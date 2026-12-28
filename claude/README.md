# 대한민국 건물 화재 위험도 지도

**Apriori·PCY 기반 건축물 화재 피해 패턴 분석과 위험도 평가의 신뢰성 검증**
빅데이터개론 2026-2 · Team01

소방청 화재 기록 230,071건(2020–2025년)과 국토교통부 건축물대장의 건물 8,069,276동으로 건물의 화재 위험을 지도에 보여 줍니다.

> **건물 화재 위험도 = 1년 동안의 발생률 × 불이 났을 때 피해가 큰 비율**

조건이 같은 건물들의 평균과 순위입니다. 공식 안전등급이 아닙니다. 조건은 용도, 구조, 지붕, 층수, 연면적, 지은 때와 그 동네에 소방대가 보통 얼마나 빨리 오는지입니다. 재산피해는 물가와 시도마다 다른 기록 방식을 맞춘 금액으로 잽니다. 가중치는 사람이 정하지 않고, 과거 화재를 건축물대장의 건물에 이어 대장에 적힌 조건으로 배웁니다.

![지도 화면](docs/지도.png)

## 실행

**Windows**: `지도_켜기.bat`을 두 번 누르면 브라우저가 열립니다. 파이썬 3.10 이상이 필요하고, 따로 설치할 라이브러리는 없습니다.

**파이썬이 없을 때**: GitHub에 로그인한 뒤 [Actions](https://github.com/HiddenTroller/bigdata-test/actions/workflows/claude-exe.yml) 탭에서 가장 최근 실행을 열고 아래쪽 Artifacts의 `FireRiskMap`을 받아 압축을 풀고 `FireRiskMap.exe`를 누릅니다.

**명령으로**: `python server_lsh.py`

키가 없으면 가상 건물 35동으로 된 시연 모드로 열립니다. 전국 구역 통계와 분석 리포트는 그대로 볼 수 있습니다. 실제 건물을 보려면 `.env.example`을 `.env`로 복사하고 키를 넣으세요. 발급 방법은 [docs/API_발급.md](docs/API_발급.md)에 있고, 키가 잘 되는지는 `키_점검.bat`(또는 `python check_live.py --solar 3`)으로 확인합니다.

## 화면

- 왼쪽 안내판에서 **재산피해, 인명피해, 확산**과 **1년 동안, 불이 났을 때**를 바꿉니다. 처음에는 1년 동안의 재산피해를 보여 줍니다.
- 건물을 누르면 전국에서 상위 몇 %인지, 그 값이 나온 계산(발생률 × 피해율), 피해를 키우거나 줄이는 조건, 걸린 규칙, 비슷한 과거 화재, 점검 목록, 공식 기준 대조가 나옵니다. 대장에 없는 속성은 직접 넣어 다시 계산할 수 있습니다.
- '불이 났을 때'에서는 시간대, 계절, 습도, 바람을 바꿔 볼 수 있습니다.
- 지도 아래의 눈금자는 색의 뜻과, 고른 건물이 전국에서 어디쯤인지를 보여 줍니다. 칸을 누르면 그 등급만 남습니다. 시도, 시군구, 읍면동 단계에서는 2020–2025년 화재 통계가 나옵니다. 보이는 것은 표(CSV)로 저장됩니다.

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/Team01_새_보고서.pdf](docs/Team01_새_보고서.pdf) | 새 보고서. 화면의 분석 리포트를 인쇄한 것 |
| [docs/없앤_오류와_범위.md](docs/없앤_오류와_범위.md) | 검토에서 지적된 21가지와 앞의 판에 남아 있던 오류를 어떻게 없앴는지, 이 지도가 답하지 않는 것, 주제를 잡는 방향, 발표에서 바꿔 말할 문장 |
| [docs/보고서.md](docs/보고서.md) | 수정 보고서: 이전 판과의 비교, 찾은 오류, 영상·PDF에서 바꿀 곳 |
| [docs/가중치_근거.md](docs/가중치_근거.md) | 점수의 가중치를 정한 방법, 없앤 배점, 공식 기준 대응표 |
| [docs/검증.md](docs/검증.md) | 자료 점검, 시간 분할 검증, 발생률 확인, 무작위 대조, 제출 실험 재현 |
| [docs/성능_비교.md](docs/성능_비교.md) | A-Priori와 PCY, LSH, 예측 방법들의 성능 |
| [docs/테스트_결과.md](docs/테스트_결과.md) | 자동화 테스트 결과 |

## 결과 다시 만들기

```bash
python reproduce.py                 # 모든 결과와 문서 (2코어에서 약 1시간)
python reproduce.py --only 지도      # 지도에 쓰는 결과만 (약 22분)
python reproduce.py --test          # 끝나고 테스트까지
python fire_pipeline.py --no-llm    # 전체 화재의 A-Priori·PCY 비교 (강의에서 쓰던 명령)
```

원자료는 `data/소방청_화재현황_2020_2025.csv.gz`와, 2021년부터의 건축물 화재에 번진 범위가 더 적혀 있는 `data/소방청_화재_20260831.csv.gz`, 진압결과가 적혀 있는 `data/소방청_화재_정보_20260831.csv.gz`(조사서번호와 진압결과만 남김)입니다. 읽을 때마다 해시를 확인합니다. 건축물대장에서 센 건물 수와 화재를 건물에 이은 결과는 `data/stock/`에 들어 있고, 대장 전체 파일로 다시 만드는 방법은 [그 폴더의 설명](data/stock/README.md)에 있습니다. 주소와 지번은 넣지 않았습니다. 만드는 데 쓰지 않은 바깥 자료로 확인한 결과(`data/outside_check.json`)도 저장된 것을 씁니다. 그 자료를 받는 곳은 `scripts/outside_check.py`에 적었습니다. 문서와 보고서의 숫자는 모두 `data/`의 결과 파일에서 읽습니다.

## 테스트

```bash
python -m unittest discover -s tests -t . -v
node tests/test_scores.js           # Node.js가 있을 때
python tests/browser.py             # 실제 브라우저로 눌러 보기 (pip install playwright)
```

## Windows 실행파일 만들기

```bash
pip install pyinstaller
python build_app.py                 # dist/FireRiskMap.exe를 만들고 바로 시험
```

`.env`는 실행파일에 들어가지 않으니 exe와 같은 폴더에 두세요. GitHub에 올리면 Windows 서버가 같은 일을 합니다.

## 구성

| 파일 | 하는 일 |
| --- | --- |
| `scripts/fire_data.py`, `dataset.py` | 원자료 읽기, 건축물 화재의 정의, 조건 만들기, 피해의 기준(물가와 시도 맞추기). 모든 단계가 함께 씁니다 |
| `scripts/check_limits.py` | 재산피해와 확산의 기준이 어느 해, 어느 시도에서나 같은 뜻인지 확인 |
| `scripts/mining.py` | A-Priori, PCY |
| `scripts/mine_pcy_bonferroni_rules.py`, `pair_groups.py` | PCY → 피셔·층화 검정과 본페로니 → `data/pcy_rules.json` |
| `scripts/get_register.py`, `get_emd_fires.py`, `link_buildings.py`, `find_unit.py` | 건축물대장 전체 파일과 읍면동이 든 화재 자료를 받아, 화재를 건물과 읍면동에 잇기. 2024년부터의 읍면동은 출동 기록과 건물로 확률을 구함 → `data/stock/`, `data/building_links.json` |
| `scripts/register.py`, `occurrence.py`, `arrival.py` | 대장에서 센 건물 수, 이은 결과, 발생률, 동네의 소방대 도착 시간 ([자료 설명](data/stock/README.md)) |
| `scripts/logistic.py`, `scoring.py` | 가중치 추정, 점수를 계산하는 방법 |
| `scripts/at_fire.py`, `annual.py`, `build_model.py` | 화재를 대장의 건물에 이어 대장의 조건으로 배운 '불이 났을 때'와 '1년 동안', 지도용 모형 |
| `static/score.js` | 화면의 점수 계산 (파이썬과 같은 계산) |
| `scripts/validate_scores.py`, `metrics.py`, `baselines.py`, `decision_tree.py` | 시간 분할 검증, 전국 건물 속의 순위, 비교 방법 |
| `scripts/pair_checks.py`, `sensitivity.py`, `compare_versions.py`, `reproduce_submission.py`, `audit_data.py`, `small_fires.py` | 규칙 따져 보기, 민감도, 이전 판과의 비교, 제출 실험 재현, 자료 점검, 소규모 화재 |
| `scripts/more_conditions.py`, `outside_check.py` | 넣지 않은 조건을 더 넣어 보기, 만드는 데 쓰지 않은 자료로 확인 |
| `scripts/compare_mining.py`, `benchmark.py`, `check_lsh.py` | A-Priori·PCY와 LSH의 성능 |
| `scripts/similar_fire_lsh.py`, `regions.py`, `build_regions.py` | 비슷한 화재 찾기, 행정구역 이름과 통계 |
| `scripts/vworld_service.py`, `bldg_hub_service.py`, `building_codes.py`, `official_criteria.py` | 건물·대장 조회, 코드 대응표, 공식 기준 대조 |
| `scripts/solar.py`, `config.py`, `demo.py` | 점검 문장 만들기와 AI가 고른 순서 확인, 키 읽기, 시연 자료 |
| `scripts/scope.py`, `build_docs.py`, `shown.py` | 없앤 오류와 지도가 답하지 않는 것 정리, 문서 만들기, 숫자를 화면과 똑같이 반올림하기 |
| `server.py`, `index_lsh.html`, `report_lsh.html`, `static/` | 서버와 화면 |

## 자료와 출처

소방청 화재현황 2020–2025년 · 소방청_화재, 소방청_화재 정보 2026-08-31([공공데이터포털](https://www.data.go.kr)) · 소방청 지역별 화재피해 현황 2020–2023년 · 국토교통부 건축물대장 표제부 2026년 11월, 건축물통계 2019–2025년과 건설공사비지수([설명](data/stock/README.md)) · 브이월드와 건축HUB(국토교통부) · Open-Meteo · 행정구역 경계 통계청 2018년([설명](static/geo/README.md)) · 2015년 전국 화재(R 패키지 datatoys), 경상남도 대지별 화재(LH COMPAS) · Leaflet 1.9.4([고지](static/leaflet/LICENSE.txt)) · 글꼴 Gothic A1([SIL OFL](static/fonts/OFL.txt))

팀 원본은 [minkipper/apriori-solar-fire-mining의 final](https://github.com/minkipper/apriori-solar-fire-mining/tree/339dd8506e3b79610dbc18d044ca71686f0e3599/final)입니다. 연속지적도로 대장을 잇는 방법, 해마다 다시 배우는 검증, 무작위 대조는 팀원 저장소 [seenos/fire-damage-analysis](https://github.com/seenos/fire-damage-analysis)에서 배웠고, `tests/jochiwon_codes.json`은 그 저장소의 조회 기록입니다.
