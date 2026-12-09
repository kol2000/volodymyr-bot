import unittest

from web_evidence import (
    EvidenceArticle,
    select_evidence,
    clean_public_text,
    evidence_is_relevant,
)


class WebEvidenceTests(unittest.TestCase):

    def test_table_rows(self):

        page = """
        <html>
        <body>
        <h1>Солнечное затмение 2027 года</h1>
        <table>
            <tr>
                <td>Сфакс</td>
                <td>09:11:27</td>
                <td>56,2°</td>
                <td>5 м 40 с</td>
            </tr>
            <tr>
                <td>Луксор</td>
                <td>10:05:07</td>
                <td>81,8°</td>
                <td>6 м 20 с</td>
            </tr>
        </table>
        </body>
        </html>
        """

        body = EvidenceArticle(page).text()

        row = next(
            line for line in body.splitlines()
            if "Сфакс" in line
        )

        self.assertIn("09:11:27", row)
        self.assertIn("56,2°", row)
        self.assertIn("5 м 40 с", row)
        self.assertNotIn("Луксор", row)

        selected = select_evidence(
            body,
            "Солнечное затмение 2027 года в Сфаксе",
        )

        self.assertIn("Сфакс", selected)
        self.assertIn("5 м 40 с", selected)

    def test_numeric_values(self):

        text = (
            "Население составляет 47 327 407 человек. "
            "Продолжительность составляет 383 секунды. "
            "Матч закончился со счётом 3:3."
        )

        self.assertEqual(
            clean_public_text(text),
            text,
        )

    def test_irrelevant_year(self):

        self.assertFalse(
            evidence_is_relevant(
                "Аргентина выступает на чемпионате мира "
                "2026 года. Последние новости турнира.",
                "Чемпионат мира 2022 Аргентина",
            )
        )


if __name__ == "__main__":
    unittest.main()
