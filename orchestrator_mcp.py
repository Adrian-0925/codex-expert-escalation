"""Entry point registered in Codex config: `python orchestrator_mcp.py` (stdio MCP server)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from relay.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
