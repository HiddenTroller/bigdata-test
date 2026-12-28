"""대한민국 건물 화재 위험도 지도 — 로컬 웹 서버.

화면 파일과 분석 결과 JSON을 보내 주고, 브이월드·기상·Solar 요청을 대신 보낸다. API 키는 브라우저로 나가지 않는다.
브이월드 키가 없으면 가상 건물 35동으로 된 시연 모드로 열린다.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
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
for _dir in (ROOT_DIR, BUNDLE_DIR):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))

from scripts import annual, arrival, building_codes, config, demo, fire_data, similar_fire_lsh, solar, vworld_service  # noqa: E402

START_PAGE = "/index_lsh.html"
# 화면이 직접 받는 파일만 내보낸다. 그 밖의 파일(.env, 코드, 원자료, 캐시, 폴더 목록)은 404.
RESULT_FILES = ("score_model.json", "pcy_rules.json", "pair_checks.json", "validation_report.json", "sensitivity.json", "mining.json", "lsh_benchmark.json", "lsh_check.json", "small_fires.json", "comparison.json", "submission_check.json", "audit.json", "regions.json", "occurrence.json", "scope.json", "limits_check.json", "building_links.json", "more_conditions.json", "outside_check.json")
PUBLIC_FILES = frozenset(
    {
        START_PAGE,
        "/report_lsh.html",
        "/static/app_lsh.js",
        "/static/report.js",
        "/static/score.js",
        "/static/regions.js",
        "/static/geo/regions.topo.json",
        "/static/style.css",
        "/static/report.css",
        "/static/leaflet/leaflet.min.js",
        "/static/leaflet/leaflet.css",
        *(f"/static/fonts/GothicA1-{weight}.woff2" for weight in ("Regular", "Bold", "Black")),
        *(f"/data/{name}" for name in RESULT_FILES),
    }
)
# 서버만 읽는 파일. 실행파일에 함께 넣는다
SERVER_FILES = (f"data/{annual.ANNUAL_NAME}", *(f"data/stock/{name}" for name in arrival.NAMES))
# 다른 이름으로 이 서버를 부르는 것(DNS 리바인딩)을 막는다.
ALLOWED_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "[::1]"})
TILE_LAYERS = {"Base": "png", "white": "png", "midnight": "png", "Hybrid": "png", "Satellite": "jpeg"}
MAX_BODY = 200_000
# 대장에 없는 속성을 직접 고를 때의 목록. 화재 통계에 같은 뜻의 분류가 있는 것만 넣는다.
CHOICES = {"usage": list(building_codes.USE_ITEMS), "structure": sorted(building_codes.WALL_CLASSES), "roof": sorted(building_codes.ROOF_CLASSES)}


class BadRequest(ValueError):
    pass


def _numbers(raw: str, count: int, name: str) -> list[float]:
    try:
        values = [float(x) for x in raw.split(",")]
    except ValueError as exc:
        raise BadRequest(f"{name} 값이 숫자가 아닙니다.") from exc
    if len(values) != count or not all(map(math.isfinite, values)):
        raise BadRequest(f"{name} 값은 숫자 {count}개여야 합니다.")
    return values


def _strings(payload: dict[str, Any], key: str, limit: int = 20) -> list[str]:
    value = payload.get(key) or []
    if not isinstance(value, list) or len(value) > limit or not all(isinstance(v, str) for v in value):
        raise BadRequest(f"{key}는 문자열 {limit}개 이하의 목록이어야 합니다.")
    return value


class FireRiskRequestHandler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".woff2": "font/woff2",
    }
    _cache_control = "no-store"

    def end_headers(self) -> None:
        # CORS 헤더를 보내지 않는다. 화면과 API가 같은 주소라 필요 없고, 열어 두면 다른 웹사이트가 응답을 읽을 수 있다.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", self._cache_control)
        super().end_headers()

    def _host_allowed(self) -> bool:
        if self.server.server_address[0] not in ("127.0.0.1", "localhost", "::1"):
            return True  # --host로 다른 주소에 연 것은 사용자가 정한 공개 실행
        host = (self.headers.get("Host") or "").strip().lower()
        name = host if host.endswith("]") else host.rsplit(":", 1)[0]
        return name in ALLOWED_HOSTNAMES

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # 화면이 다른 곳으로 옮겨 가며 요청을 끊은 것

    def log_message(self, format: str, *args: Any) -> None:
        """오류만 적는다. 요청마다 한 줄씩 쌓이면 정작 봐야 할 안내가 밀려 올라간다."""
        if len(args) > 1 and str(args[1]).startswith(("4", "5")):
            super().log_message(format, *args)

    def _answer(self, work: Any) -> None:
        """요청 오류 400, 키 없음 503, 바깥 서비스 오류 502로 구분해 알린다."""
        try:
            result = work()
        except BadRequest as exc:
            self._send_json({"error": str(exc), "code": "bad_request"}, 400)
        except (vworld_service.MissingKey, solar.SolarKeyMissing) as exc:
            self._send_json({"error": str(exc), "code": "missing_key"}, 503)
        except (RuntimeError, OSError) as exc:
            self._send_json({"error": config.mask_keys(str(exc)), "code": "upstream_error"}, 502)
        else:
            self._send_json(result)

    # ───────────── POST ─────────────
    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise BadRequest("Content-Length가 숫자가 아닙니다.") from exc
        if not 0 < length <= MAX_BODY:
            raise BadRequest("요청 본문 크기가 올바르지 않습니다.")
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError as exc:
            raise BadRequest("요청 본문이 올바른 JSON이 아닙니다.") from exc
        if not isinstance(payload, dict):
            raise BadRequest("요청 본문은 JSON 객체여야 합니다.")
        return payload

    def do_POST(self) -> None:
        if not self._host_allowed():
            self.send_error(403, "Forbidden host")
            return
        # 브라우저는 다른 사이트에서 보내는 application/json 요청을 먼저 확인받는데, 이 서버는 허락하지 않으므로 막힌다.
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self._send_json({"error": "Content-Type은 application/json이어야 합니다.", "code": "bad_request"}, 415)
            return
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/ai/checklist":
            self._answer(self._checklist)
        elif path == "/api/fires/similar":
            self._answer(self._similar_fires)
        elif path == "/api/attributes":
            self._answer(self._attributes)
        else:
            self._send_json({"error": "없는 주소입니다.", "code": "not_found"}, 404)

    def _attributes(self) -> dict[str, Any]:
        """대장에 없는 속성을 직접 적은 값으로 채워 다시 계산한다."""
        p = self._read_json()
        given = p.get("given")
        if not isinstance(given, dict):
            raise BadRequest("given은 적은 값의 객체여야 합니다.")

        def number(source: dict[str, Any], key: str, top: float) -> float | None:
            v = source.get(key)
            if v is None:
                return None
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= top:
                raise BadRequest(f"{key}는 0보다 크고 {top:,.0f} 이하인 숫자여야 합니다.")
            return float(v)

        for key, allowed in CHOICES.items():
            if given.get(key) is not None and given[key] not in allowed:
                raise BadRequest(f"{key} 값이 목록에 없습니다.")
        use_class = p.get("use_class")
        texts = {k: p.get(k) or "" for k in ("use_name", "sido", "frame", "usage", "structure", "roof")}
        if use_class not in (None, 0, 1, 2, 3, 4) or isinstance(use_class, bool) or not all(isinstance(v, str) and len(v) <= 1_000 for v in texts.values()):
            raise BadRequest("대장의 값(use_class, use_name, sido, frame, usage, structure, roof)이 올바르지 않습니다.")
        limits = {"floors": 200, "total_area_m2": 10_000_000}
        building = {"static_basket": _strings(p, "static_basket"), "use_class": use_class, **texts, "built_year": int(y) if (y := number(p, "built_year", 2100)) else None, **{k: number(p, k, top) for k, top in limits.items()}}
        return vworld_service.fill_attributes(building, {**{k: given.get(k) for k in CHOICES}, **{k: number(given, k, top) for k, top in limits.items()}})

    def _checklist(self) -> dict[str, Any]:
        payload = self._read_json()
        try:
            return solar.generate_checklist(payload)
        except (ValueError, OverflowError) as exc:  # OverflowError: 1e999처럼 무한대가 되는 숫자
            raise BadRequest(str(exc)) from exc

    def _similar_fires(self) -> dict[str, Any]:
        p = self._read_json()
        top_k = p.get("top_k", 3)
        if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= similar_fire_lsh.MAX_TOP_K:
            raise BadRequest(f"top_k는 1에서 {similar_fire_lsh.MAX_TOP_K} 사이의 정수여야 합니다.")
        static, env = _strings(p, "static_basket"), _strings(p, "env_items")
        if not static:
            raise BadRequest("확인된 건물 속성이 없어 비슷한 화재를 찾을 수 없습니다.")
        target, scope = p.get("target", "prop"), p.get("scope", "major")
        if target not in fire_data.TARGETS or scope not in similar_fire_lsh.SCOPES:
            raise BadRequest("target 또는 scope 값이 올바르지 않습니다.")
        return similar_fire_lsh.get_lsh_index().query(
            static, env, address=str(p.get("address") or "")[:200], top_k=top_k, target=target, scope=scope, exact=p.get("exact") is True
        )

    # ───────────── GET ─────────────
    def do_GET(self) -> None:
        if not self._host_allowed():
            self.send_error(403, "Forbidden host")
            return
        url = urllib.parse.urlparse(self.path)
        query = {k: v[0].strip() for k, v in urllib.parse.parse_qs(url.query).items()}
        path = START_PAGE if url.path == "/" else url.path
        if path == "/api/status":
            self._send_json({"keys": {name: bool(config.api_key(name)) for name in config.KEY_NAMES}, "choices": CHOICES})
        elif path == "/api/demo":
            self._send_json(demo.demo_data())
        elif path == "/api/weather":
            self._answer(lambda: self._weather(query))
        elif path == "/api/vworld/search":
            self._answer(lambda: self._search(query))
        elif path == "/api/vworld/buildings":
            self._answer(lambda: self._buildings(query))
        elif path.startswith("/api/vworld/wmts/"):
            self._tile(path)
        elif path in PUBLIC_FILES:
            self.path = path
            super().do_GET()
        else:
            self.send_error(404, "Not Found")

    def do_HEAD(self) -> None:
        self.send_error(405, "Method Not Allowed")

    def do_OPTIONS(self) -> None:
        self.send_error(405, "Method Not Allowed")

    @staticmethod
    def _weather(query: dict[str, str]) -> dict[str, Any]:
        lat, lon = _numbers(f"{query.get('lat', '')},{query.get('lon', '')}", 2, "lat, lon")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise BadRequest("위경도 범위를 벗어났습니다.")
        return vworld_service.fetch_live_weather(lat, lon)

    @staticmethod
    def _search(query: dict[str, str]) -> dict[str, Any]:
        q = query.get("q", "")[:100]
        if not q:
            raise BadRequest("검색어가 비어 있습니다.")
        return {"items": vworld_service.search_vworld_places(q)}

    @staticmethod
    def _buildings(query: dict[str, str]) -> dict[str, Any]:
        min_lon, min_lat, max_lon, max_lat = _numbers(query.get("bbox", ""), 4, "bbox")
        if max_lon <= min_lon or max_lat <= min_lat or not (-180 <= min_lon and max_lon <= 180 and -90 <= min_lat and max_lat <= 90):
            raise BadRequest("bbox는 '서쪽 경도,남쪽 위도,동쪽 경도,북쪽 위도' 순서여야 합니다.")
        return vworld_service.get_viewport_dataset(min_lon, min_lat, max_lon, max_lat)

    def _tile(self, path: str) -> None:
        parts = path.removeprefix("/api/vworld/wmts/").split("/")
        if len(parts) != 4 or parts[0] not in TILE_LAYERS or not all(p.isascii() and p.isdigit() for p in parts[1:]):
            self.send_error(404, "Not Found")
            return
        key = config.api_key("vworld")
        if not key:
            self.send_error(503, "VWORLD_API_KEY not configured")
            return
        layer, z, y, x = parts
        tile = f"https://api.vworld.kr/req/wmts/1.0.0/{key}/{layer}/{z}/{y}/{x}.{TILE_LAYERS[layer]}"
        try:
            req = urllib.request.Request(tile, headers=vworld_service.HTTP_HEADERS)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data, content_type = resp.read(), resp.headers.get("Content-Type") or f"image/{TILE_LAYERS[layer]}"
        except urllib.error.HTTPError as exc:
            self.send_error(404 if exc.code == 404 else 502, "Tile upstream error")
            return
        except OSError:
            self.send_error(502, "Tile fetch failed")
            return
        self._cache_control = "public, max-age=86400"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FireRiskServer(ThreadingHTTPServer):
    # Windows에서는 이 설정이 켜져 있으면 이미 쓰는 포트도 겹쳐 열려서, 먼저 켠 서버가 응답하게 된다.
    allow_reuse_address = os.name != "nt"


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    """port부터 10개 안에서 비어 있는 포트를 쓴다. port가 0이면 운영체제가 고른다."""
    handler = partial(FireRiskRequestHandler, directory=str(BUNDLE_DIR))
    for candidate in range(port, port + 11) if port else (0,):
        try:
            return FireRiskServer((host, candidate), handler)
        except OSError:
            continue
    raise OSError(f"포트 {port}-{port + 10}을 모두 다른 프로그램이 쓰고 있습니다.")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="대한민국 건물 화재 위험도 지도 서버")
    parser.add_argument("--host", default="127.0.0.1", help="서버를 열 주소 (기본 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="포트 (기본 8000)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않는다")
    args = parser.parse_args()
    try:
        server = make_server(args.host, args.port)
    except OSError as exc:
        print(f"[오류] {exc}")
        if IS_FROZEN:
            input("엔터 키를 누르면 종료합니다...")
        sys.exit(1)

    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0", "localhost") else args.host
    url = f"http://{shown}:{server.server_address[1]}{START_PAGE}"
    print(f"대한민국 건물 화재 위험도 지도: {url}")
    for service, label in (("vworld", "브이월드(지도·건물, 필수)"), ("building_hub", "건축HUB(지붕·세부 용도)"), ("solar", "Solar(체크리스트)")):
        print(f"  {label}: {'키 있음' if config.api_key(service) else '키 없음 → ' + config.KEY_NAMES[service][0]}")
    if not config.api_key("vworld"):
        print("  → 키가 없어 가상 건물 35동으로 된 시연 모드로 엽니다.")
    print("  끝내려면 이 창을 닫거나 Ctrl+C를 누르세요.", flush=True)

    threading.Thread(target=lambda: (annual.load(), similar_fire_lsh.get_lsh_index()), daemon=True).start()  # 첫 질의를 기다리지 않게 미리 만든다
    def stop(*_: Any) -> None:
        raise KeyboardInterrupt

    for name in ("SIGTERM", "SIGBREAK"):  # 창을 닫거나 작업을 끝낼 때도 아래의 정리를 거친다 (SIGBREAK는 Windows에만 있다)
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    if not args.no_browser:
        threading.Thread(target=lambda: (time.sleep(0.5), webbrowser.open(url)), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료합니다.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
