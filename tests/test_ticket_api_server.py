import os
import sys
import types
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fake_dashscope = types.ModuleType("dashscope")
fake_dashscope.api_key = None
fake_dashscope.MultiModalConversation = type(
    "MultiModalConversation", (), {"call": staticmethod(lambda *_, **__: None)}
)
sys.modules["dashscope"] = fake_dashscope

os.environ.setdefault("TICKET_API_KEY", "test-key")
os.environ.setdefault("DASHSCOPE_API_KEY", "dashscope-key")
os.environ.setdefault("MIN_IMAGE_BYTES", "1")

from ticket_recognizer import TicketResult  # noqa: E402
import ticket_api_server  # noqa: E402


class FakeRecognizer:
    def __init__(self, result: TicketResult):
        self._result = result

    def recognize(self, source, filename=None, request_id=None):
        return self._result


def _make_client(result: TicketResult):
    ticket_api_server.recognizer = FakeRecognizer(result)
    ticket_api_server.health_tracker = ticket_api_server.DashScopeHealthTracker()
    return TestClient(ticket_api_server.app)


def test_recognize_success_returns_payload():
    result = TicketResult(
        status="succeeded",
        invoice={"invoice_number": "INV-1"},
        raw_response='{"invoice_number":"INV-1"}',
        duration_ms=1200,
        errors=[],
    )
    client = _make_client(result)

    files = {"file": ("ticket.jpg", b"fake-bytes", "image/jpeg")}
    resp = client.post(
        "/api/v1/tickets/recognize",
        files=files,
        data={"request_id": "manual-id"},
        headers={"X-API-Key": "test-key"},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "succeeded"
    assert body["invoice"]["invoice_number"] == "INV-1"
    assert body["request_id"] == "manual-id"


def test_recognize_returns_422_on_rejection():
    result = TicketResult(
        status="rejected",
        invoice=None,
        raw_response='{"error":"BLURRY"}',
        duration_ms=800,
        errors=[{"code": "BLURRY", "message": "blurred"}],
    )
    client = _make_client(result)

    files = {"file": ("blurry.jpg", b"blurry", "image/jpeg")}
    resp = client.post(
        "/api/v1/tickets/recognize",
        files=files,
        headers={"X-API-Key": "test-key"},
    )

    assert resp.status_code == 422
    assert resp.json()["status"] == "rejected"


def test_recognize_requires_api_key():
    result = TicketResult(
        status="succeeded",
        invoice={"invoice_number": "INV-2"},
        raw_response="{}",
        duration_ms=10,
        errors=[],
    )
    client = _make_client(result)

    files = {"file": ("ticket.jpg", b"fake", "image/jpeg")}
    resp = client.post("/api/v1/tickets/recognize", files=files)

    assert resp.status_code == 401
    assert resp.json()["errors"][0]["code"] == "auth_failed"


def test_recognize_validates_missing_file():
    result = TicketResult(
        status="succeeded",
        invoice=None,
        raw_response="{}",
        duration_ms=10,
        errors=[],
    )
    client = _make_client(result)

    resp = client.post("/api/v1/tickets/recognize", headers={"X-API-Key": "test-key"})

    assert resp.status_code == 400
    assert resp.json()["errors"][0]["code"] == "invalid_input"


def test_recognize_rejects_tiny_payload():
    ticket_api_server.MIN_IMAGE_BYTES = 1024
    try:
        result = TicketResult(
            status="succeeded",
            invoice=None,
            raw_response="{}",
            duration_ms=5,
            errors=[],
        )
        client = _make_client(result)

        files = {"file": ("tiny.jpg", b"1" * 100, "image/jpeg")}
        resp = client.post("/api/v1/tickets/recognize", files=files, headers={"X-API-Key": "test-key"})

        assert resp.status_code == 400
        body = resp.json()
        assert body["errors"][0]["code"] == "payload_too_small"
    finally:
        ticket_api_server.MIN_IMAGE_BYTES = 1
