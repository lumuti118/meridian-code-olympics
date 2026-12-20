"""MERIDIAN: a deadline parser that proves the instant, or refuses to guess.

The design rule is one sentence: *an input is accepted only when it denotes
exactly one instant.*  Everything else -- an ambiguous slash date, a zone
abbreviation that means three different offsets, a local time that occurs
twice when the clocks go back, a date with no time, a two-digit year -- is a
structured refusal that names the ambiguity and how to resolve it, never a
silent guess and never a traceback.

Every accepted input comes with an audit trace: the decisions that were made,
in order, so a human can check the answer without reading this file.

Standard library only.  Time-zone rules come from ``zoneinfo`` (the system
IANA database); fixed-offset abbreviations are a small explicit table below,
because abbreviations are not in the IANA database and pretending otherwise
is how parsers go wrong.
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

__all__ = ["MeridianError", "Result", "Options", "parse", "MAX_INPUT"]

MAX_INPUT = 500  # characters; a deadline is not a novel, and bounds are a feature
UTC = timezone.utc


class MeridianError(ValueError):
    """A refusal. ``code`` is stable for programs; ``hint`` is for humans."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint

    def as_dict(self) -> dict:
        return {"ok": False, "error": self.code, "message": self.message, "hint": self.hint}


@dataclass
class Options:
    now: datetime | None = None          # aware; injected so tests are deterministic
    default_tz: str | None = None        # only used when the input names no zone
    order: str | None = None             # "DMY" or "MDY" for numeric dates
    fold: str | None = None              # "earlier" or "later" for repeated local times
    date_only: str | None = None         # "start" or "end" for a date with no time


@dataclass
class Result:
    original: str
    instant: datetime                    # always aware, always UTC
    zone_label: str
    trace: list[str] = field(default_factory=list)

    def iso(self) -> str:
        d = self.instant.astimezone(UTC)
        return f"{d.year:04d}-{d:%m-%dT%H:%M:%S}.{d.microsecond // 1000:03d}Z"

    def as_dict(self, now: datetime | None = None) -> dict:
        d = {"ok": True, "input": self.original, "utc": self.iso(),
             "epoch_seconds": int(self.instant.timestamp()) if _epoch_ok(self.instant) else None,
             "zone": self.zone_label, "trace": list(self.trace)}
        if now is not None:
            d["seconds_from_now"] = int((self.instant - now).total_seconds())
        return d


def _epoch_ok(dt: datetime) -> bool:
    return 1970 <= dt.year <= 9999 or dt.year >= 1900


# --------------------------------------------------------------------------- #
# Tables.  Explicit, small, and documented in the README.  An abbreviation is
# either unambiguous (fixed), known-ambiguous (refused by name), or unknown
# (refused).  There is no fourth, silent, category.
# --------------------------------------------------------------------------- #
FIXED_ZONES = {  # abbreviation -> (offset hours, minutes, what it means)
    "UTC": (0, 0, "Coordinated Universal Time"), "GMT": (0, 0, "Greenwich Mean Time"),
    "Z": (0, 0, "Zulu"), "WIB": (7, 0, "Western Indonesian Time"),
    "WITA": (8, 0, "Central Indonesian Time"), "WIT": (9, 0, "Eastern Indonesian Time"),
    "SGT": (8, 0, "Singapore Time"), "HKT": (8, 0, "Hong Kong Time"),
    "JST": (9, 0, "Japan Standard Time"), "KST": (9, 0, "Korea Standard Time"),
    "MSK": (3, 0, "Moscow Time"), "CET": (1, 0, "Central European Time"),
    "CEST": (2, 0, "Central European Summer Time"), "EET": (2, 0, "Eastern European Time"),
    "EEST": (3, 0, "Eastern European Summer Time"),
    "EST": (-5, 0, "Eastern Standard Time"), "EDT": (-4, 0, "Eastern Daylight Time"),
    "MST": (-7, 0, "Mountain Standard Time"), "MDT": (-6, 0, "Mountain Daylight Time"),
    "PST": (-8, 0, "Pacific Standard Time"), "PDT": (-7, 0, "Pacific Daylight Time"),
    "AKST": (-9, 0, "Alaska Standard Time"), "AKDT": (-8, 0, "Alaska Daylight Time"),
    "HST": (-10, 0, "Hawaii Standard Time"), "AEST": (10, 0, "Australian Eastern Standard"),
    "AEDT": (11, 0, "Australian Eastern Daylight"), "AWST": (8, 0, "Australian Western"),
    "NZST": (12, 0, "New Zealand Standard"), "NZDT": (13, 0, "New Zealand Daylight"),
    "NPT": (5, 45, "Nepal Time"), "IST_ID": (7, 0, ""),  # placeholder removed below
}
del FIXED_ZONES["IST_ID"]

AMBIGUOUS_ZONES = {
    "CST": "Central Standard Time (UTC-6), China Standard Time (UTC+8) or Cuba Standard Time (UTC-5)",
    "IST": "India Standard Time (UTC+5:30), Irish Standard Time (UTC+1) or Israel Standard Time (UTC+2)",
    "BST": "British Summer Time (UTC+1) or Bangladesh Standard Time (UTC+6)",
    "AST": "Atlantic Standard Time (UTC-4) or Arabia Standard Time (UTC+3)",
    "CDT": "Central Daylight Time (UTC-5) or Cuba Daylight Time (UTC-4)",
    "SST": "Samoa Standard Time (UTC-11) or Singapore Time (UTC+8)",
    "ET": "Eastern Time, which is UTC-5 or UTC-4 depending on the date",
    "PT": "Pacific Time, which is UTC-8 or UTC-7 depending on the date",
    "CT": "Central Time, which is UTC-6 or UTC-5 depending on the date",
    "MT": "Mountain Time, which is UTC-7 or UTC-6 depending on the date",
}

MONTHS = {}
for _i, _names in enumerate([
        "jan january januari", "feb february februari", "mar march maret",
        "apr april", "may mei", "jun june juni", "jul july juli",
        "aug august agu agustus", "sep sept september", "oct october okt oktober",
        "nov november", "dec december des desember"], start=1):
    for _n in _names.split():
        MONTHS[_n] = _i

WEEKDAYS = {}
for _i, _names in enumerate([
        "mon monday sen senin", "tue tues tuesday sel selasa",
        "wed wednesday rab rabu", "thu thur thurs thursday kam kamis",
        "fri friday jum jumat", "sat saturday sab sabtu",
        "sun sunday min minggu"]):  # Monday = 0, as in date.weekday()
    for _n in _names.split():
        WEEKDAYS[_n] = _i

_IANA = None


def _iana_names() -> set:
    global _IANA
    if _IANA is None:
        try:
            _IANA = set(available_timezones())
        except Exception:            # no tz database on this machine
            _IANA = set()
    return _IANA


# --------------------------------------------------------------------------- #
# Input hygiene
# --------------------------------------------------------------------------- #
_BIDI = set("‪‫‬‭‮⁦⁧⁨⁩‎‏")


def _normalise(raw, trace: list[str]) -> str:
    if not isinstance(raw, str):
        raise MeridianError("NOT_TEXT", f"input must be text, got {type(raw).__name__}")
    if len(raw) > MAX_INPUT:
        raise MeridianError("TOO_LONG",
                            f"input is {len(raw)} characters; the limit is {MAX_INPUT}",
                            "Send one deadline, not a document.")
    bad = [c for c in raw if c in _BIDI]
    if bad:
        raise MeridianError("BIDI_CONTROL",
                            "input contains Unicode direction-control characters, "
                            "so what you see may not be what it says",
                            "Retype the deadline as plain text.")
    for c in raw:
        if unicodedata.category(c) == "Cc" and c not in "\t\n\r":
            raise MeridianError("CONTROL_CHARACTER",
                                f"input contains control character U+{ord(c):04X}")
    # NFKC folds full-width digits and compatibility forms into ASCII, so
    # "２１ Ｄｅｃ" is the same deadline as "21 Dec" -- and we say so in the trace.
    s = unicodedata.normalize("NFKC", raw)
    s = s.replace("−", "-").replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+", " ", s).strip()
    if s != raw.strip():
        trace.append("normalised Unicode (NFKC), dashes and whitespace")
    if not s:
        raise MeridianError("EMPTY", "input is empty",
                            "Try: 21 Dec 2026 18:00 UTC")
    return s


# --------------------------------------------------------------------------- #
# Zones
# --------------------------------------------------------------------------- #
_OFFSET_RE = re.compile(r"^(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?$", re.I)


def resolve_zone(token: str, trace: list[str]):
    """Return (tzinfo, label). Raises a named refusal for anything unclear."""
    t = token.strip().strip("()[]")
    up = t.upper()
    if up in AMBIGUOUS_ZONES:
        raise MeridianError("AMBIGUOUS_ZONE",
                            f"{up} does not name one offset: it can mean {AMBIGUOUS_ZONES[up]}",
                            "Use an IANA name (Asia/Shanghai) or an explicit offset (UTC+8).")
    if up in FIXED_ZONES:
        h, m, what = FIXED_ZONES[up]
        off = timedelta(hours=h, minutes=m if h >= 0 else -m)
        trace.append(f"zone {up} = {what}, fixed offset {_fmt_offset(off)}")
        return timezone(off, up), up
    m = _OFFSET_RE.match(t)
    if m and (t[0] in "+-" or up.startswith(("UTC", "GMT"))):
        sign = 1 if m.group(1) == "+" else -1
        h, mins = int(m.group(2)), int(m.group(3) or 0)
        if mins > 59:
            raise MeridianError("BAD_OFFSET", f"offset minutes {mins} is not a minute")
        total = sign * (h * 60 + mins)
        if not (-12 * 60 <= total <= 14 * 60):
            raise MeridianError("BAD_OFFSET",
                                f"offset {t} is outside the real range UTC-12:00 to UTC+14:00")
        off = timedelta(minutes=total)
        trace.append(f"zone {t} = explicit fixed offset {_fmt_offset(off)}")
        return timezone(off), f"UTC{_fmt_offset(off)}"
    if t in _iana_names() or "/" in t:
        try:
            z = ZoneInfo(t)
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            raise MeridianError("UNKNOWN_ZONE", f"{t!r} is not an IANA time-zone name",
                                "Names look like Asia/Jakarta or America/New_York.")
        trace.append(f"zone {t} = IANA rules, daylight saving included")
        return z, t
    raise MeridianError("UNKNOWN_ZONE", f"{t!r} is not a time zone I can prove",
                        "Use UTC, an offset like UTC+7, or an IANA name like Asia/Jakarta.")


def _fmt_offset(off: timedelta) -> str:
    total = int(off.total_seconds() // 60)
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"{sign}{total // 60:02d}:{total % 60:02d}"


def _looks_like_zone(token: str) -> bool:
    t = token.strip("()[]")
    up = t.upper()
    if up in FIXED_ZONES or up in AMBIGUOUS_ZONES or "/" in t and not t[0].isdigit():
        return True
    if re.match(r"^(UTC|GMT)[+-]", up) or re.match(r"^[+-]\d{1,2}(:?\d{2})?$", t):
        return True
    if t in _iana_names():
        return True
    # A trailing all-caps word that is not a keyword is almost certainly a zone
    # the writer believed in; refusing it by name beats a generic parse error.
    return bool(re.match(r"^[A-Z]{2,5}$", t)) and up.lower() not in (
        set(WEEKDAYS) | set(MONTHS) | {"am", "pm"})


def _split_zone(s: str):
    parts = s.rsplit(" ", 1)
    if len(parts) == 2 and _looks_like_zone(parts[1]):
        return parts[0], parts[1].strip("()[]")
    return s, None


def _attach(naive: datetime, tz, label: str, opts: Options, trace: list[str]) -> datetime:
    """Attach a zone to a wall-clock time, proving it exists exactly once.

    The proof is a round trip: a wall time is real in a zone only if going to
    UTC and back lands on the same wall time.  Zero survivors means the clocks
    jumped over it; two means they repeated it.
    """
    survivors = {}
    for fold in (0, 1):
        aware = naive.replace(tzinfo=tz, fold=fold)
        if aware.astimezone(UTC).astimezone(tz).replace(tzinfo=None) == naive:
            survivors[aware.astimezone(UTC)] = aware
    if not survivors:
        raise MeridianError(
            "NONEXISTENT_LOCAL_TIME",
            f"{naive:%Y-%m-%d %H:%M:%S} never happens in {label}: the clocks jump over it",
            "Pick a time before or after the daylight-saving gap, or give the instant in UTC.")
    if len(survivors) == 2:
        instants = sorted(survivors)
        if opts.fold not in ("earlier", "later"):
            raise MeridianError(
                "REPEATED_LOCAL_TIME",
                f"{naive:%Y-%m-%d %H:%M:%S} happens twice in {label} "
                f"({instants[0]:%H:%M} UTC and {instants[1]:%H:%M} UTC) when the clocks go back",
                "Say which one: --fold earlier or --fold later.")
        chosen = instants[0] if opts.fold == "earlier" else instants[1]
        trace.append(f"repeated local time; took the {opts.fold} occurrence, as instructed")
        return chosen
    instant = next(iter(survivors))
    trace.append(f"wall time exists exactly once in {label} "
                 f"(offset {_fmt_offset(survivors[instant].utcoffset())})")
    return instant


# --------------------------------------------------------------------------- #
# Times and dates
# --------------------------------------------------------------------------- #
_TIME_RE = re.compile(
    r"^(\d{1,2})(?:[:.](\d{2})(?:[:.](\d{2})(?:\.(\d{1,6}))?)?)?\s*(am|pm|a\.m\.|p\.m\.)?$", re.I)


def _parse_time(text: str, trace: list[str]):
    """Return (time, extra_days). Refuses 13pm, 24:01, leap seconds, bare hours."""
    s = text.strip().lower().removeprefix("at ").strip()
    if s in ("noon", "midday", "tengah hari"):
        trace.append("noon = 12:00 local")
        return time(12, 0), 0
    if s in ("midnight", "tengah malam"):
        trace.append("midnight = 00:00 at the start of the named date")
        return time(0, 0), 0
    m = _TIME_RE.match(s)
    if not m:
        raise MeridianError("BAD_TIME", f"{text!r} is not a time of day I can prove",
                            "Times look like 18:00, 18.00, 6:30 pm, noon or midnight.")
    h = int(m.group(1))
    mins = int(m.group(2)) if m.group(2) else None
    sec = int(m.group(3)) if m.group(3) else 0
    micro = int((m.group(4) or "0").ljust(6, "0"))
    meridiem = (m.group(5) or "").replace(".", "")
    if mins is None and not meridiem:
        raise MeridianError("INCOMPLETE_TIME",
                            f"{text!r} is a bare hour; deadlines need minutes",
                            "Write 18:00, not 18.")
    mins = mins or 0
    if mins > 59:
        raise MeridianError("BAD_TIME", f"minute {mins} does not exist")
    if sec == 60:
        raise MeridianError("LEAP_SECOND",
                            "23:59:60 is a leap second; civil time zones do not carry it, "
                            "so I will not pretend to place it",
                            "Give the instant as 00:00:00 of the next day.")
    if sec > 60:
        raise MeridianError("BAD_TIME", f"second {sec} does not exist")
    if meridiem:
        if not 1 <= h <= 12:
            raise MeridianError("BAD_TIME", f"{h} {meridiem} does not exist on a 12-hour clock")
        h = h % 12 + (12 if meridiem == "pm" else 0)
        trace.append(f"12-hour clock: {text.strip()} = {h:02d}:{mins:02d}")
    if h == 24:
        if (mins, sec, micro) != (0, 0, 0):
            raise MeridianError("BAD_TIME", "24:00 is the end of the day; 24:01 is nothing")
        trace.append("24:00 = 00:00 of the following day (ISO 8601)")
        return time(0, 0), 1
    if h > 24:
        raise MeridianError("BAD_TIME", f"hour {h} does not exist")
    return time(h, mins, sec, micro), 0


def _make_date(y: int, mo: int, d: int, trace: list[str]) -> date:
    if not 1 <= mo <= 12:
        raise MeridianError("BAD_DATE", f"month {mo} does not exist")
    last = calendar.monthrange(y, mo)[1] if 1 <= y <= 9999 else 31
    if not 1 <= d <= last:
        raise MeridianError("BAD_DATE",
                            f"{calendar.month_name[mo]} {y} has {last} days, so day {d} does not exist")
    try:
        return date(y, mo, d)
    except ValueError as e:
        raise MeridianError("BAD_DATE", str(e))


def _year(text: str) -> int:
    if len(text) != 4:
        raise MeridianError("AMBIGUOUS_YEAR",
                            f"year {text!r} does not say which century",
                            "Write all four digits: 2026.")
    y = int(text)
    if y == 0:
        raise MeridianError("BAD_DATE", "there is no year 0 in the civil calendar")
    return y


def _finish(d: date, time_text, zone_token, opts, trace, weekday=None):
    if weekday is not None and d.weekday() != weekday:
        raise MeridianError(
            "WEEKDAY_MISMATCH",
            f"the input says {calendar.day_name[weekday]}, but {d.isoformat()} "
            f"is a {calendar.day_name[d.weekday()]}",
            "One of the two is a typo; I will not choose for you.")
    if weekday is not None:
        trace.append(f"weekday check: {d.isoformat()} really is a {calendar.day_name[weekday]}")
    if time_text is None or not str(time_text).strip():
        if opts.date_only not in ("start", "end"):
            raise MeridianError(
                "MISSING_TIME",
                f"{d.isoformat()} is a whole day, not an instant: a deadline at the "
                "start of it and one at the end are 24 hours apart",
                "Add a time, or say --date-only start|end.")
        t, extra = (time(0, 0), 0) if opts.date_only == "start" else (time(23, 59, 59, 999000), 0)
        trace.append(f"date only; took the {opts.date_only} of the day, as instructed")
    else:
        t, extra = _parse_time(str(time_text), trace)
    if zone_token is None:
        if not opts.default_tz:
            raise MeridianError(
                "MISSING_ZONE",
                "no time zone: the same wall time is 26 different instants around the world, "
                "and this machine's zone is not evidence about yours",
                "Add UTC, an offset like UTC+7, or an IANA name like Asia/Jakarta.")
        zone_token = opts.default_tz
        trace.append(f"no zone in the input; used the caller's default {zone_token}")
    tz, label = resolve_zone(zone_token, trace)
    naive = datetime.combine(d + timedelta(days=extra), t)
    return _attach(naive, tz, label, opts, trace), label


# --------------------------------------------------------------------------- #
# Grammars
# --------------------------------------------------------------------------- #
_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?)"
    r"(?:\s*(Z|[+-]\d{2}:?\d{2}|[+-]\d{2})|\s+([A-Za-z][A-Za-z0-9_+\-/]*))?)?$", re.I)
_NAMED_A = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)?[ \-]([A-Za-z]+)\.?[ ,\-]+(\d{2,4})"
                      r"(?:\s+(?:at\s+)?(.+))?$", re.I)
_NAMED_B = re.compile(r"^([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{2,4})"
                      r"(?:\s+(?:at\s+)?(.+))?$", re.I)
_NUM_YMD = re.compile(r"^(\d{4})[/.](\d{1,2})[/.](\d{1,2})(?:\s+(?:at\s+)?(.+))?$")
_NUM_AMB = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})(?:\s+(?:at\s+)?(.+))?$")
_EPOCH = re.compile(r"^@?(-?\d+)\s*(s|ms|seconds|milliseconds)?$", re.I)
_UNITS = {"second": "seconds", "seconds": "seconds", "sec": "seconds", "s": "seconds",
          "minute": "minutes", "minutes": "minutes", "min": "minutes", "m": "minutes",
          "hour": "hours", "hours": "hours", "h": "hours", "hr": "hours", "hrs": "hours",
          "day": "days", "days": "days", "d": "days", "week": "weeks", "weeks": "weeks",
          "w": "weeks", "month": "months", "months": "months", "year": "years", "years": "years",
          "detik": "seconds", "menit": "minutes", "jam": "hours", "hari": "days",
          "minggu": "weeks", "bulan": "months", "tahun": "years"}


def _relative(s: str, opts, trace):
    m = re.match(r"^(?:in|dalam)\s+(.+)$", s, re.I) or re.match(r"^(.+?)\s+from now$", s, re.I)
    ago = re.match(r"^(.+?)\s+ago$", s, re.I)
    if not m and not ago:
        return None
    body, sign = (ago.group(1), -1) if ago else (m.group(1), 1)
    pairs = re.findall(r"(\d{1,9})\s*([A-Za-z]+)", body)
    if not pairs or re.sub(r"\b(?:and|dan)\b|[,\s]", "", re.sub(r"\d{1,9}\s*[A-Za-z]+", "", body)):
        # leftover junk (or a decimal like 1.5 hours) must not be silently dropped
        if re.search(r"\d\.\d", body):
            raise MeridianError("FRACTIONAL_DURATION",
                                "fractional durations hide rounding; 1.5 hours is 90 minutes",
                                "Write whole units: in 90 minutes.")
        raise MeridianError("BAD_DURATION", f"{body!r} is not a duration I can prove",
                            "Durations look like: in 3 days 4 hours")
    seen, amounts = set(), {}
    for n, unit in pairs:
        key = _UNITS.get(unit.lower())
        if key is None:
            raise MeridianError("BAD_DURATION", f"{unit!r} is not a unit of time I know")
        if key in seen:
            raise MeridianError("BAD_DURATION", f"{key} appears twice; add them up yourself")
        seen.add(key)
        amounts[key] = sign * int(n)
    if abs(amounts.get("years", 0)) > 200 or abs(amounts.get("days", 0)) > 73000 \
            or abs(amounts.get("seconds", 0)) > 6_300_000_000:
        raise MeridianError("OUT_OF_RANGE", "that duration leaves the calendar this tool proves")
    now = _now(opts).astimezone(UTC)
    months = amounts.pop("months", 0) + 12 * amounts.pop("years", 0)
    base = now
    if months:
        total = (now.year * 12 + now.month - 1) + months
        y, mo = divmod(total, 12)
        mo += 1
        last = calendar.monthrange(y, mo)[1]
        d = min(now.day, last)
        if d != now.day:
            trace.append(f"calendar months: day {now.day} does not exist in "
                         f"{calendar.month_name[mo]} {y}, clamped to {d}")
        base = now.replace(year=y, month=mo, day=d)
        trace.append(f"calendar arithmetic for months/years, from {now:%Y-%m-%d} UTC")
    delta = timedelta(weeks=amounts.get("weeks", 0), days=amounts.get("days", 0),
                      hours=amounts.get("hours", 0), minutes=amounts.get("minutes", 0),
                      seconds=amounts.get("seconds", 0))
    trace.append(f"relative to now = {now:%Y-%m-%dT%H:%M:%SZ}; "
                 "a day here is exactly 24 hours, because the arithmetic is in UTC")
    return base + delta, "UTC"


def _now(opts) -> datetime:
    n = opts.now or datetime.now(UTC)
    if n.tzinfo is None:
        raise MeridianError("NAIVE_NOW", "the supplied 'now' has no time zone")
    return n


def _day_words(s: str, zone_token, opts, trace):
    low = s.lower()
    m = re.match(r"^(today|tomorrow|yesterday|hari ini|besok|kemarin)(?:\s+(?:at\s+)?(.+))?$", low)
    rel = None
    if m:
        rel = {"today": 0, "hari ini": 0, "tomorrow": 1, "besok": 1,
               "yesterday": -1, "kemarin": -1}[m.group(1)]
        time_text, word = m.group(2), m.group(1)
    else:
        m = re.match(r"^(next|last)\s+([a-z]+)(?:\s+(?:at\s+)?(.+))?$", low)
        if not m or m.group(2) not in WEEKDAYS:
            return None
        time_text, word = m.group(3), f"{m.group(1)} {m.group(2)}"
    # "Tomorrow" is a different date in Jakarta and in New York, so the zone
    # has to be settled before the date can be.
    if zone_token is None and not opts.default_tz:
        raise MeridianError("MISSING_ZONE",
                            f"{word!r} depends on where you are standing",
                            "Add a zone: tomorrow 09:00 Asia/Jakarta")
    tz, label = resolve_zone(zone_token or opts.default_tz, trace)
    here = _now(opts).astimezone(tz).date()
    if rel is not None:
        d = here + timedelta(days=rel)
    else:
        target, direction = WEEKDAYS[m.group(2)], (1 if m.group(1) == "next" else -1)
        step = (target - here.weekday()) * direction % 7 or 7   # strictly after/before today
        d = here + timedelta(days=direction * step)
        trace.append(f"{word} means strictly {'after' if direction > 0 else 'before'} "
                     f"today in {label}, so {d.isoformat()}")
    trace.append(f"today in {label} is {here.isoformat()}; {word} is {d.isoformat()}")
    return _finish(d, time_text, zone_token or opts.default_tz, opts, trace)


def _epoch(s: str, trace):
    m = _EPOCH.match(s)
    if not m or not re.search(r"\d{5,}", s) and not m.group(2):
        return None
    digits, unit = m.group(1), (m.group(2) or "").lower()
    n = int(digits)
    if unit in ("ms", "milliseconds"):
        seconds, why = n / 1000, "unit given: milliseconds"
    elif unit:
        seconds, why = float(n), "unit given: seconds"
    elif len(digits.lstrip("-")) == 10:
        seconds, why = float(n), "10 digits: epoch seconds"
    elif len(digits.lstrip("-")) == 13:
        seconds, why = n / 1000, "13 digits: epoch milliseconds"
    else:
        raise MeridianError("AMBIGUOUS_EPOCH",
                            f"{digits} has {len(digits.lstrip('-'))} digits; bare epoch values are "
                            "only provable at 10 (seconds) or 13 (milliseconds)",
                            "Say the unit: 1798761600s or 1798761600000ms.")
    if not (-62135596800 <= seconds <= 253402300799):
        raise MeridianError("OUT_OF_RANGE", "that epoch value is outside years 1 to 9999")
    trace.append(f"epoch value, {why}")
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds), "UTC"


def parse(raw, opts: Options | None = None) -> Result:
    """Parse one deadline. Returns a Result, or raises MeridianError. Nothing else."""
    opts = opts or Options()
    trace: list[str] = []
    try:
        return _parse(raw, opts, trace)
    except MeridianError:
        raise
    except (ValueError, OverflowError, KeyError) as e:   # calendar edges, never a traceback
        raise MeridianError("OUT_OF_RANGE", f"that date leaves the provable calendar: {e}")


def _parse(raw, opts, trace) -> Result:
    s = _normalise(raw, trace)
    original = raw if isinstance(raw, str) else s

    weekday = None
    m = re.match(r"^([A-Za-z]+)\.?,\s+(.+)$", s) or re.match(r"^([A-Za-z]+)\.?\s+(\d.+)$", s)
    if m and m.group(1).lower() in WEEKDAYS:
        weekday, s = WEEKDAYS[m.group(1).lower()], m.group(2)

    m = _ISO_RE.match(s)
    if m:
        d = _make_date(_year(m.group(1)), int(m.group(2)), int(m.group(3)), trace)
        trace.append("ISO 8601 date: year-month-day, no other reading exists")
        instant, label = _finish(d, m.group(4), m.group(5) or m.group(6), opts, trace, weekday)
        return Result(original, instant, label, trace)

    body, zone_token = _split_zone(s)

    got = _epoch(body, trace) if zone_token is None else None
    if got is None:
        got = _relative(body, opts, trace)
    if got is None:
        got = _day_words(body, zone_token, opts, trace)
    if got is not None:
        return Result(original, got[0], got[1], trace)

    m = _NAMED_A.match(body)
    if m and m.group(2).lower() in MONTHS:
        d = _make_date(_year(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)), trace)
        trace.append(f"named month {m.group(2)!r}: day and month cannot be swapped")
        instant, label = _finish(d, m.group(4), zone_token, opts, trace, weekday)
        return Result(original, instant, label, trace)
    m = _NAMED_B.match(body)
    if m and m.group(1).lower() in MONTHS:
        d = _make_date(_year(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)), trace)
        trace.append(f"named month {m.group(1)!r}: day and month cannot be swapped")
        instant, label = _finish(d, m.group(4), zone_token, opts, trace, weekday)
        return Result(original, instant, label, trace)

    m = _NUM_YMD.match(body)
    if m:
        d = _make_date(_year(m.group(1)), int(m.group(2)), int(m.group(3)), trace)
        trace.append("year first: the only numeric order that cannot be misread")
        instant, label = _finish(d, m.group(4), zone_token, opts, trace, weekday)
        return Result(original, instant, label, trace)

    m = _NUM_AMB.match(body)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), _year(m.group(3))
        if a > 12 and b <= 12:
            d, why = _make_date(y, b, a, trace), f"{a} cannot be a month, so this is day/month"
        elif b > 12 and a <= 12:
            d, why = _make_date(y, a, b, trace), f"{b} cannot be a month, so this is month/day"
        elif a > 12 and b > 12:
            raise MeridianError("BAD_DATE", f"neither {a} nor {b} can be a month")
        elif a == b:
            d, why = _make_date(y, a, b, trace), "day and month are the same number; both readings agree"
        elif opts.order in ("DMY", "MDY"):
            mo, day = (b, a) if opts.order == "DMY" else (a, b)
            d, why = _make_date(y, mo, day, trace), f"ambiguous numbers; used the caller's {opts.order}"
        else:
            raise MeridianError(
                "AMBIGUOUS_DATE",
                f"{a}/{b}/{y} is {date(y, b, a):%d %B} in most of the world and "
                f"{date(y, a, b):%d %B} in the United States",
                "Name the month, use 2026-02-01, or pass --order DMY|MDY.")
        trace.append(why)
        instant, label = _finish(d, m.group(4), zone_token, opts, trace, weekday)
        return Result(original, instant, label, trace)

    raise MeridianError(
        "UNRECOGNISED",
        f"{s!r} is not a deadline shape I can prove",
        "Shapes I prove: '21 Dec 2026 18:00 UTC', '2026-12-21T18:00Z', "
        "'tomorrow 09:00 Asia/Jakarta', 'in 3 days 4 hours', epoch seconds.")
