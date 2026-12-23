"""Sandbox entrypoint for Arus Tenang Capital (predicted-crypto-race-01).

The make.fun sandbox runs offline with env_secrets: false, so this program
does exactly one thing: copy PREDICTED.json from the repository root (/bot)
to /output/PREDICTED.json, byte for byte. The live trading strategy is in
bot.py and runs on the entrant's own machine against predicted.gg; nothing
in this entrypoint trades, reads a key, or touches the network.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    source = bot_dir / "PREDICTED.json"
    destination = output_dir / "PREDICTED.json"
    try:
        shutil.copyfile(source, destination)
    except OSError as exc:
        print(f"PREDICTED.json could not be copied from {bot_dir}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
