"""Приложение: middleware безопасности, прежние маршруты, /api/v1, раздача собранного фронта."""
import json
import math
import os
import time
from collections import OrderedDict, deque

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .catalog import LIMITS, STATIC_DIR
from .core import DATA, InputError, analyze, compare
from .v1 import ApiError, router as v1_router

MAX_BODY_BYTES = LIMITS["max_body_bytes"]

APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
           "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; "
           "frame-ancestors 'none'; form-action 'self'")
# Swagger UI и ReDoc грузят ассеты с CDN и используют встроенный скрипт — ослабление только для этих страниц.
DOCS_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.redoc.ly; "
            "font-src 'self' data: https://fonts.gstatic.com; connect-src 'self'; worker-src 'self' blob:; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
DOCS_PATHS = ("/docs", "/docs/oauth2-redirect", "/redoc")
BASE_HEADERS = (
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "DENY"),
    ("referrer-policy", "no-referrer"),
    ("permissions-policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"),
    ("cross-origin-opener-policy", "same-origin"),
    ("cross-origin-resource-policy", "same-origin"),
)


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class RateLimiter:
    """Скользящее окно по IP в памяти. Размер словаря ограничен: старые клиенты вытесняются (LRU)."""

    def __init__(self, limit, window=60.0, max_clients=10_000, clock=time.monotonic):
        self.limit, self.window, self.max_clients, self.clock = limit, window, max_clients, clock
        self.clients = OrderedDict()

    def reset(self):
        self.clients.clear()

    def hit(self, key):
        """None — запрос разрешён; иначе число секунд до следующей попытки."""
        if self.limit <= 0:
            return None
        now = self.clock()
        bucket = self.clients.get(key)
        if bucket is None:
            while len(self.clients) >= self.max_clients:
                self.clients.popitem(last=False)
            bucket = self.clients[key] = deque()
        else:
            self.clients.move_to_end(key)
        while bucket and bucket[0] <= now - self.window:
            bucket.popleft()
        if len(bucket) >= self.limit:
            return max(1, math.ceil(bucket[0] + self.window - now))
        bucket.append(now)
        return None


limiter = RateLimiter(_env_int("RATE_LIMIT_PER_MINUTE", 120))


def _error_body(code, message, hint=None):
    return json.dumps({"ok": False, "errors": [{"code": code, "path": "$", "message": message, "hint": hint}]},
                      ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class SecurityMiddleware:
    """Чистый ASGI: заголовки безопасности, лимит частоты для /api, лимит тела до разбора (включая chunked)."""

    def __init__(self, app, max_body=MAX_BODY_BYTES, rate_limiter=None):
        self.app, self.max_body = app, max_body
        self.limiter = rate_limiter or limiter

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        csp = DOCS_CSP if path in DOCS_PATHS else APP_CSP

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in BASE_HEADERS:
                    headers.setdefault(name, value)
                headers.setdefault("content-security-policy", csp)
                if path.startswith("/api/"):
                    headers.setdefault("cache-control", "no-store")
            await send(message)

        async def reply(status, body, extra=()):
            headers = [(b"content-type", b"application/json; charset=utf-8"),
                       (b"content-length", str(len(body)).encode())]
            headers += [(k.encode(), v.encode()) for k, v in extra]
            await send_with_headers({"type": "http.response.start", "status": status, "headers": headers})
            await send_with_headers({"type": "http.response.body", "body": body})

        method = scope.get("method", "GET")
        if path.startswith("/api/") and method != "OPTIONS":
            client = scope.get("client") or ("unknown", 0)
            retry = self.limiter.hit(client[0])
            if retry is not None:
                await reply(429, _error_body("request.rate_limited",
                                             f"Слишком много запросов: не более {self.limiter.limit} в минуту с одного адреса.",
                                             f"Повторите через {retry} с."), [("retry-after", str(retry))])
                return

        if method in ("POST", "PUT", "PATCH", "DELETE"):
            too_large = _error_body("request.body_too_large",
                                    f"Тело запроса больше {self.max_body // 1024} КБ.",
                                    "Уменьшите файл: процесс — не более 30 этапов, тексты — до 2000 символов.")
            length = None
            for name, value in scope.get("headers", []):
                if name == b"content-length":
                    length = value
            if length is not None:
                if not length.isdigit():
                    await reply(400, _error_body("request.bad_content_length", "Некорректный заголовок Content-Length."))
                    return
                if int(length) > self.max_body:
                    await reply(413, too_large)
                    return
            chunks, total = [], 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body = message.get("body", b"")
                total += len(body)
                if total > self.max_body:
                    await reply(413, too_large)
                    return
                chunks.append(body)
                if not message.get("more_body", False):
                    break
            buffered = b"".join(chunks)
            delivered = False

            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": buffered, "more_body": False}
                return await receive()

            await self.app(scope, replay, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)


class SafeStaticFiles(StaticFiles):
    """Если каталога static/ нет — 404 JSON, а не падение при старте или запросе."""

    async def check_config(self):
        if self.directory is not None and os.path.isdir(self.directory):
            await super().check_config()


def _allowed_origins():
    raw = os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173")
    return [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]


app = FastAPI(title="AI Process Architect", version=__version__, debug=False,
              description="Детерминированный анализ процессов As-Is и калькулятор To-Be. Анализ — раскрытые правила, без LLM.")
app.add_middleware(SecurityMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=_allowed_origins(), allow_credentials=False,
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"], max_age=600)
app.mount("/static", SafeStaticFiles(directory=STATIC_DIR, check_dir=False), name="static")
app.include_router(v1_router)


@app.exception_handler(ApiError)
async def api_error(request, exc):
    return exc.response()


@app.exception_handler(InputError)
async def input_error(request, exc):
    return JSONResponse(status_code=422, content={"error": str(exc)})


HTTP_MESSAGES = {404: "Ресурс не найден.", 405: "Метод не поддерживается для этого адреса."}


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    message = HTTP_MESSAGES.get(exc.status_code, "Ошибка запроса.")
    return JSONResponse(status_code=exc.status_code,
                        content={"ok": False, "errors": [{"code": f"http.{exc.status_code}", "path": request.url.path,
                                                          "message": message, "hint": None}]},
                        headers=getattr(exc, "headers", None))


@app.exception_handler(Exception)
async def internal_error(request, exc):
    return JSONResponse(status_code=500, content={"ok": False, "errors": [{
        "code": "internal", "path": "$", "message": "Внутренняя ошибка сервера. Подробности не раскрываются.",
        "hint": "Проверьте входные данные; если ошибка повторяется — сообщите команде."}]})


@app.get("/", include_in_schema=False)
def index():
    page = STATIC_DIR / "index.html"
    if not page.is_file():
        return JSONResponse(status_code=404, content={"ok": False, "errors": [{
            "code": "frontend.not_built", "path": "/",
            "message": "Интерфейс не собран: файл static/index.html отсутствует.",
            "hint": "Соберите фронтенд (vite build) в static/. API доступен по /api/v1, документация — /docs."}]})
    return FileResponse(page)


# ------------------------------------------------------------------ прежние маршруты (совместимость)

@app.get("/api/examples/{name}")
def example(name: str):
    files = {f"P{i:03}": DATA / "processes" / f"P{i:03}.json" for i in range(1, 4)}
    files["scenario"] = DATA / "scenario_P001_to_be.json"
    if name not in files:
        raise InputError("Неизвестный пример")
    return json.loads(files[name].read_text(encoding="utf-8"))


@app.post("/api/evaluate")
async def evaluate(request: Request):
    raw = await request.body()
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise InputError("Не удалось прочитать JSON") from exc
    if not isinstance(body, dict) or "process" not in body or set(body) - {"process", "scenario"}:
        raise InputError("Ожидается объект с process и необязательным scenario")
    analysis = analyze(body["process"])
    scenario = body.get("scenario", analysis["scenario"])
    comparison = compare(body["process"], scenario)
    return dict(analysis=analysis, scenario=scenario, comparison=comparison)
