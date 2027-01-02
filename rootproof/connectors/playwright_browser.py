"""A browser from a Playwright server in a container of its own, one for each run.

Nothing is installed here, and what the browser can reach is in docker_sandbox. It keeps no
traces, screenshots or recordings.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from playwright.sync_api import Error, Page, sync_playwright

from rootproof.connectors.browser import TEST_RUN_MARKER, BrowserFailure, SeenRequest
from rootproof.connectors.docker_sandbox import DockerSandbox

VIEWPORTS = {"desktop": {"width": 1280, "height": 800}, "mobile": {"width": 390, "height": 844}}


@dataclass
class _Session:
    page: Page
    requests: list[SeenRequest] = field(default_factory=list)


class PlaywrightBrowser:
    def __init__(self, sandbox: DockerSandbox | None = None) -> None:
        self.sandbox = sandbox or DockerSandbox()

    @contextmanager
    def session(self, device: str) -> Iterator[_Session]:
        with self.sandbox.start() as box, sync_playwright() as playwright:
            try:
                browser = playwright.chromium.connect(box.server, timeout=30_000)
            except Error:
                raise BrowserFailure("can't reach the browser server") from None
            try:
                context = browser.new_context(
                    base_url=box.app_url,
                    viewport=VIEWPORTS[device],
                    user_agent=_user_agent(browser.version),
                )
                context.set_default_timeout(30_000)
                session = _Session(context.new_page())
                unfinished = _watch(session)
                try:
                    yield session
                finally:
                    _settle(session.page, unfinished)
            finally:
                browser.close()


def _user_agent(version: str) -> str:
    """An ordinary browser's, with the mark that tells a test run from a customer."""
    return (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{version} Safari/537.36 {TEST_RUN_MARKER}"
    )


def _watch(session: _Session) -> set:
    """Record what the app answers, and keep track of the requests still running."""
    unfinished: set = set()

    def answered(response) -> None:
        if request_id := response.headers.get("x-request-id"):
            path = urlsplit(response.url).path
            method, status = response.request.method, response.status
            session.requests.append(SeenRequest(request_id, method, path, status))

    session.page.on("request", unfinished.add)
    session.page.on("requestfinished", unfinished.discard)
    session.page.on("requestfailed", unfinished.discard)
    session.page.on("response", answered)
    return unfinished


def _settle(page: Page, unfinished: set, wait_s: float = 10) -> None:
    """A run ends only when its own requests have, so none of them runs into the next one."""
    deadline = time.monotonic() + wait_s
    with suppress(Error):  # the page may be gone already
        while unfinished and time.monotonic() < deadline:
            page.wait_for_timeout(100)
