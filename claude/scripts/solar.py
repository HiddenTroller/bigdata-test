"""Upstage Solar 호출: 규칙 감사(fire_pipeline.py)와 건물별 예방 체크리스트(server.py)가 함께 쓴다."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

from scripts import config
from scripts.similar_fire_lsh import MIN_ALIKE

API_URL = "https://api.upstage.ai/v1/chat/completions"
DEFAULT_MODELS = ("solar-pro4", "solar-pro3", "solar-pro2", "solar-mini-4-5")
PRIORITIES = ("긴급", "중요", "권장")


class SolarError(RuntimeError):
    pass


class SolarKeyMissing(SolarError):
    pass


def chat(system: str, user: str, *, model: str = "", temperature: float = 0.2, timeout: int = 60) -> tuple[str, str]:
    """(답변, 쓴 모델). 모델 이름이 거절되면 다음 모델로 넘어간다."""
    key = config.api_key("solar")
    if not key:
        raise SolarKeyMissing("Upstage 키(UPSTAGE_API_KEY)가 없습니다. .env 파일을 확인하세요.")
    chosen = model or config.setting("UPSTAGE_MODEL")
    models = list(dict.fromkeys([m for m in (chosen, *DEFAULT_MODELS) if m]))
    last = ""
    for name in models:
        body = {
            "model": name,
            "temperature": temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        req = urllib.request.Request(
            API_URL,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "FireRiskMap/2.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"], name
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
            if exc.code in (400, 404) and "model" in last.lower():
                continue
            raise SolarError(config.mask_keys(f"Solar 호출 실패 {last}")) from exc
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as exc:
            raise SolarError(config.mask_keys(f"Solar 호출 실패: {exc}")) from exc
    raise SolarError(config.mask_keys(f"쓸 수 있는 Solar 모델이 없습니다. {last}"))


def extract_json(text: str) -> dict[str, Any]:
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    body = fenced.group(1) if fenced else text[text.find("{") : text.rfind("}") + 1]
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise SolarError("Solar 답변이 약속한 JSON 형식이 아닙니다.") from exc
    if not isinstance(data, dict):
        raise SolarError("Solar 답변이 약속한 JSON 형식이 아닙니다.")
    return data


CHECKLIST_SYSTEM = (
    "당신은 소방안전 점검 안내문을 쓰는 도우미입니다. 사용자가 준 자료에 있는 사실과 숫자만 쓰고, "
    "'미확인'으로 적힌 속성은 추측하지 마세요. 항상 JSON 객체 하나만 출력합니다."
)


def _show(value: Any, unit: str = "") -> str:
    return f"{value}{unit}" if value not in (None, "", []) else "미확인"


def _dicts(value: Any, limit: int) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)][:limit] if isinstance(value, list) else []


def _strings(value: Any, limit: int = 10) -> list[str]:
    return [str(v)[:80] for v in value][:limit] if isinstance(value, list) else []


def checklist_prompt(payload: dict[str, Any]) -> str:
    def section(name: str) -> dict[str, Any]:
        v = payload.get(name)
        return v if isinstance(v, dict) else {}

    b, ev, env = section("building"), section("evaluation"), section("environment")
    casualty = ev.get("mode") == "casualty"
    target = "인명피해(사상자 발생)" if casualty else "대형 재산피해(건축물 화재 피해액 상위 5%)"
    rules = [
        f"{i}) {' + '.join(_strings(r.get('items')))}: 과거 화재 {_show(r.get('total_fires'))}건 중 {_show(r.get('count'))}건이 {target}, "
        f"평균의 {_show(r.get('lift'))}배 (가장 많은 발화요인: {_show(r.get('top_cause'))})"
        for i, r in enumerate(_dicts(payload.get("matched_rules"), 3), 1)
    ]
    cases = [
        f"{i}) [{'같은 지역' if c.get('is_same_region') else '다른 지역'}] {_show(c.get('date'))} {_show(c.get('region'))} · {_show(c.get('place'))} · "
        f"{_show(c.get('structure'))} · 원인 {_show(c.get('cause'))} · {_show(c.get('property_display'))} · {_show(c.get('casualties'))}"
        for i, c in enumerate(_dicts(payload.get("similar_cases"), 4), 1)
    ]
    alike = section("alike")
    causes = [f"{_show(c.get('cause'))} {round(100 * c['share'])}%" for c in _dicts(alike.get("causes"), 4) if isinstance(c.get("share"), (int, float))]
    count = alike.get("n")
    share = f"조건이 비슷한 화재 {count:,}건 전체의 발화요인: {', '.join(causes)}\n" if isinstance(count, int) and count >= MIN_ALIKE and causes else ""
    return f"""아래 자료만 근거로 건물 관리자가 바로 할 수 있는 화재 예방 안내를 써 주세요.

[건물] (건축물대장·공간정보에서 확인된 값)
- 이름: {_show(b.get('name'))} / 주소: {_show(b.get('address'))}
- 용도: {_show(b.get('usage'))} (세부: {_show(b.get('usage_detail'))})
- 구조: {_show(b.get('structure'))} / 지붕: {_show(b.get('roof'))}
- 사용승인: {_show(b.get('built_year'), '년')} / 지상 {_show(b.get('floors'), '층')} / 연면적 {_show(b.get('total_area_m2'), '㎡')}
- 20m 안의 다른 건물: {_show(b.get('neighbor_count_20m'), '동')} / 불을 쓰는 업소: {_show(', '.join(_strings(b.get('fire_poi_types'))))}
- 가장 가까운 소방서·안전센터(직선거리): {_show(b.get('nearest_fire_station'))} {_show(b.get('dist_fire_station_m'), 'm')}

[지금 조건] {', '.join(_strings(env.get('items'))) or '미확인'} (습도 {_show(env.get('humidity'), '%')}, 풍속 {_show(env.get('wind'), 'm/s')})

[위험 순위] 기준: {target}. 과거 건축물 화재의 {_show(ev.get('score'), '%')}보다 위험한 조건, 등급 {_show(ev.get('grade'))}.
이 값은 '불이 났을 때 피해가 커질 가능성'의 순위이며 불이 날 확률이 아닙니다.

[걸린 규칙]
{chr(10).join(rules) or '없음'}

[비슷한 실제 화재] (다른 건물에서 난 화재이며 이 건물의 이력이 아님)
{share}{chr(10).join(cases) or '없음'}

[출력 형식]
{{"summary": "지금 조건에서 주의할 점을 자료를 근거로 2~3문장", "items": [{{"priority": "긴급|중요|권장", "title": "15자 안팎", "detail": "할 일 한 문장. 근거로 쓴 자료를 함께 적기"}}]}}
- items는 중요한 순서로 4~5개.
- '미확인' 속성이나 자료에 없는 시설은 있다고 쓰지 말고, 필요하면 '확인하기'를 할 일로 적으세요."""


def generate_checklist(payload: dict[str, Any]) -> dict[str, Any]:
    text, model = chat(CHECKLIST_SYSTEM, checklist_prompt(payload), temperature=0.2, timeout=30)
    data = extract_json(text)
    items = []
    for it in _dicts(data.get("items"), 5):
        title, detail = str(it.get("title") or "").strip(), str(it.get("detail") or "").strip()
        if title or detail:
            priority = str(it.get("priority") or "").strip()
            items.append({"priority": priority if priority in PRIORITIES else "중요", "title": title, "detail": detail})
    summary = str(data.get("summary") or "").strip()
    if not summary and not items:
        raise SolarError("Solar 답변이 비어 있습니다.")
    return {"summary": summary, "items": items, "model": model}
