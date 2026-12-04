"""Регрессии аудита безопасности и корректности: каждая найденная проблема закрыта тестом здесь."""
import json
import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from architect import api, importers
from helpers import client, codes, deepcopy, process, scenario, synthetic

CSV_HEADER = "step_id,name,role,action_type,processing_min,waiting_min,automation_policy"
CSV_META = {"process_id": "P100", "name": "Импорт", "monthly_volume": 10, "hourly_cost_rub": 600}


def one_step(processing, waiting=0, volume=1, rate=60):
    """Процесс из одного этапа — удобен для проверок арифметики на краях."""
    return {"process_id": "E1", "name": "Край", "monthly_volume": volume, "hourly_cost_rub": rate, "steps": [{
        "step_id": "s1", "name": "Этап", "role": "Оператор", "action_type": "data_entry",
        "processing_min": processing, "waiting_min": waiting, "automation_policy": "allow", "next_steps": []}]}


def override(step_id="s1", technology="rules_api", **fields):
    item = {"step_id": step_id, "technology": technology, "rationale": "Проверка края"}
    for kind in ("processing", "waiting"):
        if kind + "_min" in fields or kind + "_factor" in fields:
            item[kind + "_assumption"] = "Допущение для теста"
    item.update(fields)
    return item


def sc(process_obj, overrides, context=None):
    result = {"scenario_id": "T", "process_id": process_obj["process_id"], "name": "Тест", "step_overrides": overrides}
    if context is not None:
        result["comparison_context"] = context
    return result


class UnicodeAndParsingTests(unittest.TestCase):
    """Непарные суррогаты давали 500 (ответ нельзя закодировать в UTF-8), а 1e-400 молча становилось 0."""

    def setUp(self):
        self.c = client()

    def post_raw(self, path, raw):
        return self.c.post(path, content=raw, headers={"content-type": "application/json"})

    def test_lone_surrogate_in_value_is_400_everywhere(self):
        p = json.dumps({"process": process("P001")}).replace('"P001"', '"\\ud800"', 1).encode()
        for path in ("/api/v1/process/validate", "/api/v1/analyze", "/api/v1/calculate"):
            with self.subTest(path=path):
                r = self.post_raw(path, p)
                self.assertEqual(r.status_code, 400, r.text)
                self.assertEqual(codes(r), ["request.encoding"])

    def test_lone_surrogate_in_keys(self):
        cases = [("/api/v1/calculate", b'{"\\udc00": 1, "process": null}'),
                 ("/api/v1/calculate", b'{"process": {"\\ud800": 1}}'),
                 ("/api/v1/analyze", b'{"process": null, "settings": {"\\ud800": 1}}'),
                 ("/api/v1/import/csv", b'{"csv": "a", "process": {"\\ud800": 1}}'),
                 ("/api/v1/import/csv", b'{"csv": "step_id,\\ud800", "process": {}}')]
        for path, raw in cases:
            with self.subTest(raw=raw):
                r = self.post_raw(path, raw)
                self.assertEqual(r.status_code, 400, r.text)
                self.assertEqual(codes(r), ["request.encoding"])

    def test_valid_surrogate_pair_and_control_chars_are_data(self):
        p = process("P001")
        p["steps"][0]["name"] = "Эмодзи \U0001F600 <script>alert(1)</script> ‮\u0000"
        r = self.c.post("/api/v1/analyze", json={"process": p})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.headers["content-type"].startswith("application/json"))
        r = self.c.post("/api/v1/process/validate", json={"process": p})
        self.assertEqual(r.json()["process"]["steps"][0]["name"], p["steps"][0]["name"])

    def test_legacy_evaluate_rejects_surrogate_and_deep_json(self):
        r = self.post_raw("/api/evaluate", b'{"process": {"name": "\\ud800"}}')
        self.assertEqual(r.status_code, 422)
        self.assertIn("error", r.json())
        r = self.post_raw("/api/evaluate", b'{"process":' + b"[" * 900 + b"]" * 900 + b"}")
        self.assertEqual(r.status_code, 422)

    def test_float_underflow_is_rejected_not_zeroed(self):
        base = json.dumps({"process": one_step(5)})
        for literal in ("1e-400", "1E-999999", "0.5e-330"):
            with self.subTest(literal=literal):
                r = self.post_raw("/api/v1/calculate", base.replace('"processing_min": 5', f'"processing_min": {literal}').encode())
                self.assertEqual(r.status_code, 400, r.text)
                self.assertEqual(codes(r), ["limits.number_too_small"])
        for literal in ("0", "0.0", "-0", "-0.0", "0e-400", "0.000E5"):
            with self.subTest(literal=literal):
                r = self.post_raw("/api/v1/calculate", base.replace('"processing_min": 5', f'"processing_min": {literal}').encode())
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(r.json()["as_is"]["active_minutes"], 0)

    def test_huge_exponent_and_huge_int_are_400_fast(self):
        for raw in (b'{"process": 1e999999}', b'{"process": ' + b"9" * 100_000 + b"}", b"[" * 100_000 + b"]" * 100_000):
            started = time.perf_counter()
            r = self.post_raw("/api/v1/calculate", raw)
            self.assertIn(r.status_code, (400, 413))
            self.assertLess(time.perf_counter() - started, 1.0)

    def test_type_confusion_values(self):
        base = json.dumps({"process": one_step(5)})
        for literal, code in (("true", "schema.type"), ('"5"', "schema.type"), ("null", "schema.type"),
                              ("1000000001", "limits.number_too_large"), ("1e-10", "limits.number_too_small")):
            with self.subTest(literal=literal):
                r = self.post_raw("/api/v1/calculate", base.replace('"processing_min": 5', f'"processing_min": {literal}').encode())
                self.assertEqual(r.status_code, 422)
                self.assertIn(code, codes(r))
        r = self.post_raw("/api/v1/calculate", base.replace('"processing_min": 5', '"processing_min": 1e400').encode())
        self.assertEqual(codes(r), ["request.non_finite"])


class CsvHardeningTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def imp(self, text, meta=None):
        return self.c.post("/api/v1/import/csv", json={"csv": text, "process": meta or CSV_META})

    def test_only_delimiters_is_csv_empty_not_500(self):
        for text in (",,,,", "," * 200_000, ";;;\n;;;\n", " , , \n"):
            with self.subTest(size=len(text)):
                r = self.imp(text)
                self.assertEqual(r.status_code, 422, r.text)
                self.assertEqual(codes(r), ["csv.empty"])

    def test_header_with_blank_rows_only(self):
        r = self.imp(CSV_HEADER + "\n" + "," * 200_000)
        self.assertEqual(r.status_code, 422)
        self.assertIn("schema.minItems", codes(r))

    def test_single_long_line_and_errors_capped(self):
        r = self.imp("a" * 250_000)
        self.assertEqual(codes(r), ["csv.malformed"])
        r = self.imp(",".join(f"c{i}" for i in range(20_000)))
        self.assertEqual(r.status_code, 422)
        self.assertLessEqual(len(r.json()["errors"]), 50)

    def test_number_regex_is_linear(self):
        cell = "1" * 100_000 + "x"
        started = time.perf_counter()
        self.assertIsNone(importers._number(cell))
        self.assertIsNone(importers._number("1." + "1" * 100_000 + "e" * 50_000))
        self.assertLess(time.perf_counter() - started, 0.5)

    def test_csv_number_edge_cases(self):
        self.assertIsNone(importers._number("1e999999"))
        self.assertIsNone(importers._number("1E-999999"))  # было: молча 0.0
        self.assertIsNone(importers._number("=1+1"))
        self.assertEqual(importers._number("0e-500"), 0.0)
        self.assertEqual(importers._number("12,5"), 12.5)
        self.assertEqual(importers._number("1 000"), 1000)

    def test_formula_text_stays_plain_text(self):
        text = CSV_HEADER + '\ns1,"=HYPERLINK(""http://x"")",+cmd,data_entry,1,1,allow'
        r = self.imp(text)
        self.assertEqual(r.status_code, 200, r.text)
        step = r.json()["process"]["steps"][0]
        self.assertEqual(step["name"], '=HYPERLINK("http://x")')
        self.assertEqual(step["role"], "+cmd")
        r = self.imp(CSV_HEADER + "\ns1,n,r,data_entry,=1+1,1,allow")
        self.assertEqual(codes(r), ["csv.not_a_number"])


class HeadersAndErrorsTests(unittest.TestCase):
    """CSP и прочие заголовки — на всех ответах; ошибки — в едином формате."""

    def setUp(self):
        self.c = client()

    def assert_secure(self, r):
        self.assertIn("default-src 'self'", r.headers.get("content-security-policy", ""))
        self.assertEqual(r.headers.get("x-frame-options"), "DENY")
        self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")

    def test_permissions_policy_has_no_interest_cohort(self):
        r = self.c.get("/api/v1/health")
        self.assertNotIn("interest-cohort", r.headers["permissions-policy"])
        self.assertIn("geolocation=()", r.headers["permissions-policy"])

    def test_cors_preflight_has_security_headers(self):
        ok = self.c.options("/api/v1/analyze", headers={"Origin": "http://localhost:5173",
                                                         "Access-Control-Request-Method": "POST"})
        self.assertEqual(ok.status_code, 200)
        self.assert_secure(ok)
        bad = self.c.options("/api/v1/analyze", headers={"Origin": "https://evil.example",
                                                          "Access-Control-Request-Method": "POST"})
        self.assertEqual(bad.status_code, 400)
        self.assert_secure(bad)
        self.assertNotIn("access-control-allow-origin", bad.headers)
        self.assertEqual(codes(bad), ["request.cors_rejected"])
        for origin in ("null", "http://localhost:5173.evil.example", "http://LOCALHOST:5173"):
            r = self.c.get("/api/v1/health", headers={"Origin": origin})
            self.assertNotIn("access-control-allow-origin", r.headers, origin)

    def test_cors_disallowed_method_and_header(self):
        r = self.c.options("/api/v1/analyze", headers={"Origin": "http://localhost:5173",
                                                        "Access-Control-Request-Method": "DELETE"})
        self.assertEqual(r.status_code, 400)
        r = self.c.options("/api/v1/analyze", headers={"Origin": "http://localhost:5173",
                                                        "Access-Control-Request-Method": "POST",
                                                        "Access-Control-Request-Headers": "x-evil"})
        self.assertEqual(r.status_code, 400)

    def test_500_has_security_headers_and_unified_body(self):
        c = TestClient(api.app, raise_server_exceptions=False)
        with mock.patch("architect.calc.compute", side_effect=RuntimeError("секрет /Users/x/architect")):
            r = c.post("/api/v1/calculate", json={"process": process("P001")})
        self.assertEqual(r.status_code, 500)
        self.assert_secure(r)
        self.assertEqual(codes(r), ["internal"])
        self.assertNotIn("секрет", r.text)
        self.assertNotIn("Traceback", r.text)

    def test_413_429_404_405_formats_and_headers(self):
        r = self.c.post("/api/v1/calculate", content=b"x" * (api.MAX_BODY_BYTES + 1))
        self.assertEqual(r.status_code, 413)
        self.assert_secure(r)
        for method, url, status in (("GET", "/nope", 404), ("GET", "/api/nope", 404),
                                    ("DELETE", "/api/v1/health", 405), ("PUT", "/api/v1/calculate", 405),
                                    ("GET", "/static/does-not-exist.js", 404)):
            r = self.c.request(method, url)
            self.assertEqual(r.status_code, status, url)
            self.assert_secure(r)
            body = r.json()
            self.assertFalse(body["ok"])
            self.assertEqual(body["errors"][0]["code"], f"http.{status}")

    def test_bad_content_length(self):
        r = self.c.post("/api/v1/calculate", content=b"{}", headers={"content-length": "-1"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(codes(r), ["request.bad_content_length"])

    def test_no_version_or_stack_leak_in_errors(self):
        r = self.c.post("/api/v1/calculate", content=b"{")
        self.assertNotIn("python", r.text.lower())
        self.assertNotIn("starlette", r.text.lower())

    def test_docs_and_static_csp(self):
        docs = self.c.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("'unsafe-inline'", docs.headers["content-security-policy"])
        self.assertNotIn("unsafe-eval", docs.headers["content-security-policy"])
        for url in ("/openapi.json", "/static/favicon.svg", "/"):
            r = self.c.get(url)
            self.assertIn("script-src 'self';", r.headers["content-security-policy"], url)


class PathTraversalTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def test_samples_and_examples_whitelist(self):
        for bad in ("..%2F..%2Fdata%2Fprocess.schema", "..%252F..%252Fdata", "P001%00", "%2e%2e%2fREADME.md",
                    "P001%2F..%2FP002", "%ED%A0%80", "%FF"):
            r = self.c.get("/api/v1/samples/" + bad)
            self.assertEqual(r.status_code, 404, bad)
            self.assertFalse(r.json()["ok"])
            r = self.c.get("/api/examples/" + bad)
            self.assertIn(r.status_code, (404, 422), bad)
            self.assertNotIn("process_id", r.text)

    def test_static_traversal(self):
        for bad in ("/static/..%2F..%2Farchitect%2Fapi.py", "/static/%2e%2e/%2e%2e/requirements.txt",
                    "/static/..%252F..%252Frequirements.txt", "/static/%00", "/static/assets/"):
            r = self.c.get(bad)
            self.assertEqual(r.status_code, 404, bad)
            self.assertNotIn("fastapi", r.text)


class RateLimitTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def test_spoofed_headers_do_not_reset_limit(self):
        old = api.limiter.limit
        api.limiter.limit = 2
        api.limiter.reset()
        try:
            statuses = [self.c.get("/api/v1/health", headers={"X-Real-IP": f"10.0.0.{i}",
                                                               "Forwarded": f"for=10.1.0.{i}"}).status_code
                        for i in range(4)]
            self.assertEqual(statuses, [200, 200, 429, 429])
            r = self.c.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
            self.assertEqual(r.headers.get("access-control-allow-origin"), "http://localhost:5173")
            self.assertEqual(self.c.get("/static/favicon.svg").status_code, 200)
            self.assertEqual(self.c.options("/api/v1/analyze", headers={
                "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"}).status_code, 200)
        finally:
            api.limiter.limit = old
            api.limiter.reset()

    def test_retry_after_counts_down(self):
        now = [100.0]
        rl = api.RateLimiter(1, window=60, clock=lambda: now[0])
        self.assertIsNone(rl.hit("a"))
        self.assertEqual(rl.hit("a"), 60)
        now[0] = 145.2
        self.assertEqual(rl.hit("a"), 15)
        now[0] = 160.0
        self.assertIsNone(rl.hit("a"))


class DosBudgetTests(unittest.TestCase):
    """Тяжёлые, но допустимые по размеру входы обрабатываются быстро и с ограниченным числом ошибок."""

    def setUp(self):
        self.c = client()

    def timed(self, path, payload):
        started = time.perf_counter()
        r = self.c.post(path, json=payload)
        return r, time.perf_counter() - started

    def test_30_steps_with_max_strings(self):
        p = synthetic(30)
        for i, s in enumerate(p["steps"]):
            s["step_id"] = "x" * 196 + f"{i:04}"
            s["name"], s["role"], s["description"] = "Ж" * 200, "Р" * 200, "д" * 2000
        for i, s in enumerate(p["steps"]):
            s["next_steps"] = [p["steps"][i + 1]["step_id"]] if i < 29 else []
        for path in ("/api/v1/analyze", "/api/v1/calculate"):
            r, spent = self.timed(path, {"process": p})
            self.assertEqual(r.status_code, 200, r.text[:300])
            self.assertLess(spent, 2.0)

    def test_thousands_of_errors_are_capped(self):
        p = process("P001")
        bad_overrides = [{"step_id": f"zz{i}", "technology": "bad", "rationale": ""} for i in range(3000)]
        cases = [("/api/v1/calculate", {"process": p, "scenario": sc(p, bad_overrides)}),
                 ("/api/v1/process/validate", {"process": dict(p, steps=[{"x": 1}] * 5000)}),
                 ("/api/v1/analyze", {"process": p, "settings": {f"k{i}": 1 for i in range(10_000)}})]
        for path, payload in cases:
            with self.subTest(path=path):
                r, spent = self.timed(path, payload)
                self.assertEqual(r.status_code, 422)
                self.assertLessEqual(len(r.json()["errors"]), 50)
                self.assertLess(spent, 2.0)

    def test_many_valid_duplicate_overrides(self):
        p = process("P001")
        s = scenario()
        s["step_overrides"] = [deepcopy(s["step_overrides"][0]) for _ in range(500)]
        r, spent = self.timed("/api/v1/calculate", {"process": p, "scenario": s})
        self.assertEqual(r.status_code, 422)
        self.assertIn("scenario.duplicate_step", codes(r))
        self.assertLessEqual(len(r.json()["errors"]), 50)
        self.assertLess(spent, 2.0)


class CalculationEdgeTests(unittest.TestCase):
    def setUp(self):
        self.c = client()

    def calc(self, p, s=None):
        r = self.c.post("/api/v1/calculate", json={"process": p, "scenario": s})
        self.assertEqual(r.status_code, 200, r.text[:400])
        return r.json()

    def test_zero_active_but_nonzero_waiting(self):
        p = one_step(0, waiting=30)
        d = self.calc(p, sc(p, [override(technology="manual", waiting_factor=0.5)]))["delta"]
        self.assertIsNone(d["active_reduction_percent"])
        self.assertEqual(d["cycle_reduction_percent"], 50)
        self.assertEqual(d["waiting_reduction_percent"], 50)

    def test_factor_zero_and_negative_saving(self):
        p = one_step(10, waiting=20, volume=6, rate=100)
        r = self.calc(p, sc(p, [override(processing_factor=0, waiting_factor=0)]))
        self.assertEqual(r["to_be"]["active_minutes"], 0)
        self.assertEqual(r["delta"]["active_reduction_percent"], 100)
        self.assertEqual(r["delta"]["gross_labor_saving_rub_per_month"], 100)
        r = self.c.post("/api/v1/calculate", json={"process": p, "scenario": sc(p, [override(processing_factor=1.5)])}).json()
        self.assertEqual(r["delta"]["active_saved_per_case_min"], -5)
        self.assertEqual(r["delta"]["active_reduction_percent"], -50)
        self.assertEqual(r["delta"]["gross_labor_saving_rub_per_month"], -50)
        self.assertIn("warn.factor_above_one", [w["code"] for w in r["warnings"]])

    def test_factor_result_above_limit_rejected(self):
        p = one_step(1_000_000_000)
        r = self.c.post("/api/v1/calculate", json={"process": p, "scenario": sc(p, [override(processing_factor=2)])})
        self.assertEqual(r.status_code, 422)
        self.assertIn("limits.number_too_large", codes(r))

    def test_extreme_magnitudes(self):
        p = synthetic(30, volume=1_000_000_000, rate=1_000_000_000)
        for s in p["steps"]:
            s["processing_min"] = 1_000_000_000
        r = self.calc(p)
        self.assertEqual(r["as_is"]["active_minutes"], 30_000_000_000)
        self.assertEqual(r["as_is"]["monthly_labor_cost_rub"], 500_000_000_000_000_000_000_000_000)
        r = self.calc(one_step(1e-9, volume=1, rate=1e-9))
        self.assertEqual(r["as_is"]["active_minutes"], 0)  # 1e-9 → 6 знаков
        self.assertEqual(r["formulas"][0]["substitution"], "0")

    def test_decimal_exactness_and_half_up(self):
        p = one_step(0.1, waiting=0.2)
        self.assertEqual(self.calc(p)["as_is"]["cycle_minutes"], 0.3)
        self.assertEqual(self.calc(one_step(0.0000005))["as_is"]["active_minutes"], 0.000001)
        self.assertEqual(self.calc(one_step(0.0000025))["as_is"]["active_minutes"], 0.000003)  # не банковское
        r = self.calc(one_step(1, volume=1, rate=1))
        self.assertEqual(r["as_is"]["monthly_labor_hours"], 0.016667)

    def test_comparison_context_applies_to_both_states(self):
        p = process("P001")
        s = scenario()
        s["comparison_context"] = {"monthly_volume": 2000, "hourly_cost_rub": 600}
        r = self.calc(p, s)
        self.assertAlmostEqual(r["as_is"]["monthly_labor_hours"], 2000 * 68 / 60, places=4)
        self.assertAlmostEqual(r["to_be"]["monthly_labor_hours"], 2000 * 42 / 60, places=4)
        self.assertAlmostEqual(r["delta"]["gross_labor_saving_rub_per_month"], 2000 * 26 / 60 * 600, places=2)
        self.assertEqual(r["context"]["original"], {"monthly_volume": 1000, "hourly_cost_rub": 1200})
        self.assertEqual(sorted(r["context"]["overridden_fields"]), ["hourly_cost_rub", "monthly_volume"])

    def test_repeated_application_does_not_accumulate(self):
        p, s = process("P001"), scenario()
        first = self.c.post("/api/v1/calculate", json={"process": p, "scenario": s}).content
        for _ in range(5):
            self.assertEqual(self.c.post("/api/v1/calculate", json={"process": p, "scenario": s}).content, first)
        s2 = sc(p, [override("s2", processing_factor=0.5, human_control="Специалист сверяет результат")])
        a = self.calc(p, s2)["steps"][1]["to_be"]["processing_min"]
        b = self.calc(p, s2)["steps"][1]["to_be"]["processing_min"]
        self.assertEqual(a, b)
        self.assertEqual(a, 9)

    def test_hundred_identical_requests_identical_bytes(self):
        p, s = process("P002"), None
        bodies = {self.c.post("/api/v1/calculate", json={"process": p, "scenario": s}).content for _ in range(100)}
        self.assertEqual(len(bodies), 1)

    def test_input_not_mutated_all_endpoints(self):
        p, s = process("P001"), scenario()
        before = deepcopy((p, s))
        for path, payload in (("/api/v1/process/validate", {"process": p}),
                              ("/api/v1/analyze", {"process": p}),
                              ("/api/v1/scenario/validate", {"process": p, "scenario": s}),
                              ("/api/v1/calculate", {"process": p, "scenario": s})):
            self.c.post(path, json=payload)
        from architect import calc
        calc.compute(p, s)
        self.assertEqual((p, s), before)


if __name__ == "__main__":
    unittest.main()
