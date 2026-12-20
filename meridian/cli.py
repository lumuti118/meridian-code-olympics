"""Command line: one deadline, a batch, a calendar file, a demo, a web page.

Exit codes are part of the contract: 0 proved, 2 refused, 64 usage.
A refusal is a successful run of this program, so it goes to stdout in
--json mode and never prints a traceback.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from .ics import to_ics
from .parser import MeridianError, Options, parse, resolve_zone

UTC = timezone.utc
DEMO = [
    "Monday 21 Dec 2026 18:00 UTC",
    "21 Desember 2026 18.00 WIB",
    "December 21, 2026 6:00 PM America/New_York",
    "2026-12-21T18:00:00Z",
    "01/02/2026 09:00 UTC",
    "21 Dec 2026 18:00 CST",
    "8 Mar 2026 02:30 America/New_York",
    "1 Nov 2026 01:30 America/New_York",
    "Tuesday 21 Dec 2026 18:00 UTC",
    "29 Feb 2026 12:00 UTC",
    "21 Dec 2026",
    "in 3 days 4 hours",
]


def human_delta(seconds: int) -> str:
    sign = "in" if seconds >= 0 else "ago"
    s = abs(seconds)
    parts = []
    for name, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        n, s = divmod(s, size)
        if n or (name == "s" and not parts):
            parts.append(f"{n}{name}")
    body = " ".join(parts[:3])
    return f"{sign} {body}" if sign == "in" else f"{body} ago"


def render(text: str, opts: Options, targets: list[str], now: datetime) -> tuple[str, int]:
    try:
        r = parse(text, opts)
    except MeridianError as e:
        lines = [f"REFUSED  {text}", f"  {e.code}: {e.message}"]
        if e.hint:
            lines.append(f"  fix: {e.hint}")
        return "\n".join(lines), 2
    lines = [f"PROVED   {text}",
             f"  UTC    {r.instant:%Y-%m-%d %H:%M:%S}Z   ({human_delta(int((r.instant-now).total_seconds()))})"]
    for t in targets:
        tz, label = resolve_zone(t, [])
        local = r.instant.astimezone(tz)
        lines.append(f"  {label:<18} {local:%Y-%m-%d %H:%M:%S} {local:%a}")
    lines += [f"  proof  {step}" for step in r.trace]
    return "\n".join(lines), 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="meridian", description=__doc__.splitlines()[0])
    p.add_argument("deadline", nargs="*", help="one deadline, quoted")
    p.add_argument("--tz", help="default zone when the input names none")
    p.add_argument("--to", action="append", default=[], metavar="ZONE",
                   help="also show the instant in this zone (repeatable)")
    p.add_argument("--order", choices=["DMY", "MDY"])
    p.add_argument("--fold", choices=["earlier", "later"])
    p.add_argument("--date-only", choices=["start", "end"])
    p.add_argument("--now", help="pin 'now' (ISO with zone) for reproducible runs")
    p.add_argument("--json", action="store_true")
    p.add_argument("--batch", action="store_true", help="one deadline per stdin line")
    p.add_argument("--ics", metavar="TITLE", help="print an .ics calendar event")
    p.add_argument("--demo", action="store_true", help="proved and refused, side by side")
    p.add_argument("--serve", type=int, metavar="PORT", help="local web page, stdlib only")
    a = p.parse_args(argv)

    try:
        now = parse(a.now).instant if a.now else datetime.now(UTC)
    except MeridianError as e:
        print(f"--now refused: {e.message}", file=sys.stderr)
        return 64
    opts = Options(now=now, default_tz=a.tz, order=a.order, fold=a.fold, date_only=a.date_only)

    if a.serve:
        from .web import serve
        return serve(a.serve)
    if a.demo:
        for text in DEMO:
            print(render(text, opts, ["Asia/Jakarta"], now)[0], "\n")
        return 0
    if a.batch:
        worst = 0
        for i, line in enumerate(sys.stdin, 1):
            if i > 10000:
                print(json.dumps({"ok": False, "error": "TOO_MANY_LINES",
                                  "message": "batch limit is 10000 lines"}))
                return 2
            line = line.rstrip("\n")
            if not line.strip():
                continue
            try:
                print(json.dumps(parse(line, opts).as_dict(now), ensure_ascii=False))
            except MeridianError as e:
                worst = 2
                print(json.dumps({**e.as_dict(), "input": line, "line": i}, ensure_ascii=False))
        return worst
    if not a.deadline:
        p.print_help()
        return 64
    text = " ".join(a.deadline)
    if a.ics:
        try:
            r = parse(text, opts)
        except MeridianError as e:
            print(f"REFUSED  {e.code}: {e.message}\n  fix: {e.hint}", file=sys.stderr)
            return 2
        sys.stdout.write(to_ics(a.ics, r.instant, description="\n".join(r.trace), now=now))
        return 0
    if a.json:
        try:
            print(json.dumps(parse(text, opts).as_dict(now), indent=2, ensure_ascii=False))
            return 0
        except MeridianError as e:
            print(json.dumps({**e.as_dict(), "input": text}, indent=2, ensure_ascii=False))
            return 2
    try:
        out, code = render(text, opts, a.to, now)
    except MeridianError as e:                      # a bad --to zone, named not crashed
        print(f"REFUSED  {e.code}: {e.message}\n  fix: {e.hint}")
        return 2
    print(out)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
