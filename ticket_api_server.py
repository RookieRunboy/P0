import hashlib
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import dashscope
from fastapi import FastAPI, File, Form, Header, UploadFile, status
from fastapi.responses import JSONResponse

from qwen_batch_extract import PROMPT
from ticket_recognizer import TicketRecognizer, DEFAULT_MAX_SIDE

logger = logging.getLogger("ticket_api_server")

API_KEY = os.getenv("TICKET_API_KEY")
if not API_KEY:
    raise RuntimeError("TICKET_API_KEY is required to start the API server")

dashscope_key = os.getenv("DASHSCOPE_API_KEY")
if not dashscope_key:
    raise RuntimeError("DASHSCOPE_API_KEY is required to call DashScope")
dashscope.api_key = dashscope_key

DEFAULT_MIN_IMAGE_BYTES = int(0.1 * 1024 * 1024)
MIN_IMAGE_BYTES = int(os.getenv("MIN_IMAGE_BYTES", str(DEFAULT_MIN_IMAGE_BYTES)))
MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(8 * 1024 * 1024)))
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/jpg"}

RETRIES = int(os.getenv("TICKET_API_RETRIES", os.getenv("QWEN_RETRIES", "3")))
BACKOFF = float(os.getenv("QWEN_BACKOFF", "1.0"))
BACKOFF_MAX = float(os.getenv("QWEN_BACKOFF_MAX", "16.0"))
QPS = float(os.getenv("QWEN_QPS", "3.0"))


class DashScopeHealthTracker:
    def __init__(self):
        self._lock = threading.Lock()
        self._status = "unknown"
        self._detail: Optional[str] = None
        self._checked_at: Optional[datetime] = None

    def mark_success(self):
        with self._lock:
            self._status = "reachable"
            self._detail = None
            self._checked_at = datetime.now(timezone.utc)

    def mark_failure(self, message: Optional[str]):
        with self._lock:
            self._status = "unreachable"
            self._detail = message
            self._checked_at = datetime.now(timezone.utc)

    def snapshot(self):
        with self._lock:
            return {
                "dashscope": self._status,
                "detail": self._detail,
                "checked_at": self._checked_at,
            }


recognizer = TicketRecognizer(
    prompt=PROMPT,
    model=os.getenv("QWEN_VL_MODEL", "qwen3-vl-flash"),
    retries=RETRIES,
    backoff=BACKOFF,
    backoff_max=BACKOFF_MAX,
    qps=QPS,
    max_side=DEFAULT_MAX_SIDE,
    tmp_dir=Path.cwd(),
)
health_tracker = DashScopeHealthTracker()

app = FastAPI(title="Ticket Recognition API", version="1.0.0")


def _hash_filename(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _auth_failure():
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={
            "status": "failed",
            "errors": [
                {"code": "auth_failed", "message": "invalid api key"},
            ],
        },
    )


def _verify_api_key(value: Optional[str]):
    if value == API_KEY:
        return None
    return _auth_failure()


def _invalid_input(message: str, code: str = "invalid_input", status_code: int = 400):
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "failed",
            "errors": [{"code": code, "message": message}],
        },
    )


@app.post("/api/v1/tickets/recognize")
async def recognize_ticket(
    file: Optional[UploadFile] = File(default=None),
    request_id: Optional[str] = Form(default=None),
    x_request_id: Optional[str] = Header(default=None, alias="X-Request-Id"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
):
    auth_error = _verify_api_key(x_api_key)
    if auth_error:
        return auth_error

    if file is None:
        return _invalid_input("file is required and must be jpeg/png")

    filename = file.filename or "upload.jpg"
    content_type = (file.content_type or "").lower()
    if content_type not in ALLOWED_CONTENT_TYPES and not filename.lower().endswith((".jpg", ".jpeg", ".png")):
        return _invalid_input("file is required and must be jpeg/png")

    data = await file.read()
    if not data:
        return _invalid_input("file is empty")
    if len(data) < MIN_IMAGE_BYTES:
        return _invalid_input(
            f"file must be at least {MIN_IMAGE_BYTES / (1024 * 1024):.2f} MB",
            code="payload_too_small",
        )
    if len(data) > MAX_IMAGE_BYTES:
        return _invalid_input(
            f"file exceeds limit {MAX_IMAGE_BYTES} bytes",
            code="payload_too_large",
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    req_id = request_id or x_request_id or str(uuid.uuid4())
    result = recognizer.recognize(data, filename=filename, request_id=req_id)

    if result.status in ("succeeded", "rejected"):
        health_tracker.mark_success()
    else:
        detail = result.errors[0]["message"] if result.errors else None
        health_tracker.mark_failure(detail)

    response_body = {
        "request_id": req_id,
        "status": result.status,
        "duration_ms": result.duration_ms,
        "invoice": result.invoice,
        "raw_response": result.raw_response,
        "errors": result.errors,
        "received_at": datetime.now(timezone.utc).isoformat(),
    }

    status_code = status.HTTP_200_OK
    if result.status == "rejected":
        status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    elif result.status == "failed":
        status_code = status.HTTP_502_BAD_GATEWAY

    logger.info(
        "request_id=%s file_hash=%s status=%s duration_ms=%s",
        req_id,
        _hash_filename(filename),
        result.status,
        result.duration_ms,
    )
    return JSONResponse(status_code=status_code, content=response_body)


@app.get("/api/health")
async def health():
    snapshot = health_tracker.snapshot()
    dashscope_status = snapshot["dashscope"]
    http_status = status.HTTP_200_OK if dashscope_status == "reachable" else status.HTTP_503_SERVICE_UNAVAILABLE
    response = {
        "status": "ok" if http_status == status.HTTP_200_OK else "degraded",
        "dashscope": dashscope_status,
    }
    if snapshot["detail"]:
        response["detail"] = snapshot["detail"]
    if snapshot["checked_at"]:
        response["checked_at"] = snapshot["checked_at"].isoformat()
    return JSONResponse(status_code=http_status, content=response)
