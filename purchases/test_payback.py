from unittest import TestCase

from .payback import parse_balance


class PaybackBalanceParserTests(TestCase):
    def test_reads_explicit_balance_from_purchase_notification(self):
        html = """
            <div>Du hast 14 &deg;P</div><div>Du hast 14 &deg;P</div>
            <h1>Deine &deg;Punkte-Information</h1>
            <p>Vielen Dank für deinen Einkauf am 02.01.2027.</p>
            <table><tr><td>2 &deg;P</td><td>0 &deg;P</td><td>2 &deg;P</td></tr>
            <tr><td>Basis&deg;Punkte</td><td>Extra&deg;Punkte</td><td>Gesamt</td></tr></table>
            <table><tr><td>Dein <span>&deg;Punktestand</span> betr&auml;gt jetzt:</td>
            <td><strong>14</strong>&nbsp;&#176;P</td></tr></table>
            <p>Extra&deg;Punkte für den nächsten Einkauf 5FACH &deg;P</p>
        """
        self.assertEqual(parse_balance(html), 14)

    def test_handles_zero_and_grouped_points(self):
        for value, expected in (("0", 0), ("1.234.567", 1234567), ("1&#8239;234", 1234)):
            with self.subTest(value=value):
                self.assertEqual(
                    parse_balance(f"<p>Dein °Punktestand beträgt jetzt: {value} °P</p>"),
                    expected,
                )

    def test_ignores_other_points_and_non_content_markup(self):
        html = """
            <head><title>Dein °Punktestand beträgt jetzt: 12 °P</title></head>
            <style>Dein °Punktestand beträgt jetzt: 13 °P</style>
            <script>Dein °Punktestand beträgt jetzt: 14 °P</script>
            <!-- Dein °Punktestand beträgt jetzt: 15 °P -->
            <p>Du hast 16 °P</p><p>Gesamt 2 °P</p>
        """
        self.assertIsNone(parse_balance(html))

    def test_requires_a_whole_number_and_points_unit(self):
        for value in ("", "14", "14,5 °P", "1.23 °P", "−14 °P", "14 °Plus"):
            with self.subTest(value=value):
                self.assertIsNone(parse_balance(f"Dein °Punktestand beträgt jetzt: {value}"))

    def test_accepts_duplicates_and_rejects_conflicting_balances(self):
        balance = "<p>Dein °Punktestand beträgt jetzt: 14 °P</p>"
        self.assertEqual(parse_balance(balance + balance), 14)
        self.assertIsNone(parse_balance(balance + balance.replace("14", "19")))
