import json
import tempfile
import unittest
from pathlib import Path

from relay.codex_cli import python_script_command  # noqa: E402
from relay import vitest_adapter as adapter
from relay import rewrite_hook, runs

ROOT = Path(__file__).resolve().parents[1]

# Captured from Vitest 5.1.2. Local paths are shortened and COLOUR keeps its ANSI formatting.
PASS = r"""
 RUN  v5.1.2 D:/fixture/vitest

 ✓ tiny.test.js (1 test) 3ms

 Test Files  1 passed (1)
      Tests  1 passed (1)
   Start at  12:42:41
   Duration  429ms (transform 47%, import 30%, worker 18%, tests 5%)

"""

COLOUR = (
    '\n'
    '\x1b[1m\x1b[30m\x1b[46m RUN \x1b[49m\x1b[39m\x1b[22m \x1b[36mv5.1.2 \x1b[39m\x1b[90mD:/fixture/vitest\x1b[39m\n'
    '\n'
    ' \x1b[32m✓\x1b[39m tiny.test.js\x1b[2m > \x1b[22mtiny addition\x1b[32m 2\x1b[2mms\x1b[22m\x1b[39m\n'
    '\n'
    '\x1b[2m Test Files \x1b[22m \x1b[1m\x1b[32m1 passed\x1b[39m\x1b[22m\x1b[90m (1)\x1b[39m\n'
    '\x1b[2m      Tests \x1b[22m \x1b[1m\x1b[32m1 passed\x1b[39m\x1b[22m\x1b[90m (1)\x1b[39m\n'
    '\x1b[2m   Start at \x1b[22m 12:42:42\n'
    '\x1b[2m   Duration \x1b[22m 334ms\x1b[2m (import 42%, transform 26%, worker 24%, tests 8%, environment 1%)\x1b[22m\n'
    '\n'
)

MIXED = r"""
 RUN  v5.1.2 D:/fixture/vitest

 ❯ one.test.js (5 tests | 2 failed | 1 skipped | 1 todo) 12ms
   ❯ outer (5)
     ❯ inner (5)
       × case 1 8ms
       × case 2 1ms
       ✓ passes here 0ms
       ↓ skipped here
       □ todo here
 ❯ broken.test.js (0 test)
 ✓ pass.test.js (36 tests) 6ms
 ↓ skip.test.js (1 test | 1 skipped)

⎯⎯⎯⎯⎯⎯ Failed Suites 1 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  broken.test.js [ broken.test.js ]
Error: Cannot find module './missing-module'
Require stack:
- D:/fixture\vitest\broken.test.js
 ❯ broken.test.js:1:1
      1| require('./missing-module')
       | ^
      2| test('never runs', () => {})
      3|

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[1/3]⎯


⎯⎯⎯⎯⎯⎯⎯ Failed Tests 2 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  one.test.js > outer > inner > case 1
AssertionError: expected { n: 1 } to deeply equal { n: +0 }

- Expected
+ Received

  {
-   "n": 0,
+   "n": 1,
  }

 ❯ one.test.js:3:51
      1| describe('outer', () => {
      2|   describe('inner', () => {
      3|     test.each([1, 2])('case %i', n => expect({n}).toEqual({n: 0}))
       |                                                   ^
      4|     test('passes here', () => expect(true).toBe(true))
      5|     test.skip('skipped here', () => {})

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[2/3]⎯

 FAIL  one.test.js > outer > inner > case 2
AssertionError: expected { n: 2 } to deeply equal { n: +0 }

- Expected
+ Received

  {
-   "n": 0,
+   "n": 2,
  }

 ❯ one.test.js:3:51
      1| describe('outer', () => {
      2|   describe('inner', () => {
      3|     test.each([1, 2])('case %i', n => expect({n}).toEqual({n: 0}))
       |                                                   ^
      4|     test('passes here', () => expect(true).toBe(true))
      5|     test.skip('skipped here', () => {})

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[3/3]⎯


 Test Files  2 failed | 1 passed | 1 skipped (4)
      Tests  2 failed | 37 passed | 2 skipped | 1 todo (42)
   Start at  12:35:48
   Duration  646ms (worker 38%, import 30%, tests 16%, transform 15%, environment 1%)

"""

VERBOSE = r"""
 RUN  v5.1.2 D:/fixture/vitest

 × one.test.js > outer > inner > case 1 6ms
   → expected { n: 1 } to deeply equal { n: +0 }
 × one.test.js > outer > inner > case 2 1ms
   → expected { n: 2 } to deeply equal { n: +0 }
 ✓ one.test.js > outer > inner > passes here 0ms
 ↓ one.test.js > outer > inner > skipped here
 □ one.test.js > outer > inner > todo here

⎯⎯⎯⎯⎯⎯⎯ Failed Tests 2 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  one.test.js > outer > inner > case 1
AssertionError: expected { n: 1 } to deeply equal { n: +0 }

- Expected
+ Received

  {
-   "n": 0,
+   "n": 1,
  }

 ❯ one.test.js:3:51
      1| describe('outer', () => {
      2|   describe('inner', () => {
      3|     test.each([1, 2])('case %i', n => expect({n}).toEqual({n: 0}))
       |                                                   ^
      4|     test('passes here', () => expect(true).toBe(true))
      5|     test.skip('skipped here', () => {})

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[1/2]⎯

 FAIL  one.test.js > outer > inner > case 2
AssertionError: expected { n: 2 } to deeply equal { n: +0 }

- Expected
+ Received

  {
-   "n": 0,
+   "n": 2,
  }

 ❯ one.test.js:3:51
      1| describe('outer', () => {
      2|   describe('inner', () => {
      3|     test.each([1, 2])('case %i', n => expect({n}).toEqual({n: 0}))
       |                                                   ^
      4|     test('passes here', () => expect(true).toBe(true))
      5|     test.skip('skipped here', () => {})

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[2/2]⎯


 Test Files  1 failed (1)
      Tests  2 failed | 1 passed | 1 skipped | 1 todo (5)
   Start at  12:42:43
   Duration  423ms (worker 36%, import 31%, tests 18%, transform 15%)

"""

SKIPPED = r"""
 RUN  v5.1.2 D:/fixture/vitest


 Test Files  1 skipped (1)
      Tests  1 skipped (1)
   Start at  12:34:29
   Duration  595ms (import 43%, worker 35%, transform 22%, environment 1%)

"""

class ParseTests(unittest.TestCase):
    def parse(self, fixture, code):
        parsed = adapter.parse(fixture, code)
        self.assertTrue(parsed["ok"], parsed.get("why"))
        return parsed

    def test_pass_and_colour(self):
        parsed = self.parse(PASS, 0)
        self.assertEqual((parsed["status"], parsed["ran"], parsed["passed"]), ("passed", 1, 1))
        self.assertEqual(parsed["passed_test_ids"], [])
        self.assertFalse(any("✓" in line for line in parsed["other_output"]))
        colour = self.parse(COLOUR.replace("\n", "\r\n"), 0)
        self.assertEqual(colour["passed_test_ids"], ["tiny.test.js::tiny addition"])
        self.assertNotIn("\\u001b", json.dumps(colour))

    def test_mixed_default_and_verbose_ids(self):
        default = self.parse(MIXED, 1)
        verbose = self.parse(VERBOSE, 1)
        self.assertEqual((default["ran"], default["passed"], default["failures"], default["errors"],
                          default["skipped"]), (42, 37, 2, 1, 3))
        self.assertFalse(default["verbose"])
        self.assertTrue(verbose["verbose"])
        self.assertEqual(verbose["passed_test_ids"], ["one.test.js::outer > inner > passes here"])
        self.assertEqual([item["reason"] for item in verbose["skipped_detail"]], ["", "todo"])
        ids = [f"one.test.js::outer > inner > case {i}" for i in (1, 2)]
        self.assertEqual([f["test_id"] for f in default["failures_detail"]], ["broken.test.js"] + ids)
        self.assertEqual([f["test_id"] for f in verbose["failures_detail"]], ids)
        for block, i in zip(default["failures_detail"][1:], (1, 2)):
            self.assertIn("- Expected\n+ Received", block["text"])
            self.assertIn(f'+   "n": {i}', block["text"])
            self.assertIn("❯ one.test.js:3:51", block["text"])
        error = default["failures_detail"][0]
        self.assertEqual(error["kind"], "ERROR")
        self.assertIn("Cannot find module './missing-module'", error["text"])
        self.assertIn("❯ broken.test.js:1:1", error["text"])

    def test_preserves_output_outside_the_report(self):
        fixture = PASS.replace(" ✓", "stdout | tiny.test.js\ncustom test message\n\n ✓", 1)
        parsed = self.parse(fixture, 0)
        self.assertEqual(parsed["other_output"], ["stdout | tiny.test.js", "custom test message"])
        skipped = self.parse(SKIPPED, 0)
        self.assertEqual((skipped["ran"], skipped["passed"], skipped["skipped"]), (1, 0, 1))
        self.assertEqual(self.parse(PASS, 1)["status"], "failed_exit_code")

    def test_agent_reporter_can_omit_passing_file_progress(self):
        agent = PASS.replace(next(line for line in PASS.splitlines() if line.startswith(" ✓")), "")
        self.assertEqual(self.parse(agent, 0)["passed"], 1)

    def test_unreconciled_output_is_refused(self):
        for fixture, code in (
            (MIXED, 0),
            (MIXED + MIXED, 1),
            (MIXED.replace("1 skipped (4)", "1 skipped (5)"), 1),
            (MIXED.replace("36 tests", "35 tests"), 1),
            (MIXED.replace("Failed Suites 1", "Failed Suites 2"), 1),
            (MIXED.replace("[2/3]", "[3/3]"), 1),
            (MIXED.replace(" FAIL  broken.test.js [ broken.test.js ]", "missing title"), 1),
            (VERBOSE.replace("× one.test.js > outer > inner > case 1",
                             "× one.test.js > outer > inner > changed case"), 1),
            (VERBOSE.replace("✓ one.test.js", "✓ another.test.js"), 1),
            (VERBOSE.split("Duration")[0], 1),
            (PASS + "\n PASS  Waiting for file changes...", 0),
        ):
            with self.subTest(tail=fixture[-110:]):
                self.assertEqual(set(adapter.parse(fixture, code)), {"ok", "why"})


class DetectTests(unittest.TestCase):
    def test_launchers_and_scripts(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            cwd = Path(folder)
            (cwd / "package.json").write_text(json.dumps({"scripts": {
                "test": "vitest run", "test:unit": "pnpm exec vitest run --reporter=verbose",
                "bare": "vitest", "watch": "vitest watch", "dev": "vitest dev",
                "compound": "vitest run && echo done", "build": "echo vitest run",
            }}), encoding="utf-8")
            for argv in (["vitest", "run"], ["vitest", "--run"], ["vitest", "--watch=false"],
                         [r"C:\project\node_modules\.bin\vitest.cmd", "run"],
                         ["npx", "--yes", "vitest", "run"], ["pnpm", "exec", "vitest", "run"],
                         ["yarn", "vitest", "run"], ["yarn", "exec", "vitest", "run"],
                         ["node", r"C:\my project\vitest.mjs", "run"], ["npm", "test"],
                         ["npm.cmd", "run", "test:unit", "--", "--globals"],
                         ["pnpm", "test"], ["pnpm", "test:unit"], ["yarn", "test:unit"]):
                with self.subTest(argv=argv):
                    self.assertTrue(adapter.detect(argv, cwd))
                    self.assertEqual(runs.adapter_for(argv, cwd), "vitest")
            for argv in ([], ["echo", "vitest", "run"], ["node", "other.mjs", "vitest", "run"],
                         ["vitest"], ["vitest", "watch"], ["vitest", "dev", "--run"],
                         ["vitest", "run", "--watch"], ["vitest", "--run=false"],
                         ["npx", "vitest", "--watch"], ["pnpm", "exec", "vitest"],
                         ["yarn", "vitest"], ["npm", "test", "--", "--watch"], ["yarn", "bare"], ["yarn", "watch"],
                         ["yarn", "dev"], ["npm", "run", "compound"], ["npm", "run", "build"]):
                with self.subTest(argv=argv):
                    self.assertFalse(adapter.detect(argv, cwd))

    def test_hook_uses_package_script_and_respects_watch(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            cwd = Path(folder)
            (cwd / "package.json").write_text('{"scripts":{"test":"vitest run"}}', encoding="utf-8")

            def rewrite(command):
                return rewrite_hook.rewrite({"tool_name": "Bash", "cwd": folder,
                                             "tool_input": {"command": command}})

            command = "npm test -- --reporter=verbose"
            wrapped = f"{python_script_command(rewrite_hook.WRAPPER)} -- {command}"
            self.assertEqual(rewrite(command), wrapped)
            self.assertEqual(rewrite(f'$env:CI="true"; {command}; exit $LASTEXITCODE'),
                             f'$env:CI="true"; {wrapped}; exit $LASTEXITCODE')
            self.assertIsNone(rewrite("npm test -- --watch"))
            self.assertIsNone(rewrite("npx vitest dev"))
            self.assertIsNone(rewrite("vitest"))


if __name__ == "__main__":
    unittest.main()
