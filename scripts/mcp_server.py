"""Console entry point for the optional local MutaUI MCP server."""

from __future__ import annotations

import sys
from pathlib import Path

def main() -> int:
    source_root = Path(__file__).resolve().parents[1] / "src"
    if str(source_root) not in sys.path:
        sys.path.insert(0, str(source_root))
    from mutaui.mcp_server import run_stdio

    return run_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
