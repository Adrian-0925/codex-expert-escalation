"""Run wrapper: `python -X utf8 orchestrator_run.py [--step NAME] -- <command ...>` (see relay/run_cli.py)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from relay.run_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
