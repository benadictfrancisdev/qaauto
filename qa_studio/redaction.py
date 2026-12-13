from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]+=*", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{8,}\b"), "[JWT]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "[API_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[API_KEY]"),
    (re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"), "[TAX_ID]"),
    (re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"), "[TAX_ID]"),
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE), "[EMAIL]"),
    (re.compile(r"\b(?:\+?\d[\d ()-]{8,}\d)\b"), "[PHONE]"),
    (re.compile(r"\b(password|passwd|secret|access_token|refresh_token|api_key)\s*[:=]\s*[^\s,;]+", re.IGNORECASE), r"\1=[REDACTED]"),
]
URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)


def _redact_patterns(value: str) -> str:
    for pattern, replacement in PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def redact_sensitive_text(value: str) -> str:
    value = URL_PATTERN.sub(lambda match: redact_url(match.group(0)), value)
    return _redact_patterns(value)


def redact_url(value: str) -> str:
    try:
        parts = urlsplit(value)
        query = urlencode([(key, "[REDACTED]") for key, _ in parse_qsl(parts.query, keep_blank_values=True)])
        hostname = parts.hostname or ""
        if ":" in hostname and not hostname.startswith("["):
            hostname = f"[{hostname}]"
        netloc = f"{hostname}:{parts.port}" if parts.port is not None else hostname
        return urlunsplit((parts.scheme, netloc, parts.path, query, ""))
    except ValueError:
        return _redact_patterns(value)
