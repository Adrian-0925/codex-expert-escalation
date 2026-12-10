import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from relay.codex_cli import python_script_command  # noqa: E402
from relay import jest_adapter as adapter
from relay import rewrite_hook, run_cli, runs

ROOT = Path(__file__).resolve().parents[1]

# Captured from Jest 30.5.2. Local paths are shortened and the default fixture
# has its ANSI formatting removed.
PASS = r"""PASS ./tiny.test.js

Test Suites: 1 passed, 1 total
Tests:       1 passed, 1 total
Snapshots:   0 total
Time:        0.727 s
Ran all test suites matching tiny.test.js.
"""

COLOUR = (
    '\x1b[0m\x1b[7m\x1b[1m\x1b[32m PASS \x1b[39m\x1b[22m\x1b[27m\x1b[0m \x1b[2m./\x1b[22m\x1b[1mtiny.test.js\x1b[22m\n'
    '  \x1b[32m√\x1b[39m \x1b[2mtiny addition (4 ms)\x1b[22m\n'
    '\n'
    '\x1b[1mTest Suites: \x1b[22m\x1b[1m\x1b[32m1 passed\x1b[39m\x1b[22m, 1 total\n'
    '\x1b[1mTests:       \x1b[22m\x1b[1m\x1b[32m1 passed\x1b[39m\x1b[22m, 1 total\n'
    '\x1b[1mSnapshots:   \x1b[22m0 total\n'
    '\x1b[1mTime:\x1b[22m        0.581 s, estimated 1 s\n'
    '\x1b[2mRan all test suites\x1b[22m\x1b[2m matching \x1b[22mtiny.test.js\x1b[2m.\x1b[22m\n'
)

MIXED = r"""FAIL ./one.test.js
  ● outer › inner › case 1

    expect(received).toEqual(expected) // deep equality

    - Expected  - 1
    + Received  + 1

      Object {
    -   "n": 0,
    +   "n": 1,
      }

      1 | describe('outer', () => {
      2 |   describe('inner', () => {
    > 3 |     test.each([1, 2])('case %i', n => expect({n}).toEqual({n: 0}))
        |                                                   ^
      4 |     test('passes here', () => expect(true).toBe(true))
      5 |     test.skip('skipped here', () => {})
      6 |     test.todo('todo here')

      at toEqual (one.test.js:3:51)

  ● outer › inner › case 2

    expect(received).toEqual(expected) // deep equality

    - Expected  - 1
    + Received  + 1

      Object {
    -   "n": 0,
    +   "n": 2,
      }

      1 | describe('outer', () => {
      2 |   describe('inner', () => {
    > 3 |     test.each([1, 2])('case %i', n => expect({n}).toEqual({n: 0}))
        |                                                   ^
      4 |     test('passes here', () => expect(true).toBe(true))
      5 |     test.skip('skipped here', () => {})
      6 |     test.todo('todo here')

      at toEqual (one.test.js:3:51)

FAIL ./broken.test.js
  ● Test suite failed to run

    Cannot find module './missing-module' from 'broken.test.js'

    > 1 | require('./missing-module')
        | ^
      2 | test('never runs', () => {})
      3 |

      at Resolver._throwModNotFoundError (node_modules/jest-resolve/build/index.js:1031:11)
      at Object.require (broken.test.js:1:1)

PASS ./pass.test.js

Test Suites: 2 failed, 1 skipped, 1 passed, 3 of 4 total
Tests:       2 failed, 2 skipped, 1 todo, 37 passed, 42 total
Snapshots:   0 total
Time:        0.64 s, estimated 1 s
Ran all test suites.
"""

VERBOSE = (
    'FAIL ./one.test.js\n'
    '  outer\n'
    '    inner\n'
    '      × case 1 (6 ms)\n'
    '      × case 2 (1 ms)\n'
    '      √ passes here\n'
    '      ○ skipped skipped here\n'
    '      ✎ todo todo here\n'
    '\n'
    '  ● outer › inner › case 1\n'
    '\n'
    '    expect(received).toEqual(expected) // deep equality\n'
    '\n'
    '    - Expected  - 1\n'
    '    + Received  + 1\n'
    '\n'
    '      Object {\n'
    '    -   "n": 0,\n'
    '    +   "n": 1,\n'
    '      }\n'
    '\n'
    "    \x1b[0m \x1b[90m 1 |\x1b[39m describe(\x1b[32m'outer'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m {\n"
    "     \x1b[90m 2 |\x1b[39m   describe(\x1b[32m'inner'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m {\n"
    "    \x1b[31m\x1b[1m>\x1b[22m\x1b[39m\x1b[90m 3 |\x1b[39m     test\x1b[33m.\x1b[39meach([\x1b[35m1\x1b[39m\x1b[33m,\x1b[39m \x1b[35m2\x1b[39m])(\x1b[32m'case %i'\x1b[39m\x1b[33m,\x1b[39m n \x1b[33m=>\x1b[39m expect({n})\x1b[33m.\x1b[39mtoEqual({n\x1b[33m:\x1b[39m \x1b[35m0\x1b[39m}))\n"
    '     \x1b[90m   |\x1b[39m                                                   \x1b[31m\x1b[1m^\x1b[22m\x1b[39m\n'
    "     \x1b[90m 4 |\x1b[39m     test(\x1b[32m'passes here'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m expect(\x1b[36mtrue\x1b[39m)\x1b[33m.\x1b[39mtoBe(\x1b[36mtrue\x1b[39m))\n"
    "     \x1b[90m 5 |\x1b[39m     test\x1b[33m.\x1b[39mskip(\x1b[32m'skipped here'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m {})\n"
    "     \x1b[90m 6 |\x1b[39m     test\x1b[33m.\x1b[39mtodo(\x1b[32m'todo here'\x1b[39m)\x1b[0m\n"
    '\n'
    '      at toEqual (one.test.js:3:51)\n'
    '\n'
    '  ● outer › inner › case 2\n'
    '\n'
    '    expect(received).toEqual(expected) // deep equality\n'
    '\n'
    '    - Expected  - 1\n'
    '    + Received  + 1\n'
    '\n'
    '      Object {\n'
    '    -   "n": 0,\n'
    '    +   "n": 2,\n'
    '      }\n'
    '\n'
    "    \x1b[0m \x1b[90m 1 |\x1b[39m describe(\x1b[32m'outer'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m {\n"
    "     \x1b[90m 2 |\x1b[39m   describe(\x1b[32m'inner'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m {\n"
    "    \x1b[31m\x1b[1m>\x1b[22m\x1b[39m\x1b[90m 3 |\x1b[39m     test\x1b[33m.\x1b[39meach([\x1b[35m1\x1b[39m\x1b[33m,\x1b[39m \x1b[35m2\x1b[39m])(\x1b[32m'case %i'\x1b[39m\x1b[33m,\x1b[39m n \x1b[33m=>\x1b[39m expect({n})\x1b[33m.\x1b[39mtoEqual({n\x1b[33m:\x1b[39m \x1b[35m0\x1b[39m}))\n"
    '     \x1b[90m   |\x1b[39m                                                   \x1b[31m\x1b[1m^\x1b[22m\x1b[39m\n'
    "     \x1b[90m 4 |\x1b[39m     test(\x1b[32m'passes here'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m expect(\x1b[36mtrue\x1b[39m)\x1b[33m.\x1b[39mtoBe(\x1b[36mtrue\x1b[39m))\n"
    "     \x1b[90m 5 |\x1b[39m     test\x1b[33m.\x1b[39mskip(\x1b[32m'skipped here'\x1b[39m\x1b[33m,\x1b[39m () \x1b[33m=>\x1b[39m {})\n"
    "     \x1b[90m 6 |\x1b[39m     test\x1b[33m.\x1b[39mtodo(\x1b[32m'todo here'\x1b[39m)\x1b[0m\n"
    '\n'
    '      at toEqual (one.test.js:3:51)\n'
    '\n'
    'Test Suites: 1 failed, 1 total\n'
    'Tests:       2 failed, 1 skipped, 1 todo, 1 passed, 5 total\n'
    'Snapshots:   0 total\n'
    'Time:        0.724 s, estimated 1 s\n'
    'Ran all test suites matching one.test.js.\n'
)

SKIPPED = r"""Test Suites: 1 skipped, 0 of 1 total
Tests:       1 skipped, 1 total
Snapshots:   0 total
Time:        0.371 s
Ran all test suites matching skip.test.js.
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
        self.assertNotIn("PASS", "\n".join(parsed["other_output"]))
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
        self.assertEqual(verbose["passed_test_ids"], ["one.test.js::outer › inner › passes here"])
        self.assertEqual([item["reason"] for item in verbose["skipped_detail"]], ["", "todo"])
        ids = [f"one.test.js::outer › inner › case {i}" for i in (1, 2)]
        self.assertEqual([f["test_id"] for f in default["failures_detail"]], ids + ["broken.test.js"])
        self.assertEqual([f["test_id"] for f in verbose["failures_detail"]], ids)
        for block, i in zip(default["failures_detail"], (1, 2)):
            self.assertIn("    - Expected  - 1", block["text"])
            self.assertIn(f'    +   "n": {i}', block["text"])
            self.assertIn("at toEqual (one.test.js:3:51)", block["text"])
        error = default["failures_detail"][-1]
        self.assertEqual(error["kind"], "ERROR")
        self.assertIn("Cannot find module './missing-module'", error["text"])
        self.assertIn("at Object.require (broken.test.js:1:1)", error["text"])
        self.assertIn("Snapshots:   0 total", default["summary_line"])

    def test_skipped_and_failed_exit(self):
        skipped = self.parse(SKIPPED, 0)
        self.assertEqual((skipped["ran"], skipped["passed"], skipped["skipped"]), (1, 0, 1))
        self.assertEqual(self.parse(PASS, 1)["status"], "failed_exit_code")

    def test_snapshot_activity_and_agent_reporter(self):
        fixture = """PASS ./snap.test.js
 › 1 snapshot written.

Snapshot Summary
 › 1 snapshot written from 1 test suite.

Test Suites: 1 passed, 1 total
Tests:       1 passed, 1 total
Snapshots:   1 written, 1 total
Time:        0.752 s
Ran all test suites matching snap.test.js.
"""
        parsed = self.parse(fixture, 0)
        self.assertIn("Snapshots:   1 written, 1 total", parsed["summary_line"])
        self.assertIn("Snapshot Summary", parsed["other_output"])
        agent = self.parse(MIXED.replace("PASS ./pass.test.js\n", ""), 1)
        self.assertEqual((agent["passed"], agent["errors"]), (37, 1))

    def test_unreconciled_output_is_refused(self):
        for fixture, code in (
            (MIXED, 0),
            (MIXED + MIXED, 1),
            (MIXED.replace("3 of 4 total", "4 of 4 total"), 1),
            (MIXED.replace("2 failed, 2 skipped", "3 failed, 2 skipped").replace("42 total", "43 total"), 1),
            (MIXED.replace("Snapshots:   0 total", "Snapshots:   1 passed, 2 total"), 1),
            (MIXED.replace("  ● Test suite failed to run", "  unknown reporter"), 1),
            (MIXED.replace("PASS ./pass.test.js", "PASS ./pass.test.js\nPASS ./extra.test.js"), 1),
            (VERBOSE.replace("× case 1", "× another case"), 1),
            (VERBOSE.split("Snapshots:")[0], 1),
            ("Watch Usage: Press w to show more.\n" + PASS, 0),
        ):
            with self.subTest(tail=fixture[-110:]):
                self.assertEqual(set(adapter.parse(fixture, code)), {"ok", "why"})


class DetectTests(unittest.TestCase):
    def test_launchers_and_scripts(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            cwd = Path(folder)
            (cwd / "package.json").write_text(json.dumps({"scripts": {
                "test": "jest", "test:unit": "npx jest --verbose", "watch": "jest --watchAll",
                "compound": "jest && echo done", "build": "echo jest",
            }}), encoding="utf-8")
            for argv in (["jest"], ["npx", "--no-install", "jest", "--verbose"],
                         [r"C:\project\node_modules\.bin\jest.cmd"], ["pnpm", "exec", "jest"],
                         ["yarn", "jest"], ["yarn", "exec", "jest"], ["node", r"C:\my project\jest.js"],
                         ["npm", "test"], ["npm.cmd", "run", "test:unit", "--", "--runInBand"],
                         ["pnpm", "test"], ["yarn", "test:unit"], ["jest", "--watchAll=false"]):
                with self.subTest(argv=argv):
                    self.assertTrue(adapter.detect(argv, cwd))
                    self.assertEqual(runs.adapter_for(argv, cwd), "jest")
            for argv in ([], ["echo", "jest"], ["node", "other.js", "jest"], ["jest", "--watch"],
                         ["npx", "jest", "--watchAll=true"], ["pnpm", "exec", "jest", "--watchAll"],
                         ["yarn", "watch"], ["yarn", "run", "test", "--watch"],
                         ["npm", "test", "--", "--watch"], ["npm", "run", "compound"], ["npm", "run", "build"]):
                with self.subTest(argv=argv):
                    self.assertFalse(adapter.detect(argv, cwd))

    def test_hook_wraps_one_shot_and_leaves_watch_alone(self):
        def rewrite(command):
            return rewrite_hook.rewrite({"tool_name": "Bash", "cwd": str(ROOT), "tool_input": {"command": command}})

        command = 'node "D:/some path/node_modules/jest/bin/jest.js" --verbose'
        wrapped = f"{python_script_command(rewrite_hook.WRAPPER)} -- {command}"
        self.assertEqual(rewrite(f"{command}; exit $LASTEXITCODE"), f"{wrapped}; exit $LASTEXITCODE")
        self.assertIsNone(rewrite("npx jest --watchAll"))
        self.assertIsNone(rewrite("jest | more"))


class RunWrapperTests(unittest.TestCase):
    def test_wrapper_runs_fixture_logs_and_tracks_issues(self):
        with tempfile.TemporaryDirectory(prefix="jest-wrapper-", dir=ROOT) as folder:
            cwd = Path(folder)
            raw = VERBOSE.replace("\n", "\r\n").encode()
            fixture = cwd / "fixture.txt"
            fixture.write_bytes(raw)
            # Substitute only executable resolution so CI needs neither Node nor Jest.
            # The wrapper still detects Jest, launches a subprocess and handles its real exit code.
            emitter = [sys.executable, "-c",
                       "import sys; from pathlib import Path; "
                       "sys.stdout.buffer.write(Path(sys.argv[1]).read_bytes()); sys.exit(1)",
                       str(fixture)]
            output = io.StringIO()
            with (patch("relay.run_cli.Path.cwd", return_value=cwd),
                  patch("relay.runs.resolve", return_value=emitter), redirect_stdout(output)):
                code = run_cli.main(["--workspace", folder, "--", "jest", "--verbose"])
            self.assertEqual(code, 1)
            shown = output.getvalue()
            self.assertIn("ran 5, passed 1, failures 2, errors 0", shown)
            self.assertIn("issues: new I1, I2", shown)
            self.assertNotIn("√ passes here", shown)
            rdir, = (cwd / ".relay" / "runs").iterdir()
            self.assertEqual((rdir / "raw.log").read_bytes(), raw)
            meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["adapter"], "jest")
            self.assertLess(meta["shown_bytes"], meta["raw_bytes"])
            stored = json.loads((cwd / ".relay" / "issues.json").read_text(encoding="utf-8"))
            self.assertEqual({issue["key"] for issue in stored["issues"].values()},
                             {f"test:FAIL:one.test.js::outer › inner › case {i}" for i in (1, 2)})


if __name__ == "__main__":
    unittest.main()
