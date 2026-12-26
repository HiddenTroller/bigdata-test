"""API 키 읽기. 시스템 환경변수가 먼저이고, 없으면 실행 파일 옆(또는 프로젝트 폴더)의 .env를 본다."""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

ROOT_DIR = Path(__file__).resolve().parent.parent

# 이름 → 이 순서로 찾는다. 뒤쪽은 예전 문서에 적혀 있던 이름이다.
KEY_NAMES: dict[str, tuple[str, ...]] = {
    "vworld": ("VWORLD_API_KEY",),
    "building_hub": ("BLDG_HUB_API_KEY", "DATA_GO_KR_API_KEY", "FIRE_API_KEY"),
    "solar": ("UPSTAGE_API_KEY",),
}


def env_file_path() -> Path | None:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates = [exe_dir / ".env", Path.cwd() / ".env"]
    else:
        candidates = [ROOT_DIR / ".env", Path.cwd() / ".env"]
    return next((p for p in candidates if p.is_file()), None)


def read_env_file() -> dict[str, str]:
    path = env_file_path()
    values: dict[str, str] = {}
    if path is None:
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip("\"'")
    return values


def _usable(value: str | None) -> str:
    """.env.example을 복사만 하고 채우지 않은 값은 키가 아니다."""
    v = (value or "").strip()
    return "" if v.startswith("your_") or v.startswith("여기에") else v


def setting(name: str, default: str = "") -> str:
    return _usable(os.environ.get(name)) or _usable(read_env_file().get(name)) or default


def api_key(service: str) -> str:
    for name in KEY_NAMES[service]:
        value = setting(name)
        if value:
            return value
    return ""


def mask_keys(text: str) -> str:
    """오류 글에 키가 섞여 나가지 않게 지운다."""
    for service in KEY_NAMES:
        key = api_key(service)
        if key:
            text = text.replace(key, "***").replace(quote(key, safe=""), "***")
    return text


# ───────────── 요청 제한 ─────────────
# 하루 한도를 넘었다는 답을 받으면 한동안 새 요청을 보내지 않는다. 같은 실패를 되풀이해 한도만 더 쓰는 일을 막는다.
PAUSE_SECONDS = 600
_PAUSED: dict[str, tuple[float, str]] = {}
_PAUSE_LOCK = threading.Lock()


def pause(service: str, reason: str) -> None:
    with _PAUSE_LOCK:
        _PAUSED[service] = (time.monotonic() + PAUSE_SECONDS, reason)


def check_pause(service: str) -> None:
    with _PAUSE_LOCK:
        until, reason = _PAUSED.get(service, (0.0, ""))
    if time.monotonic() < until:
        raise RuntimeError(f"{reason} (요청을 {PAUSE_SECONDS // 60}분 동안 쉬는 중입니다)")
