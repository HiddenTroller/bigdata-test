"""실행파일(FireRiskMap)을 만들고, 만든 파일을 실제로 켜서 시험한다. 만드는 컴퓨터에만 PyInstaller가 필요하다.

    pip install pyinstaller
    python build_app.py             →  dist/FireRiskMap.exe  (Windows에서 돌려야 .exe가 나온다)
    python build_app.py --test-only    이미 만든 파일만 시험

시험하는 것: 파이썬이 없는 환경, 한글과 공백이 든 폴더, 이미 쓰이는 포트, exe 옆의 .env 읽기, 화면·자료·검색·보고서, 끈 뒤 남는 것.
.env는 실행파일에 넣지 않는다. exe와 같은 폴더에 두면 읽는다.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

from scripts import dataset, fire_data
from server import PUBLIC_FILES, SERVER_FILES

ROOT = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
EXE = ROOT / "dist" / ("FireRiskMap.exe" if WINDOWS else "FireRiskMap")


def build() -> None:
    files = sorted({f.lstrip("/") for f in PUBLIC_FILES} | set(SERVER_FILES) | {f"data/{name}" for name in dataset.DIGESTS})
    missing = [f for f in files if not (ROOT / f).is_file()]
    if missing:
        sys.exit(f"파일이 없습니다: {missing}\npython reproduce.py로 결과를 먼저 만드세요.")
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--console", "--noupx", "--name", "FireRiskMap"]
    for f in files:
        command += ["--add-data", f"{ROOT / f}{os.pathsep}{Path(f).parent.as_posix()}"]
    if subprocess.run([*command, str(ROOT / "server_lsh.py")], cwd=ROOT).returncode:
        sys.exit("실행파일을 만들지 못했습니다.")


def ask(url: str, body: dict[str, Any] | None = None) -> bytes:
    req = urllib.request.Request(url, json.dumps(body).encode() if body else None, {"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def clean_environment(temp: Path) -> dict[str, str]:
    """파이썬도 API 키도 없는 컴퓨터처럼 만든 환경변수."""
    if not WINDOWS:
        return {"PATH": "/nonexistent", "HOME": str(temp), "TMPDIR": str(temp), "LANG": "C.UTF-8"}
    root = os.environ["SystemRoot"]
    keep = ("SystemRoot", "SystemDrive", "ComSpec", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "ProgramData", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
    return {**{k: os.environ[k] for k in keep if k in os.environ}, "PATH": f"{root}\\System32;{root}", "TEMP": str(temp), "TMP": str(temp)}


def hold_port(sock: socket.socket) -> int:
    """포트 하나를 차지하고 번호를 돌려준다. 운영체제가 연결할 때 잠깐 빌려 쓰는 번호대(32768 이상)는 시험이 헷갈릴 수 있어 피한다."""
    for port in range(18000, 19000, 20):
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            continue
        sock.listen()
        return port
    sys.exit("시험에 쓸 빈 포트가 없습니다.")


def test(exe: Path) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        folder, temp = Path(tmp) / "화재 위험도 지도 (시험)", Path(tmp) / "임시"
        folder.mkdir()
        temp.mkdir()
        app = folder / exe.name
        shutil.copy2(exe, app)
        (folder / ".env").write_text("VWORLD_API_KEY=시험용-실제-키-아님\nUPSTAGE_API_KEY=your_upstage_api_key_here\n", encoding="utf-8")
        with socket.socket() as busy:  # 이 포트는 다른 프로그램이 쓰고 있다
            taken = hold_port(busy)
            log = open(Path(tmp) / "log.txt", "w+", encoding="utf-8", errors="replace")
            started = time.perf_counter()
            process = subprocess.Popen(
                [str(app), "--port", str(taken), "--no-browser"], cwd=tmp, env=clean_environment(temp), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
            )
            try:
                base = None
                while base is None:
                    if process.poll() is not None or time.perf_counter() - started > 120:
                        log.seek(0)
                        sys.exit(f"실행파일이 켜지지 않았습니다.\n{log.read()}")
                    time.sleep(0.3)
                    for port in range(taken + 1, taken + 11):
                        try:
                            status = json.loads(ask(f"http://127.0.0.1:{port}/api/status"))
                            base = f"http://127.0.0.1:{port}"
                            break
                        except (OSError, ValueError):
                            continue
                print(f"  켜지는 데 {time.perf_counter() - started:.1f}초, 쓰던 포트 {taken}을 피해 {base}")
                assert status["keys"] == {"vworld": True, "building_hub": False, "solar": False}, f".env를 잘못 읽음: {status}"
                for path in PUBLIC_FILES:
                    assert ask(base + path) == (ROOT / path.lstrip("/")).read_bytes(), f"{path} 내용이 다름"
                shown = [f["properties"] for f in json.loads(ask(base + "/api/demo"))["buildings"]["features"]]
                assert len(shown) == 35 and sum(b["annual"] is not None for b in shown) == 33, "가상 건물의 1년 위험이 계산되지 않음"
                known = {k: shown[0][k] for k in ("static_basket", "use_class", "sido", "floors", "total_area_m2", "built_year")}
                filled = json.loads(ask(base + "/api/attributes", {**known, "static_basket": [i for i in known["static_basket"] if not i.startswith("구조(기둥벽)")], "given": {"structure": "철골조"}}))
                assert filled["filled"] == ["구조"] and filled["annual"]["fires"] > 0
                n_fires = fire_data.load_json("pcy_rules.json")["metadata"]["n_fires"]
                found = json.loads(ask(base + "/api/fires/similar", {"static_basket": ["장소대:운수자동차시설", "장소중:운수시설"], "env_items": []}))
                assert found["stats"]["indexed_fires"] == n_fires and len(found["similar_cases"]) == 3
                reply = json.loads(ask(base + "/api/ai/checklist", {"target": "prop", "building": {"static_basket": ["장소중:운수시설"], "usage": "운수시설"}, "result": {"score": 50, "grade": "C"}}))
                assert reply["source"] == "basic"
                print("  화면·자료·검색·보고서·1년 위험·기본 체크리스트 정상")
            finally:
                process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGTERM)
                try:
                    code = process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    sys.exit("끄라는 신호를 보냈는데 꺼지지 않았습니다.")
                log.close()
        left = [p.name for p in temp.iterdir()]
        assert not left, f"끈 뒤 임시 파일이 남음: {left}"
        with socket.socket() as again:  # 듣고 있는 프로그램이 남아 있으면 실패한다
            if not WINDOWS:  # 리눅스는 방금 끝난 연결의 흔적 때문에 막을 수 있어 그것만 무시한다
                again.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            again.bind(("127.0.0.1", int(base.rsplit(":", 1)[1])))
        print(f"  끄면 포트와 임시 파일이 모두 정리됨 (종료 코드 {code})")
    print(f"실행파일 시험 통과: {exe} ({exe.stat().st_size / 1e6:.0f}MB)")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test-only", action="store_true")
    if not ap.parse_args().test_only:
        build()
    test(EXE)


if __name__ == "__main__":
    main()
