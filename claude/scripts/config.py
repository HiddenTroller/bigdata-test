"""API 키 읽기. 시스템 환경변수가 먼저이고, 없으면 실행 파일 옆(또는 프로젝트 폴더)의 .env를 본다."""

from __future__ import annotations

import os
import sys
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
