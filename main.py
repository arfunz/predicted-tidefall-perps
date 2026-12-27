"""Offline sandbox entrypoint for predicted-perps-week-01 (Python 3.13).

The make.fun grading sandbox has no network and no secrets; it only needs
PREDICTED.json (the bind-by-receipt file for the tidefall-perps agent)
copied to the output directory, byte-identical on both verification runs.
Live trading happens outside the sandbox via bot.py on the entrant's own
machine. Paths resolve from this file / the standard sandbox locations,
never from the caller's working directory.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def find_predicted() -> Path:
    candidates = [
        Path(os.environ["MAKEFUN_BOT_DIR"]) / "PREDICTED.json"
        if os.environ.get("MAKEFUN_BOT_DIR") else None,
        Path("/bot/PREDICTED.json"),
        Path(__file__).resolve().parent / "PREDICTED.json",
    ]
    for cand in candidates:
        if cand is not None and cand.is_file():
            return cand
    raise FileNotFoundError("PREDICTED.json not found beside main.py or in /bot")


def main() -> int:
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        src = find_predicted()
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    shutil.copyfile(src, output_dir / "PREDICTED.json")
    print(f"copied {src} -> {output_dir / 'PREDICTED.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
