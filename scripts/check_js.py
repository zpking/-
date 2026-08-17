"""无 Node 环境下用 esprima（纯 Python）校验前端 JS 语法。

用法：python scripts/check_js.py
"""
import sys
from pathlib import Path

import esprima

ROOT = Path(__file__).resolve().parent.parent
TARGETS = ["web/app.js", "web/api.js"]


def main():
    failed = False
    for rel in TARGETS:
        path = ROOT / rel
        src = path.read_text(encoding="utf-8")
        try:
            esprima.parseScript(src)
            print(f"OK   {rel}")
        except Exception as exc:  # noqa: BLE001
            failed = True
            print(f"FAIL {rel}  {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
