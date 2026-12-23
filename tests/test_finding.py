import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import yaml

from app.finding.clean_names import clean_name
from app.finding.clean_suppliers import clean_suppliers
from app.finding.match_rows import find_matches
from finding import COLUMNS, main, read_columns


def write_table(path, headers, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class FindingTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.columns_file = self.folder / "columns.yml"
        self.extra_field = "source note"
        columns = read_columns(COLUMNS)
        columns["engagement"]["search_columns_eng"] = ["name A", "name B"]
        self.use_columns(columns)
        self.output = self.folder / "output" / "engagement_candidates.csv"

    def test_legal_endings_require_a_base_name_and_the_end_of_the_field(self):
        for ending in ("GmbH", "S.A.R.L.", "Ltda.", "Pte Ltd", "Pty Ltd", "Pvt Ltd",
                       "Sdn. Bhd.", "Sendirian Berhad", "Pte.Ltd.", "PtyLtd", "PvtLtd", "SdnBhd", "SendirianBerhad"):
            with self.subTest(ending=ending):
                self.assertEqual(clean_name(f"Orion {ending}"), "orion")
        for source, expected in [
            ("Co-op", "co op"), ("SCA", "sca"), ("OrionGmbH", "oriongmbh"),
            ("GmbH Services", "gmbh"), ("Pte Network", "pte network"),
            ("GmbH", "gmbh"), ("The GmbH", "gmbh"), ("Pte Ltd", "pte"),
        ]:
            with self.subTest(source=source):
                self.assertEqual(clean_name(source), expected)

    def test_marketing_cloud_is_removed_only_as_a_pair(self):
        self.assertEqual(clean_name("Salesforce Marketing Cloud"), "salesforce")
        self.assertEqual(clean_name("MARKETING-CLOUD Salesforce"), "salesforce")
        self.assertEqual(clean_name("Marketing Cloud"), "")
        self.assertEqual(clean_name("Marketing Analytics Cloud"), "marketing analytics cloud")
        self.assertEqual(clean_name("MarketingCloud"), "marketingcloud")

    def test_success_factors_is_removed_only_as_a_pair(self):
        self.assertEqual(clean_name("SAP Success   Factors Ltd"), "sap")
        self.assertEqual(clean_name("Success-Factors SAP"), "sap")
        self.assertEqual(clean_name("Success Factors"), "")
        self.assertEqual(clean_name("Success Capital Factors"), "success capital factors")
        self.assertEqual(clean_name("SuccessFactors"), "successfactors")

    def test_service_and_services_are_removed_as_whole_words_on_both_sources(self):
        rows = self.run_finding([("I1", "SUPPLIER", "ServiceNow Service")],
                                [("E1", "SERVICES ServiceNow", "", "")])
        self.assertEqual(rows[0]["standardised_supplier_name"], "servicenow")
        self.assertEqual(rows[0]["match_type"], "EXACT")
        self.assertEqual(rows[0]["found_name_in_source"], "SERVICES ServiceNow")

    def test_legal_endings_match_on_both_sources_and_preserve_source_values(self):
        rows = self.run_finding([("I1", "SUPPLIER", "Orion Pte Ltd")], [("E1", "Orion GmbH", "", "")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["match_type"], "EXACT")
        self.assertEqual(rows[0]["classified_supplier_name"], "Orion Pte Ltd")
        self.assertEqual(rows[0]["found_name_in_source"], "Orion GmbH")

    def use_columns(self, columns):
        self.columns_file.write_text(yaml.safe_dump(columns), encoding="utf-8")
        self.incident = columns["incident"]
        self.engagement = columns["engagement"]
        self.candidate = columns["candidate"]
        self.status = columns["candidate"]["status"]
        self.search_fields = self.engagement["search_columns_eng"]

    def run_finding(self, incidents, engagements, source_fields=None):
        if source_fields is None:
            source_fields = [*self.search_fields, self.extra_field]
        write_table(self.folder / "CLASSIFIED_INCIDENTS.csv",
                    [self.incident["identifier"], self.incident["classification"], self.incident["supplier"]], incidents)
        write_table(self.folder / "ENG_ALL.csv",
                    [self.engagement["identifier"], *source_fields],
                    engagements)
        main(self.folder, self.output, columns_file=self.columns_file)
        return read_rows(self.output)

    def test_strongest_method_per_pair_and_first_record_on_ties(self):
        incidents = [
            ("I1", "SUPPLIER", "Microsoft"), ("I2", "SUPPLIER", "Microsoft"),
            ("I1", "SUPPLIER", "Microsoft"),
        ]
        engagements = [
            ("01", "Microsfot", "", "early fuzzy"),
            ("02", "Microsfot", "Microsoft UK", "substring"),
            ("01", "Microsoft UK", "Microsoft Ltd.", "first exact"),
            ("01", "Microsoft", "", "later exact"),
            ("03", "Microsfot", "", "fuzzy"),
            ("04", "Microsoft", "Microsoft", "exact tie across fields"),
            ("05", "Microsoft UK", "Microsoft US", "substring tie across fields"),
        ]
        rows = self.run_finding(incidents, engagements)
        for incident_id in ("I1", "I2"):
            actual = [(row[self.engagement["identifier"]], row[self.candidate["method"]], row[self.candidate["source_value"]],
                       row[self.candidate["source_field"]], row[self.extra_field], row["fuzzy_similarity_pct"])
                      for row in rows if row[self.incident["identifier"]] == incident_id]
            self.assertEqual(actual, [
                ("01", "EXACT", "Microsoft Ltd.", self.search_fields[1], "first exact", ""),
                ("04", "EXACT", "Microsoft", self.search_fields[0], "exact tie across fields", ""),
                ("02", "SUBSTRING", "Microsoft UK", self.search_fields[1], "substring", ""),
                ("05", "SUBSTRING", "Microsoft UK", self.search_fields[0], "substring tie across fields", ""),
                ("03", "FUZZY", "Microsfot", self.search_fields[0], "fuzzy", "77.78"),
            ])

    def test_exact_matches_fill_the_limit_independently_for_each_incident(self):
        incidents = [("I1", "SUPPLIER", "Cisco"), ("I2", "SUPPLIER", "Cisco")]
        engagements = [("F", "Misco", "", ""), ("S", "Cisco UK", "", "")]
        exact_ids = [f"E{number}" for number in range(141)]
        engagements.extend((key, "Cisco", "", "") for key in exact_ids)
        rows = self.run_finding(incidents, engagements)

        for incident_id in ("I1", "I2"):
            selected = [row for row in rows if row["incident_id"] == incident_id]
            self.assertEqual([row["ENGAGEMENT_ID"] for row in selected], exact_ids[:140])
            self.assertTrue(all(row["match_type"] == "EXACT" for row in selected))

    def test_remaining_places_go_to_the_highest_scoring_unique_engagements(self):
        engagements = [
            ("F1", "SouthPrint", "", ""), ("F2", "SouthPoint", "", ""),
            ("F3", "SouthPoint", "", ""), ("F1", "NorthPoinx", "", "higher score"),
        ]
        engagements.extend((f"S{number}", "NorthPoint UK", "", "") for number in range(137))
        engagements.append(("E", "NorthPoint", "", "late exact"))
        rows = self.run_finding([("I1", "SUPPLIER", "NorthPoint")], engagements)

        expected_ids = ["E"] + [f"S{number}" for number in range(137)] + ["F1", "F2"]
        self.assertEqual([row["ENGAGEMENT_ID"] for row in rows], expected_ids)
        self.assertEqual(rows[-2][self.extra_field], "higher score")
        self.assertEqual([float(row["fuzzy_similarity_pct"]) for row in rows[-2:]], [90, 80])

    def test_short_substring_requires_a_whole_word_in_the_matching_field(self):
        incidents = [("I1", "SUPPLIER", "ICE"), ("I2", "SUPPLIER", "INE")]
        engagements = [
            ("01", "ICE Ltd.", "", ""),
            ("02", "Office Supplies", "ICE Data Services", ""),
            ("03", "Basic East", "ICEGroup", ""),
            ("04", "Online", "UK-INE", ""),
            ("05", "Office Supplies", "Engineering", ""),
        ]
        rows = self.run_finding(incidents, engagements)
        actual = [(row[self.incident["supplier"]], row[self.engagement["identifier"]],
                   row[self.candidate["method"]], row[self.candidate["source_value"]]) for row in rows]
        self.assertEqual(actual, [
            ("ICE", "01", "EXACT", "ICE Ltd."),
            ("ICE", "02", "SUBSTRING", "ICE Data Services"),
            ("INE", "04", "SUBSTRING", "UK-INE"),
        ])

    def test_substring_length_cutoff_uses_the_cleaned_query(self):
        incidents = [
            ("I1", "SUPPLIER", "X"), ("I2", "SUPPLIER", "XY"),
            ("I3", "SUPPLIER", "Apex Ltd."), ("I4", "SUPPLIER", "Orion"),
        ]
        engagements = [
            ("01", "X Press", "", ""), ("02", "XY West", "", ""),
            ("03", "EMEA Apex", "", ""), ("04", "NorthOrionCloud", "", ""),
            ("05", "Xpress", "XYartbox", ""), ("06", "ApexCloud", "Apet", ""),
        ]
        rows = self.run_finding(incidents, engagements)
        actual = [(row[self.incident["identifier"]], row[self.engagement["identifier"]],
                   row[self.candidate["method"]]) for row in rows]
        self.assertEqual(actual, [
            ("I1", "01", "SUBSTRING"), ("I2", "02", "SUBSTRING"),
            ("I3", "03", "SUBSTRING"), ("I4", "04", "SUBSTRING"),
        ])

    def test_fuzzy_accepts_seventy_percent_and_rejects_lower_scores(self):
        rows = self.run_finding([("I1", "SUPPLIER", "NorthPoint")], [
            ("01", "SouthPrint", "", ""),   # 70%
            ("02", "SouthPlaint", "", ""),  # 63.64%
            ("03", "NorthPo", "", ""),      # 70% at the length cutoff
            ("04", "SouthPoint", "", ""),   # 80%
        ])
        self.assertEqual([(row["found_name_in_source"], row["match_type"], float(row["fuzzy_similarity_pct"]))
                          for row in rows], [
            ("SouthPoint", "FUZZY", 80), ("SouthPrint", "FUZZY", 70), ("NorthPo", "FUZZY", 70),
        ])

    def test_fuzzy_score_comes_from_the_first_passing_span_of_the_retained_field(self):
        rows = self.run_finding([("I1", "SUPPLIER", "NorthPoint")], [
            ("01", "SouthPrint NorthPoinx", "NorthPoinx", "first"),
            ("01", "NorthPoinx", "", "later"),
            ("02", "SouthPrint NorthPoinx", "", "other engagement"),
        ])
        self.assertEqual([(row["found_name_in_source"], row["matched_supplier_column"],
                           float(row["fuzzy_similarity_pct"])) for row in rows], [
            ("NorthPoinx", self.search_fields[1], 90),
            ("SouthPrint NorthPoinx", self.search_fields[0], 70),
        ])

    def test_shared_cleaning_keeps_abbreviations_without_expanding_them(self):
        incidents = [
            ("I1", "SUPPLIER", "B.T."), ("I2", "SUPPLIER", "North & Star 24 Holdings"),
        ]
        engagements = [
            ("01", "British Telecom", "", ""), ("02", "BT UK Ltd.", "", ""),
            ("03", "btartbox", "BT", ""), ("04", "North-and-Star 24 Solution Ltd.", "", ""),
        ]
        rows = self.run_finding(incidents, engagements)
        actual = [(row[self.incident["supplier"]], row[self.candidate["search_name"]],
                   row[self.engagement["identifier"]], row[self.candidate["method"]]) for row in rows]
        self.assertEqual(actual, [
            ("B.T.", "bt", "03", "EXACT"),
            ("B.T.", "bt", "02", "SUBSTRING"),
            ("North & Star 24 Holdings", "north star 24", "04", "EXACT"),
        ])
        self.assertEqual(rows[-1][self.candidate["source_value"]], "North-and-Star 24 Solution Ltd.")

    def test_cleaned_supplier_and_product_names_in_candidate_csv(self):
        cases = [
            ("Vendor G.C.P.", "GCP Global LLC", "gcp", "EXACT"),
            ("SuccessFactors", "SAP SuccessFactors (UK) LIMITED", "successfactors", "SUBSTRING"),
            ("Amazon Web Services", "Amazon Web LLC", "amazon web", "EXACT"),
            ("AWS", "AWS UK Ltd.", "aws", "SUBSTRING"),
            ("Google Clould Platfrom", "Google Cloud Platform LLC", "google clould platfrom", "FUZZY"),
            ("Equifax bureau", "Equifax Workforce Solutions LLC", "equifax", "SUBSTRING"),
            ("Vendoria GlobalNet Bureaucracy", "Vendoria GlobalNet Bureaucracy Ltd",
             "vendoria globalnet bureaucracy", "EXACT"),
        ]
        for incident_name, source_name, search_name, method in cases:
            with self.subTest(incident_name=incident_name):
                row, = self.run_finding([("I1", "SUPPLIER", incident_name)], [("01", source_name, "", "")])
                self.assertEqual(row[self.incident["supplier"]], incident_name)
                self.assertEqual(row[self.candidate["search_name"]], search_name)
                self.assertEqual(row[self.candidate["method"]], method)
                self.assertEqual(row[self.candidate["source_value"]], source_name)

    def test_one_csv_for_matches_unmatched_and_invalid_names_in_source_order(self):
        incidents = [
            ("001", "SUPPLIER", " B.T. "), ("002", "SUPPLIER", "North Star"),
            ("003", "SUPPLIER", "Holding Solutions Ltd."), ("004", "SUPPLIER", "  "),
            ("005", "HSBC", "North Star"), ("006", "SUPPLIER", "Unknown"),
        ]
        engagements = [("010", "North Star", "", "source, value"), ("011", "", "North Star UK", "")]
        rows = self.run_finding(incidents, engagements)
        self.assertEqual([(row["incident_id"], row["ENGAGEMENT_ID"], row[self.status]) for row in rows], [
            ("001", "", "NO_MATCH"), ("002", "010", "MATCHED"), ("002", "011", "MATCHED"),
            ("003", "", "INVALID_NAME"),
        ])
        self.assertEqual(rows[0]["classified_supplier_name"], " B.T. ")
        self.assertEqual(rows[0]["standardised_supplier_name"], "bt")
        self.assertEqual(rows[1][self.extra_field], "source, value")
        self.assertEqual(rows[3]["classified_supplier_name"], "Holding Solutions Ltd.")
        self.assertEqual(rows[3]["standardised_supplier_name"], "")
        for row in (rows[0], rows[3]):
            for column in [*self.search_fields, self.extra_field, "matched_supplier_column",
                           "match_type", "found_name_in_source", "fuzzy_similarity_pct"]:
                self.assertEqual(row[column], "")
        rerun = self.run_finding([("001", "SUPPLIER", "Acme")], [])
        self.assertEqual([row[self.status] for row in rerun], ["NO_MATCH"])
        self.assertEqual(self.run_finding([("006", "SUPPLIER", "Unknown")], []), [])
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_one_outcome_per_incident_without_a_match_and_separate_blank_ids(self):
        incidents = [
            ("I1", "SUPPLIER", "Ltd"), ("I2", "SUPPLIER", "Other"),
            ("I1", "SUPPLIER", "Acme"), ("I2", "SUPPLIER", "North Star"),
            ("I3", "SUPPLIER", "Ltd"), ("I3", "SUPPLIER", "Ltd"),
            ("", "SUPPLIER", "Acme"), ("", "SUPPLIER", "Other"),
            ("I2", "SUPPLIER", "Other"),
        ]
        rows = self.run_finding(incidents, [("E1", "North Star", "", "")])
        self.assertEqual([(row["incident_id"], row["classified_supplier_name"], row[self.status])
                          for row in rows], [
            ("I1", "Acme", "NO_MATCH"), ("I2", "North Star", "MATCHED"),
            ("I3", "Ltd", "INVALID_NAME"), ("", "Acme", "NO_MATCH"), ("", "Other", "NO_MATCH"),
        ])

    def test_selection_excludes_blank_and_unknown_supplier_names(self):
        incidents = [
            ("I1", "SUPPLIER", ""), ("I2", "SUPPLIER", " \t "),
            ("I3", "SUPPLIER", "Unknown"), ("I4", "SUPPLIER", "  unKNOWN "),
            ("I5", "SUPPLIER", " Unknown Ventures "), ("I6", "supplier", "Unknown Ventures"),
        ]
        rows = self.run_finding(incidents, [("E1", "Unknown Ventures", "", "")])
        self.assertEqual([row[self.incident["identifier"]] for row in rows], ["I5"])
        self.assertEqual(rows[0][self.incident["supplier"]], " Unknown Ventures ")
        self.assertEqual(rows[0][self.status], "MATCHED")

    def test_all_headers_can_be_renamed(self):
        columns = read_columns(COLUMNS)
        for section, fields in columns.items():
            for role in fields:
                fields[role] = f"{section} {role}"
        columns["engagement"]["search_columns_eng"] = ["renamed company", "renamed supplier"]
        self.use_columns(columns)

        incidents = [("01", "SUPPLIER", "B.T."), ("02", "SUPPLIER", "Ltd")]
        engagements = [("003", "British Telecom", "BT", "original value")]
        rows = self.run_finding(incidents, engagements)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][self.incident["identifier"]], "01")
        self.assertEqual(rows[0][self.engagement["identifier"]], "003")
        self.assertEqual(rows[0][self.candidate["method"]], "EXACT")
        self.assertEqual(rows[0][self.candidate["search_name"]], "bt")
        self.assertEqual(rows[0][self.candidate["source_field"]], self.search_fields[1])
        self.assertEqual(rows[0][self.candidate["source_value"]], "BT")
        self.assertEqual(rows[0][self.candidate["fuzzy_similarity_pct"]], "")
        self.assertEqual(rows[0][self.status], "MATCHED")
        self.assertEqual(rows[1][self.incident["identifier"]], "02")
        self.assertEqual(rows[1][self.status], "INVALID_NAME")

    def test_every_matching_field_reaches_deduplication_in_yaml_order(self):
        fields = ["trading name", "region name", "brand name", "legal name"]
        columns = read_columns(self.columns_file)
        columns["engagement"]["search_columns_eng"] = [fields[2], fields[1], fields[3], fields[0], "absent"]
        self.use_columns(columns)
        values = ["Microsoft Ltd.", "Microsoft UK", "Microsfot", "Microsoft Inc."]

        # The CSV order differs from the search order, and one configured header is absent.
        supplier = dict(zip(fields, values))
        supplier[self.engagement["identifier"]] = "007"
        suppliers = clean_suppliers([supplier], self.search_fields)
        incident = {self.incident["identifier"]: "I1"}
        matches = find_matches([(incident, "microsoft")], suppliers,
                               self.incident["identifier"], self.engagement["identifier"])
        raw = [(row[-3], method) for _, _, method, row in matches]
        self.assertEqual(raw, [
            (fields[2], "FUZZY"), (fields[1], "SUBSTRING"), (fields[3], "EXACT"), (fields[0], "EXACT"),
        ])

        rows = self.run_finding([("I1", "SUPPLIER", "Microsoft")], [("007", *values)], fields)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][self.candidate["method"]], "EXACT")
        self.assertEqual(rows[0][self.candidate["source_field"]], fields[3])
        self.assertEqual(rows[0][self.candidate["source_value"]], "Microsoft Inc.")

    def test_default_search_uses_only_normalised_name_and_preserves_raw_name(self):
        self.use_columns(read_columns(COLUMNS))
        rows = self.run_finding([("I1", "SUPPLIER", "AXA")], [
            ("01", "AXA", "Unrelated"), ("02", "AXA", ""), ("03", "Other", "AXA"),
        ], ["THIRD_PARTY_NAME", "THIRD_PARTY_NORMALISED_NAME"])
        self.assertEqual([row["ENGAGEMENT_ID"] for row in rows], ["03"])
        self.assertEqual(rows[0]["matched_supplier_column"], "THIRD_PARTY_NORMALISED_NAME")
        self.assertEqual(rows[0]["THIRD_PARTY_NAME"], "Other")

    def test_vertical_engagement_csv_with_one_available_search_field(self):
        write_table(self.folder / "CLASSIFIED_INCIDENTS.csv",
                    [self.incident["identifier"], self.incident["classification"], self.incident["supplier"]],
                    [("I1", "SUPPLIER", "AXA")])
        write_table(self.folder / "ENG_ALL.csv", [self.engagement["identifier"], "01"],
                    [(self.search_fields[1], "AXA UK")])
        main(self.folder, self.output, columns_file=self.columns_file)
        rows = read_rows(self.output)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][self.candidate["source_field"]], self.search_fields[1])
        self.assertEqual(rows[0][self.candidate["method"]], "SUBSTRING")

    def test_no_configured_search_field_in_csv(self):
        with self.assertRaisesRegex(ValueError, "at least one configured search column"):
            self.run_finding([], [], source_fields=[self.extra_field])

    def test_legacy_status_mapping_is_used_in_the_single_csv(self):
        columns = read_columns(self.columns_file)
        del columns["candidate"]["status"]
        del columns["candidate"]["fuzzy_similarity_pct"]
        columns["invalid_name_report"] = {"status": "retrieval outcome"}
        self.columns_file.write_text(yaml.safe_dump(columns), encoding="utf-8")
        rows = self.run_finding([("01", "SUPPLIER", "Acme")], [])
        self.assertEqual(rows[0]["retrieval outcome"], "NO_MATCH")
        self.assertEqual(rows[0]["fuzzy_similarity_pct"], "")
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_invalid_search_field_lists(self):
        columns = read_columns(self.columns_file)
        for value in ([], "single string", [" "], [4], ["name", "name"]):
            with self.subTest(value=value):
                columns["engagement"]["search_columns_eng"] = value
                self.columns_file.write_text(yaml.safe_dump(columns), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "search_columns_eng"):
                    read_columns(self.columns_file)
