import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase

import open_finding
from finding_playground import run_finding


class FindingPlaygroundTests(TestCase):
    def test_launcher_serves_playground_and_searches_by_alias(self):
        self.assertIs(open_finding.main, run_finding.main)
        page = Path(run_finding.__file__).with_name("index.html")
        with TemporaryDirectory() as directory, run_finding.open_server(0) as server:
            register = Path(directory) / "ENG_ALL.csv"
            register.write_text("ENGAGEMENT_ID,THIRD_PARTY_NAME\nE1,Google Ltd\n", encoding="utf-8")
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
                self.assertEqual(result["search_name"], "google")
                self.assertEqual(result["match_count"], 1)
                row = dict(zip(result["headers"], result["rows"][0]))
                self.assertEqual(row["ENGAGEMENT_ID"], "E1")
                self.assertEqual(row["match_type"], "EXACT")
            finally:
                client.close()
                server.shutdown()
                thread.join()
