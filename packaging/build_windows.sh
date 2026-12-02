#!/usr/bin/env bash
# 在 Linux 上组装 Windows x64 安装包。
# 安装包内是 Windows 嵌入式 Python 3.12 和 win_amd64 轮子，需在 Windows 上安装后运行。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$ROOT/release/win-stage"
WHEELS="$ROOT/release/wheels-win"
APP="$STAGE/app"
PYVER="3.12.7"
EMBED_URL="https://www.python.org/ftp/python/${PYVER}/python-${PYVER}-embed-amd64.zip"
EMBED_ZIP="$STAGE/python-${PYVER}-embed-amd64.zip"

mkdir -p "$STAGE" "$WHEELS" "$ROOT/release"
if [[ ! -f "$EMBED_ZIP" ]]; then
  curl -fsSL -o "$EMBED_ZIP" "$EMBED_URL"
fi

rm -rf "$APP"
mkdir -p "$APP/python" "$APP/src"
unzip -q -o "$EMBED_ZIP" -d "$APP/python"

# 嵌入式 Python 只要存在 python312._pth 就进入隔离模式：忽略 PYTHONPATH。
# 源码在安装目录的 src\ 下，必须把相对 python.exe 的 ..\src 写进 ._pth，
# 否则 pythonw.exe -m ganggou 会因找不到模块直接退出，窗口不会出现。
PTH="$(echo "$APP/python"/python*._pth)"
APP="$APP" PTH="$PTH" python3 - <<'PY'
import os
from pathlib import Path
text = "python312.zip\n.\nLib\\site-packages\n..\\src\nimport site\n"
Path(os.environ["PTH"]).write_bytes(text.replace("\n", "\r\n").encode("ascii"))
PY

if [[ -x "$ROOT/.venv/bin/pip" ]]; then
  PIP=("$ROOT/.venv/bin/pip")
else
  PIP=(python3 -m pip)
fi
# 二进制轮子必须是 win_amd64。纯 Python 轮子单独下载，避免把 Linux 的 .so 打进安装包。
rm -f "$WHEELS"/*manylinux* "$WHEELS"/*linux* || true
"${PIP[@]}" download -d "$WHEELS" \
  --python-version 312 --implementation cp --abi cp312 \
  --platform win_amd64 --only-binary=:all: \
  PySide6-Essentials shiboken6 numpy pillow fonttools charset-normalizer ezdxf
"${PIP[@]}" download -d "$WHEELS" --only-binary=:all: --platform any \
  reportlab pypdf pyparsing typing_extensions || \
"${PIP[@]}" download -d "$WHEELS" reportlab pypdf pyparsing typing_extensions

SITE="$APP/python/Lib/site-packages"
mkdir -p "$SITE"
for whl in "$WHEELS"/*.whl; do
  case "$whl" in
    *manylinux*|*linux*) echo "跳过 Linux 轮子: $whl"; continue ;;
  esac
  unzip -q -o "$whl" -d "$SITE"
done
# 去掉 pip 带下来的 dist-info 以外的测试和大缓存
find "$SITE" -type d -name "__pycache__" -prune -exec rm -rf {} +

cp -a "$ROOT/src/ganggou" "$APP/src/ganggou"
find "$APP/src" -type d -name "__pycache__" -prune -exec rm -rf {} +
cp "$ROOT/packaging/windows_launch.pyw" "$APP/launch.pyw"

# cmd.exe 需要 CRLF。桌面快捷方式指向这个 bat；pythonw 没有控制台，
# 启动失败时由 launch.pyw 弹出对话框。
APP="$APP" python3 - <<'PY'
import os
from pathlib import Path
app = Path(os.environ["APP"])

def write_bat(name: str, text: str) -> None:
    body = text.strip("\n").replace("\n", "\r\n") + "\r\n"
    (app / name).write_bytes(body.encode("ascii"))

write_bat(
    "启动钢构图算.bat",
    r"""
@echo off
cd /d "%~dp0"
set "PYTHONUTF8=1"
start "" "%~dp0python\pythonw.exe" "%~dp0launch.pyw"
""",
)
write_bat(
    "钢构图算-控制台.bat",
    r"""
@echo off
cd /d "%~dp0"
set "PYTHONUTF8=1"
"%~dp0python\python.exe" -m ganggou.cli self-check
echo.
pause
""",
)
PY

cp "$ROOT/README.md" "$APP/使用说明.md"
cp "$ROOT/CHANGELOG.md" "$APP/更新记录.md"

# 确认关键文件是 Windows PE
file "$APP/python/python.exe" | grep -q "PE32+"
test -d "$SITE/PySide6"
test -d "$SITE/ezdxf"
test -f "$APP/src/ganggou/__main__.py"
test -f "$APP/launch.pyw"
grep -q '\\src' "$PTH"
# 批处理必须是 CRLF，否则部分 Windows 上 cmd 不执行最后一条命令。
grep -q $'\r' "$APP/启动钢构图算.bat"

cd "$ROOT/packaging"
makensis -INPUTCHARSET UTF8 gts.nsi
echo "安装包已写出：$ROOT/release/钢构图算-GTS-0.1.1-win64-setup.exe"
ls -lh "$ROOT/release/钢构图算-GTS-0.1.1-win64-setup.exe"
