"""The test suite is half the entry, so it is organised by the way a judge
will attack the program: correct inputs, ambiguous inputs, hostile inputs,
calendar edges, daylight saving, then a seeded fuzz run whose only assertion
is the contract itself -- a Result or a MeridianError, never anything else.

Run everything:  python3 -m unittest discover -s tests -v
"""

import json
import random
import string
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from meridian import MeridianError, Options, parse          # noqa: E402
from meridian.ics import to_ics                             # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 4, 0, tzinfo=UTC)   # Sunday; 11:00 in Jakarta


def ok(text, **kw):
    return parse(text, Options(now=kw.pop("now", NOW), **kw)).instant


def code(text, **kw):
    try:
        parse(text, Options(now=kw.pop("now", NOW), **kw))
    except MeridianError as e:
        return e.code
    raise AssertionError(f"{text!r} was accepted; it should have been refused")


def at(y, mo, d, h=0, mi=0, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=UTC)


class Proved(unittest.TestCase):
    def test_the_deadline_of_this_very_competition(self):
        self.assertEqual(ok("Monday 21 Dec 2026 18:00 UTC"), at(2026, 12, 21, 18))
        # ...which is 01:00 on the 22nd in Jakarta, the fact this tool exists for
        self.assertEqual(ok("22 Dec 2026 01:00 Asia/Jakarta"), at(2026, 12, 21, 18))

    def test_shapes_that_all_mean_one_instant(self):
        want = at(2026, 12, 21, 18)
        for text in ["2026-12-21T18:00:00Z", "2026-12-21 18:00 UTC", "21 Dec 2026 18:00 UTC",
                     "December 21, 2026 6:00 PM UTC", "21st December 2026 18:00 GMT",
                     "21/12/2026 18:00 UTC", "12/21/2026 18:00 UTC", "2026/12/21 18:00 UTC",
                     "21-Dec-2026 18:00 UTC", "21 Dec 2026 19:00 CET",
                     "21 Dec 2026 13:00 EST", "21 Dec 2026 18:00 (UTC)",
                     "2026-12-21T20:00:00+02:00", "2026-12-21T13:00:00-0500",
                     "21 Dec 2026 18:00 UTC+0", "Mon, 21 Dec 2026 18:00 UTC"]:
            with self.subTest(text=text):
                self.assertEqual(ok(text), want)

    def test_indonesian(self):
        self.assertEqual(ok("21 Desember 2026 18.00 WIB"), at(2026, 12, 21, 11))
        self.assertEqual(ok("21 Desember 2026 18.00 WITA"), at(2026, 12, 21, 10))
        self.assertEqual(ok("21 Desember 2026 18.00 WIT"), at(2026, 12, 21, 9))
        self.assertEqual(ok("Senin 21 Desember 2026 18.00 WIB"), at(2026, 12, 21, 11))
        self.assertEqual(ok("besok 09.00 Asia/Jakarta"), at(2026, 12, 21, 2))
        self.assertEqual(ok("dalam 2 jam 30 menit"), NOW + timedelta(hours=2, minutes=30))

    def test_twelve_hour_clock(self):
        self.assertEqual(ok("21 Dec 2026 12:00 am UTC"), at(2026, 12, 21, 0))
        self.assertEqual(ok("21 Dec 2026 12:00 pm UTC"), at(2026, 12, 21, 12))
        self.assertEqual(ok("21 Dec 2026 12:30 am UTC"), at(2026, 12, 21, 0, 30))
        self.assertEqual(ok("21 Dec 2026 6pm UTC"), at(2026, 12, 21, 18))
        self.assertEqual(ok("21 Dec 2026 noon UTC"), at(2026, 12, 21, 12))
        self.assertEqual(ok("21 Dec 2026 midnight UTC"), at(2026, 12, 21, 0))

    def test_offsets_including_the_odd_ones(self):
        self.assertEqual(ok("21 Dec 2026 18:00 UTC+5:30"), at(2026, 12, 21, 12, 30))
        self.assertEqual(ok("21 Dec 2026 18:00 NPT"), at(2026, 12, 21, 12, 15))   # +5:45
        self.assertEqual(ok("21 Dec 2026 18:00 UTC+14"), at(2026, 12, 21, 4))
        self.assertEqual(ok("21 Dec 2026 18:00 UTC-12"), at(2026, 12, 22, 6))
        self.assertEqual(ok("21 Dec 2026 18:00 Pacific/Kiritimati"), at(2026, 12, 21, 4))

    def test_seconds_and_fractions(self):
        self.assertEqual(ok("2026-12-21T18:00:30.5Z").microsecond, 500000)
        self.assertEqual(ok("21 Dec 2026 18:00:59 UTC"), at(2026, 12, 21, 18, 0, 59))

    def test_24_00_is_the_next_day(self):
        self.assertEqual(ok("21 Dec 2026 24:00 UTC"), at(2026, 12, 22, 0))
        self.assertEqual(ok("31 Dec 2026 24:00 UTC"), at(2027, 1, 1, 0))

    def test_leap_years(self):
        self.assertEqual(ok("29 Feb 2024 12:00 UTC"), at(2024, 2, 29, 12))
        self.assertEqual(ok("29 Feb 2000 12:00 UTC"), at(2000, 2, 29, 12))  # divisible by 400

    def test_epoch(self):
        self.assertEqual(ok("1798761600"), at(2027, 1, 1))
        self.assertEqual(ok("1798761600000"), ok("1798761600"))
        self.assertEqual(ok("@1798761600s"), ok("1798761600"))
        self.assertEqual(ok("0s"), at(1970, 1, 1))

    def test_relative(self):
        self.assertEqual(ok("in 3 days 4 hours"), NOW + timedelta(days=3, hours=4))
        self.assertEqual(ok("in 90 minutes"), NOW + timedelta(minutes=90))
        self.assertEqual(ok("2 hours ago"), NOW - timedelta(hours=2))
        self.assertEqual(ok("in 1 week"), NOW + timedelta(days=7))
        self.assertEqual(ok("in 0 minutes"), NOW)

    def test_calendar_months_clamp_and_say_so(self):
        jan31 = datetime(2026, 1, 31, 12, tzinfo=UTC)
        r = parse("in 1 month", Options(now=jan31))
        self.assertEqual(r.instant, at(2026, 2, 28, 12))
        self.assertTrue(any("clamped" in s for s in r.trace))
        self.assertEqual(ok("in 1 year", now=datetime(2024, 2, 29, tzinfo=UTC)), at(2025, 2, 28))

    def test_day_words_depend_on_where_you_stand(self):
        # 04:00 UTC on the 20th is still the 19th in New York.
        self.assertEqual(ok("today 23:00 America/New_York"), at(2026, 12, 20, 4))
        self.assertEqual(ok("tomorrow 09:00 Asia/Jakarta"), at(2026, 12, 21, 2))
        self.assertEqual(ok("yesterday 09:00 UTC"), at(2026, 12, 19, 9))

    def test_next_weekday_is_strict(self):
        # NOW is a Sunday in UTC, so "next Sunday" is a week away, not today.
        self.assertEqual(ok("next Sunday 09:00 UTC"), at(2026, 12, 27, 9))
        self.assertEqual(ok("next Monday 09:00 UTC"), at(2026, 12, 21, 9))
        self.assertEqual(ok("last Friday 09:00 UTC"), at(2026, 12, 18, 9))

    def test_explicit_disambiguation_is_honoured(self):
        self.assertEqual(ok("01/02/2026 09:00 UTC", order="DMY"), at(2026, 2, 1, 9))
        self.assertEqual(ok("01/02/2026 09:00 UTC", order="MDY"), at(2026, 1, 2, 9))
        self.assertEqual(ok("21 Dec 2026", date_only="start", default_tz="UTC"), at(2026, 12, 21))
        end = ok("21 Dec 2026", date_only="end", default_tz="UTC")
        self.assertEqual((end.hour, end.minute, end.second), (23, 59, 59))
        self.assertEqual(ok("21 Dec 2026 18:00", default_tz="Asia/Jakarta"), at(2026, 12, 21, 11))

    def test_same_number_day_and_month_agree(self):
        self.assertEqual(ok("05/05/2026 09:00 UTC"), at(2026, 5, 5, 9))

    def test_unicode_that_means_the_same_thing(self):
        self.assertEqual(ok("２１ Dec 2026 18:00 UTC"), at(2026, 12, 21, 18))  # full-width
        self.assertEqual(ok("  21   Dec\t2026   18:00   UTC "), at(2026, 12, 21, 18))

    def test_trace_explains_every_decision(self):
        r = parse("Monday 21 Dec 2026 6:00 PM America/New_York", Options(now=NOW))
        joined = " ".join(r.trace)
        for word in ("named month", "weekday", "12-hour", "IANA", "exactly once"):
            self.assertIn(word, joined)


class DaylightSaving(unittest.TestCase):
    def test_spring_forward_gap_is_refused(self):
        self.assertEqual(code("8 Mar 2026 02:30 America/New_York"), "NONEXISTENT_LOCAL_TIME")
        self.assertEqual(code("29 Mar 2026 02:30 Europe/Berlin"), "NONEXISTENT_LOCAL_TIME")
        self.assertEqual(code("4 Oct 2026 02:30 Australia/Sydney"), "NONEXISTENT_LOCAL_TIME")

    def test_the_minutes_either_side_of_the_gap_are_real(self):
        self.assertEqual(ok("8 Mar 2026 01:59 America/New_York"), at(2026, 3, 8, 6, 59))
        self.assertEqual(ok("8 Mar 2026 03:00 America/New_York"), at(2026, 3, 8, 7, 0))

    def test_fall_back_repeat_is_refused_then_resolvable(self):
        self.assertEqual(code("1 Nov 2026 01:30 America/New_York"), "REPEATED_LOCAL_TIME")
        self.assertEqual(ok("1 Nov 2026 01:30 America/New_York", fold="earlier"), at(2026, 11, 1, 5, 30))
        self.assertEqual(ok("1 Nov 2026 01:30 America/New_York", fold="later"), at(2026, 11, 1, 6, 30))

    def test_half_hour_dst_lord_howe(self):
        # Lord Howe Island shifts by 30 minutes, which breaks naive DST code.
        self.assertEqual(code("4 Oct 2026 02:15 Australia/Lord_Howe"), "NONEXISTENT_LOCAL_TIME")

    def test_summer_and_winter_offsets_differ(self):
        self.assertEqual(ok("21 Jun 2026 18:00 America/New_York"), at(2026, 6, 21, 22))
        self.assertEqual(ok("21 Dec 2026 18:00 America/New_York"), at(2026, 12, 21, 23))

    def test_a_zone_that_skipped_a_whole_day(self):
        # Samoa jumped the date line: 30 December 2011 never happened there.
        self.assertEqual(code("30 Dec 2011 12:00 Pacific/Apia"), "NONEXISTENT_LOCAL_TIME")


class Refused(unittest.TestCase):
    def test_ambiguity_is_refused_by_name(self):
        cases = {
            "01/02/2026 09:00 UTC": "AMBIGUOUS_DATE",
            "21 Dec 2026 18:00 CST": "AMBIGUOUS_ZONE",
            "21 Dec 2026 18:00 IST": "AMBIGUOUS_ZONE",
            "21 Dec 2026 18:00 ET": "AMBIGUOUS_ZONE",
            "21 Dec 26 18:00 UTC": "AMBIGUOUS_YEAR",
            "21/12/26 18:00 UTC": "AMBIGUOUS_YEAR",
            "123456789": "AMBIGUOUS_EPOCH",
            "21 Dec 2026": "MISSING_TIME",
            "2026-12-21": "MISSING_TIME",
            "21 Dec 2026 18:00": "MISSING_ZONE",
            "tomorrow 09:00": "MISSING_ZONE",
            "Tuesday 21 Dec 2026 18:00 UTC": "WEEKDAY_MISMATCH",
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(code(text), want)

    def test_impossible_calendar(self):
        for text in ["29 Feb 2026 12:00 UTC", "29 Feb 1900 12:00 UTC", "31 Apr 2026 12:00 UTC",
                     "32 Jan 2026 12:00 UTC", "0 Jan 2026 12:00 UTC", "2026-13-01T12:00Z",
                     "2026-02-30T12:00Z", "13/13/2026 12:00 UTC", "21 Dec 0000 12:00 UTC"]:
            with self.subTest(text=text):
                self.assertEqual(code(text), "BAD_DATE")

    def test_impossible_clock(self):
        cases = {"21 Dec 2026 25:00 UTC": "BAD_TIME", "21 Dec 2026 24:01 UTC": "BAD_TIME",
                 "21 Dec 2026 18:60 UTC": "BAD_TIME", "21 Dec 2026 13:00 pm UTC": "BAD_TIME",
                 "21 Dec 2026 0:30 am UTC": "BAD_TIME", "21 Dec 2026 18:00:61 UTC": "BAD_TIME",
                 "31 Dec 2026 23:59:60 UTC": "LEAP_SECOND",
                 "21 Dec 2026 18 UTC": "INCOMPLETE_TIME"}
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(code(text), want)

    def test_impossible_offsets_and_zones(self):
        self.assertEqual(code("21 Dec 2026 18:00 UTC+15"), "BAD_OFFSET")
        self.assertEqual(code("21 Dec 2026 18:00 UTC+14:01"), "BAD_OFFSET")
        self.assertEqual(code("21 Dec 2026 18:00 UTC+7:99"), "BAD_OFFSET")
        self.assertEqual(code("21 Dec 2026 18:00 Mars/Olympus"), "UNKNOWN_ZONE")
        self.assertEqual(code("21 Dec 2026 18:00 XYZ"), "UNKNOWN_ZONE")

    def test_hostile_input(self):
        self.assertEqual(code(""), "EMPTY")
        self.assertEqual(code("   \t  "), "EMPTY")
        self.assertEqual(code("x" * 501), "TOO_LONG")
        self.assertEqual(code("21 Dec 2026 18:00 UTC\x00"), "CONTROL_CHARACTER")
        self.assertEqual(code("21 Dec 2026 \u202e18:00 UTC"), "BIDI_CONTROL")
        self.assertEqual(code(None), "NOT_TEXT")
        self.assertEqual(code(20261221), "NOT_TEXT")
        self.assertEqual(code("'; DROP TABLE deadlines; --"), "UNRECOGNISED")
        self.assertEqual(code("<script>alert(1)</script>"), "UNRECOGNISED")
        self.assertEqual(code("in 999999999 days"), "OUT_OF_RANGE")
        self.assertEqual(code("in 1.5 hours"), "FRACTIONAL_DURATION")
        self.assertEqual(code("in 3 days 2 days"), "BAD_DURATION")
        self.assertEqual(code("in 3 fortnights"), "BAD_DURATION")
        self.assertEqual(code("999999999999s"), "OUT_OF_RANGE")
        self.assertEqual(code("next Funday 09:00 UTC"), "UNRECOGNISED")
        self.assertEqual(code("21 Smarch 2026 18:00 UTC"), "UNRECOGNISED")

    def test_refusals_carry_a_fix(self):
        for text in ["01/02/2026 09:00 UTC", "21 Dec 2026", "21 Dec 2026 18:00 CST",
                     "8 Mar 2026 02:30 America/New_York", "hello"]:
            with self.assertRaises(MeridianError) as cm:
                parse(text, Options(now=NOW))
            self.assertTrue(cm.exception.hint, text)


class Contract(unittest.TestCase):
    def test_seeded_fuzz_never_breaks_the_contract(self):
        rng = random.Random(20261221)
        alphabet = string.printable + "é漢\u202e\x00"
        words = ["Dec", "UTC", "CST", "18:00", "2026", "21", "in", "days", "tomorrow",
                 "Asia/Jakarta", "24:00", "29", "Feb", "/", "T", "Z", "+14", "pm"]
        for i in range(4000):
            if i % 2:
                text = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 60)))
            else:
                text = " ".join(rng.choice(words) for _ in range(rng.randrange(1, 7)))
            try:
                r = parse(text, Options(now=NOW))
                self.assertIsNotNone(r.instant.tzinfo)
                self.assertEqual(r.instant.utcoffset(), timedelta(0))
            except MeridianError as e:
                self.assertTrue(e.code and e.message)

    def test_round_trip_through_iso(self):
        for text in ["21 Dec 2026 18:00 Asia/Jakarta", "8 Mar 2026 03:00 America/New_York",
                     "29 Feb 2024 23:59 Pacific/Kiritimati", "in 3 days 4 hours"]:
            r = parse(text, Options(now=NOW))
            self.assertEqual(parse(r.iso(), Options(now=NOW)).instant,
                             r.instant.replace(microsecond=r.instant.microsecond // 1000 * 1000))

    def test_json_shape(self):
        d = parse("21 Dec 2026 18:00 UTC", Options(now=NOW)).as_dict(NOW)
        self.assertEqual(d["utc"], "2026-12-21T18:00:00.000Z")
        self.assertEqual(d["seconds_from_now"], 38 * 3600)
        json.dumps(d)   # must be serialisable as it stands


class CalendarExport(unittest.TestCase):
    def test_escaping_and_utc(self):
        ics = to_ics("Submit; win, maybe \\o/\nnow", at(2026, 12, 21, 18), now=NOW)
        self.assertIn("DTSTART:20261221T180000Z", ics)
        self.assertIn(r"Submit\; win\, maybe \\o/\nnow", ics)
        self.assertTrue(ics.endswith("\r\n"))

    def test_folding_is_75_octets_and_never_splits_utf8(self):
        ics = to_ics("漢字" * 80 + "é" * 40, at(2026, 12, 21, 18), now=NOW)
        for line in ics.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)
            line.encode().decode()          # a split sequence would raise here
        unfolded = ics.replace("\r\n ", "")
        self.assertIn("漢字" * 80, unfolded)


class CommandLine(unittest.TestCase):
    root = Path(__file__).resolve().parent.parent

    def run_cli(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-m", "meridian", *args], cwd=self.root,
                              input=stdin, capture_output=True, text=True, timeout=30)

    def test_exit_codes_and_no_tracebacks(self):
        good = self.run_cli("21 Dec 2026 18:00 UTC", "--now", "2026-12-20T04:00:00Z")
        self.assertEqual(good.returncode, 0)
        self.assertIn("PROVED", good.stdout)
        bad = self.run_cli("01/02/2026 09:00 UTC")
        self.assertEqual(bad.returncode, 2)
        self.assertIn("AMBIGUOUS_DATE", bad.stdout)
        self.assertNotIn("Traceback", bad.stdout + bad.stderr)

    def test_batch_isolates_failures(self):
        p = self.run_cli("--batch", stdin="21 Dec 2026 18:00 UTC\nnonsense\nin 2 hours\n")
        rows = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual([r["ok"] for r in rows], [True, False, True])
        self.assertEqual(rows[1]["line"], 2)
        self.assertEqual(p.returncode, 2)

    def test_demo_runs(self):
        p = self.run_cli("--demo", "--now", "2026-12-20T04:00:00Z")
        self.assertEqual(p.returncode, 0)
        self.assertGreaterEqual(p.stdout.count("REFUSED"), 6)


if __name__ == "__main__":
    unittest.main()
