"""
Production AI Agent — Part 6 Final Project.
"""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
import re
import sys
import time
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
import redis

from app.auth import verify_api_key
from app.config import settings
from app.cost_guard import check_budget, record_cost
from app.rate_limiter import check_rate_limit
from app.redis_client import close_redis, r, redis_healthy
from utils.mock_llm import ask as llm_ask

HISTORY_TTL_SECONDS = 3600
HISTORY_MAX_MESSAGES = 20


class JsonFormatter(logging.Formatter):
    """Định dạng mỗi dòng log thành một JSON object hợp lệ."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "lvl": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        return json.dumps(payload, ensure_ascii=False)


def _setup_logger() -> logging.Logger:
    app_logger = logging.getLogger("production_agent")
    app_logger.setLevel(logging.INFO)
    app_logger.propagate = False
    if not app_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        app_logger.addHandler(handler)
    return app_logger


logger = _setup_logger()
START_TIME = time.time()


def _load_history(user_id: str) -> list[dict]:
    if r is None:
        return []
    try:
        raw = r.get(f"history:{user_id}")
        return json.loads(raw) if raw else []
    except (redis.RedisError, ValueError):
        return []


def _append_history(user_id: str, role: str, content: str) -> list[dict]:
    history = _load_history(user_id)
    history.append(
        {
            "role": role,
            "content": content,
            "ts": datetime.now(timezone.utc).isoformat(),
        }
    )
    if len(history) > HISTORY_MAX_MESSAGES:
        history = history[-HISTORY_MAX_MESSAGES:]
    if r is not None:
        try:
            r.setex(
                f"history:{user_id}",
                HISTORY_TTL_SECONDS,
                json.dumps(history, ensure_ascii=False),
            )
        except redis.RedisError:
            pass
    return history


def _answer_with_history(question: str, history: list[dict]) -> str:
    """Gọi mock LLM và tận dụng ngữ cảnh hội thoại trước đó trong Redis nếu có."""
    q_lower = question.lower()
    prev_user_msgs = [m["content"] for m in history if m.get("role") == "user"]

    if prev_user_msgs:
        if any(p in q_lower for p in ("what is my name", "my name?", "tên tôi")):
            for msg in reversed(prev_user_msgs):
                match = re.search(r"(?:my name is|tên tôi là)\s+([^\.,!\?]+)", msg, re.I)
                if match:
                    name = match.group(1).strip()
                    return f"Your name is {name} (remembered from Redis conversation history)."
        if any(p in q_lower for p in ("what did i just say", "previous message", "vừa nói gì")):
            return f"You previously said: \"{prev_user_msgs[-1]}\"."

    return llm_ask(question)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Agent startup complete",
        extra={
            "extra_fields": {
                "event": "startup",
                "environment": settings.environment,
                "port": settings.port,
            }
        },
    )
    yield
    logger.info(
        "Graceful shutdown initiated — closing connections",
        extra={"extra_fields": {"event": "graceful_shutdown"}},
    )
    close_redis()


app = FastAPI(
    title="Production AI Agent",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.environment != "production" else None,
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "http_request",
            extra={
                "extra_fields": {
                    "event": "request",
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "ms": duration_ms,
                }
            },
        )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.error(
        "unhandled_error",
        extra={
            "extra_fields": {
                "event": "error",
                "path": request.url.path,
                "error_type": type(exc).__name__,
            }
        },
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: Optional[str] = Field(default=None, max_length=128)


@app.get("/")
def root():
    """Root endpoint — thân thiện khi mở Public URL trực tiếp trên trình duyệt."""
    return {
        "service": "Production AI Agent",
        "status": "ok",
        "environment": settings.environment,
        "endpoints": {
            "health": "/health",
            "ready": "/ready",
            "ask": "POST /ask (requires X-API-Key)",
        },
    }


@app.get("/health")
def health():
    """Liveness probe — luôn trả 200 khi process còn sống, không phụ thuộc Redis."""
    return {
        "status": "ok",
        "environment": settings.environment,
        "uptime_seconds": round(time.time() - START_TIME, 1),
    }


@app.get("/ready")
def ready():
    """Readiness probe — 200 khi Redis sẵn sàng, 503 khi Redis không kết nối được."""
    if not redis_healthy():
        raise HTTPException(status_code=503, detail="Redis is not ready")
    return {"status": "ready", "redis": "connected"}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    check_rate_limit(api_key)
    check_budget()

    prior_history = _load_history(body.user_id) if body.user_id else []
    answer = _answer_with_history(body.question, prior_history)

    history_len = 0
    if body.user_id:
        _append_history(body.user_id, "user", body.question)
        updated = _append_history(body.user_id, "assistant", answer)
        history_len = len(updated)

    input_tokens = max(1, len(body.question) // 4)
    output_tokens = max(1, len(answer) // 4)
    cost_usd = record_cost(input_tokens, output_tokens)

    logger.info(
        "ask_completed",
        extra={
            "extra_fields": {
                "event": "ask",
                "user_id": body.user_id,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_usd": round(cost_usd, 6),
            }
        },
    )
    return {
        "question": body.question,
        "answer": answer,
        "history_length": history_len,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": round(cost_usd, 6),
        },
    }


@app.get("/history/{user_id}")
def get_history(user_id: str, _api_key: str = Depends(verify_api_key)):
    """Đọc lịch sử hội thoại lưu trong Redis theo user_id (stateless)."""
    messages = _load_history(user_id)
    return {"user_id": user_id, "count": len(messages), "messages": messages}
