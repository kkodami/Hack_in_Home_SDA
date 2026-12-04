"""Общие утилиты тестов: загрузка данных организаторов, клиент API без лимита частоты."""
import json
from copy import deepcopy
from pathlib import Path

from fastapi.testclient import TestClient

from architect import api

DATA = Path(__file__).resolve().parents[1] / "data"
TOL = 0.01


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def process(pid="P001"):
    return load(f"processes/{pid}.json")


def scenario():
    return load("scenario_P001_to_be.json")


def expected():
    return load("tests/expected_public_metrics.json")


def client():
    api.limiter.reset()
    api.ai_limiter.reset()
    return TestClient(api.app)


def codes(response):
    return [e["code"] for e in response.json().get("errors", [])]


def synthetic(n, volume=500, rate=1000):
    """Детерминированный синтетический линейный процесс из n этапов разных типов и политик."""
    actions = ["data_entry", "document_analysis", "rule_check", "data_lookup", "expert_judgment",
               "approval", "notification", "reporting", "other"]
    policies = ["allow", "human_review", "manual_only"]
    roles = ["Оператор", "Специалист", "Руководитель", "Сервис", "Аналитик"]
    steps = []
    for i in range(n):
        steps.append({
            "step_id": f"x{i + 1}", "name": f"Операция {i + 1}", "role": roles[i % len(roles)],
            "action_type": actions[i % len(actions)], "processing_min": (i * 7) % 23 + 0.5,
            "waiting_min": (i * 13) % 97, "error_rate": ((i * 3) % 10) / 100,
            "automation_policy": policies[i % len(policies)],
            "next_steps": [f"x{i + 2}"] if i + 1 < n else [],
            "description": ["Ввод из бумажных сканов", "Стандартная форма", "Текстовый комментарий", ""][i % 4],
        })
        if not steps[-1]["description"]:
            del steps[-1]["description"]
    return {"process_id": f"SYN-{n}", "name": f"Синтетический процесс {n}", "monthly_volume": volume,
            "hourly_cost_rub": rate, "steps": steps}


__all__ = ["DATA", "TOL", "load", "process", "scenario", "expected", "client", "codes", "synthetic", "deepcopy"]
