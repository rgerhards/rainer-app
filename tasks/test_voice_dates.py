from datetime import date, datetime
from unittest import TestCase
from zoneinfo import ZoneInfo

from .voice_dates import clock_for, draft


class DateTests(TestCase):
    def proposal(self, phrase, *, now=None):
        return draft(phrase, "Termin", date(2026, 12, 31), now=now)

    def test_clocks(self):
        for phrase, clock in (
            ("halb elf", "10:30"), ("viertel nach acht", "08:15"),
            ("dreiviertel acht morgens", "07:45"), ("viertel vor sieben abends", "18:45"),
            ("halb vier nachmittags", "15:30"), ("15 Uhr 30", "15:30"), ("15:45", "15:45"),
            ("18.45 Uhr", "18:45"), ("um 18.45", "18:45"),
            ("neun, ach nein, lieber um halb elf", "10:30"),
        ):
            with self.subTest(phrase=phrase):
                result = self.proposal("Zahnarzt morgen um " + phrase)
                self.assertEqual((result["due"], result["due_time"]), ("2027-01-01", clock))
                self.assertEqual(result["reminder_mode"], "due")

    def test_repeat_reminder_is_next_future_berlin_occurrence_without_due(self):
        phrase = "Erinnere mich jeden Abend um 18.45 Uhr daran, dass ich ans Essen denken muss."
        now = datetime(2026, 12, 31, 18, 44, tzinfo=ZoneInfo("Europe/Berlin"))
        result = self.proposal(phrase, now=now)
        self.assertEqual(result["repeat_days"], 1)
        self.assertEqual(result["reminder_mode"], "custom")
        self.assertEqual(result["remind_at"], "2026-12-31T18:45")
        self.assertEqual(result["due"], "")
        self.assertEqual(result["due_time"], "")

        after = self.proposal(phrase, now=now.replace(minute=45))
        self.assertEqual(after["remind_at"], "2027-01-01T18:45")

    def test_recurring_intervals(self):
        evening = self.proposal("Jeden Abend um sieben essen")
        self.assertEqual(evening["remind_at"], "2026-12-31T19:00")
        self.assertTrue(self.proposal("Täglich um 25.60 Uhr")["warning"])
        morning = self.proposal("Jeden Morgen einkaufen")
        self.assertEqual(morning["repeat_days"], 1)
        self.assertEqual(morning["due"], "")
        self.assertEqual(self.proposal("Täglich Medikamente nehmen")["repeat_days"], 1)

        monday = self.proposal("Jeden Montag Papier wegbringen")
        self.assertEqual(monday["repeat_days"], 7)
        self.assertEqual(monday["due"], "2027-01-04")

        friday = self.proposal("Jeden zweiten Freitag Papier wegbringen")
        self.assertEqual(friday["repeat_days"], 14)
        self.assertEqual(friday["due"], "2027-01-01")

        every_three_days = self.proposal("Alle drei Tage gießen")
        self.assertEqual(every_three_days["repeat_days"], 3)

    def test_unsupported_repeat_cadence_requests_clarification(self):
        for phrase in ("Jedes Mal daran denken", "Jeden Monat die Miete zahlen", "Alle zwei Monate gießen",
                       "Jeden Werktag um acht ins Büro", "Montag bis Freitag um 10 Uhr"):
            with self.subTest(phrase=phrase):
                result = self.proposal(phrase)
                self.assertEqual(result["repeat_days"], 0)
                self.assertIn("Wiederholung ist unklar", result["warning"])

    def test_calendar_dates_are_not_dotted_clock_times(self):
        self.assertEqual(clock_for("am 02.01.2027"), "")
        result = self.proposal("Erinnere mich am 02.01.2027 daran")
        self.assertEqual(result["remind_at"], "2027-01-02T09:00")
        self.assertEqual(result["due_time"], "")

    def test_separate_deadline(self):
        result = self.proposal("Bis Freitag den Bericht abgeben. Erinnere mich Mittwoch um 15 Uhr daran")
        self.assertEqual(result["due"], "2027-01-01")
        self.assertEqual(result["due_time"], "")
        self.assertEqual(result["remind_at"], "2027-01-06T15:00")

    def test_relative_reminder_without_deadline(self):
        for phrase in ("übermorgen", "in zwei Tagen", "2. Januar", "02.01.2027"):
            result = self.proposal("Erinnere mich " + phrase + " um neun an die Bücher")
            self.assertEqual(result["due"], "")
            self.assertEqual(result["remind_at"], "2027-01-02T09:00")
            self.assertEqual(result["reminder_mode"], "custom")

    def test_split_uebermorgen_from_whisper(self):
        phrase = "Erinnere mich über morgen um viertel nach acht daran die gelbe Tonne rauszustellen."
        result = self.proposal(phrase)
        self.assertEqual(result["remind_at"], "2027-01-02T08:15")
        self.assertEqual(result, self.proposal(phrase.replace("über morgen", "übermorgen")))

    def test_split_uebermorgen_deadline(self):
        self.assertEqual(self.proposal("Bis Über   Morgen Bericht abgeben")["due"], "2027-01-02")

    def test_morgen_keeps_its_meaning(self):
        for phrase in ("Morgen einkaufen", "Mit Paul über morgen sprechen", "Gegenüber morgen anrufen",
                       "Ich möchte über morgen nachdenken", "Zeit, um über morgen zu sprechen"):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.proposal(phrase)["due"], "2027-01-01")

    def test_invalid_or_missing(self):
        for phrase in ("Nistkasten 17 kontrollieren", "31. Februar", "morgen um 25:30"):
            result = self.proposal(phrase)
            self.assertEqual(result["due"], "")
            self.assertEqual(result["reminder_mode"], "off")
            self.assertTrue(result["warning"])
