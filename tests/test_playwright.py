"""Playwright adapter tests. Fixtures are synthetic, written in the documented reporter formats."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay import playwright_adapter as pw, runs  # noqa: E402

WARN = ("(node:1234) Warning: The 'NO_COLOR' env is ignored due to the 'FORCE_COLOR' env being set.\n"
        "(Use `node --trace-warnings ...` to show where the warning was created)\n")

LIST_FAIL = (
    "\nRunning 6 tests using 2 workers\n\n" + WARN + WARN +
    "".join(f"  ok {i} [web] › e2e\\shop.spec.ts:{10 + i}:1 › item {i} shows a price (1.{i}s)\n" for i in range(1, 4)) +
    "  -  4 [web] › e2e\\shop.spec.ts:40:1 › basket on mobile\n"
    "  x  5 [web] › e2e\\shop.spec.ts:50:1 › checkout keeps the total (2.0s)\n"
    "  ok 6 [web] › e2e\\shop.spec.ts:60:1 › receipt prints (0.9s)\n\n"
    "  1) [web] › e2e\\shop.spec.ts:50:1 › checkout keeps the total ─────────────\n\n"
    "    Error: expect(received).toBe(expected) // Object.is equality\n\n"
    "    Expected: 42\n    Received: 41\n\n"
    "      52 |   const total = await page.locator('.total').textContent();\n"
    "    > 53 |   expect(Number(total)).toBe(42);\n"
    "         |                         ^\n"
    "        at D:\\shop\\e2e\\shop.spec.ts:53:25\n\n"
    "    Error Context: test-results\\shop-checkout\\error-context.md\n\n"
    "  1 failed\n"
    "    [web] › e2e\\shop.spec.ts:50:1 › checkout keeps the total ──────────────\n"
    "  1 skipped\n"
    "  4 passed (6.1s)\n")

LINE_NO_PROJECT = (
    "\nRunning 3 tests using 1 worker\n\n"
    "[1/3] unit\\math.spec.ts:3:1 › adds\n"
    "[2/3] unit\\math.spec.ts:8:1 › divides\n"
    "  1) unit\\math.spec.ts:8:1 › divides ─────\n\n"
    "    Error: division by zero\n        at unit\\math.spec.ts:9:3\n\n"
    "[3/3] unit\\math.spec.ts:12:1 › rounds\n"
    "  1 failed\n\n"
    "    unit\\math.spec.ts:8:1 › divides ──────\n\n"
    "  2 passed (1.0s)\n")


class ParseTests(unittest.TestCase):
    def test_list_reporter_keeps_failure_summary_and_folds_warnings(self):
        r = pw.parse(LIST_FAIL, 1)
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["counts"], {"passed": 4, "failed": 1, "skipped": 1})
        self.assertEqual(r["status"], "failed")
        b = r["failures_detail"][0]
        self.assertIn("Expected: 42", b["text"])
        self.assertIn("error-context.md", b["text"])
        self.assertEqual(b["message"], "Error: expect(received).toBe(expected) // Object.is equality")
        self.assertEqual(b["test_id"], "[web] e2e/shop.spec.ts › checkout keeps the total")  # no line:col
        self.assertIn("[web] e2e/shop.spec.ts › item 2 shows a price", r["passed_test_ids"])
        self.assertTrue(any(l.endswith("[x2]") and "NO_COLOR" in l for l in r["other_output"]))
        meta = {"run_id": "r", "started_at": "-", "command": ["npx", "playwright", "test"], "exit_code": 1,
                "status": "completed", "seconds": 1, "code_version": {"id": "x"}, "adapter": "playwright",
                "log_saved": False, "raw_text": LIST_FAIL, "raw_bytes": len(LIST_FAIL.encode())}
        view = runs.render(meta, r)
        self.assertIn("result: ran 6: 4 passed, 1 failed, 1 skipped (6.1s)", view)
        self.assertIn("> 53 |   expect(Number(total)).toBe(42);", view)
        self.assertIn("summary, verbatim:", view)
        self.assertNotIn("item 2 shows a price", view)
        self.assertLess(len(view), len(LIST_FAIL))

    def test_line_reporter_without_project(self):
        r = pw.parse(LINE_NO_PROJECT, 1)
        self.assertTrue(r["ok"], r.get("why"))
        self.assertEqual(r["counts"], {"passed": 2, "failed": 1})
        self.assertEqual(r["failures_detail"][0]["test_id"], "unit/math.spec.ts › divides")
        self.assertFalse(r["verbose"])  # line reporter: passes are not listed by name

    def test_untrustworthy_outputs_pass_through(self):
        self.assertFalse(pw.parse("hello", 0)["ok"])
        self.assertFalse(pw.parse(LIST_FAIL + LIST_FAIL, 1)["ok"])  # two runs in one output
        self.assertFalse(pw.parse(LIST_FAIL.replace("  4 passed (6.1s)", "  9 passed (6.1s)"), 1)["ok"])
        self.assertFalse(pw.parse(LIST_FAIL.split("  1 failed")[0], 1)["ok"])  # cut off before the summary
        no_block = LIST_FAIL.split("  1) ")[0] + "  1 failed\n    [web] › e2e\\shop.spec.ts:50:1 › checkout keeps the total\n  1 skipped\n  4 passed (6.1s)\n"
        self.assertFalse(pw.parse(no_block, 1)["ok"])

    def test_ansi_colours_are_ignored(self):
        coloured = LIST_FAIL.replace("  4 passed", "\x1b[32m  4 passed\x1b[39m")
        self.assertTrue(pw.parse(coloured, 1)["ok"])


class DetectTests(unittest.TestCase):
    def test_direct_and_npm_script(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "package.json").write_text(json.dumps({"scripts": {
            "test:unit": "playwright test -c playwright.unit.config.ts", "build": "vite build"}}), encoding="utf-8")
        self.assertTrue(pw.detect(["npx", "playwright", "test"], d))
        self.assertTrue(pw.detect(["npm", "run", "test:unit", "--", "--workers=2"], d))
        self.assertTrue(pw.detect(["npm.cmd", "run", "test:unit"], d))
        self.assertFalse(pw.detect(["npm", "run", "build"], d))
        self.assertFalse(pw.detect(["npm", "run", "test:unit"], None))
        self.assertEqual(runs.adapter_for(["npm", "run", "test:unit"], d), "playwright")
        self.assertEqual(runs.adapter_for(["python", "-m", "unittest"], d), "unittest")


if __name__ == "__main__":
    unittest.main()
