"""Windows 실행파일(FireRiskMap.exe)을 만든다. 만들 때만 PyInstaller가 필요하고, 만든 파일은 Python 없이 돈다.

    pip install pyinstaller
    python build_exe.py            →  dist/FireRiskMap.exe

.env는 실행파일에 넣지 않는다. 실행할 때 exe와 같은 폴더에 .env를 둔다.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from scripts import fire_data
from server import PUBLIC_FILES

ROOT = Path(__file__).resolve().parent


def main() -> None:
    files = {f.lstrip("/") for f in PUBLIC_FILES} | {f"data/{fire_data.FIRE_CSV_NAME}"}
    missing = [f for f in sorted(files) if not (ROOT / f).is_file()]
    if missing:
        sys.exit(f"파일이 없습니다: {missing}")
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console", "--name", "FireRiskMap"]
    for f in sorted(files):
        command += ["--add-data", f"{ROOT / f}{os.pathsep}{Path(f).parent.as_posix()}"]
    sys.exit(subprocess.run([*command, str(ROOT / "server.py")], cwd=ROOT).returncode)


if __name__ == "__main__":
    main()
