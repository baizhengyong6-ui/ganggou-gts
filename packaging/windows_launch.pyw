"""Start the installed app with embedded Python.

python312._pth puts the interpreter in isolated mode, so PYTHONPATH is
ignored and `pythonw.exe -m ganggou` cannot see src/ganggou. This launcher
adds that directory itself. On failure it writes startup-error.log and
shows a dialog, because pythonw otherwise exits with no window.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _fail(exc: BaseException) -> None:
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        (ROOT / "startup-error.log").write_text(text, encoding="utf-8")
    except OSError:
        pass
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text[-1800:], "钢构图算无法启动", 0x00000010)
    except Exception:
        pass


def main() -> int:
    try:
        from ganggou.ui import main as gui_main

        return int(gui_main())
    except SystemExit as exc:
        code = exc.code
        if code in (0, None):
            return 0
        if isinstance(code, int):
            return code
        _fail(exc)
        return 1
    except Exception as exc:
        _fail(exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
