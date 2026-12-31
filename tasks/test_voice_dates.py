from datetime import date
from unittest import TestCase

from .voice_dates import draft


class DateTests(TestCase):
    def proposal(self, phrase):
        return draft(phrase, "Termin", date(2026, 12, 31))

    def test_clocks(self):
        for phrase, clock in (
            ("halb elf", "10:30"), ("viertel nach acht", "08:15"),
            ("dreiviertel acht morgens", "07:45"), ("viertel vor sieben abends", "18:45"),
            ("halb vier nachmittags", "15:30"), ("15 Uhr 30", "15:30"), ("15:45", "15:45"),
            ("neun, ach nein, lieber um halb elf", "10:30"),
        ):
            with self.subTest(phrase=phrase):
                result = self.proposal("Zahnarzt morgen um " + phrase)
                self.assertEqual((result["due"], result["due_time"]), ("2027-01-01", clock))
                self.assertEqual(result["reminder_mode"], "due")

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
