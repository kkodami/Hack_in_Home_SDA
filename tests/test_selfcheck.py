"""GET /selfcheck: живая самопроверка P01–P16 на реальных функциях движка."""
import json
import unittest
from copy import deepcopy

from fastapi import FastAPI
from fastapi.testclient import TestClient

from architect import __version__, selfcheck
from architect.routes_extra import router

app = FastAPI()
app.include_router(router, prefix="/api/v1")

EXPERT = {"P09", "P10", "P14", "P15"}


class SelfcheckTests(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(app)
        self._orig_load = selfcheck._load

    def tearDown(self):
        selfcheck._load = self._orig_load

    def patch_load(self, mutate):
        """Подмена данных: mutate(relpath, obj) меняет загруженный объект."""
        original = self._orig_load

        def fake(relpath):
            obj = deepcopy(original(relpath))
            mutate(relpath, obj)
            return obj
        selfcheck._load = fake

    def by_id(self, result):
        return {c["id"]: c for c in result["checks"]}

    def test_all_sixteen_pass(self):
        r = self.c.get("/api/v1/selfcheck")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"], [c for c in body["checks"] if not c["passed"]])
        self.assertEqual((body["passed"], body["total"]), (16, 16))
        self.assertEqual(body["engine_version"], __version__)
        self.assertEqual([c["id"] for c in body["checks"]], [f"P{i:02d}" for i in range(1, 17)])
        for c in body["checks"]:
            self.assertEqual(set(c), {"id", "title", "what", "expected", "actual", "passed", "kind"})
            self.assertEqual(c["kind"], "expert" if c["id"] in EXPERT else "technical")
            self.assertTrue(c["actual"] and c["what"] and c["expected"])
        checks = self.by_id(body)
        self.assertIn("68 / 245 / 313 мин", checks["P02"]["actual"])
        self.assertIn("42 / 206 / 248 мин", checks["P03"]["actual"])
        self.assertIn("155 / 525 / 680 мин", checks["P08"]["actual"])
        self.assertIn("no_changes_needed", checks["P09"]["actual"])

    def test_deterministic(self):
        a = self.c.get("/api/v1/selfcheck").content
        b = self.c.get("/api/v1/selfcheck").content
        self.assertEqual(a, b)

    def test_changed_process_data_fails_meaningfully(self):
        def mutate(relpath, obj):
            if relpath == "processes/P001.json":
                obj["steps"][0]["processing_min"] = 9
        self.patch_load(mutate)
        result = selfcheck.run()
        checks = self.by_id(result)
        self.assertFalse(result["ok"])
        self.assertFalse(checks["P02"]["passed"])
        self.assertIn("69 / 245 / 314 мин", checks["P02"]["actual"])
        self.assertIn("active_minutes", checks["P02"]["actual"])
        self.assertFalse(checks["P16"]["passed"])
        self.assertTrue(checks["P08"]["passed"])  # другие процессы не затронуты
        self.assertTrue(checks["P13"]["passed"])

    def test_expert_check_detects_missing_human_control(self):
        def mutate(relpath, obj):
            if relpath == "scenario_P001_to_be.json":
                obj["step_overrides"][1].pop("human_control")
        self.patch_load(mutate)
        checks = self.by_id(selfcheck.run())
        self.assertFalse(checks["P14"]["passed"])
        self.assertIn("human_control", checks["P14"]["actual"])

    def test_wrong_expected_metrics_detected(self):
        def mutate(relpath, obj):
            if relpath == "tests/expected_public_metrics.json":
                obj["P002_as_is"]["active_minutes"] = 150
        self.patch_load(mutate)
        result = selfcheck.run()
        checks = self.by_id(result)
        self.assertFalse(checks["P08"]["passed"])
        self.assertIn("155 вместо 150", checks["P08"]["actual"])
        self.assertEqual(result["passed"], 15)

    def test_exception_in_one_check_does_not_break_others(self):
        original = self._orig_load

        def broken(relpath):
            if relpath == "processes/P003.json":
                raise FileNotFoundError("нет файла P003.json")
            return original(relpath)
        selfcheck._load = broken
        result = selfcheck.run()
        checks = self.by_id(result)
        self.assertEqual(result["total"], 16)
        self.assertFalse(checks["P09"]["passed"])
        self.assertIn("FileNotFoundError", checks["P09"]["actual"])
        self.assertNotIn("Traceback", checks["P09"]["actual"])
        self.assertTrue(checks["P01"]["passed"])
        self.assertTrue(checks["P02"]["passed"])
        json.dumps(result, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
