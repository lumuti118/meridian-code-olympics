# MERIDIAN

**Code Olympics Winter 2026 — Precision lane.**

A deadline parser that **proves the instant, or refuses to guess**.

Most date parsers answer every input. That is the bug. `01/02/2026` is two
different days. `CST` is three different offsets. `02:30` on the morning the
clocks jump forward never happens at all, and `01:30` on the morning they go
back happens twice. A parser that quietly picks one has not parsed your
deadline — it has invented one, and you find out after the deadline.

MERIDIAN has one rule: **an input is accepted only when it denotes exactly one
instant.** Everything else is a structured refusal that names the ambiguity
and tells you how to resolve it. Every accepted input comes with an audit
trace of the decisions that were made, so the answer can be checked without
reading the code.

I built this in Jakarta, where this competition's own deadline — Monday
21 December 2026, 18:00 UTC — is 01:00 on *Tuesday*. Getting that wrong by a
day is not a hypothetical.

## Run it (one minute, nothing to install)

Python 3.9+, standard library only. No dependencies, no build step, no keys.

```sh
git clone <this repository> && cd meridian-code-olympics
python3 -m meridian --demo                                   # proved and refused, side by side
python3 -m meridian "Monday 21 Dec 2026 18:00 UTC" --to Asia/Jakarta --to America/New_York
python3 -m meridian "01/02/2026 09:00 UTC"                  # refused, and why
python3 -m meridian --serve 8000                             # web page at 127.0.0.1:8000
```

**Tests — one command:**

```sh
python3 -m unittest discover -s tests -v
```

37 tests, about half a second, no network. `DEMO.txt` is a captured demo run.

## What it looks like

```
PROVED   Monday 21 Dec 2026 18:00 UTC
  UTC    2026-12-21 18:00:00Z   (in 1d 14h)
  Asia/Jakarta       2026-12-22 01:00:00 Tue
  proof  named month 'Dec': day and month cannot be swapped
  proof  weekday check: 2026-12-21 really is a Monday
  proof  zone UTC = Coordinated Universal Time, fixed offset +00:00
  proof  wall time exists exactly once in UTC (offset +00:00)

REFUSED  8 Mar 2026 02:30 America/New_York
  NONEXISTENT_LOCAL_TIME: 2026-03-08 02:30:00 never happens in
  America/New_York: the clocks jump over it
  fix: Pick a time before or after the daylight-saving gap, or give the
  instant in UTC.
```

## Shapes it proves

| Shape | Example |
|---|---|
| ISO 8601 | `2026-12-21T18:00:00Z`, `2026-12-21T20:00+02:00`, `2026-12-21 18:00 Asia/Jakarta` |
| Named month, English or Indonesian | `21 Dec 2026 18:00 UTC`, `December 21, 2026 6:00 PM America/New_York`, `Senin 21 Desember 2026 18.00 WIB` |
| Numeric, when only one reading exists | `21/12/2026`, `12/21/2026`, `2026/12/21`, `05/05/2026` |
| Day words, in a named zone | `tomorrow 09:00 Asia/Jakarta`, `besok 09.00 WIB`, `next Friday 18:00 UTC` |
| Relative | `in 3 days 4 hours`, `2 hours ago`, `dalam 2 jam 30 menit`, `in 1 month` |
| Epoch | `1798761600`, `1798761600000`, `@1798761600s` |
| Clock edges | `24:00`, `12:00 am`, `noon`, `midnight`, seconds and fractions |

Zones: IANA names with full daylight-saving rules, explicit offsets
(`UTC+5:30`, `+0700`), and a small explicit table of *unambiguous*
abbreviations (UTC, WIB/WITA/WIT, CET, EST, JST, NPT at +5:45, …).

## Edge cases covered — and tested

Every line below is a test, not a claim.

**Ambiguity refused by name:** slash dates where both readings exist ·
`CST`/`IST`/`BST`/`AST`/`CDT`/`SST` and the season-dependent `ET`/`PT`/`CT`/`MT` ·
two-digit years · a date with no time (start and end are 24 hours apart) ·
a time with no zone (the machine's zone is not evidence) · `tomorrow` with no
zone · bare epoch values that are neither 10 nor 13 digits · a weekday that
contradicts the date (`Tuesday 21 Dec 2026` — one of them is a typo).

**Daylight saving, proved by round trip rather than by table:** spring-forward
gaps in New York, Berlin and Sydney · the exact minutes either side of a gap ·
fall-back repeats, resolvable with `--fold earlier|later` · Lord Howe Island's
30-minute shift · **Samoa, 30 December 2011, a whole day that never happened**
when the country jumped the date line · summer vs winter offsets.

**Calendar:** 29 Feb 2024 yes, 2026 no, 1900 no, 2000 yes · 31 April · day 0 and
day 32 · month 13 · year 0 · `24:00` is the next day, `24:01` is nothing ·
`13:00 pm`, `0:30 am`, minute 60 · the leap second `23:59:60`, refused with a
reason instead of silently placed · `in 1 month` from 31 January clamps to
28 February and says so in the trace.

**Hostile input:** empty and whitespace · 501 characters · NUL and control
characters · Unicode bidi controls (what you see may not be what it says) ·
full-width digits normalised, and the trace admits it · non-text types ·
SQL and script payloads · `in 999999999 days` · fractional, duplicated and
invented units · unknown zones, offsets past UTC+14 and `UTC+7:99`.

**The contract itself:** a seeded 4,000-case fuzz run asserting only that every
input returns a UTC instant or a `MeridianError` — never a traceback, never a
naive datetime. Plus ISO round trips, JSON shape, RFC 5545 escaping and
75-octet line folding that never splits a UTF-8 sequence, CLI exit codes, and
batch mode isolating a bad line instead of dying on it.

## Resolving a refusal

Refusals are not dead ends; the caller can supply the missing fact, and the
trace records that they did:

```sh
python3 -m meridian "01/02/2026 09:00 UTC" --order DMY
python3 -m meridian "1 Nov 2026 01:30 America/New_York" --fold earlier
python3 -m meridian "21 Dec 2026" --date-only end --tz Asia/Jakarta
python3 -m meridian "21 Dec 2026 18:00 UTC" --json
python3 -m meridian "21 Dec 2026 18:00 UTC" --ics "Code Olympics deadline" > deadline.ics
printf '21 Dec 2026 18:00 UTC\nnonsense\nin 2 hours\n' | python3 -m meridian --batch
```

Exit codes: `0` proved, `2` refused, `64` usage. A refusal is a successful run.

## Decisions, and what I deliberately do not do

- **Proof by round trip.** A wall time is real in a zone only if going to UTC
  and back lands on the same wall time. Zero survivors means the clocks jumped
  over it; two means they repeated it. No DST table to keep up to date, and it
  handles Samoa and Lord Howe for free.
- **Abbreviations are a table, not a guess.** They are not in the IANA database.
  Mine are either fixed, known-ambiguous, or unknown — there is no fourth,
  silent category.
- **No default zone, ever.** `--tz` exists, but the caller must say it.
- **Relative days are 24 hours**, because the arithmetic is in UTC, and the
  trace says so. Months and years are calendar arithmetic with clamping.
- **`next Friday` is strictly after today** in the named zone; on a Friday it is
  a week away. Documented, tested, traced.
- **Not handled, on purpose:** free-form prose ("the Friday after next, roughly"),
  languages other than English and Indonesian, leap seconds as instants,
  non-Gregorian calendars, and anything needing a paid service. Each of these
  is refused as `UNRECOGNISED` with the shapes that do work, rather than
  half-parsed. On Windows, `zoneinfo` needs the system tz database; without it
  IANA names are refused by name while UTC, offsets and abbreviations still work.
- **Standard library only**, including the web page and the calendar export, so
  a clean checkout runs with no install step and no API key.

## Layout

```
meridian/parser.py   the parser: hygiene, zones, DST proof, grammars, refusals
meridian/cli.py      one deadline, batch, .ics, demo, exit codes
meridian/ics.py      RFC 5545 by hand: escaping, 75-octet folding
meridian/web.py      local web page over the same parser, never a second one
tests/test_meridian.py
EXPLAIN.md           a plain-language walkthrough of every part
DEMO.txt             captured demo output
```

## How AI tools were used

AI assistance (Muse) was used heavily and openly: to implement the parser,
CLI, web page and calendar export, to write and run the test suite, and to
draft this README, all under my direction and against a specification I set —
one rule (accept only what denotes exactly one instant), standard library only,
refusals as a feature, and a test for every claim. The edge-case list was built
by attacking the program the way the judges said they would: empty, malformed,
huge and ambiguous input. `EXPLAIN.md` walks through every part in plain
language so the code can be explained without the tool in the room. No code was
copied from another project, and there are no dependencies to attribute.

## Team

Solo entry: Ijo Lumut, Indonesia.
