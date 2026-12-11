"""
DevPilot AI - URL helpers shared by the test executor and demo mode.
"""

import urllib.parse
from typing import Optional


def _port(parsed: urllib.parse.ParseResult) -> int:
    return parsed.port or (443 if parsed.scheme == "https" else 80)


def has_dot_segments(url: str) -> bool:
    """True if the URL path contains '.' or '..' segments (also when percent-encoded)."""
    path = urllib.parse.urlparse(url).path
    return any(urllib.parse.unquote(seg) in (".", "..") for seg in path.split("/"))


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
