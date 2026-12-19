#!/usr/bin/env python3
"""Build a hardened, stripped-bytecode & minified-frontend release package in dist/protected/.

What this does (100% Python stdlib):
1. Minifies web/index.html -> web/index.min.html (strips comments & excess whitespace)
2. Compiles app.py and uni_bot/*.py to optimized bytecode (.pyc, optimize=2: strips docstrings & asserts)
3. Assembles dist/protected/ containing ONLY compiled .pyc files, minified UI, and launchers (no raw .py source!)
4. Note: For maximum native x64 binary protection if distributing externally, compile with Nuitka:
       pip install nuitka && python -m nuitka --onefile --include-data-dir=web=web app.py
"""

from __future__ import annotations

from pathlib import Path
import py_compile
import re
import shutil

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
DIST_DIR = BASE_DIR / "dist" / "protected"


def minify_html(src_html: str) -> str:
    # Remove HTML comments
    out = re.sub(r"<!--.*?-->", "", src_html, flags=re.DOTALL)
    # Remove /* ... */ block comments inside CSS/JS
    out = re.sub(r"/\*.*?\*/", "", out, flags=re.DOTALL)
    # Strip leading/trailing whitespace per line while preserving JS line endings safely
    lines = []
    for line in out.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Remove full-line // comments safely (avoids touching https:// URLs)
        if stripped.startswith("//"):
            continue
        lines.append(stripped)
    return "\n".join(lines)


def build_protected_release() -> Path:
    # 1. Generate minified web/index.min.html
    src_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    min_html = minify_html(src_html)
    min_path = WEB_DIR / "index.min.html"
    min_path.write_text(min_html, encoding="utf-8")

    # 2. Assemble clean dist/protected/ with stripped optimize=2 bytecode only (zero .py source)
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    (DIST_DIR / "uni_bot").mkdir(parents=True, exist_ok=True)
    (DIST_DIR / "web").mkdir(parents=True, exist_ok=True)

    py_compile.compile(str(BASE_DIR / "app.py"), cfile=str(DIST_DIR / "app.pyc"), optimize=2, doraise=True)
    for py_file in (BASE_DIR / "uni_bot").glob("*.py"):
        target_pyc = DIST_DIR / "uni_bot" / (py_file.stem + ".pyc")
        py_compile.compile(str(py_file), cfile=str(target_pyc), optimize=2, doraise=True)

    shutil.copy2(min_path, DIST_DIR / "web" / "index.min.html")
    if (BASE_DIR / "profile.json").is_file():
        shutil.copy2(BASE_DIR / "profile.json", DIST_DIR / "profile.json")

    launcher = (
        "@echo off\r\n"
        "setlocal\r\n"
        'set "SCRIPT_DIR=%~dp0"\r\n'
        'set "PY_EXE=%LOCALAPPDATA%\\Python\\pythoncore-3.14-64\\python.exe"\r\n'
        'if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\\Python\\bin\\python.exe"\r\n'
        '"%PY_EXE%" "%SCRIPT_DIR%app.pyc" --port 8765\r\n'
        "endlocal\r\n"
    )
    (DIST_DIR / "Launch_Protected.bat").write_text(launcher, encoding="utf-8")

    print(f"Minified UI written : {min_path} ({len(min_html):,} bytes vs {len(src_html):,} bytes source)")
    print(f"Protected release   : {DIST_DIR} (stripped optimize=2 .pyc bytecode, 0 raw .py files)")
    return DIST_DIR


if __name__ == "__main__":
    build_protected_release()
