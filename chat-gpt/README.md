# 화재 패턴 연구소 · 건물 피해 지도

**Apriori·PCY 기반 건축물 화재 피해 패턴 분석과 위험도 평가의 신뢰성 검증** — MinHash·LSH 유사 사례 탐색과 의사결정나무 비교를 중심으로
빅데이터개론 2026-2 · Team01

소방청 화재 기록 230,071건(2020–2025년)에서 피해가 컸던 조건을 찾아, 건물마다 *불이 났을 때 피해가 커질 가능성*을 지도에 보여 줍니다. 불이 날 확률이나 공식 안전등급이 아닙니다.

[분석 보고서 PDF](docs/Team01-revised.pdf) · [자막 시연 영상](docs/Team01-revised.mp4) · [수정 및 재검증](docs/재검증.md)

**장소 × 발화요인 × 최초착화물** 분석은 보고서 첫 부분에서 볼 수 있습니다. 세 항목이 확인된 118,807건의 화재에서 1% 이상 나타난 조합 22개를 CSV로 저장할 수 있습니다. 발화요인과 최초착화물은 과거 사건 설명에만 씁니다.

![지도 화면](docs/지도.png)

## 실행

Python 3.10 이상이면 됩니다. 따로 설치할 것은 없습니다.

```bash
python server_lsh.py
```

브라우저가 열립니다. V-World 키가 없으면 가상 건물 35동으로 된 시연 모드로 열리고, 전국 구역 통계와 분석 보고서는 그대로 볼 수 있습니다. 끝내려면 실행 창에서 Ctrl+C를 누릅니다.

전국의 실제 건물을 보려면 `.env.example`을 `.env`로 복사하고 키를 넣습니다. 발급 방법은 [docs/API_발급.md](docs/API_발급.md)에 있습니다. 키가 잘 되는지는 `python check_live.py`로 확인합니다.

## 검토서 반영 결과

2020–2023년에 학습하고 2024–2025년에 시험했습니다. 건물 속성이 전부 비어 판정을 보류한 4건을 제외하고 같은 48,861건에 매긴 백분위 점수를 비교했습니다.

| 피해 | 원기록 AUC | 기존 모형에 결측 보완 | 지도용 재학습 AUC |
| --- | ---: | ---: | ---: |
| 재산피해 | 0.8022 | 0.7951 | 0.7876 |
| 인명피해 | 0.6355 | 0.6302 | 0.6172 |
| 대규모 소실 | 0.6866 | 0.6829 | 0.6771 |

건물을 누르면 확인된 속성 수, 조건에 따른 점수 범위와 세 피해의 추정 비율이 나옵니다. 실주소 대장의 연결 정확도는 별도 검증이 필요합니다. [지도 계산 재검증](docs/검증.md)에서 용도별 차이와 연도별 설정을 볼 수 있습니다.

## 결과 읽기

- 지도는 6개년 전체 자료로 학습했습니다. 검증 비율은 2020–2023년에 기준을 정하고 2024–2025년에 평가한 별도 모형의 결과입니다. 두 기준을 범례에 따로 표기했습니다.
- 대규모 소실은 탄 면적으로 구분합니다. 인접 건물로 불이 번질 확률은 산출하지 않습니다.
- 읍면동은 경계만 표시하며 색상과 CSV에는 시군구 단위 집계가 사용됩니다. 전국 경계는 2018년 기준입니다.
- 시연역은 가상 건물입니다. 영상은 실제 프로그램 화면을 순서대로 캡처해 자막으로 설명한 무음 시연본입니다.

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/보고서.md](docs/보고서.md) | 수정 전후 비교, 찾은 오류, 영상·PDF에서 바꿀 곳, 해결하지 못한 것 |
| [docs/가중치_근거.md](docs/가중치_근거.md) | 점수의 가중치를 정한 방법, 없앤 배점, 공식 기준 대응표 |
| [docs/성능_비교.md](docs/성능_비교.md) | A-Priori와 PCY, LSH, 예측 방법들의 성능 |
| [docs/검증.md](docs/검증.md) | 자료 점검, 시간 분할 검증, 해마다 다시 배우기, 무작위 대조, 제출 실험 재현 |
| [docs/테스트_결과.md](docs/테스트_결과.md) | 자동화 테스트 결과 |
| [docs/Team01-revised.pdf](docs/Team01-revised.pdf) | 화면의 분석 보고서를 인쇄한 것 |

## 결과 다시 만들기

```bash
python reproduce.py                 # 모든 결과와 문서 (2코어에서 약 20분)
python reproduce.py --only 지도      # 시점별 재학습과 지도에 쓰는 결과
python reproduce.py --only 문서      # 문서만
python fire_pipeline.py --no-llm    # 전체 화재의 A-Priori·PCY 비교 (강의에서 쓰던 명령)
```

`python scripts/benchmark.py`, `python scripts/check_lsh.py`처럼 하나씩 돌려도 됩니다. 원자료는 `data/소방청_화재현황_2020_2025.csv.gz`이고 읽을 때마다 해시를 확인합니다.

## 테스트

```bash
python -m tests.verify_map                      # Node.js 필요. 시험 48,865건과 화면 계산 대조
python -m unittest discover -s tests -t . -v    # Node.js가 있으면 화면과 파이썬의 점수가 같은지도 봅니다
node tests/test_scores.js
python tests/browser.py                    # 실제 크롬으로 눌러 보기 (pip install playwright)
```

## Windows 실행파일

```bash
pip install pyinstaller
python build_app.py                        # dist/FireRiskMap.exe를 만들고 바로 시험
```

파이썬이 없는 컴퓨터에서도 돕니다. `.env`는 실행파일에 들어가지 않으니 exe와 같은 폴더에 두세요. GitHub에 올리면 Windows 서버가 같은 일을 하고, 만들어진 exe를 저장소의 Actions 탭에서 받을 수 있습니다.

## 구성

| 파일 | 하는 일 |
| --- | --- |
| `scripts/fire_data.py` | 원자료 읽기, 건축물 화재의 정의, 조건 만들기. 모든 단계가 함께 씁니다 |
| `scripts/place_patterns.py` | 장소 대분류·발화요인·최초착화물의 빈발 조합과 독립 대조 |
| `scripts/mining.py` | A-Priori, PCY |
| `scripts/mine_pcy_bonferroni_rules.py`, `pair_groups.py` | PCY → 피셔·층화 검정과 본페로니 → `data/pcy_rules.json` |
| `scripts/pair_checks.py` | 규칙 따져 보기: 피해를 섞은 자료, 조건을 맞춘 비교 |
| `scripts/logistic.py`, `scoring.py`, `build_model.py` | 가중치 추정, 점수, 지도용 모형 |
| `static/score.js` | 화면의 점수 계산 (파이썬과 같은 계산) |
| `scripts/validate_scores.py`, `metrics.py`, `baselines.py`, `decision_tree.py` | 시간 분할 검증과 비교 방법 |
| `scripts/sensitivity.py`, `compare_versions.py`, `reproduce_submission.py`, `audit_data.py`, `small_fires.py` | 민감도, 수정 전후 비교, 제출 실험 재현, 자료 점검, 소규모 화재 |
| `scripts/compare_mining.py`, `benchmark.py`, `check_lsh.py` | A-Priori·PCY와 LSH의 성능 |
| `scripts/similar_fire_lsh.py`, `regions.py`, `build_regions.py` | 비슷한 화재 찾기, 행정구역 이름과 통계 |
| `scripts/vworld_service.py`, `bldg_hub_service.py`, `building_codes.py`, `official_criteria.py` | 건물·대장 조회, 코드 대응표, 공식 기준 대조 |
| `scripts/solar.py`, `config.py`, `demo.py` | AI 점검표와 답 검사, 키 읽기, 시연 자료 |
| `server.py`, `index_lsh.html`, `report_lsh.html`, `static/` | 서버와 화면 |

## 자료와 출처

소방청 화재현황 2020–2025년 · 브이월드와 건축HUB(국토교통부) · Open-Meteo · 행정구역 경계 통계청 2018년([설명](static/geo/README.md)) · Leaflet 1.9.4([고지](static/leaflet/LICENSE.txt))

고치기 전 원본은 [minkipper/apriori-solar-fire-mining의 final](https://github.com/minkipper/apriori-solar-fire-mining/tree/339dd8506e3b79610dbc18d044ca71686f0e3599/final)입니다. 연속지적도로 대장을 잇는 방법, 해마다 다시 배우는 검증, 무작위 대조는 팀원 저장소 [seenos/fire-damage-analysis](https://github.com/seenos/fire-damage-analysis)에서 배웠고, `tests/jochiwon_codes.json`은 그 저장소의 조회 기록입니다. `docs/submission/`에는 비교용으로 제출 당시 문서를 두었습니다.
