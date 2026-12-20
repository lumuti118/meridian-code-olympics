# MERIDIAN, explained plainly

**The one idea.** A normal date parser always gives an answer. MERIDIAN only
answers when the input can mean exactly one moment in time. If it could mean
two, or none, it refuses and explains. Everything in the code serves that.

**The journey of an input** (`meridian/parser.py`, function `parse`):

1. **Hygiene** (`_normalise`). Reject non-text, anything over 500 characters,
   control characters and Unicode direction tricks. Fold full-width digits and
   odd dashes into ASCII, and write that down in the trace.
2. **Weekday prefix.** If the input starts with "Monday", remember it. Later we
   check the date really is a Monday; if not, somebody made a typo and we will
   not guess which half is wrong.
3. **Shape matching, most certain first.** ISO 8601, then epoch numbers, then
   relative durations ("in 3 days"), then day words ("tomorrow", "besok",
   "next Friday"), then named months in English or Indonesian, then numeric
   dates. Numeric is last because it is the only shape that can be ambiguous,
   and there the code checks whether one number is over 12 (only one reading),
   whether both are equal (readings agree), or whether it must refuse.
4. **Time** (`_parse_time`). 24:00 becomes the next day, 24:01 is refused,
   12 am is 00:00, 13 pm does not exist, and 23:59:60 is a leap second we
   refuse honestly instead of placing it wrongly.
5. **Zone** (`resolve_zone`). IANA names use Python's `zoneinfo` and the system
   time-zone database. Abbreviations come from a small table in the file: some
   are fixed (WIB is always +7), some are known-ambiguous (CST is -6, +8 or -5)
   and refused by name, the rest are unknown. Offsets must be inside the real
   range, UTC-12 to UTC+14.
6. **The proof** (`_attach`). This is the heart. To test whether a wall-clock
   time exists in a zone, convert it to UTC and back. If you do not land on the
   same wall time, the clocks jumped over it — it never happened. Try both
   `fold` values: if two different UTC instants survive, the clocks repeated
   that hour, and the caller must say earlier or later. This one trick handles
   normal daylight saving, Lord Howe Island's 30-minute shift, and Samoa
   skipping 30 December 2011 entirely, with no special cases.
7. **Result or refusal.** A `Result` is always UTC and carries the trace: every
   decision, in order. A `MeridianError` carries a stable code, a sentence for
   a human, and a fix. `parse` catches calendar overflow so those are the only
   two things that can ever come out — the fuzz test checks exactly that.

**The rest.** `cli.py` is presentation only: one deadline, `--batch` for many
lines where a bad line does not kill the rest, `--json`, `--ics`, `--demo`,
exit codes 0 proved / 2 refused / 64 usage. `ics.py` writes a calendar file by
hand: escape `; , \ ` and newlines, fold lines at 75 bytes without cutting a
UTF-8 character in half. `web.py` is a window on the same parser using only
`http.server`, with escaped input and a strict content-security policy — never
a second implementation that could disagree with the tested one.

**Questions a judge might ask.** Why refuse a date with no time? Because the
start and end of a day are 24 hours apart, and a deadline is an instant.
Why is "in 1 day" exactly 24 hours? Because relative arithmetic is done in UTC;
months and years are calendar arithmetic and clamp (31 Jan + 1 month = 28 Feb).
Why no default time zone? Because the server's zone is not evidence about the
writer's. What breaks it? Prose, other languages, non-Gregorian calendars —
refused as UNRECOGNISED rather than half-parsed.
