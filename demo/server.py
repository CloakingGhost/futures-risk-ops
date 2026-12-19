"""데모 화면 서버. 실행은 demo/run.sh [--port 18095] [--fake]

127.0.0.1 에만 연다(주소를 바꾸는 옵션 없음). 다른 사이트가 이 PC 의 브라우저를 시켜 버튼을 누르지 못하게
Host·Origin 을 확인하고, 실행할 때마다 새로 만드는 토큰이 있는 POST 만 받는다.
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "ops-agent")]

from engine import Engine, Refused  # noqa: E402
from pipeline import BUTTONS  # noqa: E402
from world import FakeWorld, RealWorld  # noqa: E402

HOST = "127.0.0.1"
TOKEN_HEADER = "X-Demo-Token"


def make_handler(engine: Engine, token: str) -> type[BaseHTTPRequestHandler]:
    page = (HERE / "static" / "index.html").read_text(encoding="utf-8")
    actions = {f"/inject/{sid}": (lambda sid=sid: engine.inject(sid)) for sid in BUTTONS}
    actions["/revert"] = engine.revert
    actions["/approve-request"] = engine.request_approval

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "demo", ""

        def _send(self, code: int, kind: str, body: str, **headers: str) -> None:
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            for name, value in headers.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, code: int, body: Any) -> None:
            self._send(code, "application/json", json.dumps(body, ensure_ascii=False))

        def _hosts(self) -> set[str]:
            port = self.server.server_address[1]
            return {f"{HOST}:{port}", f"localhost:{port}"}

        def _local(self) -> bool:
            origin = self.headers.get("Origin")
            ok = self.headers.get("Host") in self._hosts() and (
                origin is None or origin in {f"http://{h}" for h in self._hosts()})
            if not ok:
                self._json(403, {"error": "forbidden"})
            return ok

        def do_GET(self) -> None:  # noqa: N802
            if not self._local():
                return
            if self.path == "/":
                nonce = secrets.token_urlsafe(16)
                csp = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; "
                       "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
                self._send(200, "text/html", page.replace("__NONCE__", nonce).replace("__TOKEN__", token),
                           Content_Security_Policy=csp)
            elif self.path == "/state":
                self._json(200, engine.snapshot())
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._local():
                return
            if not hmac.compare_digest(self.headers.get(TOKEN_HEADER, "").encode(), token.encode()):
                self._json(403, {"error": "forbidden"})
                return
            action = actions.get(self.path)
            if action is None:
                self._json(404, {"error": "not found"})
                return
            try:
                action()
            except Refused as reason:
                self._json(409, {"error": str(reason)})
            else:
                self._json(202, {"ok": True})

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            if self.command != "GET":
                logging.getLogger("demo").info("%s %s", self.command, self.path)

    return Handler


def make_server(engine: Engine, port: int, token: str) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((HOST, port), make_handler(engine, token))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="demo/run.sh", description="margin-watch demo screen (drill environment only)")
    parser.add_argument("--port", type=int, default=18095)
    parser.add_argument("--fake", action="store_true", help="made-up run without a cluster, to check the screen")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    engine = Engine(FakeWorld() if args.fake else RealWorld())
    try:
        server = make_server(engine, args.port, secrets.token_urlsafe(32))
    except OSError as error:
        print(f"error: cannot listen on {HOST}:{args.port} ({error.strerror})", file=sys.stderr)
        return 1
    stop = threading.Event()
    threading.Thread(target=engine.loop, args=(stop,), daemon=True).start()
    print(f"demo screen: http://{HOST}:{args.port}/{'  (fake run)' if args.fake else ''}  stop with Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
