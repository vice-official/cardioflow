import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import uuid4

import httpx
import pytest

from cardioflow.push_http import HttpPushSender
from cardioflow.reminders import PushDeliveryError


@pytest.mark.parametrize("response", [
    {"accepted": False, "idempotency_key": "example"},
    {"accepted": True, "idempotency_key": "other-event"},
    {"accepted": 1, "idempotency_key": "example"},
])
def test_sender_requires_exact_acknowledgement(response):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(202, json=response))) as client:
        sender = HttpPushSender(endpoint="https://push.example.invalid/test", token="synthetic-only", client=client)
        with pytest.raises(PushDeliveryError):
            sender.send(patient_id=uuid4(), message="Синтетическое напоминание.", idempotency_key="example")


def test_working_http_transport_retries_the_same_idempotency_key():
    if os.getenv("CARDIOFLOW_TEST_SSE") != "1":
        pytest.skip("Укажите CARDIOFLOW_TEST_SSE=1 для теста на локальном HTTP-сокете.")
    calls = []

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers["Authorization"], self.headers["Idempotency-Key"], payload))
            key = self.headers["Idempotency-Key"]
            if len(calls) == 1:
                self.send_response(503)
                self.end_headers()
                return
            self.send_response(202)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"accepted": True, "idempotency_key": key}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        runner = Thread(target=server.serve_forever, daemon=True)
        runner.start()
        try:
            ident = uuid4()
            with httpx.Client(trust_env=False) as client:
                sender = HttpPushSender(
                    endpoint=f"http://127.0.0.1:{server.server_port}/push", token="synthetic-only", client=client,
                )
                args = {"patient_id": ident, "message": "Синтетическое напоминание.", "idempotency_key": "request-1"}
                with pytest.raises(PushDeliveryError):
                    sender.send(**args)
                sender.send(**args)
        finally:
            server.shutdown()
            runner.join(timeout=3)

    assert calls == [("/push", "Bearer synthetic-only", "request-1", {
        "synthetic": True, "patient_id": str(ident), "message": "Синтетическое напоминание.",
    })] * 2
