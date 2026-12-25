"""Built-in threaded HTTP server serving the REST API and web dashboard."""

from __future__ import annotations

import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Tuple
from urllib.parse import urlparse

from .switcher import ProfitMiningController

WEB_DIR = Path(__file__).resolve().parent / "web"


def create_server(
    controller: ProfitMiningController,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer bound to host:port."""

    class ProfitMinerHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep terminal output clean; API requests are silent unless debugging
            return

        def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, file_path: Path) -> None:
            if not file_path.is_file():
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> Tuple[Dict[str, Any], str]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > 1_000_000:
                return {}, "Payload too large"
            if length <= 0:
                return {}, ""
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    return {}, "JSON body must be an object"
                return parsed, ""
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                return {}, f"Invalid JSON: {exc}"

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/status":
                self._send_json(controller.get_dashboard_payload())
                return
            if path == "/api/health":
                self._send_json({"ok": True, "state": controller.get_dashboard_payload()["state"]})
                return

            # Serve static frontend assets safely within WEB_DIR
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            candidate = (WEB_DIR / rel).resolve()
            if not str(candidate).startswith(str(WEB_DIR.resolve())):
                self._send_json({"error": "Forbidden"}, status=HTTPStatus.FORBIDDEN)
                return
            self._send_file(candidate)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            body, err = self._read_json_body()
            if err:
                self._send_json({"error": err}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/start":
                payload = controller.start_mining()
                self._send_json(payload)
                return
            if path == "/api/stop":
                payload = controller.stop_mining()
                self._send_json(payload)
                return
            if path == "/api/rotate-next":
                payload = controller.rotate_next_coin()
                self._send_json(payload)
                return
            if path == "/api/install-miners":
                target = str(body.get("target", "all"))
                try:
                    payload = controller.install_miners_async(target=target)
                    self._send_json(payload)
                except (ValueError, FileNotFoundError) as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            if path == "/api/generate-wallets":
                payout = str(body.get("payout_mode", "btc"))
                payload = controller.generate_local_wallets(default_payout=payout)
                self._send_json(payload)
                return
            if path == "/api/refresh-balances":
                payload = controller.refresh_balances()
                self._send_json(payload)
                return
            if path == "/api/refresh":
                force = bool(body.get("force_market", True))
                controller.evaluate_cycle(force_market=force) if controller.get_dashboard_payload()["enabled"] else controller.refresh_state(force_market=force)
                self._send_json(controller.get_dashboard_payload())
                return
            if path == "/api/config":
                controller.config_store.update(body)
                if controller.get_dashboard_payload()["enabled"]:
                    controller.evaluate_cycle(force_market=False)
                else:
                    controller.refresh_state(force_market=False)
                self._send_json(controller.get_dashboard_payload())
                return

            self._send_json({"error": "Unknown endpoint"}, status=HTTPStatus.NOT_FOUND)

    server = ThreadingHTTPServer((host, port), ProfitMinerHandler)
    server.daemon_threads = True
    return server
