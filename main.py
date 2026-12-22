"""Sandbox entrypoint for the predicted-crypto-race-01 entry.

The grader runs this file offline. Its only job is to copy the committed
PREDICTED.json bind receipt next to it into /output/PREDICTED.json,
byte for byte, so the house can verify the bind and read the signed
window snapshot from predicted.gg.
"""

import os
import shutil
import sys


def source_path():
    """Locate PREDICTED.json beside this file, or under /bot in the sandbox."""
    here = os.path.dirname(os.path.abspath(__file__))
    beside = os.path.join(here, "PREDICTED.json")
    if os.path.exists(beside):
        return beside
    return "/bot/PREDICTED.json"


def main():
    src = source_path()
    out_dir = "/output" if os.path.isdir("/output") else os.path.join(os.getcwd(), "output")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "PREDICTED.json")
    shutil.copyfile(src, dst)
    print(f"copied {src} -> {dst} ({os.path.getsize(dst)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
