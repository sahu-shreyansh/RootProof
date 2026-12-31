"""A browser from a Playwright server, which runs in Docker so nothing is installed here.

It keeps no traces, screenshots or recordings.
"""

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from playwright.sync_api import Error, Page, sync_playwright

from rootproof.connectors.browser import TEST_RUN_MARKER, BrowserFailure, SeenRequest

APP_URL = os.environ.get("SHOPLAB_URL") or "http://localhost:3000"
SERVER = os.environ.get("PLAYWRIGHT_SERVER") or "ws://127.0.0.1:3005/"
VIEWPORTS = {"desktop": {"width": 1280, "height": 800}, "mobile": {"width": 390, "height": 844}}


@dataclass
class _Session:
    page: Page
    requests: list[SeenRequest] = field(default_factory=list)


class PlaywrightBrowser:
    def __init__(self, app_url: str = APP_URL, server: str = SERVER) -> None:
        self.app_url = app_url
        self.server = server

    @contextmanager
    def session(self, device: str) -> Iterator[_Session]:
        with sync_playwright() as playwright:
            try:
                # The browser reaches localhost through this process, so the app's address is
                # the same inside the server's container as outside it.
                browser = playwright.chromium.connect(
                    self.server, timeout=30_000, expose_network="<loopback>"
                )
            except Error:
                raise BrowserFailure("can't reach the browser server") from None
            try:
                context = browser.new_context(
                    base_url=self.app_url,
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
