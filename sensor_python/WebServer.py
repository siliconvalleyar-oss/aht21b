#!/usr/bin/env python3
"""
Python adapter for the HTTP web server.
Adapted from src/web/WebServer.cpp.

Expone las lecturas de los sensores por HTTP en el puerto configurado
(8080 por defecto), con los mismos endpoints y el mismo HTML/JSON que el C++:
  GET /                -> dashboard HTML (auto-recarga cada 2 s)
  GET /index.html      -> igual que /
  GET /api/readings    -> JSON con version, timestamp, loop_count, aht21b, bh1750
  GET /health          -> {"status":"ok"}
  Otros                -> 404 {"error":"not_found"}
"""

import html
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _build_json(r: dict) -> str:
    """Mismo JSON que WebServer::buildJson() (flotantes con 2 decimales)."""
    ok_aht = "true" if r.get("aht21b_ok") else "false"
    ok_bh = "true" if r.get("bh1750_ok") else "false"
    return (
        "{"
        f"\"version\":{json.dumps(r.get('version', ''))},"
        f"\"timestamp\":{json.dumps(r.get('timestamp', ''))},"
        f"\"loop_count\":{int(r.get('loop_count', 0))},"
        "\"aht21b\":{"
        f"\"ok\":{ok_aht},"
        f"\"temperature_c\":{r.get('temperature_c', 0.0):.2f},"
        f"\"humidity_pct\":{r.get('humidity_pct', 0.0):.2f}"
        "},"
        "\"bh1750\":{"
        f"\"ok\":{ok_bh},"
        f"\"lux\":{r.get('lux', 0.0):.2f}"
        "}"
        "}"
    )


def _build_html(r: dict) -> str:
    """Mismo HTML que WebServer::buildHtml()."""
    version = html.escape(str(r.get("version", "")))
    timestamp = html.escape(str(r.get("timestamp", "")))
    loop_count = int(r.get("loop_count", 0))

    out = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<meta http-equiv='refresh' content='2'>",
        "<title>AHT21B Sensor</title>",
        "<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem;",
        "background:#0f172a;color:#e2e8f0} .card{background:#1e293b;border-radius:12px;padding:1rem 1.25rem;margin:1rem 0}",
        "h1{margin:.2rem 0 1rem 0;font-size:1.6rem} .ok{color:#4ade80}.err{color:#f87171} .muted{color:#94a3b8}",
        "code{background:#0b1220;padding:.1rem .35rem;border-radius:4px}</style></head><body>",
        "<h1>AHT21B / BH1750 Monitor</h1>",
        f"<div class='card'><div class='muted'>Version <code>{version}</code> · "
        f"{timestamp} · loop {loop_count}</div></div>",
    ]

    out.append("<div class='card'><h2>AHT21B</h2>")
    if r.get("aht21b_ok"):
        out.append(
            f"<p class='ok'>OK</p><p>Temperature: <strong>{r.get('temperature_c', 0.0):.2f} "
            f"&deg;C</strong></p><p>Humidity: <strong>{r.get('humidity_pct', 0.0):.2f} %</strong></p>"
        )
    else:
        out.append("<p class='err'>Read error / not detected</p>")
    out.append("</div>")

    out.append("<div class='card'><h2>BH1750</h2>")
    if r.get("bh1750_ok"):
        out.append(
            f"<p class='ok'>OK</p><p>Light: <strong>{r.get('lux', 0.0):.2f} lux</strong></p>"
        )
    else:
        out.append("<p class='err'>Read error / not detected</p>")
    out.append("</div>")

    out.append("<div class='card muted'>API: <code>/api/readings</code> · <code>/health</code></div>")
    out.append("</body></html>")
    return "".join(out)


class _Handler(BaseHTTPRequestHandler):
    server_version = "AHT21B_bh1750"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # Como el C++: sin log de cada petición.
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        r = self.server.provider()

        if path == "/api/readings":
            status = 200
            ctype = "application/json; charset=utf-8"
            body = _build_json(r)
        elif path in ("/", "/index.html"):
            status = 200
            ctype = "text/html; charset=utf-8"
            body = _build_html(r)
        elif path == "/health":
            status = 200
            ctype = "application/json; charset=utf-8"
            body = '{"status":"ok"}'
        else:
            status = 404
            ctype = "application/json; charset=utf-8"
            body = '{"error":"not_found"}'

        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


class WebServer:
    """
    Servidor HTTP con un hilo, equivalente a Web::WebServer del C++.

    `provider` es una función sin argumentos que devuelve un dict con:
      version, timestamp, loop_count, aht21b_ok, temperature_c,
      humidity_pct, bh1750_ok, lux.
    """

    def __init__(self, port: int, provider):
        self.port = port
        self._provider = provider
        self._httpd = None
        self._thread = None

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        try:
            httpd = ThreadingHTTPServer(("0.0.0.0", self.port), _Handler)
        except OSError as e:
            print(f"[web] bind: {e}", file=sys.stderr)
            return False
        httpd.daemon_threads = True
        httpd.provider = self._provider
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        print(f"[web] server listening on port {self.port}", flush=True)
        return True

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()
