"""PII-safe server error logging (the filter `trust portal serve` attaches to uvicorn.error)."""
import logging
import sys

from trustportal.logsafe import PiiSafeErrors, install_on_uvicorn


def _boom(who: str):
    raise ValueError(f"{who} leaked")          # the message is built at run time, as real ones are: source text is code, not data


class _Cap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.out: list[str] = []

    def emit(self, record):
        self.out.append(self.format(record))


def test_filter_keeps_type_and_frames_but_not_the_message():
    addr = "alice@example.com"
    log = logging.getLogger("test.logsafe")
    flt, h = PiiSafeErrors(), _Cap()
    log.addFilter(flt)
    log.addHandler(h)
    log.propagate = False
    try:
        try:
            _boom(addr)
        except ValueError:
            log.error("Exception in ASGI application\n", exc_info=sys.exc_info())
        log.error("plain line for %s", "bob-id")                       # records without exc_info pass through unchanged
    finally:
        log.removeHandler(h)
        log.removeFilter(flt)
    text = h.out[0]
    assert "alice@example.com" not in text
    assert not any(line.startswith("ValueError:") for line in text.splitlines())      # no final "Type: message" line
    assert text.startswith("Exception in ASGI application: ValueError")
    assert "test_logsafe.py" in text and "in _boom" in text and "raise ValueError" in text   # frames are kept
    assert h.out[1] == "plain line for bob-id"


def test_chained_exceptions_never_surface_their_messages():
    who = "carol@example.com"                      # built into the messages at run time: no source line holds the address
    log = logging.getLogger("test.logsafe.chain")
    flt, h = PiiSafeErrors(), _Cap()
    log.addFilter(flt)
    log.addHandler(h)
    log.propagate = False
    try:
        try:
            try:
                raise KeyError(who)
            except KeyError as inner:
                raise RuntimeError(who) from inner
        except RuntimeError:
            log.exception("boom")
    finally:
        log.removeHandler(h)
        log.removeFilter(flt)
    assert "example.com" not in h.out[0] and "RuntimeError" in h.out[0]


def test_install_on_uvicorn_is_idempotent():
    lg = logging.getLogger("uvicorn.error")
    before = [f for f in lg.filters if isinstance(f, PiiSafeErrors)]
    try:
        install_on_uvicorn()
        install_on_uvicorn()
        assert len([f for f in lg.filters if isinstance(f, PiiSafeErrors)]) == max(len(before), 1)
    finally:
        for f in [f for f in lg.filters if isinstance(f, PiiSafeErrors)]:
            lg.removeFilter(f)
        for f in before:
            lg.addFilter(f)


def test_app_factory_installs_the_filter_once(env, monkeypatch):
    """`uvicorn trustportal.app:app_factory --factory` (not only `trust portal serve`) must log PII-safe errors."""
    from trustportal.app import app_factory
    lg = logging.getLogger("uvicorn.error")
    before = [f for f in lg.filters if isinstance(f, PiiSafeErrors)]
    for f in before:
        lg.removeFilter(f)
    monkeypatch.setenv("TRUST_CLIENT", env.slug)
    try:
        app_factory()
        app_factory()
        assert len([f for f in lg.filters if isinstance(f, PiiSafeErrors)]) == 1
    finally:
        for f in [f for f in lg.filters if isinstance(f, PiiSafeErrors)]:
            lg.removeFilter(f)
        for f in before:
            lg.addFilter(f)
