"""CLI and strictly loopback Demo Server for YAMIR Core (MIT)."""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import socketserver
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import YamirConfig
from .demo_seed import DEFAULT_DEMO_ANCHOR_DATE, seed_demo_database
from .engine import get_demo_timeline, get_demo_today_snapshot

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1"})
_ALLOWED_HOST_NAMES: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
_DEMO_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "connect-src 'self'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'"
)


def _is_allowed_loopback_host_header(raw_host: str | None) -> bool:
    if not raw_host or not isinstance(raw_host, str):
        return False
    h = raw_host.strip().lower()
    if not h or any(c in h for c in (" ", "/", "@", "\\", "\r", "\n")):
        return False
    if h.startswith("["):
        end_idx = h.find("]")
        if end_idx == -1:
            return False
        host_part = h[1:end_idx]
        rest = h[end_idx + 1 :]
        if rest and (not rest.startswith(":") or not rest[1:].isdigit()):
            return False
        return host_part in _ALLOWED_HOST_NAMES
    if ":" in h:
        host_part, port_part = h.rsplit(":", 1)
        if not port_part.isdigit():
            return False
        return host_part in _ALLOWED_HOST_NAMES
    return h in _ALLOWED_HOST_NAMES

_DEMO_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>YAMIR Core · MIT Synthetic Demo</title>
  <style>
    :root { --bg:#F4F7FB; --card:#FFFFFF; --ink:#0F172A; --muted:#5A667A; --border:#DCE3EE; --cyan:#0284C7; --violet:#7C3AED; --green:#059669; }
    @media (prefers-color-scheme: dark) {
      :root { --bg:#0B1120; --card:#111827; --ink:#EDF2F7; --muted:#94A3B8; --border:#25324A; --cyan:#22D3EE; --violet:#A78BFA; --green:#34D399; }
    }
    body { margin:0; font:15px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; background:var(--bg); color:var(--ink); font-variant-numeric:tabular-nums; }
    main { max-width:900px; margin:0 auto; padding:24px 16px 48px; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:16px; padding:16px 18px; margin:14px 0; }
    .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:12px; }
    .k { color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.05em; }
    .v { font-size:22px; font-weight:700; margin-top:4px; }
    .pill { display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; border:1px solid var(--border); color:var(--cyan); }
  </style>
</head>
<body>
  <main>
    <h1>YAMIR Core <span class="pill">MIT Synthetic Demo</span></h1>
    <p id="subtitle" style="color:var(--muted)">Loading 35-day synthetic demo snapshot...</p>
    <div id="cards" class="grid"></div>
    <section class="card"><div class="k">Dual-Verdict Labs &amp; Derived Ratios (Not a Diagnosis)</div><div id="labs"></div></section>
    <section class="card"><div class="k">R-01Q N-of-1 Trials (planned != performed != skipped)</div><div id="trials"></div></section>
  </main>
  <script>
    (async function(){
      const res = await fetch('/api/today', { cache: 'no-store' });
      const data = await res.json();
      document.getElementById('subtitle').textContent =
        'Date ' + data.date + ' · Solar ' + (data.solar.sunrise_local || '—') + '–' + (data.solar.sunset_local || '—') +
        ' (' + data.solar.daylight_label + ') · Not a medical diagnosis';
      const cardsEl = document.getElementById('cards');
      for (const c of data.metrics_cards) {
        const d = document.createElement('div');
        d.className = 'card';
        const k = document.createElement('div'); k.className = 'k'; k.textContent = c.metric;
        const v = document.createElement('div'); v.className = 'v'; v.textContent = c.value === null ? '—' : String(c.value);
        const m = document.createElement('div'); m.style.color = 'var(--muted)'; m.style.fontSize = '12px';
        m.textContent = (c.source_id || 'missing') + ' · ' + c.position;
        d.append(k, v, m);
        cardsEl.appendChild(d);
      }
      const labsEl = document.getElementById('labs');
      for (const m of (data.labs.markers || [])) {
        const p = document.createElement('p');
        p.textContent = m.label + ': ' + m.value + ' ' + m.unit + ' (' + m.lab_verdict + ' / ' + m.optimum_verdict + ')';
        labsEl.appendChild(p);
      }
      const trEl = document.getElementById('trials');
      for (const t of (data.trials || [])) {
        const p = document.createElement('p');
        p.textContent = t.question + ' — performed: ' + t.performed_cases + ', skipped: ' + t.skipped_cases + ', verdict: ' + t.verdict;
        trEl.appendChild(p);
      }
    })();
  </script>
</body>
</html>
"""


class _ThreadingLoopbackServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler_cls: type) -> None:
        self.address_family = socket.AF_INET6 if ":" in server_address[0] else socket.AF_INET
        super().__init__(server_address, handler_cls)


def build_demo_handler(
    *,
    db_path: Path,
    anchor_date: str = DEFAULT_DEMO_ANCHOR_DATE,
    config: YamirConfig | None = None,
) -> type[BaseHTTPRequestHandler]:
    cfg = config or YamirConfig.from_env(db_path=db_path)

    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 5.0

        def setup(self) -> None:
            super().setup()
            self.close_connection = True

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_bytes(self, code: int, content_type: str, body: bytes) -> None:
            self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", _DEMO_CSP)
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self._send_bytes(code, "application/json; charset=utf-8", raw)

        def _check_host(self) -> bool:
            if not _is_allowed_loopback_host_header(self.headers.get("Host")):
                self._send_json(403, {"ok": False, "error": "forbidden_host"})
                return False
            return True

        def _method_not_allowed(self) -> None:
            if not self._check_host():
                return
            self._send_json(405, {"ok": False, "error": "method_not_allowed"})

        def do_POST(self) -> None:
            self._method_not_allowed()

        def do_PUT(self) -> None:
            self._method_not_allowed()

        def do_DELETE(self) -> None:
            self._method_not_allowed()

        def do_PATCH(self) -> None:
            self._method_not_allowed()

        def do_OPTIONS(self) -> None:
            self._method_not_allowed()

        def do_HEAD(self) -> None:
            self._method_not_allowed()

        def do_GET(self) -> None:
            try:
                if not self._check_host():
                    return
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)
                if parsed.path in ("/", "/index.html"):
                    self._send_bytes(200, "text/html; charset=utf-8", _DEMO_HTML.encode("utf-8"))
                    return
                if parsed.path == "/api/today":
                    target = (qs.get("date") or [anchor_date])[0]
                    try:
                        payload = get_demo_today_snapshot(db_path, target_date=target, config=cfg)
                    except ValueError:
                        self._send_json(400, {"ok": False, "error": "invalid_date"})
                        return
                    self._send_json(200, payload)
                    return
                if parsed.path == "/api/timeline":
                    f_date = (qs.get("from") or ["2026-11-20"])[0]
                    t_date = (qs.get("to") or [anchor_date])[0]
                    try:
                        payload = get_demo_timeline(db_path, from_date=f_date, to_date=t_date)
                    except ValueError:
                        self._send_json(400, {"ok": False, "error": "invalid_range"})
                        return
                    self._send_json(200, payload)
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})
            except Exception:
                self._send_json(500, {"ok": False, "error": "internal_error"})

    return _Handler


def create_demo_server(
    *,
    db_path: Path,
    anchor_date: str = DEFAULT_DEMO_ANCHOR_DATE,
    host: str = "127.0.0.1",
    port: int = 8799,
    config: YamirConfig | None = None,
) -> _ThreadingLoopbackServer:
    if host not in _LOOPBACK_HOSTS:
        raise ValueError(f"Demo server binds strictly to loopback (127.0.0.1 or ::1), got {host!r}")
    handler_cls = build_demo_handler(db_path=db_path, anchor_date=anchor_date, config=config)
    return _ThreadingLoopbackServer((host, int(port)), handler_cls)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="YAMIR Core (MIT) synthetic demo CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed-demo", help="Generate deterministic 35-day synthetic SQLite demo DB.")
    p_seed.add_argument("--db", type=Path, default=None)
    p_seed.add_argument("--anchor-date", default=DEFAULT_DEMO_ANCHOR_DATE)

    p_sum = sub.add_parser("summary", help="Print JSON summary of Today snapshot from demo DB.")
    p_sum.add_argument("--db", type=Path, default=None)
    p_sum.add_argument("--date", default=DEFAULT_DEMO_ANCHOR_DATE)

    p_srv = sub.add_parser("serve-demo", help="Serve loopback demo UI/API on 127.0.0.1.")
    p_srv.add_argument("--db", type=Path, default=None)
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8799)
    p_srv.add_argument("--anchor-date", default=DEFAULT_DEMO_ANCHOR_DATE)

    args = parser.parse_args(argv)
    cfg = YamirConfig.from_env(db_path=args.db)

    if args.cmd == "seed-demo":
        res = seed_demo_database(cfg.db_path, anchor_date=args.anchor_date)
        print(json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False))
        return 0

    if args.cmd == "summary":
        if not cfg.db_path.is_file():
            seed_demo_database(cfg.db_path, anchor_date=args.date)
        res = get_demo_today_snapshot(cfg.db_path, target_date=args.date, config=cfg)
        print(json.dumps(res, ensure_ascii=False, indent=2, allow_nan=False))
        return 0

    if args.cmd == "serve-demo":
        if not cfg.db_path.is_file():
            seed_demo_database(cfg.db_path, anchor_date=args.anchor_date)
        httpd = create_demo_server(
            db_path=cfg.db_path,
            anchor_date=args.anchor_date,
            host=args.host,
            port=args.port,
            config=cfg,
        )
        print(
            json.dumps(
                {
                    "status": "listening",
                    "url": f"http://{args.host}:{httpd.server_address[1]}/",
                    "db_path": str(cfg.db_path),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        try:
            httpd.serve_forever()
        finally:
            httpd.server_close()
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
