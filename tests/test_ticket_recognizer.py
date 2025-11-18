import json
import sys
import types
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Optional

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fake_dashscope = types.ModuleType("dashscope")
fake_dashscope.MultiModalConversation = type(
    "MultiModalConversation", (), {"call": staticmethod(lambda *_, **__: None)}
)
sys.modules.setdefault("dashscope", fake_dashscope)

from ticket_recognizer import TicketRecognizer


@dataclass
class StubResponse:
    status_code: int
    content_text: str = "{}"
    code: Optional[int] = None
    message: str = "error"

    def __post_init__(self):
        self.code = self.code or self.status_code
        self.output = {
            "choices": [
                {
                    "message": {
                        "content": [
                            {"text": self.content_text},
                        ]
                    }
                }
            ]
        }


class StubCaller:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def __call__(self, image_path: Path, prompt: str, model: str):
        if self.calls >= len(self._responses):
            raise AssertionError("stub exhausted")
        resp = self._responses[self.calls]
        self.calls += 1
        if isinstance(resp, Exception):
            raise resp
        return resp


def _make_image(tmp_path: Path) -> Path:
    path = tmp_path / "ticket.jpg"
    Image.new("RGB", (20, 20), color="white").save(path)
    return path


def test_ticket_recognizer_success(tmp_path):
    img = _make_image(tmp_path)
    stub = StubCaller(
        [StubResponse(HTTPStatus.OK, json.dumps({"invoice_number": "TN-01"}))]
    )
    recognizer = TicketRecognizer(
        prompt="p",
        model="m",
        retries=0,
        backoff=0,
        tmp_dir=tmp_path,
        api_caller=stub,
    )

    result = recognizer.recognize(img, filename=img.name, request_id="req-1")

    assert result.status == "succeeded"
    assert result.invoice is not None
    assert result.invoice["invoice_number"] == "TN-01"
    assert result.raw_response
    assert stub.calls == 1


def test_ticket_recognizer_quality_reject(tmp_path):
    img = _make_image(tmp_path)
    stub = StubCaller(
        [StubResponse(HTTPStatus.OK, json.dumps({"error": "BLURRY"}))]
    )
    recognizer = TicketRecognizer(
        prompt="p", model="m", retries=0, backoff=0, tmp_dir=tmp_path, api_caller=stub
    )

    result = recognizer.recognize(img, filename=img.name)

    assert result.status == "rejected"
    assert result.invoice is None
    assert result.errors[0]["code"] == "BLURRY"


def test_ticket_recognizer_retries_on_server_error(tmp_path):
    img = _make_image(tmp_path)
    stub = StubCaller(
        [
            StubResponse(HTTPStatus.INTERNAL_SERVER_ERROR, "{}", message="server error"),
            StubResponse(HTTPStatus.OK, json.dumps({"total_amount": 88.5})),
        ]
    )
    recognizer = TicketRecognizer(
        prompt="p", model="m", retries=1, backoff=0, tmp_dir=tmp_path, api_caller=stub
    )

    result = recognizer.recognize(img, filename=img.name)

    assert stub.calls == 2
    assert result.status == "succeeded"
    assert result.invoice["total_amount"] == 88.5


def test_ticket_recognizer_reports_failure_when_all_attempts_fail(tmp_path):
    img = _make_image(tmp_path)
    stub = StubCaller([RuntimeError("network down")])
    recognizer = TicketRecognizer(
        prompt="p", model="m", retries=0, backoff=0, tmp_dir=tmp_path, api_caller=stub
    )

    result = recognizer.recognize(img, filename=img.name)

    assert result.status == "failed"
    assert result.errors
    assert result.errors[0]["code"] == "exception"
