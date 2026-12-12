"""Render/Docker entrypoint for relay/scripts/mock_world.py that reads $PORT."""

from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path


def main() -> None:
    port = os.environ.get("PORT", "9210")
    script = Path(__file__).resolve().parents[1] / "scripts" / "mock_world.py"
    sys.argv = [str(script), "--port", str(port)]
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
