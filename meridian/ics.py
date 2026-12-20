"""RFC 5545 calendar export, written by hand because the edges are the point.

Text values escape backslash, semicolon, comma and newlines; lines fold at
75 *octets* (not characters) without ever splitting a UTF-8 sequence; the
instant is written in UTC so no VTIMEZONE can disagree with the parser.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

UTC = timezone.utc


def _escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
                .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))


def _fold(line: str) -> list[str]:
    out, cur = [], ""
    for ch in line:
        limit = 75 if not out else 74          # continuation lines carry a leading space
        if len((cur + ch).encode("utf-8")) > limit:
            out.append(cur)
            cur = ch
        else:
            cur += ch
    out.append(cur)
    return [out[0]] + [" " + p for p in out[1:]]


def to_ics(title: str, instant: datetime, *, minutes: int = 30,
           description: str = "", now: datetime | None = None) -> str:
    if instant.tzinfo is None:
        raise ValueError("instant must be aware")
    if not 1 <= minutes <= 60 * 24 * 30:
        raise ValueError("duration must be between 1 minute and 30 days")
    start = instant.astimezone(UTC)
    stamp = (now or datetime.now(UTC)).astimezone(UTC)
    uid = hashlib.sha256(f"{title}\0{start.isoformat()}".encode()).hexdigest()[:24]
    fmt = "%Y%m%dT%H%M%SZ"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//MERIDIAN//deadline parser//EN",
             "BEGIN:VEVENT", f"UID:{uid}@meridian", f"DTSTAMP:{stamp:{fmt}}",
             f"DTSTART:{start:{fmt}}", f"DTEND:{start + timedelta(minutes=minutes):{fmt}}",
             f"SUMMARY:{_escape(title)}"]
    if description:
        lines.append(f"DESCRIPTION:{_escape(description)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    folded: list[str] = []
    for line in lines:
        folded += _fold(line)
    return "\r\n".join(folded) + "\r\n"
