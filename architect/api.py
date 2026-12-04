import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .core import DATA, InputError, analyze, compare

ROOT = Path(__file__).resolve().parents[1]
app = FastAPI(title="AI Process Architect", version="1.0.0")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


if (ROOT / "dist" / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=ROOT / "dist" / "assets"), name="web-assets")


@app.exception_handler(InputError)
async def input_error(request, exc):
    return JSONResponse(status_code=422, content={"error": str(exc)})


@app.get("/")
def index():
    built = ROOT / "dist" / "index.html"
    return FileResponse(built if built.is_file() else ROOT / "static" / "index.html")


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
    if len(raw) > 2_000_000:
        raise InputError("JSON превышает лимит 2 МБ")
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
