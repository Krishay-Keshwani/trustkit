"""Strip secrets (always) and optionally mask emails before evidence is written."""
from __future__ import annotations

import re

_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[PRIVATE KEY REDACTED]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "AKIA****REDACTED"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"), "gh*_REDACTED"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"), "github_pat_REDACTED"),
    (re.compile(r'("(?:SecretAccessKey|SessionToken|password|Password|secret|client_secret|token)"\s*:\s*)"[^"]*"'), r'\1"REDACTED"'),
]
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def redact(text: str, mask_emails: bool = False) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    if mask_emails:
        text = _EMAIL.sub(r"\1***@\2", text)
    return text
