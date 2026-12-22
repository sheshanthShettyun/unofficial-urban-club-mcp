"""Text and output helpers."""

import io
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout


@contextmanager
def capture_stdout() -> Iterator[io.StringIO]:
    """Buffer everything printed inside the block; yield the buffer."""
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        yield buffer
