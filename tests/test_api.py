"""HTTP: формат ошибок, разбор тела, лимиты, заголовки безопасности, справочники, CSV, раздача фронта."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from architect import api
from helpers import client, codes, deepcopy, process, scenario, synthetic


class ApiBasicsTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def test_health_and_meta(self):
        r = self.c.get("/api/v1/health")
        self.assertEqual(r.json(), {"ok": True, "version": api.__version__})
        meta = self.c.get("/api/v1/meta").json()
        self.assertEqual(meta["engine"]["mode"], "rules")
        self.assertFalse(meta["engine"]["llm_used"])
        self.assertEqual(len(meta["technologies"]), 8)
        for t in meta["technologies"]:
            for key in ("id", "name", "description", "suitable_when", "not_suitable_when", "typical_risks", "is_ai"):
                self.assertIn(key, t)
        self.assertEqual({a["id"] for a in meta["action_types"]},
                         {"data_entry", "document_analysis", "rule_check", "data_lookup", "expert_judgment",
                          "approval", "notification", "reporting", "other"})
        self.assertEqual({p["id"] for p in meta["policies"]}, {"allow", "human_review", "manual_only"})
        for s in meta["settings"]:
            self.assertTrue({"key", "default", "min", "max", "description"} <= set(s))

    def test_samples_whitelist(self):
        listing = self.c.get("/api/v1/samples").json()["samples"]
        self.assertEqual([s["id"] for s in listing], ["P001", "P002", "P003"])
        self.assertEqual(listing[0]["steps_count"], 6)
        self.assertEqual(self.c.get("/api/v1/samples/P002").json(), process("P002"))
        self.assertEqual(self.c.get("/api/v1/samples/P001/scenario").json(), scenario())
        for bad in ("P004", "..%2Fprocess.schema", "%2e%2e%2fREADME.md", "P001.json"):
            r = self.c.get("/api/v1/samples/" + bad)
            self.assertEqual(r.status_code, 404, bad)
            self.assertFalse(r.json()["ok"])
        self.assertEqual(self.c.get("/api/v1/samples/P003/scenario").status_code, 404)

    def test_analyze_response_shape(self):
        body = self.c.post("/api/v1/analyze", json={"process": process("P001")}).json()
        for key in ("ok", "engine", "settings", "as_is", "steps", "verdict", "suggested_scenario"):
            self.assertIn(key, body)
        step = body["steps"][1]
        self.assertEqual(step["facts"]["active_share_pct"], 26.47)
        self.assertEqual(step["facts"]["waiting_share_pct"], 16.33)
        self.assertEqual(step["facts"]["wait_to_work_ratio"], 2.22)
        self.assertEqual(step["facts"]["monthly_labor_hours"], 300)

    def test_analyze_bytes_deterministic(self):
        payload = {"process": process("P002")}
        a = self.c.post("/api/v1/analyze", json=payload).content
        b = self.c.post("/api/v1/analyze", json=payload).content
        self.assertEqual(a, b)
        a = self.c.post("/api/v1/calculate", json={"process": process("P001"), "scenario": scenario()}).content
        b = self.c.post("/api/v1/calculate", json={"process": process("P001"), "scenario": scenario()}).content
        self.assertEqual(a, b)

    def test_suggested_scenario_passes_scenario_validate(self):
        for pid in ("P001", "P002", "P003"):
            p = process(pid)
            sc = self.c.post("/api/v1/analyze", json={"process": p}).json()["suggested_scenario"]
            r = self.c.post("/api/v1/scenario/validate", json={"process": p, "scenario": sc})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(self.c.post("/api/v1/calculate", json={"process": p, "scenario": sc}).status_code, 200)

    def test_settings_errors(self):
        r = self.c.post("/api/v1/analyze", json={"process": process("P001"), "settings": {"min_waiting_min": "30"}})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(codes(r), ["settings.type"])

    def test_process_and_scenario_errors_together(self):
        p = process("P001")
        p["steps"][0]["processing_min"] = -1
        s = scenario()
        s["step_overrides"][0]["processing_factor"] = 2
        r = self.c.post("/api/v1/calculate", json={"process": p, "scenario": s})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(set(codes(r)), {"schema.minimum", "scenario.both_value_and_factor"})

    def test_csv_import(self):
        csv_text = ("step_id;name;role;action_type;processing_min;waiting_min;error_rate;automation_policy;description\n"
                    "a1;Приём;Оператор;data_entry;7,5;10;0,04;allow;=1+2\n"
                    "a2;Решение;Руководитель;approval;5;120;;manual_only;\n")
        meta = {"process_id": "CSV1", "name": "Из CSV", "monthly_volume": 100, "hourly_cost_rub": 1000}
        r = self.c.post("/api/v1/import/csv", json={"csv": csv_text, "process": meta})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        steps = body["process"]["steps"]
        self.assertEqual(steps[0]["processing_min"], 7.5)
        self.assertEqual(steps[0]["error_rate"], 0.04)
        self.assertEqual(steps[0]["description"], "=1+2")
        self.assertNotIn("error_rate", steps[1])
        self.assertEqual(steps[0]["next_steps"], ["a2"])
        self.assertEqual(steps[1]["next_steps"], [])
        self.assertEqual(body["import"]["delimiter"], ";")
        bad = csv_text.replace("7,5", "=SUM(A1)")
        r = self.c.post("/api/v1/import/csv", json={"csv": bad, "process": meta})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(codes(r), ["csv.not_a_number"])
        r = self.c.post("/api/v1/import/csv", json={"csv": "step_id,name\n", "process": meta})
        self.assertIn("csv.missing_column", codes(r))


class RequestParsingTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def post_raw(self, raw, url="/api/v1/process/validate"):
        return self.c.post(url, content=raw, headers={"Content-Type": "application/json"})

    def test_bad_json_variants(self):
        cases = {
            b"{": ("request.invalid_json", 400),
            b"": ("request.empty_body", 400),
            b'{"process": NaN}': ("request.non_finite", 400),
            b'{"process": Infinity}': ("request.non_finite", 400),
            b'{"process": 1e999}': ("request.non_finite", 400),
            b'{"process": {}, "process": {}}': ("request.duplicate_key", 400),
            b"[" * 100000 + b"]" * 100000: ("request.too_deep", 400),
            b"[" * 40 + b"]" * 40: ("request.too_deep", 400),
            b"\xff\xfe\x00": ("request.encoding", 400),
            b"[]": ("request.not_object", 422),
            b'{"process": {}, "extra": 1}': ("request.unknown_field", 422),
            b"{}": ("request.missing_field", 422),
        }
        for raw, (code, status) in cases.items():
            with self.subTest(raw=raw[:30]):
                r = self.post_raw(raw)
                self.assertEqual(r.status_code, status)
                body = r.json()
                self.assertFalse(body["ok"])
                self.assertIn(code, [e["code"] for e in body["errors"]])
                self.assertNotIn("Traceback", r.text)

    def test_body_limit_content_length(self):
        big = b'{"process": "' + b"a" * (300 * 1024) + b'"}'
        r = self.post_raw(big)
        self.assertEqual(r.status_code, 413)
        self.assertEqual(codes(r), ["request.body_too_large"])

    def test_body_limit_chunked(self):
        def chunks():
            for _ in range(300):
                yield b"a" * 1024
        r = self.c.post("/api/v1/process/validate", content=chunks())
        self.assertEqual(r.status_code, 413)

    def test_body_just_under_limit_parses(self):
        p = process("P001")
        p["description"] = "д" * 1000
        raw = json.dumps({"process": p}, ensure_ascii=False).encode()
        self.assertLess(len(raw), api.MAX_BODY_BYTES)
        self.assertEqual(self.post_raw(raw).status_code, 200)

    def test_utf8_bom_accepted(self):
        raw = b"\xef\xbb\xbf" + json.dumps({"process": process("P003")}).encode()
        self.assertEqual(self.post_raw(raw).status_code, 200)


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def test_security_headers(self):
        for url in ("/api/v1/health", "/"):
            r = self.c.get(url)
            csp = r.headers["content-security-policy"]
            self.assertIn("default-src 'self'", csp)
            self.assertNotIn("unsafe-eval", csp)
            self.assertIn("script-src 'self';", csp)
            self.assertEqual(r.headers["x-content-type-options"], "nosniff")
            self.assertEqual(r.headers["x-frame-options"], "DENY")
            self.assertEqual(r.headers["referrer-policy"], "no-referrer")
            self.assertIn("camera=()", r.headers["permissions-policy"])
        docs = self.c.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("cdn.jsdelivr.net", docs.headers["content-security-policy"])
        self.assertEqual(self.c.post("/api/v1/process/validate", content=b"{").headers["x-frame-options"], "DENY")

    def test_cors_only_allowed_origin(self):
        ok = self.c.options("/api/v1/analyze", headers={"Origin": "http://localhost:5173",
                                                         "Access-Control-Request-Method": "POST"})
        self.assertEqual(ok.headers.get("access-control-allow-origin"), "http://localhost:5173")
        self.assertNotIn("access-control-allow-credentials", ok.headers)
        bad = self.c.get("/api/v1/health", headers={"Origin": "https://evil.example"})
        self.assertNotIn("access-control-allow-origin", bad.headers)

    def test_rate_limit_429(self):
        old = api.limiter.limit
        api.limiter.limit = 3
        api.limiter.reset()
        try:
            statuses = [self.c.get("/api/v1/health").status_code for _ in range(4)]
            self.assertEqual(statuses, [200, 200, 200, 429])
            r = self.c.get("/api/v1/health")
            self.assertEqual(r.status_code, 429)
            self.assertGreaterEqual(int(r.headers["retry-after"]), 1)
            self.assertEqual(codes(r), ["request.rate_limited"])
            self.assertEqual(self.c.get("/").status_code, 200)  # статика не лимитируется
        finally:
            api.limiter.limit = old
            api.limiter.reset()

    def test_rate_limiter_window_and_bounded_memory(self):
        now = [0.0]
        rl = api.RateLimiter(2, window=60, max_clients=5, clock=lambda: now[0])
        self.assertIsNone(rl.hit("a"))
        self.assertIsNone(rl.hit("a"))
        self.assertEqual(rl.hit("a"), 60)
        now[0] = 61
        self.assertIsNone(rl.hit("a"))
        for i in range(100):
            rl.hit(f"ip{i}")
        self.assertLessEqual(len(rl.clients), 5)

    def test_internal_error_hides_details(self):
        c = TestClient(api.app, raise_server_exceptions=False)
        with mock.patch("architect.analysis.analyze", side_effect=RuntimeError("secret detail")):
            r = c.post("/api/v1/analyze", json={"process": process("P001")})
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("secret", r.text)
        self.assertEqual(codes(r), ["internal"])

    def test_frontend_missing_gives_json_404(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(api, "STATIC_DIR", Path(tmp)):
                r = self.c.get("/")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(codes(r), ["frontend.not_built"])
        r = self.c.get("/static/does-not-exist.js")
        self.assertEqual(r.status_code, 404)
        self.assertFalse(r.json()["ok"])

    def test_legacy_routes_still_work(self):
        p = self.c.get("/api/examples/P001").json()
        r = self.c.post("/api/evaluate", json={"process": p})
        self.assertEqual(r.status_code, 200)
        self.assertIn("comparison", r.json())


class SyntheticSizeTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def test_30_and_1_step_processes_end_to_end(self):
        for n in (30, 1):
            p = synthetic(n)
            a = self.c.post("/api/v1/analyze", json={"process": p})
            self.assertEqual(a.status_code, 200, a.text)
            sc = a.json()["suggested_scenario"]
            r = self.c.post("/api/v1/calculate", json={"process": p, "scenario": sc})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(len(r.json()["steps"]), n)

    def test_zero_times_percent_null(self):
        p = process("P001")
        for s in p["steps"]:
            s["processing_min"] = s["waiting_min"] = 0
        r = self.c.post("/api/v1/calculate", json={"process": p}).json()
        self.assertIsNone(r["delta"]["active_reduction_percent"])
        self.assertIsNone(r["delta"]["cycle_reduction_percent"])
        self.assertIn("warn.all_times_zero", [w["code"] for w in r["warnings"]])

    def test_31_steps_rejected(self):
        r = self.c.post("/api/v1/process/validate", json={"process": synthetic(31)})
        self.assertEqual(r.status_code, 422)
        self.assertIn("schema.maxItems", codes(r))

    def test_input_not_mutated_by_endpoints(self):
        p, s = process("P001"), scenario()
        before = (deepcopy(p), deepcopy(s))
        self.c.post("/api/v1/analyze", json={"process": p})
        self.c.post("/api/v1/calculate", json={"process": p, "scenario": s})
        self.assertEqual((p, s), before)


if __name__ == "__main__":
    unittest.main()
