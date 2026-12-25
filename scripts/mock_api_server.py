"""Local MOCK activation API — for integration testing only.

Implements the same placeholder contract as app/providers/authorized_api.py, so the bot's
real HTTP provider code (auth, timeouts, error mapping) can be tested end to end.

Every response is SIMULATED and marked with "simulated": true. It never returns a usable
Confirmation ID and never contacts any external service. It listens on 127.0.0.1 only.

Scenarios (by the IID's last group):
    all 0 -> 200 {"status": "rejected"}
    all 9 -> 500 server error
    all 8 -> slow response (MOCK_API_SLOW_SECONDS, default 35 s) -> bot timeout
    all 7 -> 429 too many requests
    all 6 -> 200 with an invalid (non-JSON) body
    other -> 200 {"status": "success", "confirmation_id": "SIMULADO-API-LOCAL-..."}
Wrong/missing API key -> 401.

Usage:  python scripts/mock_api_server.py   (or double-click start_mock_api.bat)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KEY = "local-test-key"
DEFAULT_PORT = 8765
CONFIRMATION_PATH = "/v1/confirmation-ids"
SIMULATED_PREFIX = "SIMULADO-API-LOCAL"


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env", override=False)


def _mask(digits: str) -> str:
    return f"{digits[:3]}******{digits[-3:]}" if len(digits) > 6 else "***"


class MockApiHandler(BaseHTTPRequestHandler):
    server_version = "MockActivationAPI/1.0"
    api_key: str = DEFAULT_KEY
    slow_seconds: float = 35.0
    quiet: bool = False

    # ------------------------------------------------------------ helpers
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # never print request bodies
        if not self.quiet:
            sys.stdout.write(f"[mock-api] {self.address_string()} {fmt % args}\n")

    def _log(self, text: str) -> None:
        if not self.quiet:
            sys.stdout.write(f"[mock-api] {text}\n")
            sys.stdout.flush()

    # ------------------------------------------------------------ routes
    def do_GET(self):
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "simulated": True})
        else:
            self._send_json(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != CONFIRMATION_PATH:
            self._send_json(404, {"error": "not_found"})
            return

        expected = f"Bearer {self.api_key}"
        if not hmac.compare_digest(self.headers.get("Authorization", ""), expected):
            self._log("401 chave de API inválida")
            self._send_json(401, {"error": "unauthorized"})
            return

        try:
            length = min(int(self.headers.get("Content-Length", "0")), 10_000)
            data = json.loads(self.rfile.read(length) or b"{}")
            iid = str(data.get("installation_id", ""))
        except (ValueError, json.JSONDecodeError):
            self._send_json(400, {"error": "bad_request"})
            return
        if not iid.isdigit() or len(iid) not in (54, 63):
            self._send_json(422, {"status": "invalid", "message": "installation_id inválido", "simulated": True})
            return

        last = set(iid[-(len(iid) // 9):])
        if last == {"0"}:
            self._log(f"{_mask(iid)} -> rejeição simulada")
            self._send_json(200, {"status": "rejected", "message": "Rejeição simulada", "simulated": True})
        elif last == {"9"}:
            self._log(f"{_mask(iid)} -> erro 500 simulado")
            self._send_json(500, {"error": "simulated_server_error"})
        elif last == {"8"}:
            self._log(f"{_mask(iid)} -> resposta lenta ({self.slow_seconds:.0f}s)")
            time.sleep(self.slow_seconds)
            try:
                self._send_json(200, {"status": "success", "confirmation_id": f"{SIMULATED_PREFIX}-LENTO",
                                      "simulated": True})
            except OSError:
                pass  # client already gave up
        elif last == {"7"}:
            self._log(f"{_mask(iid)} -> 429 simulado")
            self._send_json(429, {"error": "too_many_requests"})
        elif last == {"6"}:
            self._log(f"{_mask(iid)} -> resposta inválida simulada")
            body = b"<html>not json</html>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            tag = hashlib.sha256(iid.encode()).hexdigest()[:6].upper()
            self._log(f"{_mask(iid)} -> sucesso simulado")
            self._send_json(200, {
                "status": "success",
                "confirmation_id": f"{SIMULATED_PREFIX}-{tag}-XXXXXX-XXXXXX",
                "simulated": True,
                "message": "Resultado simulado. Não é um ID de confirmação válido.",
            })


def make_server(port: int = DEFAULT_PORT, api_key: str = DEFAULT_KEY, slow_seconds: float = 35.0,
                quiet: bool = False) -> ThreadingHTTPServer:
    handler = type("ConfiguredMockApiHandler", (MockApiHandler,),
                   {"api_key": api_key, "slow_seconds": slow_seconds, "quiet": quiet})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    return server


def start_in_thread(**kwargs) -> tuple[ThreadingHTTPServer, threading.Thread]:
    server = make_server(**kwargs)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def main() -> int:
    _load_dotenv()
    api_key = os.environ.get("AUTHORIZED_API_KEY") or DEFAULT_KEY
    port = int(os.environ.get("MOCK_API_PORT") or DEFAULT_PORT)
    slow = float(os.environ.get("MOCK_API_SLOW_SECONDS") or 35)
    try:
        server = make_server(port, api_key, slow)
    except OSError as exc:
        print(f"[mock-api] ERRO: não foi possível usar a porta {port}: {exc}")
        return 1
    print("=" * 64)
    print("  API DE ATIVAÇÃO SIMULADA (somente testes) — respostas NÃO são reais")
    print(f"  Endereço : http://127.0.0.1:{port}{CONFIRMATION_PATH}")
    print(f"  Chave    : {'(do .env)' if api_key != DEFAULT_KEY else DEFAULT_KEY}")
    print("  Cenários pelo último bloco do IID: 0000000=rejeição, 9999999=erro 500,")
    print("            8888888=lento/timeout, 7777777=429, 6666666=resposta inválida")
    print("  Ctrl+C para parar.")
    print("=" * 64)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        print("[mock-api] encerrada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
