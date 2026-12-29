"""A job that takes as long as it is told to, for the reset tests."""

import time


def take(seconds: float) -> None:
    time.sleep(seconds)
