"""Serve the local, in-memory Finding playground."""

import argparse
import csv
import errno
import io
import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

PLAYGROUND_DIR = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(PLAYGROUND_DIR.parent))

import finding
from finding_playground.search import sample_search, search_supplier

APP_ID = "ws4-finding-evaluator"


def default_reference(explicit_path):
    if explicit_path is not None:
        return explicit_path
    primary = finding.INPUT / "ENG_ALL.csv"
    alternative = finding.INPUT / "ALL_ENG.csv"
    return alternative if not primary.is_file() and alternative.is_file() else primary


def reference_label(path):
    if path.parent == finding.INPUT:
        return f"data/input/{path.name}"
    return path.name


class PlaygroundHandler(BaseHTTPRequestHandler):
    def log_message(self, message, *args):
        if sys.stderr is not None:
            super().log_message(message, *args)

    def reply(self, status, payload=b"", content_type="application/json; charset=utf-8"):
        if isinstance(payload, dict):
            payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # The browser can cancel an in-flight search when the input changes.

    def local_request(self):
        port = self.server.server_port
        local_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            local_hosts.update(("127.0.0.1", "localhost"))
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        if host in local_hosts and (origin is None or origin == "http://" + host):
            return True
        self.reply(403, {"error": "Open the playground from its local server address."})
        return False

    def do_GET(self):
        if not self.local_request():
            return
        if self.path in ("/", "/index.html"):
            self.reply(200, (PLAYGROUND_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/reference":
            path = default_reference(self.server.reference_path)
            self.reply(200, {"app": APP_ID, "available": path.is_file(), "filename": path.name,
                             "location": reference_label(path)})
        elif self.path == "/api/example":
            try:
                self.reply(200, sample_search())
            except Exception:
                self.reply(500, {"error": "The local example could not run. Check the Finding configuration."})
        elif self.path == "/favicon.ico":
            self.reply(204)
        else:
            self.reply(404, {"error": "Page not found."})

    def read_body(self):
        length = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not length.isdecimal():
            raise ValueError("The request must have a known size.")
        size = int(length)
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("The upload was interrupted.")
        return data.decode("utf-8-sig")

    def search_request(self):
        if self.headers.get_content_type() == "application/json":
            data = json.loads(self.read_body())
            if not isinstance(data, dict):
                raise ValueError("Send a JSON object for the search.")
        else:
            # Existing clients send a supplier header and an optional raw CSV body.
            name = self.headers.get("X-Supplier-Name")
            if name is None:
                raise ValueError("Enter a supplier name.")
            data = {"supplier_name": unquote(name, errors="strict")}
            filename = self.headers.get("X-Reference-Name")
            if filename is not None:
                data["reference_name"] = unquote(filename, errors="strict")
                data["reference_csv"] = self.read_body()

        mode = data.get("mode", "offline")
        if mode not in ("offline", "llm"):
            raise ValueError("Choose offline or llm mode.")
        supplier = data.get("supplier_name")
        if not isinstance(supplier, str):
            raise ValueError("Enter a supplier name as text.")
        context = data.get("context", {})
        if not isinstance(context, dict) or any(value is not None and not isinstance(value, str)
                                                for value in context.values()):
            raise ValueError("Provide incident context as an object with text fields.")

        if "reference_csv" in data or "reference_name" in data:
            filename = data.get("reference_name")
            text = data.get("reference_csv")
            if not isinstance(filename, str) or not isinstance(text, str) or Path(filename).suffix.lower() != ".csv":
                raise ValueError("Provide a CSV filename and its contents together.")
            # Only the uploaded contents are searched. The filename is a display label.
            source = io.StringIO(text.removeprefix("\ufeff"), newline="")
            label = Path(filename).name
        else:
            path = default_reference(self.server.reference_path)
            if not path.is_file():
                raise ValueError(f"Cannot find {reference_label(path)}. Check the file location and press Enter again.")
            source = path.open(encoding="utf-8-sig", newline="")
            label = path.name
        return supplier, context, mode == "llm", source, label

    def do_POST(self):
        if not self.local_request():
            return
        if self.path != "/api/search":
            self.reply(404, {"error": "Page not found."})
            return
        use_llm = False
        try:
            supplier, context, use_llm, source, label = self.search_request()
            with source:
                result = search_supplier(supplier, source, label, use_llm=use_llm, context=context)
        except UnicodeError:
            self.reply(400, {"error": "Use UTF-8 for the request and engagement CSV."})
        except (ValueError, csv.Error, OverflowError) as error:
            # Provider validation errors can include the model response or incident data.
            message = str(error)
            if use_llm:
                if message.startswith("Missing settings:"):
                    message = "Set the model provider, credentials and temperature in the project .env file."
                else:
                    message = "Check the CSV, incident fields, model settings and response format."
            self.reply(400, {"error": message})
        except OSError:
            self.reply(400, {"error": "Could not read the engagement CSV. Check the file and its permissions."})
        except Exception:
            if use_llm:
                self.reply(502, {"error": "The model request failed. Check provider access and settings."})
            else:
                self.reply(500, {"error": "Finding could not complete the search. Check the local configuration."})
        else:
            self.reply(200, result)


class FindingServer(ThreadingHTTPServer):
    # Windows allows two listeners on one port when SO_REUSEADDR is enabled.
    allow_reuse_address = sys.platform != "win32"
    allow_reuse_port = False
    reference_path = None


def open_server(port):
    address = "127.0.0.1"
    try:
        return FindingServer((address, 8765 if port is None else port), PlaygroundHandler)
    except OSError as error:
        if error.errno != errno.EADDRINUSE or port is not None:
            raise
        print("Port 8765 is in use. Starting Finding on another local port.", flush=True)
        return FindingServer((address, 0), PlaygroundHandler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eng-all", type=Path, help="Default engagement CSV path.")
    parser.add_argument("--port", type=int, help="Local HTTP port (default: 8765).")
    parser.add_argument("--no-browser", action="store_true", help="Print the address without opening a tab.")
    args = parser.parse_args()
    with open_server(args.port) as server:
        server.reference_path = args.eng_all.resolve() if args.eng_all else None
        address = f"http://127.0.0.1:{server.server_port}/"
        print(f"Finding playground: {address}", flush=True)
        print("Press Ctrl+C in this terminal to stop Finding.", flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nFinding stopped.")


if __name__ == "__main__":
    main()
