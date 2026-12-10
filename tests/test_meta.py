"""Checks on the test suite itself."""

import importlib
import inspect
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))

# TestCase members a test class is meant to override.
HOOKS = {"setUp", "tearDown", "setUpClass", "tearDownClass", "maxDiff", "longMessage"}


class SuiteHygieneTests(unittest.TestCase):
    def test_no_test_class_shadows_testcase_members(self):
        # A helper named like a TestCase method (fail, skipTest, assert*) silently changes how assertions
        # behave: a `fail()` helper once swallowed every failed assertion in test_orchestrator.py.
        base = set(dir(unittest.TestCase)) - HOOKS
        found = []
        for path in sorted(TESTS.glob("test_*.py")):
            module = importlib.import_module(path.stem)
            for name, cls in inspect.getmembers(module, inspect.isclass):
                if not issubclass(cls, unittest.TestCase) or cls.__module__ != module.__name__:
                    continue
                for member in vars(cls):
                    if member in base and not member.startswith("__"):
                        found.append(f"{path.name}: {name}.{member}")
        self.assertEqual(found, [], "test classes override unittest.TestCase members")

    def test_the_check_catches_a_shadowing_helper(self):
        class Bad(unittest.TestCase):
            def fail(self, step="x"):  # noqa: the case the check above exists for
                return step

        self.assertIn("fail", set(vars(Bad)) & (set(dir(unittest.TestCase)) - HOOKS))


if __name__ == "__main__":
    unittest.main()
