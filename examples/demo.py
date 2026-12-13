"""Run four independent CLI processes against a disposable loopback newsroom."""
import argparse
import json
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        self.server.paths.append(path)
        base = self.server.base
        if path == "/wp-json/wp/v2/posts":
            created = self.server.published
            items = [{"id": i, "link": base + "/" + name, "date_gmt": created,
                      "status": "publish", "content": {"protected": False}}
                     for i, name in enumerate(["headline", "opinion", "feature"], 1)]
            self.send_response(200)
            self.send_header("X-WP-Total", "3")
            self.send_header("X-WP-TotalPages", "1")
            body = json.dumps(items).encode()
        elif path == "/sitemap.xml":
            self.send_response(200)
            body = (f"<sitemapindex><sitemap><loc>{base}/posts.xml</loc></sitemap>"
                    "</sitemapindex>").encode()
        elif path == "/posts.xml":
            if self.server.mode == "error":
                self.send_error(503)
                return
            if self.server.mode == "redirect":
                self.send_response(302)
                self.send_header("Location", base + "/unexpected")
                self.end_headers()
                return
            self.send_response(200)
            links = "".join(f"<url><loc>{base}/{name}</loc></url>" for name in self.server.stories)
            body = f"<urlset>{links}</urlset>".encode()
        else:
            self.send_error(404)
            return
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def fixture():
    server = HTTPServer(("127.0.0.1", 0), Site)
    server.base = f"http://127.0.0.1:{server.server_port}"
    server.published = (datetime.now(UTC) - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%S")
    server.paths = []
    server.stories = ["headline"]
    server.mode = "normal"
    Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    return server


def invoke(server, db, *args):
    return subprocess.run([sys.executable, "-B", "-m", "wp_sitemap_watch", server.base,
                           "--sitemap", server.base + "/sitemap.xml", "--db", str(db),
                           "--expect-all", "--exclude-id", "2", *args],
                          capture_output=True, text=True, timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="New SQLite file (default: new temporary directory)")
    parser.add_argument("--json", action="store_true", help="Emit all four reports as a JSON array")
    opts = parser.parse_args()
    path = opts.db or Path(tempfile.mkdtemp(prefix="wp-watch-")) / "demo.sqlite3"
    if path.exists():
        parser.error("Choose a new database for the demo")
    server = fixture()
    reports = []
    try:
        for mode, stories, expected in [("normal", ["headline"], 1),
                                        ("normal", ["headline", "feature"], 0),
                                        ("error", [], 3), ("normal", ["headline"], 1)]:
            server.mode, server.stories = mode, stories
            result = invoke(server, path, "--json")
            if result.returncode != expected or not result.stdout:
                raise SystemExit(result.stderr or f"Unexpected CLI exit: {result.returncode}")
            report = json.loads(result.stdout)
            reports.append(report)
            if not opts.json:
                feature = report["posts"][2]
                print(f"{len(reports)}. {report['outcome']:10} exit={result.returncode}  "
                      f"/feature: {feature['status']:12}  {report['summary']}")
        if opts.json:
            print(json.dumps(reports, indent=2))
        else:
            print("History:", path)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
