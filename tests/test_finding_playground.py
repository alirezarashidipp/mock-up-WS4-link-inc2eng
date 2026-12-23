import json
from contextlib import nullcontext
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import open_finding
from app.finding.save_csv import REVIEW_HEADERS
from finding_playground import run_finding


class FindingPlaygroundTests(TestCase):
    def test_launcher_serves_playground_and_searches_by_cleaned_name(self):
        self.assertIs(open_finding.main, run_finding.main)
        page = Path(run_finding.__file__).with_name("index.html")
        with TemporaryDirectory() as directory, run_finding.open_server(0) as server:
            register = Path(directory) / "ENG_ALL.csv"
            register.write_text("ENGAGEMENT_ID,THIRD_PARTY_NORMALISED_NAME\nE1,GCP Ltd\nE2,Google Ltd\n", encoding="utf-8")
            server.reference_path = register
            client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            thread = Thread(target=server.serve_forever, args=(0.05,))
            thread.start()
            try:
                client.request("GET", "/")
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), page.read_bytes())

                client.request("POST", "/api/search", headers={"X-Supplier-Name": "GCP"})
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                result = json.loads(response.read())
                self.assertEqual(result["search_name"], "gcp")
                self.assertEqual(result["match_count"], 1)
                row = dict(zip(result["headers"], result["rows"][0]))
                self.assertEqual(row["ENGAGEMENT_ID"], "E1")
                self.assertEqual(row["match_type"], "EXACT")
            finally:
                client.close()
                server.shutdown()
                thread.join()


class PlaygroundSearchTests(TestCase):
    def setUp(self):
        self.model = Mock()
        provider = patch("app.linking.llm_connection.llm_connection",
                         return_value=nullcontext((self.model, "offline-model", 0.1)))
        self.connect = provider.start()
        self.addCleanup(provider.stop)

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        register = Path(directory.name) / "ENG_ALL.csv"
        register.write_text("ENGAGEMENT_ID,THIRD_PARTY_NORMALISED_NAME\nE1,GCP Ltd\nE2,Google Ltd\n", encoding="utf-8")
        server = run_finding.open_server(0)
        self.addCleanup(server.server_close)
        server.reference_path = register
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(self.client.close)

    def request(self, payload=None, *, status=200, origin=None):
        if payload is None:
            self.client.request("GET", "/api/example")
        else:
            headers = {"Content-Type": "application/json"}
            if origin:
                headers["Origin"] = origin
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.client.request("POST", "/api/search", body=body, headers=headers)
        response = self.client.getresponse()
        result = json.loads(response.read())
        self.assertEqual(response.status, status, result)
        return result

    def test_default_search_uses_local_register_without_model_calls(self):
        result = self.request({"supplier_name": "G.C.P."})
        self.assertEqual(result["mode"], "offline")
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["match_count"], 1)
        self.assertEqual(result["search_name"], "gcp")
        self.connect.assert_not_called()

    def test_assisted_upload_shows_actual_calls_and_all_group_decisions(self):
        requests = []

        def respond(**request):
            payload = json.loads(request["messages"][1]["content"])
            requests.append(payload)
            output = {"keep": [1, 0]} if "suppliers" in payload else {"alternative_names": ["British Telecom"]}
            message = SimpleNamespace(refusal=None, parsed=request["response_format"](**output))
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        self.model.chat.completions.parse.side_effect = respond
        result = self.request({
            "mode": "llm", "supplier_name": "B.T.",
            "context": {
                "incident_description": "WAN failure in Zürich.\nCircuit down.",
                "incident_short_description": "WAN outage",
                "supplier_product_or_service": "Managed WAN", "problem_root_cause": "Fibre cut",
            },
            "reference_name": "upload.csv",
            "reference_csv": (
                "ENGAGEMENT_ID,THIRD_PARTY_NAME,THIRD_PARTY_NORMALISED_NAME,PRIVATE_NOTES\n"
                "001,British Telecom Ltd,British Telecom,Primary\n"
                "002,British Telecom Ltd,British Telecom,Backup\n"
                "003,Bright Tooth Dental,BT Dental,Dental services\n"
                "004,Bright Tooth Dental,BT Dental,Dental support\n"
                "005,BT,,Raw name only\n"
            ),
        })
        self.assertEqual(result["mode"], "llm")
        self.assertEqual(result["reference"], "upload.csv")
        self.assertEqual([call["input"] for call in result["calls"]], requests)
        expansion, filtering = result["calls"]
        self.assertEqual(expansion["input"], {"incident": {
            "classified_supplier_name": "B.T.", "incident_description": "WAN failure in Zürich.\nCircuit down.",
            "supplier_product_or_service": "Managed WAN", "problem_root_cause": "Fibre cut",
        }})
        self.assertEqual(expansion["output"], {"alternative_names": ["British Telecom"]})
        self.assertEqual(filtering["input"]["incident"], expansion["input"]["incident"])
        self.assertEqual(set(filtering["input"]), {"incident", "suppliers"})
        self.assertEqual(filtering["input"]["suppliers"], [
            {"supplier_number": 1, "THIRD_PARTY_NORMALISED_NAME": "British Telecom"},
            {"supplier_number": 2, "THIRD_PARTY_NORMALISED_NAME": "BT Dental"},
        ])
        self.assertEqual(filtering["output"], {"keep": [1, 0]})
        review = result["review"]
        self.assertEqual(set(review[0]), set(REVIEW_HEADERS))
        self.assertEqual([r["filter_decision"] for r in review], ["KEPT", "KEPT", "EXCLUDED", "EXCLUDED"])
        self.assertEqual(review[0]["matched_query"], "british telecom")
        self.assertEqual(result["match_count"], 2)
        index = result["headers"].index("ENGAGEMENT_ID")
        self.assertEqual([r[index] for r in result["rows"]], ["001", "002"])

    def test_example_includes_both_simulated_calls_and_never_contacts_provider(self):
        result = self.request()
        self.assertEqual(result["mode"], "sample")
        expansion, filtering = result["calls"]
        self.assertIn("alternative_names", expansion["output"])
        self.assertEqual(filtering["input"]["incident"], expansion["input"]["incident"])
        self.assertEqual(len(filtering["input"]["suppliers"]), 5)
        decisions = [row["filter_decision"] for row in result["review"]]
        self.assertEqual(len(decisions), 140)
        self.assertEqual(decisions.count("EXCLUDED"), 70)
        self.assertEqual(decisions.count("KEPT"), 70)
        self.assertEqual(result["match_count"], 70)
        self.connect.assert_not_called()

    def test_no_matches_show_the_expansion_and_skip_the_filter(self):
        def expand(**request):
            message = SimpleNamespace(refusal=None, parsed=request["response_format"](alternative_names=[]))
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        self.model.chat.completions.parse.side_effect = expand
        result = self.request({"mode": "llm", "supplier_name": "ZX"})
        self.model.chat.completions.parse.assert_called_once()
        self.assertEqual(result["status"], "NO_MATCH")
        self.assertEqual(result["match_count"], 0)
        self.assertEqual(result["review"], [])
        self.assertEqual([call["output"] for call in result["calls"]], [{"alternative_names": []}])

    def test_provider_failure_does_not_send_private_details_to_the_browser(self):
        self.model.chat.completions.parse.side_effect = RuntimeError("private provider diagnostics")
        result = self.request({"mode": "llm", "supplier_name": "BT"}, status=502)
        self.assertNotIn("private provider diagnostics", result["error"])

    def test_unknown_modes_and_cross_origin_requests_cannot_trigger_model_calls(self):
        self.request({"mode": "invalid", "supplier_name": "BT"}, status=400)
        self.request({"mode": "llm", "supplier_name": "BT", "context": {"private_notes": "Secret"}}, status=400)
        self.request({"mode": "llm", "supplier_name": "BT"}, status=403, origin="https://other.invalid")
        self.connect.assert_not_called()
