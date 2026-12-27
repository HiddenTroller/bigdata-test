"""소방청 '지역별 화재피해 현황' 오픈API(공공데이터포털 15142972)에서 2020-2023년 화재의 읍면동을 받는다.

키는 .env의 공공데이터포털 키(BLDG_HUB_API_KEY)를 쓴다. https://www.data.go.kr/data/15142972/openapi.do 에서 활용신청을 한 번 해야 한다.
강원과 전북은 이름이 바뀌기 전의 화재가 옛 이름으로만 나와서 두 이름으로 다 묻는다. 시도와 해마다 한 파일로 저장하고, 이미 받은 것은 건너뛴다.

실행: python scripts/get_emd_fires.py        →  out/읍면동/읍면동_시도_연도.json   (호출 약 350번)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlencode

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.config import api_key, mask_keys  # noqa: E402

URL = "https://apis.data.go.kr/1661000/FireDamageStatus/getOcByregionFpcnd"
SIDO = ("서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시", "울산광역시", "세종특별자치시", "경기도", "강원특별자치도", "강원도", "충청북도", "충청남도", "전북특별자치도", "전라북도", "전라남도", "경상북도", "경상남도", "제주특별자치도")
YEARS = (2020, 2021, 2022, 2023)
PAGE = 500


def ask(key: str, sido: str, year: int, page: int, url: str = URL, wait: float = 4.0) -> tuple[list[dict[str, Any]], int]:
    """(화재들, 전체 건수). 네 번까지 다시 묻고, 더 해도 소용없는 오류면 까닭을 알리고 끝낸다."""
    query = urlencode({"serviceKey": key, "pageNo": page, "numOfRows": PAGE, "resultType": "json", "startYmd": f"{year}0101", "endYmd": f"{year}1231", "sidoNm": sido})
    reason = ""
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"{url}?{query}", timeout=90) as r:
                text = r.read().decode("utf-8", "replace")
            try:
                data = json.loads(text)
            except ValueError:
                reason = text
            else:
                box = data.get("response") or data
                head, body = box.get("header") or {}, box.get("body") or {}
                if str(head.get("resultCode", "00")) in ("00", "0"):
                    items = body.get("items") or []
                    items = items.get("item", []) if isinstance(items, dict) else items
                    return (items if isinstance(items, list) else [items]), int(data.get("totalCount") or box.get("totalCount") or body.get("totalCount") or 0)
                reason = f"{head.get('resultCode')} {head.get('resultMsg')}"
        except urllib.error.HTTPError as e:
            reason = f"HTTP {e.code} " + e.read().decode("utf-8", "replace")
        except OSError as e:
            reason = f"연결 실패: {e}"
        if any(word in reason.upper() for word in ("LIMITED_NUMBER", "HTTP 429", "QUOTA")):
            sys.exit("오늘 쓸 수 있는 호출 수를 다 썼습니다. 내일 다시 실행하면 이어서 받습니다.")
        if any(word in reason.upper() for word in ("NOT_REGISTERED", "ACCESS_DENIED", "HTTP 401", "HTTP 403")):
            sys.exit("이 키로는 쓸 수 없는 자료입니다. https://www.data.go.kr/data/15142972/openapi.do 에서 활용신청을 하세요.")
        time.sleep(wait * (attempt + 1))
    sys.exit("공공데이터포털이 답하지 않습니다: " + mask_keys(reason).replace(quote(key, safe=""), "***").replace(key, "***")[:200])


def fetch(key: str, sido: str, year: int, url: str = URL, wait: float = 4.0) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        items, total = ask(key, sido, year, page, url, wait)
        rows += items
        if not items or len(rows) >= total:
            break
        page += 1
    if len(rows) != total:
        sys.exit(f"{sido} {year}년은 {total:,}건이라고 하는데 {len(rows):,}건만 왔습니다. 다시 실행하세요.")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT_DIR / "out" / "읍면동")
    args = ap.parse_args()
    key = unquote(api_key("building_hub"))  # Encoding 키를 넣어도 된다
    if not key:
        sys.exit(".env에 공공데이터포털 키(BLDG_HUB_API_KEY)가 없습니다. docs/API_발급.md를 보세요.")
    args.out.mkdir(parents=True, exist_ok=True)
    for sido in SIDO:
        for year in YEARS:
            path = args.out / f"읍면동_{sido}_{year}.json"
            if path.is_file():
                continue
            rows = fetch(key, sido, year)
            part = path.with_suffix(".part")
            part.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            part.replace(path)
            print(f"{sido} {year}년: {len(rows):,}건", flush=True)
    print(f"저장: {args.out}")


if __name__ == "__main__":
    main()
