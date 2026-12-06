#!/usr/bin/env python3
"""QBIT Explorer – a standalone, read-only web explorer and JSON API."""

import argparse
import json
import os
import re
import signal
import sqlite3
import sys
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from api import APIError, Read
from chain import Index, NETWORKS, Node, connect
from contract import specification

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/brand/layout.css": "text/css; charset=utf-8",
    "/brand/layout.js": "text/javascript; charset=utf-8",
    "/brand/qbit-logo.svg": "image/svg+xml",
    "/brand/qbit-symbol.svg": "image/svg+xml",
    "/brand/qbit-icon.png": "image/png",
    "/app.js": "text/javascript; charset=utf-8",
    "/style.css": "text/css; charset=utf-8",
    "/fonts/dm-sans.ttf": "font/ttf",
    "/fonts/OFL.txt": "text/plain; charset=utf-8",
}
PAGE = re.compile(r"/(?:|blocks|transactions|addresses|mempool|api|(?:block|tx|address)/[^/]+)")
PORTS = {"main": 9332, "aden": 49332}
WEB_PORTS = {"main": 8788, "aden": 8789}
DIRS = {"main": "", "aden": "aden-v2"}


def default_cookie(network):
    if os.environ.get("QBIT_RPC_COOKIE"):
        return Path(os.environ["QBIT_RPC_COOKIE"]).expanduser()
    base = Path.home() / ("Library/Application Support/Qbitcoin" if sys.platform == "darwin" else ".qbitcoin")
    return base / DIRS[network] / ".cookie"


def render_page(prefix, network, both_networks):
    html = (ROOT / "web/index.html").read_text().replace('href="/', f'href="{prefix}/')
    to, label = ("/", "Mainnet") if network == "aden" else ("/aden/", "Aden testnet")
    if both_networks:
        switch = f'<a data-chain-switch href="{to}">Switch to {label}</a>'
    else:
        switch = (
            f'<a data-chain-switch rel="external" href="https://explorer.postquantumbtc.org{to}">'
            f'View {label} on the public explorer</a>'
        )
    return html.replace("<!-- network-switch -->", switch)


class Handler(BaseHTTPRequestHandler):
    server_version = "QBITExplorer/1"
    sys_version = ""

    def reply(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def send_json(self, status, payload):
        self.reply(
            status,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(),
            "application/json; charset=utf-8",
        )

    def do_GET(self):
        try:
            url = urlsplit(self.path)
            path = unquote(url.path).rstrip("/") or "/"
            prefix = ""
            index = self.server.index
            if path == "/aden" or path.startswith("/aden/"):
                index = self.server.indexes.get("aden")
                if index is None:
                    raise APIError(404, "not_found", "Aden is unavailable on this explorer.")
                prefix = "/aden"
                path = path[len(prefix):] or "/"
            if path == "/api/v1/openapi.json":
                contract = specification()
                contract["servers"] = [{"url": prefix + "/api/v1"}]
                self.send_json(200, contract)
            elif path == "/api/v1" or path.startswith("/api/v1/"):
                params = parse_qs(url.query, keep_blank_values=True, max_num_fields=10)
                if any(len(v) != 1 for v in params.values()):
                    raise APIError(400, "invalid_request", "Each query parameter may appear only once.")
                with closing(connect(index.path)) as db:
                    db.execute("PRAGMA query_only=ON")
                    db.execute("BEGIN")
                    reader = Read(db, index, {k: v[0] for k, v in params.items()}, prefix + "/api/v1")
                    suffix = path[len("/api/v1") :].strip("/")
                    data = reader.resource(suffix.split("/") if suffix else [])
                self.send_json(200, {"data": data, "meta": reader.meta})
            elif path in ASSETS:
                self.reply(200, (ROOT / "web" / path[1:]).read_bytes(), ASSETS[path])
            elif PAGE.fullmatch(path):
                html = render_page(prefix, index.network, len(self.server.indexes) > 1)
                self.reply(200, html.encode(), "text/html; charset=utf-8")
            else:
                raise APIError(404, "not_found", "Resource not found.")
        except APIError as exc:
            self.send_json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
        except ValueError:
            self.send_json(400, {"error": {"code": "invalid_request", "message": "Invalid request."}})
        except sqlite3.Error:
            self.send_json(
                503,
                {
                    "error": {
                        "code": "index_unavailable",
                        "message": "The chain index is temporarily unavailable.",
                    }
                },
            )

    do_HEAD = do_GET

    def method_not_allowed(self):
        self.send_response(405)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Type", "application/json")
        body = b'{"error":{"code":"method_not_allowed","message":"Use GET or HEAD."}}'
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_PUT = do_DELETE = do_PATCH = method_not_allowed

    def log_message(self, fmt, *args):
        if args and isinstance(args[0], str) and len(args) > 1 and str(args[1]).startswith("5"):
            super().log_message(fmt, *args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", choices=NETWORKS, default="main", help="Qbitcoin network (default: main)")
    parser.add_argument("--both-networks", action="store_true", help="Serve mainnet at / and Aden at /aden/")
    parser.add_argument("--rpc-cookie", type=Path)
    parser.add_argument("--rpc-port", type=int)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".explorer")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, help="HTTP port (main: 8788, aden: 8789)")
    parser.add_argument("--poll", type=float, default=5, help="Seconds between node polls")
    opts = parser.parse_args()
    if opts.port is None:
        opts.port = WEB_PORTS[opts.network]
    if opts.rpc_port is None:
        opts.rpc_port = PORTS[opts.network]
    if (
        not 1 <= opts.port <= 65535
        or not 1 <= opts.rpc_port <= 65535
        or opts.poll < 0.25
    ):
        parser.error("Ports must be between 1 and 65535 and the polling interval must be at least 0.25 seconds.")
    indexes = {}
    if opts.both_networks and (opts.rpc_cookie or opts.network != "main"):
        parser.error("--both-networks serves mainnet at the root and takes per-network RPC settings.")
    for net in NETWORKS if opts.both_networks else (opts.network,):
        prefix = "QBIT_"+net.upper()+"_RPC_"
        host = os.environ.get(prefix+"HOST", "127.0.0.1")
        port = int(os.environ.get(prefix+"PORT", PORTS[net] if opts.both_networks else opts.rpc_port))
        user, password = os.environ.get(prefix+"USER"), os.environ.get(prefix+"PASSWORD")
        if bool(user) != bool(password) or (host != "127.0.0.1" and not password):
            parser.error(f"Set the RPC user and password for {net}.")
        credentials = f"{user}:{password}".encode() if user else None
        cookie = opts.rpc_cookie.expanduser() if opts.rpc_cookie else default_cookie(net)
        node = Node(port, cookie, host, credentials)
        indexes[net] = Index(opts.data_dir.expanduser() / ("aden-v2.sqlite3" if net == "aden" else "main.sqlite3"), node, net)
    stop = threading.Event()
    with ThreadingHTTPServer((opts.bind, opts.port), Handler) as server:
        server.indexes = indexes
        server.index = indexes[opts.network]

        def shutdown(_sig, _frame):
            stop.set()
            threading.Thread(target=server.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, shutdown)
        workers = [threading.Thread(target=index.follow, args=(opts.poll, stop), daemon=True) for index in indexes.values()]
        for worker in workers:
            worker.start()
        print(f"QBIT Explorer · {opts.network} · http://{opts.bind}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            for worker in workers:
                worker.join(timeout=16)


if __name__ == "__main__":
    main()
