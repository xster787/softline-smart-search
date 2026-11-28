"""Serve the demo UI and read-only search API on localhost."""

from __future__ import annotations

import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .ingest import DEFAULT_DB, ROOT
from .search import SearchEngine


WEB_ROOT = ROOT / "web"


class Handler(SimpleHTTPRequestHandler):
    engine: SearchEngine

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_ROOT), **kwargs)

    def send_json(self, payload: dict | list, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        raw_path = self.path
        if any(ord(character) > 127 for character in raw_path):
            try:
                raw_path = raw_path.encode("latin-1").decode("utf-8")
            except (UnicodeError, ValueError):
                pass
        parsed = urlsplit(raw_path)
        params = parse_qs(parsed.query)
        if parsed.path == "/api/search":
            query = params.get("q", [""])[0].strip()[:200]
            if not query:
                self.send_json({"error": "Введите поисковый запрос"}, 400)
                return
            self.send_json(self.engine.search(query))
            return
        if parsed.path == "/api/suggest":
            query = params.get("q", [""])[0].strip()[:100]
            self.send_json(self.engine.suggest(query))
            return
        if parsed.path == "/api/variants":
            product_key = params.get("product_key", [""])[0][:200]
            selected = {
                key: values[0][:200]
                for key, values in params.items()
                if key != "product_key" and values
            }
            data = self.engine.variants(product_key, selected)
            self.send_json(data, 404 if "error" in data else 200)
            return
        if parsed.path == "/api/health":
            self.send_json({"status": "ok", "catalog": self.engine.metadata})
            return
        return super().do_GET()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    Handler.engine = SearchEngine(args.db)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Demo: http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
