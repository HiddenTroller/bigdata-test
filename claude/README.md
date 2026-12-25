# 대한민국 건물 화재 위험도 지도 (claude/ 수정본)

2026-2 빅데이터개론 오석일조. `minkipper/apriori-solar-fire-mining` main `339dd85`의 `final/`을 가져와 오류를 고친 판입니다.
무엇을 왜 고쳤는지, main과 비교한 결과, 영상·보고서에서 바꿀 곳은 **[docs/보고서.md](docs/보고서.md)** 에 있습니다.

점수를 자료에서 추정한 가중치로 바꾸고 전국 구역 통계, 확산(소실면적), 시연 모드를 더한 다음 판은 [`chat-gpt/`](../chat-gpt)에 있습니다. 최종본으로는 그 폴더를 쓰세요. 두 폴더의 점수는 계산 방법이 달라 서로 견줄 수 없습니다.

지도의 점수는 "불이 났을 때 피해가 커질 가능성"의 순위입니다. 불이 날 확률이 아닙니다.

## 지도 실행

Python 3.10 이상이면 되고, 따로 설치할 것은 없습니다.

1. `.env.example`을 `.env`로 복사하고 키를 채웁니다. `VWORLD_API_KEY`는 꼭 필요합니다. `BLDG_HUB_API_KEY`가 없으면 지붕을 확인하지 못하고, `UPSTAGE_API_KEY`가 없으면 체크리스트만 안 됩니다.
2. 키가 잘 되는지 확인합니다: `python check_live.py --solar`
3. 지도를 켭니다: `python server_lsh.py`

키 없이 화면만 보려면 `python -m tests.fake_upstream`을 실행하세요. 시험용으로 만든 건물 네 채가 나옵니다.

## 결과 다시 만들기

```bash
python reproduce.py --test                       # 모든 결과, 보고서, 테스트 (약 6분)
python reproduce.py --main <minkipper>/final     # main과의 비교까지
python fire_pipeline.py --no-llm                 # 전체 화재 A-Priori / PCY 비교
python -m unittest discover -s tests -t .        # 테스트만
```

테스트 하나는 화면과 검증 코드의 점수가 같은지 보려고 Node.js를 씁니다. 없으면 건너뜁니다.

## Windows 실행파일

```bash
pip install pyinstaller
python build_exe.py                              # dist/FireRiskMap.exe
```

`.env`는 실행파일에 들어가지 않습니다. exe와 같은 폴더에 두세요.

## 구성

| 파일 | 하는 일 |
| --- | --- |
| `scripts/fire_data.py` | 원자료 읽기, 건축물 화재 정의, 항목 만들기 (모든 단계가 함께 씀) |
| `scripts/mining.py` | A-Priori, PCY 구현 |
| `scripts/mine_pcy_bonferroni_rules.py` | PCY → 본페로니 → `data/pcy_bonferroni_rules.json` |
| `scripts/scoring.py`, `static/scoring.js` | 점수와 등급 (검증용, 화면용) |
| `scripts/validate_scores.py` | 2020–2023 → 2024–2025 시간 분할 검증 |
| `scripts/decision_tree.py`, `scripts/train_casualty_tree.py` | 인명피해 결정 트리 |
| `scripts/similar_fire_lsh.py`, `scripts/regions.py` | MinHash·LSH 유사 화재, 행정구역 이름 맞추기 |
| `scripts/vworld_service.py`, `scripts/bldg_hub_service.py`, `scripts/building_codes.py` | 건물·대장 조회, 코드 대응표 |
| `scripts/solar.py`, `scripts/config.py` | Upstage Solar 호출, 키 읽기 |
| `scripts/benchmark_*.py`, `scripts/compare_with_main.py`, `scripts/build_report.py` | 성능 측정, main과 비교, 보고서 생성 |
| `fire_pipeline.py`, `fire_apriori.py`, `fire_pcy.py` | 전체 화재 패턴 분석과 Solar 감사 |
| `server.py`, `index_lsh.html`, `report_lsh.html`, `static/` | 서버와 화면 |

원자료: 소방청 화재현황 2020–2025 (`data/소방청_화재현황_2020_2025.csv.gz`)
