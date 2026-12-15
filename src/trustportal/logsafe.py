"""PII-safe server error logs.

An unhandled error reaches uvicorn, which logs "Exception in ASGI application" with the full traceback, and Python's
traceback ends with ``str(exception)``. That text can hold anything a library put in it: an email address, a row, a
path. This filter rewrites such records to the exception *type* plus the stack frames (file, line, function, source
line), which is what is needed to find the bug, and drops the message, its arguments and ``exc_info``.

Scope: records of the ``uvicorn.error`` logger only (the ASGI "Exception in ASGI application" record). Application
loggers and other libraries' loggers are not touched; they must not log exception messages themselves. An
``ExceptionGroup``'s sub-exceptions are not walked: the chain follows ``__cause__``/``__context__`` only, so their
messages are not logged either (nor are their frames).
"""
from __future__ import annotations

import logging
import traceback

_MAX_CHAIN = 5


def _chain(exc: BaseException | None):
    """The exception, then what caused it (explicit `from`, else the one being handled), without repeats."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen and len(seen) < _MAX_CHAIN:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)


def safe_traceback(exc_info) -> str:
    """'<Type>' plus frames for each exception in the chain; never `str(exc)` or `exc.args`."""
    etype, exc, tb = exc_info
    out: list[str] = []
    for i, e in enumerate(_chain(exc if exc is not None else None)):
        frames = "".join(traceback.format_tb(tb if i == 0 else e.__traceback__)).rstrip()
        label = type(e).__name__ if i else (etype.__name__ if etype else type(e).__name__)
        out.append(("caused by: " if i else "") + label + ("\nTraceback (most recent call last):\n" + frames if frames else ""))
    if not out:
        out.append(etype.__name__ if etype else "unknown error")
    return "\n".join(out)


class PiiSafeErrors(logging.Filter):
    """Rewrites records that carry an exception; every other record passes through untouched."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info and record.exc_info[0] is not None:
            record.msg = f"Exception in ASGI application: {safe_traceback(record.exc_info)}"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def install_on_uvicorn() -> None:
    """Attach the filter to uvicorn's error logger once (uvicorn's own log setup leaves logger filters alone)."""
    lg = logging.getLogger("uvicorn.error")
    if not any(isinstance(f, PiiSafeErrors) for f in lg.filters):
        lg.addFilter(PiiSafeErrors())
