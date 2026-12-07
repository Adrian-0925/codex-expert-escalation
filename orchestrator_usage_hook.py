"""Entry point for the optional PostModelRequest usage hook (see scripts/hooks_tool.py)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from relay.usage_hook import main  # noqa: E402

if __name__ == "__main__":
    main()
