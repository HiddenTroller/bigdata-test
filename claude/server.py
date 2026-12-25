"""조치원읍 및 전국 브이월드(V-World) 연동 건물 화재 위험도 평가 지도 웹 서버.

- 정적 HTML/CSS/JS 및 GeoJSON 파일을 UTF-8과 CORS 헤더로 서빙
- 서버 측 .env의 VWORLD_API_KEY를 안전하게 프록시하여 전국 건물(GIS건물통합정보), 장소/주소 검색, 공식 배경지도 타일 제공
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

IS_FROZEN = getattr(sys, "frozen", False)
ROOT_DIR = Path(__file__).resolve().parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", ROOT_DIR)).resolve()
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(BUNDLE_DIR) not in sys.path:
    sys.path.insert(0, str(BUNDLE_DIR))

from scripts import vworld_service  # noqa: E402

SOLAR_API_URL = "https://api.upstage.ai/v1/chat/completions"
DEFAULT_SOLAR_MODELS = ("solar-pro4", "solar-pro3", "solar-pro2")


def load_upstage_config() -> tuple[str, str]:
    """시스템 환경변수 또는 외부 .env 파일에서 UPSTAGE_API_KEY와 UPSTAGE_MODEL을 읽어온다."""
    env_vals, _ = vworld_service.read_external_env()
    key = (os.environ.get("UPSTAGE_API_KEY") or env_vals.get("UPSTAGE_API_KEY") or "").strip()
    model = (os.environ.get("UPSTAGE_MODEL") or env_vals.get("UPSTAGE_MODEL") or "").strip()
    return key, model


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if m:
        cleaned = m.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def generate_solar_checklist(payload: dict[str, Any]) -> dict[str, Any]:
    """건물 분석 결과를 바탕으로 Upstage Solar 실시간 맞춤 예방 체크리스트를 생성한다."""
    api_key, configured_model = load_upstage_config()
    if not api_key or api_key.startswith("여기에"):
        raise RuntimeError("UPSTAGE_API_KEY가 설정되어 있지 않습니다. (.env 또는 시스템 환경변수 확인)")

    b = payload.get("building") or {}
    ev = payload.get("evaluation") or {}
    env_ctx = payload.get("environment") or {}
    rules = payload.get("matched_rules") or []

    rules_lines = []
    for i, r in enumerate(rules[:3], 1):
        items_str = " + ".join(r.get("items") or [])
        rules_lines.append(
            f"{i}) [{items_str}] -> {r.get('primary_target', '위험')} 평균의 {r.get('max_lift', r.get('max_ratio', 1.0))}배(향상도) "
            f"(발화: {r.get('top_cause', '미상')}, 확산: {r.get('top_spread', '미상')})"
        )
    rules_text = "\n".join(rules_lines) if rules_lines else "발동된 고위험 PCY 규칙 없음"

    poi_names = ", ".join((b.get("fire_poi_names") or [])[:5])
    poi_types = ", ".join(b.get("fire_poi_types") or [])
    factors_text = ", ".join(b.get("risk_factors") or []) or "특이 취약 요인 없음"

    similar_cases = payload.get("similar_cases") or []
    cases_block = ""
    if similar_cases:
        case_lines = []
        for i, c in enumerate(similar_cases[:4], 1):
            tag = "동일지역" if c.get("is_same_region") else "전국유사(LSH)"
            case_lines.append(
                f"{i}) [{tag} · 유사도 {round(float(c.get('jaccard', 0)) * 100)}%] "
                f"{c.get('date', '-')} {c.get('region', '')} ({c.get('center', '')}) | "
                f"{c.get('place', '')} · {c.get('structure', '')} | "
                f"원인: {c.get('cause', '')} · 피해: {c.get('property_display', '')} ({c.get('casualties', '')})"
            )
        cases_block = "\n- 실제 과거 유사 화재 사례 (지역 이력 + MinHash·LSH 매칭):\n" + "\n".join(case_lines)

    user_prompt = f"""다음 건물의 실시간 화재 위험도 분석 결과를 바탕으로, 건물 관리자·거주자·점검자가 지금 바로 실행할 수 있는 맞춤형 화재 예방 브리핑과 체크리스트를 작성해 주세요.

[건물 정보]
- 건물명: {b.get('name') or '건물'} ({b.get('subdistrict') or '-'})
- 주소: {b.get('address') or '-'}
- 주용도: {b.get('usage') or '-'} / 주구조: {b.get('structure') or '-'} / 지붕: {b.get('roof_type') or '-'}
- 준공연도: {f"{b.get('built_year')}년 (경과 {b.get('age')}년)" if b.get('built_year') else '미기재'} / 지상 {b.get('floors') or '-'}층 / 연면적 {b.get('total_area_m2') or '-'}㎡
- 외곽선 20m 이내 인접 건물: {b.get('neighbor_count_30m', 0)}동
- 최근접 소방서: {b.get('nearest_fire_station') or '-'} ({b.get('dist_fire_station_m', '-')}m){f" / 소화전 거리: {b.get('dist_hydrant_m')}m" if b.get('dist_hydrant_m') is not None else ""}
- 입점 화기 취급 업소(POI): {b.get('fire_poi_count', 0)}곳 ({poi_types or '없음'}{f' / 예: {poi_names}' if poi_names else ''})

[위험도 분석 결과]
- 종합 위험도: {ev.get('dynamicScore', 0)}점 / 100점 ({ev.get('dynamicGrade', '-')})
- 점수 구성: PCY(k=2) {ev.get('pcyBonus', 0)}/60점 + 물리·공간 {ev.get('spatialBase', 0)}/40점 + 기상 보정 {ev.get('weatherDelta', 0)}점
- 물리·공간 취약 요인: {factors_text}
- 현재 환경 조건: {env_ctx.get('time', '-')}, {env_ctx.get('season', '-')}, 습도 {env_ctx.get('humidity', '-')}%, 풍속 {env_ctx.get('wind', '-')} m/s
- 발동된 PCY(k=2) 복합 위험 규칙:
{rules_text}{cases_block}

[출력 형식 — 반드시 아래 JSON 객체만 출력하고 다른 텍스트는 넣지 마세요]
{{
  "summary": "이 건물이 현재 조건에서 왜 위험한지(또는 양호한지) 핵심 원인을 짚어주는 2~3문장의 한국어 브리핑",
  "items": [
    {{
      "priority": "긴급",
      "title": "짧고 명확한 점검 항목 제목 (15자 내외)",
      "detail": "해당 건물 속성과 PCY 규칙·현재 기상에 맞춘 구체적 실행 조치 1문장"
    }}
  ]
}}
- items는 중요도 순으로 정확히 4~5개 작성하고, priority는 반드시 "긴급", "중요", "권장" 중 하나만 사용하세요.
- 추상적인 일반론 대신 위 건물 데이터(구조, 용도, 노후도, 입점 화기업소, 발동된 PCY 규칙, 기상)를 직접 근거로 언급하세요."""

    models_to_try = [configured_model] if configured_model else []
    for m in DEFAULT_SOLAR_MODELS:
        if m not in models_to_try:
            models_to_try.append(m)

    last_err: Exception | None = None
    for model_name in models_to_try:
        req_body = json.dumps(
            {
                "model": model_name,
                "messages": [
                    {
                        "role": "system",
                        "content": "당신은 대한민국 소방안전 및 화재 데이터 분석 전문가입니다. 항상 유효한 JSON 객체만 출력합니다.",
                    },
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.25,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(
            SOLAR_API_URL,
            data=req_body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "FireRiskMapSolar/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            content = raw["choices"][0]["message"]["content"]
            parsed = _extract_json_object(content)
            summary = str(parsed.get("summary") or "").strip()
            items = parsed.get("items") or []
            clean_items = []
            for it in items[:5]:
                if not isinstance(it, dict):
                    continue
                prio = str(it.get("priority") or "중요").strip()
                if prio not in {"긴급", "중요", "권장"}:
                    prio = "중요"
                title = str(it.get("title") or "").strip()
                detail = str(it.get("detail") or "").strip()
                if title or detail:
                    clean_items.append({"priority": prio, "title": title, "detail": detail})
            if not summary and not clean_items:
                raise RuntimeError("AI 응답 파싱 결과가 비어 있습니다.")
            return {"summary": summary, "items": clean_items, "model": model_name}
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            last_err = RuntimeError(f"Solar API HTTP {exc.code}: {err_body[:180]}")
            if exc.code in (400, 404) and "model" in err_body.lower():
                continue
            raise last_err
        except Exception as exc:
            last_err = exc
            raise

    raise last_err or RuntimeError("Solar API 호출에 실패했습니다.")

ALLOWED_WMTS_LAYERS = {
    "Base": "png",
    "white": "png",
    "midnight": "png",
    "Hybrid": "png",
    "Satellite": "jpeg",
}


# 화면이 직접 받는 파일만 내보낸다. 그 밖의 파일(.env, 코드, 원본 CSV, 캐시, 폴더 목록)은 404.
# 화면이 새 정적 파일을 받아야 하면 여기에 경로를 추가한다.
PUBLIC_FILES = frozenset(
    {
        "/index.html",
        "/index_lsh.html",
        "/report_lsh.html",
        "/static/app_lsh.js",
        "/static/style.css",
        "/data/jochiwon_pcy_bonferroni_rules.json",
        "/data/casualty_tree.json",
    }
)
# 브라우저 주소창이나 다른 사이트가 이 서버를 다른 이름으로 부르는 것(DNS 리바인딩)을 막는다.
ALLOWED_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "[::1]"})


class JochiwonRequestHandler(SimpleHTTPRequestHandler):
    """GeoJSON MIME 타입, UTF-8 인코딩 및 브이월드 백엔드 프록시 엔드포인트를 지원하는 핸들러."""

    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".geojson": "application/geo+json; charset=utf-8",
    }

    def end_headers(self) -> None:
        # CORS 헤더를 보내지 않는다: 화면과 API가 같은 주소라 필요 없고,
        # "*"로 열어 두면 사용자가 방문한 아무 웹사이트가 이 서버의 응답을 읽을 수 있다.
        self.send_header("X-Content-Type-Options", "nosniff")
        if not getattr(self, "_custom_cache", False):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_error(405, "Method Not Allowed")

    def _host_allowed(self) -> bool:
        server_host = self.server.server_address[0] if self.server else "127.0.0.1"
        if server_host not in ("127.0.0.1", "localhost", "::1"):
            return True  # --host로 다른 주소에 연 경우는 사용자가 의도한 공개 실행
        host = (self.headers.get("Host") or "").strip().lower()
        hostname = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        return hostname in ALLOWED_HOSTNAMES

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._host_allowed():
            self.send_error(403, "Forbidden host")
            return
        # 다른 사이트가 사용자 몰래 보낸 요청(예: Solar API 사용량 소모)을 막는다.
        # application/json 요청은 브라우저가 사전 확인을 거치는데, 이 서버는 CORS를 허용하지 않으므로 막힌다.
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send_json({"error": "Content-Type은 application/json이어야 합니다."}, status=415)
            return
        if parsed.path == "/api/ai/checklist":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 200_000:
                    raise ValueError("요청 본문 크기가 올바르지 않습니다.")
                raw_body = self.rfile.read(length).decode("utf-8")
                payload = json.loads(raw_body)
            except Exception as exc:
                self._send_json({"error": f"잘못된 요청 형식: {exc}"}, status=400)
                return

            try:
                result = generate_solar_checklist(payload)
                self._send_json(result)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=502)
            return

        if parsed.path == "/api/fires/similar":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 100_000:
                    raise ValueError("요청 본문 크기가 올바르지 않습니다.")
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception as exc:
                self._send_json({"error": f"잘못된 요청 형식: {exc}"}, status=400)
                return

            try:
                from scripts import similar_fire_lsh

                idx = similar_fire_lsh.get_lsh_index()
                result = idx.query(
                    static_basket=payload.get("static_basket") or [],
                    env_items=payload.get("env_items") or [],
                    address=str(payload.get("address") or ""),
                    subdistrict=str(payload.get("subdistrict") or ""),
                    nearest_station=str(payload.get("nearest_fire_station") or ""),
                    usage=str(payload.get("usage") or ""),
                    building_name=str(payload.get("building_name") or ""),
                    fire_poi_types=payload.get("fire_poi_types") or [],
                    top_k=int(payload.get("top_k") or 3),
                    prefer_casualty=bool(payload.get("prefer_casualty")),
                )
                self._send_json(result)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        self._send_json({"error": "지원하지 않는 POST 경로입니다."}, status=404)

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if not self._host_allowed():
            self.send_error(403, "Forbidden host")
            return
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/weather":
            try:
                lat = float((qs.get("lat", [""])[0] or "").strip())
                lon = float((qs.get("lon", [""])[0] or "").strip())
                if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                    raise ValueError("위경도 범위를 벗어났습니다.")
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
                return

            try:
                weather = vworld_service.fetch_live_weather(lat, lon)
                self._send_json(weather)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=502)
            return

        if path == "/api/vworld/status":
            key, domain = vworld_service.load_vworld_config()
            self._send_json({"configured": bool(key), "domain": domain})
            return

        if path == "/api/vworld/search":
            q = (qs.get("q", [""])[0] or "").strip()
            if not q:
                self._send_json({"items": []})
                return
            try:
                items = vworld_service.search_vworld_places(q, size=8)
                self._send_json({"items": items})
            except Exception as exc:
                self._send_json({"error": str(exc), "items": []}, status=502)
            return

        if path == "/api/vworld/buildings":
            raw_bbox = (qs.get("bbox", [""])[0] or "").strip()
            try:
                parts = [float(x) for x in raw_bbox.split(",")]
                if len(parts) != 4:
                    raise ValueError("bbox는 minLon,minLat,maxLon,maxLat 형식이어야 합니다.")
                min_lon, min_lat, max_lon, max_lat = parts
                if max_lon <= min_lon or max_lat <= min_lat:
                    raise ValueError("유효하지 않은 bbox 범위입니다.")
                if (max_lon - min_lon) > 0.065 or (max_lat - min_lat) > 0.055:
                    self._send_json(
                        {"error": "조회 영역이 너무 넓습니다. 지도를 조금 더 확대(줌 16 이상)해 주세요."},
                        status=400,
                    )
                    return
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=400)
                return

            try:
                result = vworld_service.get_viewport_dataset(min_lon, min_lat, max_lon, max_lat)
                self._send_json(result)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=502)
            return

        if path.startswith("/api/vworld/wmts/"):
            # /api/vworld/wmts/{layer}/{z}/{y}/{x}
            segs = path.strip("/").split("/")
            if len(segs) == 7:
                _, _, _, layer, z_s, y_s, x_s = segs
                x_clean = x_s.split(".")[0]
                if layer in ALLOWED_WMTS_LAYERS and z_s.isdigit() and y_s.isdigit() and x_clean.isdigit():
                    key, _ = vworld_service.load_vworld_config()
                    if not key:
                        self.send_error(503, "VWORLD_API_KEY not configured")
                        return
                    ext = ALLOWED_WMTS_LAYERS[layer]
                    tile_url = f"https://api.vworld.kr/req/wmts/1.0.0/{key}/{layer}/{z_s}/{y_s}/{x_clean}.{ext}"
                    try:
                        req = urllib.request.Request(tile_url, headers={"User-Agent": "FireRiskMapVWorld/1.0"})
                        with urllib.request.urlopen(req, timeout=10) as resp:
                            data = resp.read()
                            ctype = resp.headers.get("Content-Type") or f"image/{ext}"
                        self._custom_cache = True
                        self.send_response(200)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    except urllib.error.HTTPError as exc:
                        self.send_error(exc.code, "Tile upstream error")
                        return
                    except Exception:
                        self.send_error(502, "Tile fetch failed")
                        return

        if path == "/":
            path = "/index.html" if (BUNDLE_DIR / "index.html").is_file() else "/index_lsh.html"

        if path.startswith("/api/") or path not in PUBLIC_FILES:
            self.send_error(404, "Not Found")
            return

        self.path = path
        super().do_GET()

    def do_HEAD(self) -> None:
        self.send_error(405, "Method Not Allowed")


def main(default_path: str = "") -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="조치원읍 및 전국 브이월드 화재 위험도 지도 웹 서버")
    parser.add_argument("--host", default="127.0.0.1", help="바인딩 호스트 (기본: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="포트 번호 (기본: 8000)")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="서버 시작 후 브라우저 자동 열기")
    parser.add_argument("--no-browser", dest="no_browser", action="store_true", help="브라우저 자동 열기 비활성화")
    args = parser.parse_args()

    _, env_file = vworld_service.read_external_env()
    key, _ = vworld_service.load_vworld_config()
    vworld_state = "활성화됨" if key else "미설정 (VWORLD_API_KEY 필요)"
    solar_key, _ = load_upstage_config()
    solar_state = "활성화됨" if solar_key else "미설정 (UPSTAGE_API_KEY 필요)"

    raw_fire_csv = BUNDLE_DIR / "data" / "소방청_화재현황_2020_2025.csv.gz"
    csv_state = f"포함됨 ({raw_fire_csv.stat().st_size / (1024 * 1024):.1f}MB)" if raw_fire_csv.is_file() else "없음"
    env_source = str(env_file) if env_file else "시스템 환경변수 전용 (.env 미감지)"

    handler = partial(JochiwonRequestHandler, directory=str(BUNDLE_DIR))
    chosen_port = args.port
    server: ThreadingHTTPServer | None = None
    for candidate_port in range(args.port, args.port + 11):
        try:
            server = ThreadingHTTPServer((args.host, candidate_port), handler)
            chosen_port = candidate_port
            break
        except OSError:
            continue

    if server is None:
        print(f"[오류] 포트 {args.port}-{args.port + 10} 바인딩에 실패했습니다.")
        if IS_FROZEN:
            input("엔터 키를 누르면 종료합니다...")
        sys.exit(1)

    url = f"http://localhost:{chosen_port}" if args.host in ("127.0.0.1", "0.0.0.0", "localhost") else f"http://{args.host}:{chosen_port}"
    open_url = f"{url}{default_path}"
    print("=" * 68)
    print(f"[실행] 대한민국 건물 화재 위험도 지도 서버: {open_url}")
    print(f"   - 환경설정 소스 : {env_source}")
    print(f"   - 브이월드 API  : {vworld_state}")
    print(f"   - Solar AI API  : {solar_state}")
    print(f"   - 소방청 6개년 원본 데이터 : {csv_state}")
    print("   - 종료하려면 이 창을 닫거나 Ctrl+C를 누르세요.")
    print("=" * 68)

    should_open = (IS_FROZEN or args.open_browser or bool(default_path)) and not args.no_browser
    if should_open:
        threading.Thread(
            target=lambda: (time.sleep(0.45), webbrowser.open(open_url)),
            daemon=True,
        ).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료합니다.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
