"""pytest adapter and wrapper tests using pytest 9.2.0 terminal captures."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay import pytest_adapter as pytest_output, rewrite_hook, runs  # noqa: E402

# Captured on Windows with external plugins disabled. Local paths and addresses were normalised.


MIXED_DETAILS = r"""=================================== ERRORS ====================================
________________________ ERROR at setup of test_error _________________________

    @pytest.fixture
    def broken():
>       raise RuntimeError("setup broke")
E       RuntimeError: setup broke

tests\test_x.py:6: RuntimeError
_____________________ ERROR at teardown of test_teardown ______________________

    @pytest.fixture
    def cleanup():
        yield
>       raise RuntimeError("teardown broke")
E       RuntimeError: teardown broke

tests\test_x.py:11: RuntimeError
================================== FAILURES ===================================
__________________________ TestA.test_b[bad - value] __________________________

self = <test_x.TestA object at 0x00000123456789AB>, value = 2

    @pytest.mark.parametrize("value", [1, 2], ids=["good value", "bad - value"])
    def test_b(self, value):
        print("captured output")
>       assert value == 1
E       assert 2 == 1

tests\test_x.py:17: AssertionError
---------------------------- Captured stdout call -----------------------------
captured output
============================== warnings summary ===============================
tests/test_x.py::test_warning
tests/test_x.py::test_warning
  D:/fixture\tests\test_x.py:39: UserWarning: repeated warning
    warnings.warn("repeated warning", UserWarning)

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
"""

MIXED_SHORT = r"""=========================== short test summary info ===========================
FAILED tests/test_x.py::TestA::test_b[bad - value] - assert 2 == 1
ERROR tests/test_x.py::test_error - RuntimeError: setup broke
ERROR tests/test_x.py::test_teardown - RuntimeError: teardown broke
"""

PASS = r"""============================= test session starts =============================
platform win32 -- Python 3.13.16, pytest-9.2.0, pluggy-1.7.0
rootdir: D:/fixture
collected 2 items

tests\test_pass.py ..                                                    [100%]

============================== 2 passed in 0.08s ==============================
"""

MIXED = r"""============================= test session starts =============================
platform win32 -- Python 3.13.16, pytest-9.2.0, pluggy-1.7.0
rootdir: D:/fixture
collected 9 items / 1 deselected / 8 selected

tests\test_x.py .FE.EsxX.                                                [100%]

""" + MIXED_DETAILS + MIXED_SHORT + r"""= 1 failed, 3 passed, 1 skipped, 1 deselected, 1 xfailed, 1 xpassed, 2 warnings, 2 errors in 0.22s =
"""

QUIET = r""".FE.EsxX.                                                                [100%]
""" + MIXED_DETAILS + MIXED_SHORT + r"""1 failed, 3 passed, 1 skipped, 1 deselected, 1 xfailed, 1 xpassed, 2 warnings, 2 errors in 0.13s
"""

VERBOSE = r"""============================= test session starts =============================
platform win32 -- Python 3.13.16, pytest-9.2.0, pluggy-1.7.0 -- C:\fixture\python.exe
cachedir: .pytest_cache
rootdir: D:/fixture
collecting ... collected 9 items / 1 deselected / 8 selected

tests/test_x.py::TestA::test_b[good value] PASSED                        [ 12%]
tests/test_x.py::TestA::test_b[bad - value] FAILED                       [ 25%]
tests/test_x.py::test_error ERROR                                        [ 37%]
tests/test_x.py::test_teardown PASSED                                    [ 50%]
tests/test_x.py::test_teardown ERROR                                     [ 50%]
tests/test_x.py::test_skip SKIPPED (not here)                            [ 62%]
tests/test_x.py::test_xfail XFAIL (expected)                             [ 75%]
tests/test_x.py::test_xpass XPASS (perhaps)                              [ 87%]
tests/test_x.py::test_warning PASSED                                     [100%]

""" + MIXED_DETAILS + MIXED_SHORT + r"""= 1 failed, 3 passed, 1 skipped, 1 deselected, 1 xfailed, 1 xpassed, 2 warnings, 2 errors in 0.34s =
"""

ALL_REPORT = r"""============================= test session starts =============================
platform win32 -- Python 3.13.16, pytest-9.2.0, pluggy-1.7.0
rootdir: D:/fixture
collected 9 items / 1 deselected / 8 selected

tests\test_x.py .FE.EsxX.                                                [100%]

""" + MIXED_DETAILS + r"""=================================== PASSES ====================================
__________________________ TestA.test_b[good value] ___________________________
---------------------------- Captured stdout call -----------------------------
captured output
=================================== XPASSES ===================================
=========================== short test summary info ===========================
PASSED tests/test_x.py::TestA::test_b[good value]
PASSED tests/test_x.py::test_teardown
PASSED tests/test_x.py::test_warning
SKIPPED [1] tests\test_x.py:25: not here
XFAIL tests/test_x.py::test_xfail - expected
XPASS tests/test_x.py::test_xpass - perhaps
ERROR tests/test_x.py::test_error - RuntimeError: setup broke
ERROR tests/test_x.py::test_teardown - RuntimeError: teardown broke
FAILED tests/test_x.py::TestA::test_b[bad - value] - assert 2 == 1
= 1 failed, 3 passed, 1 skipped, 1 deselected, 1 xfailed, 1 xpassed, 2 warnings, 2 errors in 0.24s =
"""

COLLECTION = r"""============================= test session starts =============================
platform win32 -- Python 3.13.16, pytest-9.2.0, pluggy-1.7.0
rootdir: D:/fixture
collected 0 items / 1 error

=================================== ERRORS ====================================
______________________ ERROR collecting bad/test_bad.py _______________________
bad\test_bad.py:1: in <module>
    raise RuntimeError("collection broke")
E   RuntimeError: collection broke
=========================== short test summary info ===========================
ERROR bad/test_bad.py - RuntimeError: collection broke
!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
============================== 1 error in 0.23s ===============================
"""

EMPTY = "\nno tests ran in 0.00s\n"

UNIT_SUBTEST_PARENT = "tests/test_rates.py::PostageTests::test_each_bracket_limit_is_inclusive"
UNIT_SUBTEST_DETAILS = r"""================================== FAILURES ===================================
___________ PostageTests.test_each_bracket_limit_is_inclusive (limit=250) ___________
tests\test_rates.py:24: in test_each_bracket_limit_is_inclusive
    self.assertEqual(postage(limit), want)
E   AssertionError: 450 != 350
___________ PostageTests.test_each_bracket_limit_is_inclusive (limit=500) ___________
tests\test_rates.py:24: in test_each_bracket_limit_is_inclusive
    self.assertEqual(postage(limit), want)
E   AssertionError: 650 != 450
_______________________ PostageTests.test_weight_00250g ________________________
tests\test_rates.py:33: in test
    self.assertEqual(postage(grams), want)
E   AssertionError: 450 != 350
"""

UNIT_SUBTEST_SHORT = f"""=========================== short test summary info ===========================
SUBFAILED(limit=250) {UNIT_SUBTEST_PARENT} - AssertionError: 450 != 350
SUBFAILED(limit=500) {UNIT_SUBTEST_PARENT} - AssertionError: 650 != 450
FAILED tests/test_rates.py::PostageTests::test_weight_00250g - AssertionError: 450 != 350
"""

UNIT_SUBTEST_DEFAULT = r"""collected 3 items

tests\test_rates.py ..F                                                    [100%]

""" + UNIT_SUBTEST_DETAILS + UNIT_SUBTEST_SHORT + """========================= 3 failed, 2 passed in 0.08s =========================
"""

UNIT_SUBTEST_QUIET = """..F                                                                       [100%]
""" + UNIT_SUBTEST_DETAILS + UNIT_SUBTEST_SHORT + """3 failed, 2 passed, 1 subtests passed in 0.08s
"""

UNIT_SUBTEST_VERBOSE = f"""collecting ... collected 3 items

{UNIT_SUBTEST_PARENT}{" "}
{UNIT_SUBTEST_PARENT} PASSED [ 33%]
tests/test_rates.py::PostageTests::test_rejects_negative PASSED [ 66%]
tests/test_rates.py::PostageTests::test_weight_00250g FAILED [100%]

""" + UNIT_SUBTEST_DETAILS + UNIT_SUBTEST_SHORT + """========= 3 failed, 2 passed, 1 subtests passed in 0.08s =========
"""

UNIT_SUBTEST_ALL = UNIT_SUBTEST_DEFAULT.replace(
    UNIT_SUBTEST_SHORT,
    f"""==================================== PASSES ====================================
_________________ PostageTests.test_each_bracket_limit_is_inclusive _________________
---------------------------- Captured stdout call -----------------------------
uu
=========================== short test summary info ===========================
PASSED {UNIT_SUBTEST_PARENT}
PASSED tests/test_rates.py::PostageTests::test_rejects_negative
""" + UNIT_SUBTEST_SHORT.split("\n", 1)[1],
)

NATIVE_SUBTEST_DETAILS = """================================== FAILURES ===================================
_______________ test_checks[bad - value] [check ) - [ok]] (value='a) b') ______________
test_native.py:7: in test_checks
    assert name == 'pass'
E   AssertionError: assert 'bad - value' == 'pass'
_______________________ test_checks[bad - value] (<subtest>) ________________________
test_native.py:9: in test_checks
    assert False
E   assert False
_____________________________ test_checks[bad - value] _____________________________
contains 2 failed subtests
=========================== short test summary info ===========================
SUBFAILED[check ) - [ok]] (value='a) b') test_native.py::test_checks[bad - value] - AssertionError: assert 'bad - value' == 'pass'
SUBFAILED(<subtest>) test_native.py::test_checks[bad - value] - assert False
FAILED test_native.py::test_checks[bad - value] - contains 2 failed subtests
"""

NATIVE_SUBTEST_DEFAULT = r"""collected 1 item

test_native.py uuF                                                        [100%]

""" + NATIVE_SUBTEST_DETAILS + """============================== 3 failed in 0.08s ==============================
"""

NATIVE_SUBTEST_QUIET = """uuu-yF                                                                    [100%]
""" + NATIVE_SUBTEST_DETAILS + """3 failed, 1 skipped, 1 xfailed, 1 subtests passed in 0.08s
"""

NATIVE_SUBTEST_VERBOSE = """collecting ... collected 1 item

test_native.py::test_checks[bad - value] SUBFAILED[check ) - [ok]] (value='a) b') [100%]
test_native.py::test_checks[bad - value] SUBFAILED(<subtest>) [100%]
test_native.py::test_checks[bad - value] SUBPASSED[pass] (value=2) [100%]
test_native.py::test_checks[bad - value] SUBSKIPPED[skip] (not here) [100%]
test_native.py::test_checks[bad - value] SUBXFAIL[xfail] (known) [100%]
test_native.py::test_checks[bad - value] FAILED [100%]

""" + NATIVE_SUBTEST_DETAILS + """====== 3 failed, 1 skipped, 1 xfailed, 1 subtests passed in 0.08s ======
"""

NATIVE_SUBTEST_PASS = """collecting ... collected 1 item

test_native.py::test_pass SUBPASSED[only pass] [100%]
test_native.py::test_pass PASSED [100%]

======================== 1 passed, 1 subtests passed in 0.08s ========================
"""

UNIT_PASS_PARENT = "tests/test_rates.py::PostageTests::test_pass"
UNIT_SUBTEST_PASS = f"""collecting ... collected 1 item

{UNIT_PASS_PARENT}{" "}
{UNIT_PASS_PARENT} PASSED [100%]

======================== 1 passed, 2 subtests passed in 0.08s ========================
"""

COLOUR = (
    '\x1b[31mF\x1b[0m\x1b[31m                                                                        [100%]\x1b[0m\n'
    '================================== FAILURES ===================================\n'
    '\x1b[31m\x1b[1m_________________________________ test_colour _________________________________\x1b[0m\n'
    '\n'
    '>   \x1b[0m\x1b[94mdef\x1b[39;49;00m\x1b[90m \x1b[39;49;00m\x1b[92mtest_colour\x1b[39;49;00m(): '
    '\x1b[94massert\x1b[39;49;00m \x1b[94mFalse\x1b[39;49;00m\x1b[90m\x1b[39;49;00m\n'
    '                       ^^^^^^^^^^^^\x1b[90m\x1b[39;49;00m\n'
    '\x1b[1m\x1b[31mE   assert False\x1b[0m\n'
    '\n'
    '\x1b[1m\x1b[31mtests\\test_colour.py\x1b[0m:1: AssertionError\n'
    '\x1b[36m\x1b[1m=========================== short test summary info ===========================\x1b[0m\n'
    '\x1b[31mFAILED\x1b[0m tests/test_colour.py::\x1b[1mtest_colour\x1b[0m - assert False\n'
    '\x1b[31m\x1b[31m\x1b[1m1 failed\x1b[0m\x1b[31m in 0.13s\x1b[0m\x1b[0m\n'
)

INTERRUPTED = r"""
!!!!!!!!!!!!!!!!!!!!!!!!!!!!!! KeyboardInterrupt !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!
D:/fixture\tests\test_interrupt.py:1: KeyboardInterrupt
(to show a full traceback on KeyboardInterrupt use --full-trace)
no tests ran in 0.20s
"""

FAIL_ID = "tests/test_x.py::TestA::test_b[bad - value]"
PASS_ID = "tests/test_x.py::TestA::test_b[good value]"


class ParseTests(unittest.TestCase):
    def parse(self, output, exit_code):
        result = pytest_output.parse(output, exit_code)
        self.assertTrue(result["ok"], result.get("why"))
        return result

    def test_all_passing_and_exit_code_disagreement(self):
        r = self.parse(PASS, 0)
        self.assertEqual((r["status"], r["ran"], r["passed"], r["seconds"]), ("passed", 2, 2, 0.08))
        self.assertEqual(r["failures_detail"], [])
        self.assertEqual(r["passed_test_ids"], [])
        self.assertNotIn("[100%]", "\n".join(r["other_output"]))
        self.assertEqual(self.parse(PASS, 1)["status"], "failed_exit_code")

    def test_mixed_default_quiet_and_verbose_preserve_full_blocks(self):
        for fixture in (MIXED, QUIET, VERBOSE):
            with self.subTest(fixture=fixture.splitlines()[0]):
                r = self.parse(fixture, 1)
                self.assertEqual(r["status"], "failed")
                self.assertEqual((r["ran"], r["passed"], r["failures"], r["errors"], r["skipped"],
                                  r["expected_failures"], r["unexpected_successes"]), (8, 3, 1, 2, 1, 1, 1))
                setup, teardown, fail = r["failures_detail"]
                self.assertEqual([b["kind"] for b in (setup, teardown, fail)], ["ERROR", "ERROR", "FAIL"])
                self.assertEqual(setup["test_id"], "tests/test_x.py::test_error")
                self.assertEqual(teardown["test_id"], "tests/test_x.py::test_teardown")
                self.assertEqual(fail["test_id"], FAIL_ID)
                self.assertEqual(fail["exception"], "AssertionError")
                self.assertEqual(setup["message"], "RuntimeError: setup broke")
                for block in (setup, teardown, fail):
                    self.assertIn(block["text"], MIXED_DETAILS)
                self.assertTrue(fail["text"].endswith("\ncaptured output"))
                other = "\n".join(r["other_output"])
                self.assertIn(MIXED_SHORT.rstrip(), other)
                self.assertIn("warnings summary", other)
                self.assertEqual(other.count("tests/test_x.py::test_warning"), 1)
                self.assertEqual(len(r["warnings"]), 1)
                self.assertEqual(r["warnings"][0]["message"], "repeated warning")
                self.assertIn("2 warnings", r["summary_line"])
                self.assertIn("1 deselected", r["summary_line"])

    def test_verbose_names_passes_and_skips(self):
        r = self.parse(VERBOSE, 1)
        self.assertTrue(r["verbose"])
        self.assertEqual(r["passed_test_ids"], [PASS_ID, "tests/test_x.py::test_teardown", "tests/test_x.py::test_warning"])
        self.assertIn(FAIL_ID, r["seen_test_ids"])
        self.assertEqual(r["skipped_detail"], [{"test": "tests/test_x.py::test_skip",
                                               "test_id": "tests/test_x.py::test_skip", "reason": "not here"}])
        other = "\n".join(r["other_output"])
        self.assertNotIn(" PASSED ", other)
        self.assertIn("tests/test_x.py::test_xfail XFAIL (expected)", other)

    def test_report_all_keeps_reasons_and_output_but_reduces_passed_lines(self):
        r = self.parse(ALL_REPORT, 1)
        other = "\n".join(r["other_output"])
        self.assertIn(PASS_ID, r["passed_test_ids"])
        self.assertNotIn("PASSED ", other)
        self.assertIn("captured output", other)
        for entry in ("short test summary info", "XFAIL tests/test_x.py::test_xfail - expected",
                      "XPASS tests/test_x.py::test_xpass - perhaps", "FAILED " + FAIL_ID):
            self.assertIn(entry, other)

    def test_unittest_subtests_captured_from_progress(self):
        ids = [f"{UNIT_SUBTEST_PARENT} (limit={limit})" for limit in (250, 500)]
        for name, fixture in (("default", UNIT_SUBTEST_DEFAULT), ("quiet", UNIT_SUBTEST_QUIET),
                              ("verbose", UNIT_SUBTEST_VERBOSE), ("all", UNIT_SUBTEST_ALL)):
            with self.subTest(mode=name):
                r = self.parse(fixture, 1)
                self.assertEqual((r["ran"], r["passed"], r["failures"]), (3, 2, 3))
                self.assertEqual([b["test_id"] for b in r["failures_detail"]],
                                 ids + ["tests/test_rates.py::PostageTests::test_weight_00250g"])
                for block, test_id in zip(r["failures_detail"][:2], ids):
                    self.assertEqual(block["test"], test_id)
                    self.assertEqual(block["subtest"], test_id.removeprefix(UNIT_SUBTEST_PARENT + " "))
                    self.assertEqual(block["exception"], "AssertionError")
                    self.assertIn(block["text"], UNIT_SUBTEST_DETAILS)
                self.assertNotIn(UNIT_SUBTEST_PARENT, r["passed_test_ids"])
                self.assertTrue(set(ids) <= set(r["seen_test_ids"]))
        self.assertNotIn(UNIT_SUBTEST_PARENT + " ", self.parse(UNIT_SUBTEST_VERBOSE, 1)["other_output"])
        self.assertIn("uu", self.parse(UNIT_SUBTEST_ALL, 1)["other_output"])

    def test_native_subtest_fixture_counts_parent_and_subreports(self):
        parent = "test_native.py::test_checks[bad - value]"
        for fixture, skips in ((NATIVE_SUBTEST_DEFAULT, 0), (NATIVE_SUBTEST_QUIET, 1),
                               (NATIVE_SUBTEST_VERBOSE, 1)):
            with self.subTest(progress=fixture.splitlines()[0]):
                r = self.parse(fixture, 1)
                self.assertEqual((r["ran"], r["passed"], r["failures"], r["skipped"], r["expected_failures"]),
                                 (1, 0, 3, skips, skips))
                self.assertEqual([b["test_id"] for b in r["failures_detail"]],
                                 [f"{parent} [check ) - [ok]] (value='a) b')", f"{parent} (<subtest>)", parent])
                self.assertEqual(r["failures_detail"][-1]["message"], "contains 2 failed subtests")
        r = self.parse(NATIVE_SUBTEST_VERBOSE, 1)
        self.assertEqual(r["passed_test_ids"], [f"{parent} [pass] (value=2)"])
        self.assertIn("SUBSKIPPED[skip] (not here)", "\n".join(r["other_output"]))

    def test_separate_subtest_failure_and_skip_totals(self):
        for fixture in (NATIVE_SUBTEST_QUIET, NATIVE_SUBTEST_VERBOSE):
            separate = fixture.replace("3 failed, 1 skipped", "1 failed, 2 subtests failed, 1 subtests skipped")
            r = self.parse(separate, 1)
            self.assertEqual((r["ran"], r["failures"], r["skipped"]), (1, 3, 1))

    def test_passing_subtests_do_not_increase_ran(self):
        for fixture, passes in (
            (NATIVE_SUBTEST_PASS, ["test_native.py::test_pass", "test_native.py::test_pass [only pass]"]),
            (UNIT_SUBTEST_PASS, [UNIT_PASS_PARENT]),
            ("u. [100%]\n1 passed, 1 subtests passed in 0.08s\n", []),
            (". [100%]\n1 passed, 2 subtests passed in 0.08s\n", []),
        ):
            with self.subTest(progress=fixture.splitlines()[0]):
                r = self.parse(fixture, 0)
                self.assertEqual((r["status"], r["ran"], r["passed"], r["failures"]), ("passed", 1, 1, 0))
                self.assertEqual(r["passed_test_ids"], passes)

    def test_inconsistent_subtest_evidence_is_refused(self):
        for fixture, code in (
            (UNIT_SUBTEST_DEFAULT.replace("collected 3", "collected 4"), 1),
            (UNIT_SUBTEST_QUIET.replace("3 failed", "2 failed"), 1),
            (UNIT_SUBTEST_QUIET.replace("..F ", "..Fuuuu "), 1),
            (UNIT_SUBTEST_QUIET.replace("SUBFAILED(limit=250)", "SUBFAILED(limit=251)"), 1),
            (NATIVE_SUBTEST_DEFAULT.replace("uuF ", "uF "), 1),
            (NATIVE_SUBTEST_QUIET.replace("uuu-yF ", "uu-yF "), 1),
            (NATIVE_SUBTEST_QUIET.replace("3 failed, 1 skipped", "2 failed, 1 subtests failed, 1 skipped"), 1),
            (NATIVE_SUBTEST_VERBOSE.replace("SUBFAILED(<subtest>) [100%]", "SUBFAILED(mismatch) [100%]"), 1),
            (NATIVE_SUBTEST_VERBOSE.replace("SUBSKIPPED[skip] (not here) [100%]\n", "", 1), 1),
            (NATIVE_SUBTEST_PASS.replace("1 subtests passed", "2 subtests passed"), 0),
        ):
            with self.subTest(summary=fixture.splitlines()[-1]):
                r = pytest_output.parse(fixture, code)
                self.assertEqual(set(r), {"ok", "why"})
                self.assertFalse(r["ok"])

    def test_collection_error_and_no_tests(self):
        r = self.parse(COLLECTION, 2)
        self.assertEqual((r["status"], r["ran"], r["errors"]), ("failed", 0, 1))
        self.assertEqual(r["failures_detail"][0]["test_id"], "bad/test_bad.py")
        self.assertIn('raise RuntimeError("collection broke")', r["failures_detail"][0]["text"])
        self.assertIn("Interrupted: 1 error during collection", "\n".join(r["other_output"]))
        r = self.parse(EMPTY, 5)
        self.assertEqual((r["status"], r["ran"], r["errors"]), ("no_tests", 0, 0))

    def test_colour_and_windows_newlines(self):
        r = self.parse(COLOUR.replace("\n", "\r\n"), 1)
        self.assertEqual(r["failures_detail"][0]["test_id"], "tests/test_colour.py::test_colour")
        self.assertIn("E   assert False", r["failures_detail"][0]["text"])
        self.assertNotIn("\\u001b", json.dumps(r))

    def test_untrustworthy_outputs_are_refused(self):
        for fixture, code in ((INTERRUPTED, 2), ("unrecognised output\n", 0), (PASS, 2), (PASS, 3), (PASS, 4),
                              (MIXED + MIXED, 1), (MIXED.rsplit("\n", 2)[0], 1),
                              (PASS.replace("2 passed", "3 passed"), 0),
                              (MIXED.replace("collected 9", "collected 10"), 1),
                              (MIXED.replace("2 errors in", "1 error in"), 1),
                              (MIXED.replace("short test summary info", "custom reporter"), 1),
                              (MIXED.replace("FAILED " + FAIL_ID, "FAILED tests/test_x.py::different_test"), 1)):
            with self.subTest(exit_code=code, last_line=fixture.splitlines()[-1]):
                r = pytest_output.parse(fixture, code)
                self.assertEqual(set(r), {"ok", "why"})
                self.assertFalse(r["ok"])


class DetectTests(unittest.TestCase):
    def test_direct_module_and_managed_commands(self):
        for argv in (["pytest"], ["pytest.exe", "-v"], ["py.test", "-q"], ["pytest", "-m", "unittest"],
                     ["python", "-m", "pytest"], ["python3", "-m", "pytest", "-rA"],
                     [r"C:\my venv\Scripts\python.exe", "-X", "utf8", "-m", "pytest", "--color=yes"],
                     ["/usr/bin/python3.11", "-m", "pytest"], ["uv", "run", "pytest"],
                     ["poetry", "run", "python", "-m", "pytest", "tests/test_x.py"]):
            with self.subTest(argv=argv):
                self.assertTrue(pytest_output.detect(argv, ROOT))
                self.assertEqual(runs.adapter_for(argv, ROOT), "pytest")

    def test_unrelated_commands(self):
        for argv in ([], ["python", "-m", "unittest"], ["python", "script.py", "-m", "pytest"],
                     ["python", "-c", "print(1)", "-m", "pytest"], ["python", "-m"], ["uv", "run"],
                     ["echo", "pytest"], ["uv", "tool", "pytest"], ["poetry", "run", "ruff", "pytest"]):
            with self.subTest(argv=argv):
                self.assertFalse(pytest_output.detect(argv))

    def test_rewrite_plain_commands_and_preserve_shell_guards(self):
        def rewrite(command):
            return rewrite_hook.rewrite({"tool_name": "Bash", "cwd": str(ROOT), "tool_input": {"command": command}})

        for command in ("pytest -q", "python -m pytest -vv", "uv run pytest", "poetry run pytest -rA"):
            with self.subTest(command=command):
                prefix = (f'python -X utf8 "{rewrite_hook.WRAPPER}"' if sys.platform == "win32"
                          else shlex.join([sys.executable, "-X", "utf8", str(rewrite_hook.WRAPPER)]))
                wrapped = f"{prefix} -- {command}"
                self.assertEqual(rewrite(command), wrapped)
                self.assertEqual(rewrite(f'$env:PYTEST_ADDOPTS="-q"; {command}; exit $LASTEXITCODE'),
                                 f'$env:PYTEST_ADDOPTS="-q"; {wrapped}; exit $LASTEXITCODE')
                self.assertIsNone(rewrite(wrapped))
        self.assertIsNone(rewrite("pytest -q | more"))
        self.assertIsNone(rewrite("echo pytest"))


class RunWrapperTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows launcher resolution")
    def test_py_dot_test_resolves_to_windows_executable(self):
        executable = r"C:\fixture\Scripts\py.test.exe"
        with patch("shutil.which", return_value=executable) as which:
            self.assertEqual(runs.resolve(["py.test", "-q"]), [executable, "-q"])
        which.assert_called_once_with("py.test.exe")

    def test_wrapper_tracks_failures_and_saves_exact_log(self):
        with tempfile.TemporaryDirectory(prefix="pytest-wrapper-", dir=ROOT) as folder:
            ws = Path(folder)
            (ws / "pytest.py").write_text("import sys\nfrom pathlib import Path\n"
                                        "sys.stdout.buffer.write(Path('fixture.txt').read_bytes())\n"
                                        "sys.exit(1)\n", encoding="utf-8")
            raw = VERBOSE.replace("\n", "\r\n").encode()
            (ws / "fixture.txt").write_bytes(raw)
            env = dict(os.environ, CODEX_HOME=str(ws / "codex-home"), RELAY_CONFIG=str(ws / "none.toml"))
            result = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "orchestrator_run.py"),
                                     "--workspace", folder, "--", sys.executable, "-B", "-m", "pytest", "-v"],
                                    cwd=ws, env=env, capture_output=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("ran 8, passed 3, failures 1, errors 2", result.stdout)
            self.assertIn("E       assert 2 == 1", result.stdout)
            self.assertIn("E       RuntimeError: teardown broke", result.stdout)
            self.assertIn("issues: new I1, I2, I3", result.stdout)
            self.assertNotIn("PASSED", result.stdout)
            rdir, = (ws / ".relay" / "runs").iterdir()
            self.assertEqual((rdir / "raw.log").read_bytes(), raw)
            meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
            self.assertLess(meta["shown_bytes"], meta["raw_bytes"])
            stored = json.loads((ws / ".relay" / "issues.json").read_text(encoding="utf-8"))
            self.assertIn("test:FAIL:" + FAIL_ID, {i["key"] for i in stored["issues"].values()})


if __name__ == "__main__":
    unittest.main()
