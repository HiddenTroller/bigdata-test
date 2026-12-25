# 🔥 대한민국 건물 화재 위험도 지도 — 최종 제출본 (`final/`)

> **2026-2 빅데이터개론 최종 완성본 패키지 (2026-12-21)**  
> **포함 구성:** 최종 단일 실행파일(`FireRiskMap.exe`) · 전체 실행 소스 및 데이터 · 측정법별 차이 종합 비교 보고서(`METHOD_COMPARISON_REPORT.md`) · 최종 실행 영상(`화재_위험도_측정.mp4`)

---

## 1. 빠른 실행 방법

### 방법 A. Windows 단일 실행파일 바로 실행 (Python 불필요)
1. `.env.example`을 복사해 같은 폴더에 `.env`를 만들고 `VWORLD_API_KEY`(필수), `UPSTAGE_API_KEY`(Solar AI 체크리스트용), `DATA_GO_KR_API_KEY`(건축HUB 표제부용)를 입력합니다.
2. **`FireRiskMap.exe`**를 실행하면 로컬 서버가 켜지고 브라우저에 최종 지도 화면(`http://localhost:8000/index_lsh.html`)이 자동으로 열립니다.

### 방법 B. Python 소스코드로 실행 (Python 3.10+ 표준 라이브러리 전용)
```powershell
python server_lsh.py
```

### 알고리즘 및 시간 분할 검증 재현 (선택)
```powershell
python scripts/validate_scores.py             # 시간 분할 검증 재실행 (약 25초 -> docs/validation.md)
python scripts/mine_pcy_bonferroni_rules.py   # PCY (k=2) + 본페로니 125개 규칙 재생성
python fire_pipeline.py --csv data/소방청_화재현황_2020_2025.csv.gz --no-llm
```

---

## 2. 최종 폴더 구성

| 파일 / 폴더 | 설명 |
| :--- | :--- |
| **`FireRiskMap.exe`** | PR #4(보안 패치) · PR #5(향상도 정정·범례·한 줄 요약·`(추정)` 표기) · PR #6 반영 후 최종 재빌드한 단일 실행파일 (`30.44 MB`) |
| **`METHOD_COMPARISON_REPORT.md`** | **측정법 · 알고리즘별 성능 및 차이 종합 비교 보고서** (A-Priori vs PCY, 무검정 vs 본페로니, 비율 배수 vs 향상도, 전수 vs MinHash·LSH, 기준선·기상·CART 비교 및 검증 프로토콜 차이 해설) |
| **`화재_위험도_측정.mp4`** | 최종 완성본 실행 영상 (1920×1080 Full HD, 2분 25초, `16.89 MB`) |
| `server_lsh.py`, `server.py` | 최종 웹 서버 실행기 및 4중 보안 패치(`.env` 차단, 무 CORS, Host·Content-Type 검증)가 적용된 API 프록시 |
| `index_lsh.html`, `report_lsh.html`, `static/` | 풀스크린 화재 위험도 지도 UI(범례·한 줄 요약·시뮬레이터 포함) 및 새 창 상세 분석 리포트 페이지 |
| `scripts/` | 브이월드(`vworld_service.py`), 건축HUB(`bldg_hub_service.py`), MinHash·LSH(`similar_fire_lsh.py`), PCY+본페로니(`mine_pcy_bonferroni_rules.py`), CART 트리(`decision_tree.py`), 시간 분할 검증(`validate_scores.py`) |
| `data/` | 본페로니 검증 규칙 125개(`jochiwon_pcy_bonferroni_rules.json`), 인명피해 CART 트리(`casualty_tree.json`), 검증 결과(`validation_report.json`), 소방청 6개년 원본(`소방청_화재현황_2020_2025.csv.gz`) |
| `docs/` | 시간 분할 검증 원본 표(`validation.md`), **초기 README 대비 최종 구현 차이점 분석 보고서**(`.md`/`.pdf`), **14주차 최종 보고서 PDF**(`Week14_팀_최종보고서.pdf`) |
| `fire_apriori.py`, `fire_pcy.py`, `fire_pipeline.py` | A-Priori · PCY 알고리즘 단독 구현 및 벤치마크 파이프라인 |
| `.env.example` | 환경변수 설정 예시 파일 |

---

## 3. 관련 최종 문서
* **14주차 최종 보고서:** [`../week14/README.md`](../week14/README.md) · [`docs/Week14_팀_최종보고서.pdf`](docs/Week14_팀_최종보고서.pdf)
* **초기 README 대비 최종 구현 차이점 보고서:** [`docs/초기_README_대비_최종구현_차이점_보고서.md`](docs/초기_README_대비_최종구현_차이점_보고서.md) · [`docs/초기_README_대비_최종구현_차이점_보고서.pdf`](docs/초기_README_대비_최종구현_차이점_보고서.pdf)
* **측정법별 차이 종합 비교 보고서:** [`METHOD_COMPARISON_REPORT.md`](METHOD_COMPARISON_REPORT.md)
* **시간 분할 검증 원본 표:** [`docs/validation.md`](docs/validation.md)
