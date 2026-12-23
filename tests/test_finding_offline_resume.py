import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import finding


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(rows)


class OfflineFindingResumeTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.output = self.folder / "output" / "engagement_candidates.csv"
        write_csv(self.folder / "ENG_ALL.csv", [
            ["ENGAGEMENT_ID", "THIRD_PARTY_NORMALISED_NAME"],
            ["E1", "BT UK"],
            ["E2", "BT US"],
            ["E3", "IBM"],
        ])

    def write_incidents(self, rows):
        headers = ["incident_id", "class", "classified_supplier_name"]
        write_csv(self.folder / "CLASSIFIED_INCIDENTS.csv", [headers, *rows])

    def read_candidates(self):
        with self.output.open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def interrupt_second_incident(self):
        find_matches = finding.find_matches
        calls = 0

        def stop_on_second_call(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("Interrupted during matching")
            return find_matches(*args, **kwargs)

        with patch("finding.find_matches", side_effect=stop_on_second_call):
            with self.assertRaisesRegex(RuntimeError, "Interrupted during matching"):
                finding.main(self.folder, self.output)

    def test_resume_skips_the_complete_incident_including_nonconsecutive_rows(self):
        self.write_incidents([
            ["I2", "SUPPLIER", "BT"],
            ["I1", "SUPPLIER", "IBM"],
            ["I2", "SUPPLIER", "BT UK"],
        ])
        self.interrupt_second_incident()

        saved = self.read_candidates()
        self.assertEqual([row["incident_id"] for row in saved], ["I2", "I2"])
        self.assertEqual([row["ENGAGEMENT_ID"] for row in saved], ["E1", "E2"])
        self.assertEqual([row["match_type"] for row in saved], ["EXACT", "SUBSTRING"])
        self.assertEqual([row["classified_supplier_name"] for row in saved], ["BT UK", "BT"])

        with patch("finding.find_matches", wraps=finding.find_matches) as match:
            finding.main(self.folder, self.output)
        match.assert_called_once()
        rows = self.read_candidates()
        self.assertEqual(rows[:2], saved)
        self.assertEqual([row["incident_id"] for row in rows], ["I2", "I2", "I1"])
        self.assertEqual(rows[2]["ENGAGEMENT_ID"], "E3")
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_blank_incident_ids_resume_independently(self):
        self.write_incidents([
            ["", "SUPPLIER", "XYZ"],
            ["", "SUPPLIER", "IBM"],
        ])
        self.interrupt_second_incident()
        self.assertEqual([row["finding_status"] for row in self.read_candidates()], ["NO_MATCH"])

        with patch("finding.find_matches", wraps=finding.find_matches) as match:
            finding.main(self.folder, self.output)
        match.assert_called_once()
        rows = self.read_candidates()
        self.assertEqual([row["finding_status"] for row in rows], ["NO_MATCH", "MATCHED"])
        self.assertEqual([row["ENGAGEMENT_ID"] for row in rows], ["", "E3"])

    def test_successful_run_does_not_skip_matching_on_the_next_run(self):
        self.write_incidents([["I1", "SUPPLIER", "IBM"]])
        finding.main(self.folder, self.output)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

        with patch("finding.find_matches", wraps=finding.find_matches) as match:
            finding.main(self.folder, self.output)
        match.assert_called_once()
        self.assertEqual([row["ENGAGEMENT_ID"] for row in self.read_candidates()], ["E3"])
