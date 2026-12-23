import csv
import json
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import yaml

import finding
import linking
from app.linking.read_cases import read_candidates, read_cases


INCIDENT_HEADERS = [
    "incident_id", "class", "classified_supplier_name", "incident_short_description",
    "incident_description", "incident_work_notes",
]
ENGAGEMENT_HEADERS = [
    "ENGAGEMENT_ID", "THIRD_PARTY_NAME", "THIRD_PARTY_NORMALISED_NAME", "ENGAGEMENT_DESCRIPTION_TEXT",
]


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class FindingLLMIntegrationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "engagement_candidates.csv"
        self.review = self.root / "engagement_candidates_review.csv"
        self.alternatives = []
        self.exclude = set()
        self.requests = []
        client = Mock()
        self.parse = client.chat.completions.parse
        self.parse.side_effect = self.respond
        connection = nullcontext((client, "offline-model", 0.1))
        provider = patch("app.linking.llm_connection.llm_connection", return_value=connection)
        self.connect = provider.start()
        self.addCleanup(provider.stop)

    def respond(self, **request):
        self.assertFalse(request["store"])
        payload = json.loads(request["messages"][1]["content"])
        self.requests.append(payload)
        if "suppliers" in payload:
            table = payload["suppliers"]
            keep = [int(row[1] not in self.exclude) for row in table["rows"]]
            parsed = request["response_format"](keep=keep)
        else:
            parsed = request["response_format"](alternative_names=self.alternatives)
        message = SimpleNamespace(refusal=None, parsed=parsed)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def run_finding(self, name, engagements, extra_incidents=()):
        incident = ["001", "SUPPLIER", name, "WAN outage", "London circuit failed.", "Internal note"]
        write_csv(self.root / "CLASSIFIED_INCIDENTS.csv", INCIDENT_HEADERS, [incident, *extra_incidents])
        write_csv(self.root / "ENG_ALL.csv", ENGAGEMENT_HEADERS, engagements)
        finding.main(self.root, self.output, use_llm=True)
        return read_csv(self.output)

    def test_both_calls_share_only_four_incident_fields_and_filter_sees_only_register_names(self):
        self.alternatives = ["British Telecom", "British Telecommunications"]
        headers = [*INCIDENT_HEADERS, "supplier_product_or_service", "problem_root_cause"]
        incident = ["001", "SUPPLIER", "B.T.", "WAN outage", "London circuit failed.",
                    "Internal note", "Managed WAN", "Fibre cut"]
        write_csv(self.root / "CLASSIFIED_INCIDENTS.csv", headers, [incident])
        write_csv(self.root / "ENG_ALL.csv", ENGAGEMENT_HEADERS, [
            ["01", "BT London", "British Telecom", ""],
            ["02", "British Telecom", "", ""],
            ["03", "BT", "Other", ""],
        ])
        finding.main(self.root, self.output, use_llm=True)

        expansion, filtering = self.requests
        self.assertEqual(expansion, {"incident": {
            "classified_supplier_name": "B.T.",
            "incident_description": "London circuit failed.",
            "supplier_product_or_service": "Managed WAN",
            "problem_root_cause": "Fibre cut",
        }})
        self.assertEqual(filtering, {
            "incident": expansion["incident"],
            "suppliers": {
                "columns": ["supplier_number", "THIRD_PARTY_NORMALISED_NAME"],
                "rows": [[1, "British Telecom"]],
            },
        })
        candidate, = read_csv(self.output)
        self.assertEqual(candidate["classified_supplier_name"], "B.T.")
        self.assertEqual(candidate["incident_short_description"], "WAN outage")
        self.assertEqual(candidate["standardised_supplier_name"], "bt")
        self.assertEqual(candidate["THIRD_PARTY_NAME"], "BT London")
        self.assertEqual(candidate["matched_supplier_column"], "THIRD_PARTY_NORMALISED_NAME")
        self.assertEqual(candidate["found_name_in_source"], "British Telecom")
        review, = read_csv(self.review)
        self.assertEqual(review["matched_query"], "british telecom")
        self.assertEqual(review["query_source"], "SUGGESTED")

    def test_filter_groups_by_normalised_name_only_and_linking_reads_one_incident(self):
        self.alternatives = ["Northstar Data Systems", "N.D.S.", "Northstar Data Systems Ltd."]
        self.exclude = {"NDS Dental Supplies"}
        engagements = [
            ["01", "NDS UK Ltd", "NDS", "Primary, London"],
            ["02", "NDS London", "NDS", "Backup\nLondon"],
            ["03", "Northstar Data Systems", "Northstar Data Systems", "Network operations"],
            ["04", "NDS UK Ltd", "NDS UK Branch", "Support"],
            ["05", "Northern Dental Supplies", "NDS Dental Supplies", "Unrelated"],
            ["06", "NDS Dental Supplies Ltd", "NDS Dental Supplies", "Also unrelated"],
        ]
        rows = self.run_finding("N.D.S.", engagements)

        expansion, filtering = self.requests
        self.assertEqual(expansion, {"incident": {
            "classified_supplier_name": "N.D.S.",
            "incident_description": "London circuit failed.",
            "supplier_product_or_service": None,
            "problem_root_cause": None,
        }})
        self.assertEqual(filtering["incident"], expansion["incident"])
        suppliers = filtering["suppliers"]
        self.assertEqual(suppliers["columns"], ["supplier_number", "THIRD_PARTY_NORMALISED_NAME"])
        self.assertEqual(suppliers["rows"], [
            [1, "NDS"], [2, "Northstar Data Systems"], [3, "NDS UK Branch"], [4, "NDS Dental Supplies"],
        ])

        self.assertCountEqual([[r[h] for h in ENGAGEMENT_HEADERS] for r in rows], engagements[:4])
        for row in rows:
            self.assertEqual(row["classified_supplier_name"], "N.D.S.")
            self.assertEqual(row["standardised_supplier_name"], "nds")
            self.assertEqual(row["incident_work_notes"], "Internal note")
        headers, values = read_candidates(self.output)
        cases = read_cases(values, headers)
        self.assertEqual(list(cases), ["001"])
        self.assertEqual(len(cases["001"][1]), 4)
        review = {r["ENGAGEMENT_ID"]: r for r in read_csv(self.review)}
        self.assertEqual(review["03"]["matched_query"], "northstar data systems")
        self.assertEqual(review["03"]["query_source"], "SUGGESTED")
        self.assertEqual(review["03"]["filter_decision"], "KEPT")
        self.assertEqual(review["05"]["filter_decision"], "EXCLUDED")
        self.assertEqual(review["05"]["supplier_number"], review["06"]["supplier_number"])
        self.assertEqual(review["06"]["filter_decision"], "EXCLUDED")
        self.assertNotIn("exclusion_reason", review["06"])
        self.assertNotIn(None, review["06"])

    def test_one_keeps_and_zero_removes_every_member_in_supplier_order(self):
        self.exclude = {"BT Dental", "BT Travel"}
        names = ["BT UK", "BT Ireland", "BT Dental", "BT London", "BT Travel", "BT Dental"]
        rows = self.run_finding("BT", [[f"E{i}", "", name, ""] for i, name in enumerate(names, 1)])
        schema = self.parse.call_args.kwargs["response_format"]
        self.assertEqual(schema(keep=[1, 1, 0, 1, 0]).model_dump(), {"keep": [1, 1, 0, 1, 0]})
        self.assertEqual([row["ENGAGEMENT_ID"] for row in rows], ["E1", "E2", "E4"])
        review = read_csv(self.review)
        self.assertEqual([r["supplier_number"] for r in review if r["filter_decision"] == "EXCLUDED"],
                         ["3", "5", "3"])

    def test_each_incident_filters_its_top_140_without_backfilling_exclusions(self):
        names = [f"BT Office {i}" for i in range(1, 151)]
        self.exclude = {names[0], names[69], names[139]}
        engagements = [[str(i), "", name, ""] for i, name in enumerate(names, 1)]
        rows = self.run_finding("BT", engagements, [
            ["002", "SUPPLIER", "BT", "WAN outage", "Paris circuit failed.", ""],
        ])
        self.assertEqual(len(self.requests), 4)
        for request in self.requests[1::2]:
            self.assertEqual(json.dumps(request).count('"THIRD_PARTY_NORMALISED_NAME"'), 1)
            self.assertEqual(json.dumps(request).count('"supplier_number"'), 1)
            self.assertEqual(request["suppliers"]["rows"], [[i, name] for i, name in enumerate(names[:140], 1)])
        expected = [str(i) for i in range(2, 140) if i != 70]
        for incident in ("001", "002"):
            self.assertEqual([r["ENGAGEMENT_ID"] for r in rows if r["incident_id"] == incident], expected)

    def test_stronger_suggested_matches_can_take_all_140_places(self):
        self.alternatives = ["Northstar Data Systems"]
        original = [[f"A{i}", "NDS UK Ltd", "NDS UK", "Original"] for i in range(160)]
        other = [[f"B{i}", "Northstar Data Systems", "Northstar Data Systems", "Other"] for i in range(160)]
        rows = self.run_finding("NDS", original + other)
        baseline = self.root / "offline.csv"
        finding.main(self.root, baseline)
        offline_ids = {row["ENGAGEMENT_ID"] for row in read_csv(baseline)}
        self.assertEqual(offline_ids, {f"A{i}" for i in range(140)})
        self.assertEqual([row["ENGAGEMENT_ID"] for row in rows], [f"B{i}" for i in range(140)])
        self.assertEqual([row["query_source"] for row in read_csv(self.review)], ["SUGGESTED"] * 140)
        self.connect.assert_called_once()
        self.assertEqual(len(self.requests[1]["suppliers"]["rows"]), 1)

    def test_empty_expansion_searches_only_the_cleaned_original_name(self):
        rows = self.run_finding("B.T.", [
            ["E1", "BT Ltd", "BT", "Original spelling"],
            ["E2", "British Telecom Ltd", "British Telecom", "Full name"],
        ])
        self.assertEqual([r["ENGAGEMENT_ID"] for r in rows], ["E1"])
        self.assertEqual(rows[0]["standardised_supplier_name"], "bt")
        self.assertEqual(len(self.requests[1]["suppliers"]["rows"]), 1)

    def test_equal_matches_keep_source_order_across_search_names_after_deduplication(self):
        self.alternatives = ["Quorum"]
        other = [[str(i), "", "Quorum", ""] for i in range(138)]
        rows = self.run_finding("B.T.", other + [
            ["UK", "", "BT", "First original name match"],
            ["UK", "", "BT", "Duplicate ID"],
            ["GB", "", "BT", "Second original name match"],
            ["IE", "", "BT", "Outside the first 140 distinct IDs"],
        ])
        self.assertEqual([row["ENGAGEMENT_ID"] for row in rows], [r[0] for r in other] + ["UK", "GB"])
        self.assertEqual(rows[-1]["match_type"], "EXACT")
        sources = {row["ENGAGEMENT_ID"]: row["query_source"] for row in read_csv(self.review)}
        self.assertEqual(sources["UK"], "STANDARDISED")
        self.assertEqual(sources["GB"], "STANDARDISED")
        self.assertEqual(sources["137"], "SUGGESTED")

    def test_filter_honours_configured_order_and_groups_equivalent_spellings(self):
        columns = finding.read_columns(finding.COLUMNS)
        columns["engagement"]["search_columns_eng"] = ["alias", "missing", "business_name"]
        config = self.root / "columns.yml"
        config.write_text(yaml.safe_dump(columns), encoding="utf-8")
        write_csv(self.root / "CLASSIFIED_INCIDENTS.csv", ["class", "classified_supplier_name"],
                  [["SUPPLIER", "IBM"]])
        write_csv(self.root / "ENG_ALL.csv", ["ENGAGEMENT_ID", "business_name", "alias", "notes"], [
            ["A", "IBM Ltd", "IBM", "Private"],
            ["B", " ibm  LTD ", "ibm", "Other"],
            ["B", "IBM", "IBM London", "Duplicate ID"],
        ])
        finding.main(self.root, self.output, config, use_llm=True)
        self.assertEqual(self.requests[1]["suppliers"], {
            "columns": ["supplier_number", "alias", "business_name"],
            "rows": [[1, "IBM", "IBM Ltd"]],
        })
        rows = read_csv(self.output)
        self.assertEqual([r["matched_supplier_column"] for r in rows], ["alias", "alias"])
        self.assertEqual([r["business_name"] for r in rows], ["IBM Ltd", " ibm  LTD "])

    def test_same_acronym_is_reassessed_when_the_incident_context_changes(self):
        rows = self.run_finding("NDS", [["01", "NDS UK", "NDS", "Managed services"]], [
            ["002", "SUPPLIER", "NDS", "Hosting outage", "Paris server failed.", "Other note"],
        ])
        self.assertEqual([r["incident_id"] for r in rows], ["001", "002"])
        for filtering in (False, True):
            descriptions = [p["incident"]["incident_description"] for p in self.requests
                            if ("suppliers" in p) == filtering]
            self.assertCountEqual(descriptions, ["London circuit failed.", "Paris server failed."])

    def test_excluding_every_group_keeps_one_no_match_row(self):
        self.exclude = {"Misco"}
        rows = self.run_finding("Cisco", [["01", "Misco", "Misco", "Other supplier"]])
        self.assertEqual(read_csv(self.review)[0]["filter_decision"], "EXCLUDED")
        row, = rows
        self.assertEqual(row["finding_status"], "NO_MATCH")
        self.assertEqual(row["incident_id"], "001")
        self.assertEqual(row["standardised_supplier_name"], "cisco")
        for column in [*ENGAGEMENT_HEADERS, "matched_supplier_column", "match_type",
                       "found_name_in_source", "fuzzy_similarity_pct"]:
            self.assertEqual(row[column], "")

    def test_no_retrieved_names_skips_filtering(self):
        rows = self.run_finding("ZX", [["01", "Northstar", "Northstar", "No match"]])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual([r["finding_status"] for r in rows], ["NO_MATCH"])
        self.assertEqual([r["filter_decision"] for r in read_csv(self.review)], ["NO_MATCH"])

    def test_invalid_and_skipped_names_do_not_contact_the_provider(self):
        rows = self.run_finding("Solutions Ltd", [["01", "NDS", "NDS", "Other"]], [
            ["002", "HSBC", "NDS", "", "", ""],
            ["003", "SUPPLIER", " Unknown ", "", "", ""],
        ])
        self.assertEqual([(r["incident_id"], r["finding_status"]) for r in rows], [("001", "INVALID_NAME")])
        self.assertEqual([r["filter_decision"] for r in read_csv(self.review)], ["INVALID_NAME"])
        self.connect.assert_not_called()

    def test_only_four_distinct_usable_suggestions_are_searched_alongside_the_original(self):
        self.alternatives = ["", "Unknown", "Solutions Ltd", "I.B.M.", "X B Corp", "XB", "CD", "EF", "GH", "JK", "ZZ"]
        names = ["IBM", "XB", "CD", "EF", "GH", "JK", "ZZ"]
        rows = self.run_finding("IBM", [[name, "", name, ""] for name in names])
        self.assertEqual([r["ENGAGEMENT_ID"] for r in rows], ["IBM", "XB", "CD", "EF", "GH"])
        prompt = self.parse.call_args_list[0].kwargs["messages"][0]["content"]
        self.assertIn("0 to 4 distinct names", prompt)
        self.assertEqual(read_csv(self.review)[0]["alternative_names"].splitlines(),
                         ["x b", "cd", "ef", "gh"])

    def test_only_fuzzy_scores_of_at_least_seventy_percent_reach_the_supplier_filter(self):
        self.alternatives = ["NorthPoint"]
        rows = self.run_finding("Cisco", [
            ["01", "", "Syscom", "50%"],
            ["02", "", "mitco", "60%"],
            ["03", "", "SouthPrint", "70%"],
            ["04", "", "misco", "80%"],
        ])
        self.assertEqual(self.requests[1]["suppliers"]["rows"], [[1, "misco"], [2, "SouthPrint"]])
        self.assertEqual([r["ENGAGEMENT_ID"] for r in rows], ["04", "03"])

    def test_invalid_or_incomplete_keep_decisions_do_not_replace_prior_files(self):
        self.output.write_bytes(b"previous candidates")
        self.review.write_bytes(b"previous review")
        for flags in [[], [1, 0], [-1], [2], ["1"], [True], [False], [0.0], [None], [{"supplier_number": 1}]]:
            def bad_filter(**request):
                if "suppliers" not in json.loads(request["messages"][1]["content"]):
                    return self.respond(**request)
                response = request["response_format"](keep=flags)
                message = SimpleNamespace(refusal=None, parsed=response)
                return SimpleNamespace(choices=[SimpleNamespace(message=message)])

            self.parse.side_effect = bad_filter
            with self.subTest(flags=flags), self.assertRaisesRegex(ValueError, "keep"):
                self.run_finding("IBM", [["001", "", "IBM", ""]])
            self.assertEqual(self.output.read_bytes(), b"previous candidates")
            self.assertEqual(self.review.read_bytes(), b"previous review")

    def test_duplicate_incidents_use_one_context_and_blank_ids_remain_separate(self):
        duplicate = ["001", "SUPPLIER", "IBM", "WAN outage", "London circuit failed.", "Internal note"]
        rows = self.run_finding("IBM", [["01", "", "IBM", ""]], [
            duplicate, ["", "SUPPLIER", "IBM", "", "", ""], ["", "SUPPLIER", "IBM", "", "", ""],
        ])
        self.assertEqual([r["incident_id"] for r in rows], ["001", "", ""])
        self.assertEqual(len(self.requests), 6)

    def test_conflicting_descriptions_fail_before_requests(self):
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.run_finding("IBM", [["01", "", "IBM", ""]], [
                ["001", "SUPPLIER", "IBM", "Another incident", "", ""],
            ])
        self.connect.assert_not_called()

    def test_empty_register_needs_no_provider(self):
        rows = self.run_finding("NDS", [])
        self.assertEqual([r["finding_status"] for r in rows], ["NO_MATCH"])
        self.connect.assert_not_called()

    def test_only_retained_engagements_reach_linking_in_batches_of_twenty(self):
        self.alternatives = ["Northstar Data Systems"]
        self.exclude = {"NDS Dental Supplies"}
        kept = [[f"R{i:03}", "Northstar", "Northstar Data Systems", "WAN"] for i in range(70)]
        removed = [[f"X{i:03}", "Dental", "NDS Dental Supplies", "Supplies"] for i in range(180)]
        rows = self.run_finding("NDS", removed + kept)
        self.assertEqual(len(self.requests[1]["suppliers"]["rows"]), 2)
        self.assertEqual([r["ENGAGEMENT_ID"] for r in read_csv(self.review)],
                         [r[0] for r in kept + removed[:70]])
        self.assertEqual([r["ENGAGEMENT_ID"] for r in rows], [r[0] for r in kept])

        batches = []

        def assess(**request):
            table = json.loads(request["messages"][1]["content"])["engagements"]
            index = table["columns"].index("ENGAGEMENT_ID")
            batches.append([row[index] for row in table["rows"]])
            assessments = [
                {"candidate_number": row[0], "link_decision": "INSUFFICIENT_EVIDENCE",
                 "link_rationale": "The circuit is unspecified.", "link_decision_confidence": "MEDIUM"}
                for row in table["rows"]
            ]
            parsed = request["response_format"](assessments=assessments)
            message = SimpleNamespace(refusal=None, parsed=parsed)
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        client = Mock()
        client.chat.completions.parse.side_effect = assess
        connection = nullcontext((client, "offline-model", 0.1))
        with patch.object(linking, "llm_connection", return_value=connection):
            linking.main(self.output, self.root / "links.csv")
        self.assertEqual([len(batch) for batch in batches], [20, 20, 20, 10])
        self.assertEqual([value for batch in batches for value in batch], [r[0] for r in kept])
