"""
DevPilot AI - URL helpers shared by the test executor and demo mode.
"""

import urllib.parse
from typing import Optional


def _port(parsed: urllib.parse.ParseResult) -> int:
    return parsed.port or (443 if parsed.scheme == "https" else 80)


def decoded_path(path: str) -> str:
    """Percent-decode a path until it stops changing (so double encoding can't hide anything)."""
    for _ in range(5):
        decoded = urllib.parse.unquote(path)
        if decoded == path:
            break
        path = decoded
    return path


def has_dot_segments(url: str) -> bool:
    """True if the URL path contains '.' or '..' segments (also when percent-encoded)."""
    path = urllib.parse.urlparse(url).path
    return any(decoded_path(seg) in (".", "..") for seg in path.split("/"))


def is_under(path: str, prefix: str) -> bool:
    """Case-insensitive, encoding-proof check that a path is `prefix` or below it.

    Empty segments are dropped, so '//admin' and '/%61dmin' both count as '/admin'.
    """
    segments = [s for s in decoded_path(path).lower().split("/") if s]
    wanted = [s for s in prefix.lower().split("/") if s]
    return segments[: len(wanted)] == wanted


def relative_to_target(url: str, target: str) -> Optional[str]:
    """Path of `url` relative to `target` if it is the same origin and under its base path, else None."""
    pa, pb = urllib.parse.urlparse(url), urllib.parse.urlparse(target)
    if (pa.scheme, (pa.hostname or "").lower(), _port(pa)) != (pb.scheme, (pb.hostname or "").lower(), _port(pb)):
        return None
    base = pb.path.rstrip("/")
    path = pa.path
    if path.rstrip("/") == base:
        return "/"
    if path.startswith(base + "/"):
        return path[len(base):]
    return None


def is_within_target(url: str, target: str) -> bool:
    return relative_to_target(url, target) is not None
