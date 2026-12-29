"""Credential lookup and retry hints for the standalone search clients."""
from __future__ import annotations

from email.utils import parsedate_to_datetime
import math
import os
from pathlib import Path
import re
import time


def _usable(value: str | None) -> str:
    value = (value or "").strip()
    if not value or value.startswith("$") or any(c.isspace() for c in value):
        return ""
    return value


def _read_key_file(path: Path, names: tuple[str, ...], *, dedicated: bool = False) -> str:
    try:
        if not path.is_file():
            return ""
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
    except (OSError, UnicodeError):
        return ""
    values = {}
    for line in lines:
        label, sep, raw = line.removeprefix("export ").strip().partition("=")
        if sep and label.strip() in names:
            raw = re.split(r"\s+#", raw, maxsplit=1)[0].strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
                raw = raw[1:-1]
            values[label.strip()] = _usable(raw)
    for name in names:
        if values.get(name):
            return values[name]
    # Only a single, provider-specific key file may contain an unlabelled token.
    if dedicated and len(lines) == 1 and not values:
        token = lines[0].strip("'\"")
        if len(token) >= 12 and token not in names and "=" not in token.rstrip("="):
            return _usable(token)
    return ""


def seek_api_key(names: tuple[str, ...]) -> str:
    """Read the current environment first. Never reuse a previous request's key."""
    for name in names:
        key = _usable(os.environ.get(name))
        if key:
            return key

    home = Path.home()
    prime = home / ".prime"
    keys = prime / "agent" / "keys"
    stem = names[0].split("_")[0].lower()
    override = os.environ.get("PRIME_DOTENV")
    if override:
        key = _read_key_file(Path(override), names)
        if key:
            return key

    for path in (keys / f"{stem}.key", *(keys / f"{name.lower()}.key" for name in names),
                 prime / "keys" / f"{stem}.env", home / f".{stem}.env"):
        key = _read_key_file(path, names, dedicated=True)
        if key:
            return key

    for path in (keys / "secrets.env", prime / "agent" / ".env", prime / ".env",
                 home / ".config" / "prime" / "env", home / ".env"):
        key = _read_key_file(path, names)
        if key:
            return key
    return ""


# Leave longer waits up to the caller. Never shorten a provider's delay.
MAX_RETRY_WAIT = 8.0


def retry_after_seconds(resp, fallback: float | None = None) -> float | None:
    if resp is None:
        return fallback
    raw = (resp.headers.get("Retry-After") or resp.headers.get("retry-after") or "").strip()
    if not raw:
        return fallback
    try:
        seconds = float(raw)
    except ValueError:
        try:
            seconds = max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
        except (ValueError, TypeError, OSError, OverflowError):
            return fallback
    return seconds if math.isfinite(seconds) and seconds >= 0 else fallback
