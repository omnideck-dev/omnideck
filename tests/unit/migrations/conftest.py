"""Record which migration steps the real runner starts."""

import logging
from collections.abc import Iterator

import pytest

_PREFIX = "Running migration: "


class _StepRecorder(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.steps: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if message.startswith(_PREFIX):
            self.steps.append(message.removeprefix(_PREFIX))


@pytest.fixture
def ran() -> Iterator[list[str]]:
    """The names of the migration steps started during the test, in order."""
    logger = logging.getLogger("migrations")
    recorder = _StepRecorder()
    level = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(recorder)
    try:
        yield recorder.steps
    finally:
        logger.removeHandler(recorder)
        logger.setLevel(level)
