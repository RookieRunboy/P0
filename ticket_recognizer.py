"""Shared ticket recognition utilities for CLI and HTTP layers."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path
from typing import Any, Callable, Optional, Union

from PIL import Image
from dashscope import MultiModalConversation

logger = logging.getLogger(__name__)

DEFAULT_MAX_SIDE = int(os.getenv("QWEN_IMG_MAX_SIDE", "2000"))


class RateLimiter:
    """Simple process-wide QPS limiter."""

    def __init__(self, qps: float):
        self.qps = max(0.0, float(qps))
        self.interval = 1.0 / self.qps if self.qps > 0 else 0.0
        self._lock = threading.Lock()
        self._next_time = 0.0

    def acquire(self):
        if self.qps <= 0:
            return
        while True:
            with self._lock:
                now = time.perf_counter()
                if now >= self._next_time:
                    self._next_time = now + self.interval
                    return
                sleep_for = self._next_time - now
            time.sleep(min(sleep_for, 0.05))


def ensure_tmp_dir(base: Path) -> Path:
    tmp = base / ".qwen_tmp"
    tmp.mkdir(exist_ok=True)
    return tmp


def downscale_if_needed(src_path: Path, tmpdir: Path, max_side: int) -> Path:
    try:
        with Image.open(src_path) as im:
            im.load()
            w, h = im.size
            m = max(w, h)
            if m <= max_side:
                return src_path
            scale = max_side / float(m)
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            im = im.resize((new_w, new_h), Image.LANCZOS)
            out_path = tmpdir / (src_path.stem + "_scaled" + src_path.suffix)
            save_params: dict[str, Any] = {}
            if im.mode in ("RGBA", "P") and src_path.suffix.lower() in (".jpg", ".jpeg"):
                im = im.convert("RGB")
            if out_path.suffix.lower() in (".jpg", ".jpeg"):
                save_params.update({"quality": 85, "optimize": True})
            im.save(out_path, **save_params)
            return out_path
    except Exception:
        return src_path


def call_qwen(image_path: Path, prompt: str, model: str):
    messages = [
        {"role": "system", "content": [{"text": "你是一个信息抽取助手。"}]},
        {
            "role": "user",
            "content": [
                {"image": f"file://{image_path}"},
                {"text": prompt},
            ],
        },
    ]
    return MultiModalConversation.call(model=model, messages=messages)


@dataclass
class TicketResult:
    status: str
    invoice: Optional[dict[str, Any]] = None
    raw_response: str = ""
    duration_ms: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)


class TicketRecognizer:
    """Encapsulates DashScope recognition with retries and JSON parsing."""

    def __init__(
        self,
        *,
        prompt: str,
        model: str,
        retries: int = 3,
        backoff: float = 1.0,
        backoff_max: float = 16.0,
        qps: Optional[float] = None,
        max_side: int = DEFAULT_MAX_SIDE,
        tmp_dir: Optional[Path] = None,
        api_caller: Optional[Callable[[Path, str, str], Any]] = None,
    ):
        self.prompt = prompt
        self.model = model
        self.retries = max(0, retries)
        self.backoff = max(0.0, backoff)
        self.backoff_max = max(backoff_max, self.backoff)
        self.rate_limiter = RateLimiter(qps) if qps and qps > 0 else None
        self.max_side = max_side
        self.tmp_dir = ensure_tmp_dir(tmp_dir or Path.cwd())
        self.api_caller = api_caller or call_qwen

    def recognize(
        self,
        source: Union[bytes, bytearray, Path],
        *,
        filename: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> TicketResult:
        overall_start = time.perf_counter()
        tmp_path: Optional[Path] = None
        try:
            if isinstance(source, (bytes, bytearray)):
                tmp_path = self._write_temp_file(source, filename, request_id)
                working_path = tmp_path
                display_name = filename or tmp_path.name
            elif isinstance(source, Path):
                working_path = source
                display_name = filename or source.name
            else:
                raise TypeError("source must be bytes or Path")
            prepared = downscale_if_needed(working_path, self.tmp_dir, self.max_side)
            result = self._call_with_retry(prepared, display_name)
            result.duration_ms = int((time.perf_counter() - overall_start) * 1000)
            self._log_result(request_id, display_name, result)
            return result
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)  # type: ignore[arg-type]
                except Exception:
                    pass

    def _write_temp_file(
        self,
        payload: Union[bytes, bytearray],
        filename: Optional[str],
        request_id: Optional[str],
    ) -> Path:
        suffix = Path(filename or "upload.jpg").suffix or ".jpg"
        temp_name = f"upload_{request_id or uuid.uuid4().hex}{suffix}"
        tmp_path = self.tmp_dir / temp_name
        tmp_path.write_bytes(payload)
        return tmp_path

    def _call_with_retry(self, image_path: Path, display_name: str) -> TicketResult:
        last_error: Optional[dict[str, Any]] = None
        for attempt in range(self.retries + 1):
            if self.rate_limiter is not None:
                self.rate_limiter.acquire()
            try:
                resp = self.api_caller(image_path, self.prompt, self.model)
            except Exception as exc:
                last_error = {"code": "exception", "message": str(exc)}
                if attempt < self.retries:
                    self._sleep_with_backoff(attempt)
                    continue
                return TicketResult(status="failed", errors=[last_error])

            status_code = getattr(resp, "status_code", HTTPStatus.INTERNAL_SERVER_ERROR)
            if status_code == HTTPStatus.OK:
                text = self._extract_text(resp)
                return self._build_result_from_text(text)

            last_error = {
                "code": getattr(resp, "code", status_code),
                "message": getattr(resp, "message", "dashscope_error"),
            }
            if self._should_retry(status_code) and attempt < self.retries:
                self._sleep_with_backoff(attempt)
                continue
            return TicketResult(status="failed", errors=[last_error])
        return TicketResult(status="failed", errors=[last_error or {"code": "unknown", "message": "failed"}])

    def _extract_text(self, resp: Any) -> str:
        try:
            content = resp.output["choices"][0]["message"]["content"]
            text_items = [item.get("text") for item in content if isinstance(item, dict) and item.get("text")]
            if text_items:
                return text_items[0]
        except Exception:
            pass
        return "{}"

    def _build_result_from_text(self, text: str) -> TicketResult:
        try:
            parsed = json.loads(text)
        except Exception as exc:
            return TicketResult(
                status="failed",
                raw_response=text,
                errors=[{"code": "parse_error", "message": str(exc)}],
            )
        if isinstance(parsed, dict) and "error" in parsed:
            code = str(parsed.get("error"))
            message = parsed.get("message") or "quality rejected"
            return TicketResult(
                status="rejected",
                invoice=None,
                raw_response=text,
                errors=[{"code": code, "message": message}],
            )
        if isinstance(parsed, dict):
            return TicketResult(status="succeeded", invoice=parsed, raw_response=text)
        return TicketResult(
            status="failed",
            raw_response=text,
            errors=[{"code": "invalid_format", "message": "model response is not an object"}],
        )

    def _sleep_with_backoff(self, attempt: int) -> None:
        if self.backoff <= 0:
            return
        backoff = min(self.backoff * (2 ** attempt), self.backoff_max)
        if backoff <= 0:
            return
        jitter = random.uniform(0, 0.2)
        time.sleep(backoff + jitter)

    def _should_retry(self, status_code: Any) -> bool:
        try:
            code = int(status_code)
        except Exception:
            return True
        return code == 429 or (500 <= code <= 599)

    def _log_result(self, request_id: Optional[str], filename: str, result: TicketResult) -> None:
        name_hash = hashlib.sha256(filename.encode("utf-8", errors="ignore")).hexdigest()[:16]
        logger.info(
            "ticket_recognizer request_id=%s file_hash=%s status=%s duration_ms=%s",
            request_id or "-",
            name_hash,
            result.status,
            result.duration_ms,
        )


__all__ = [
    "TicketRecognizer",
    "TicketResult",
    "RateLimiter",
    "ensure_tmp_dir",
    "downscale_if_needed",
    "call_qwen",
    "DEFAULT_MAX_SIDE",
]
