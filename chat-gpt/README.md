# Team01 · 건축물 화재 피해 패턴 지도

**어떤 조건에서 화재 피해가 더 컸고, 그 패턴이 이후에도 유지됐을까?** 소방청 2020–2025년 자료로 Apriori와 PCY의 빈발쌍을 비교한다. 재산피해는 PCY 기반 지수, 인명피해는 전용 CART로 표시한다. 모형의 평가 단위는 이미 발생한 화재 사건이다.

[수정 보고서 PDF](docs/Team01-revised.pdf) · [자막 해설판 MP4](docs/Team01-revised.mp4) · [변경 내역과 검증 범위](docs/changes.md) · [시간 분할 검증](docs/validation.md)

![가상 건물의 재산피해 지수와 환경 시뮬레이터](docs/simulation.png)

## 실행

Python 3.10 이상에서 표준 라이브러리만으로 실행할 수 있다. 저장소의 이 폴더로 이동한다.

```sh
cd chat-gpt
python server_lsh.py
```

브라우저가 자동으로 열린다. 기본 주소는 [로컬 지도](http://localhost:8000/index_lsh.html)와 [분석 보고서](http://localhost:8000/report_lsh.html)다. 포트가 사용 중이면 콘솔에 표시한 포트를 사용한다. HTML을 파일로 열면 API가 동작하지 않는다. 종료는 Ctrl+C다.

**키 없는 시연**에서는 가상 건물 35동, 국내 화재 원자료, 배포 모델과 Leaflet을 로컬에서 읽는다. 화면 가운데 ‘시연 역사’를 누른 뒤 환경 설정에서 평시와 건조·강풍을 번갈아 누른다. 인명피해 모드를 선택한 뒤 공동주택을 검색하면 소규모 사건과 전수 대조를 시험할 수 있다. 최초 유사 사례 색인에는 몇 초가 걸린다. 실시간 지도나 실제 조치원역의 점수로 인용하지 않는다.

**전국 조회**를 사용하려면 이 폴더의 `.env.example`을 `.env`로 복사하고 발급받은 키를 채운 뒤 재시작한다. 환경변수로도 설정할 수 있다. 저장소에 키를 올리지 않는다.

| 설정 | 기능과 범위 |
|---|---|
| `VWORLD_API_KEY`, `VWORLD_DOMAIN` | V-World 배경지도, 주소·장소 검색, 도로명건물·건물통합정보와 주변 POI. 등록 도메인을 실행 주소와 맞춘다. 16단계 이상 확대한다. |
| `BLDG_HUB_API_KEY` | 선택 사항. 공공데이터포털 건축HUB 표제부의 일반 인증키를 사용한다. 기존 `DATA_GO_KR_API_KEY`와 `FIRE_API_KEY`도 인식한다. |
| `UPSTAGE_API_KEY`, `UPSTAGE_MODEL` | 선택 사항. 사용 가능한 Solar 모델을 지정한다. 지도에서 생성 버튼을 눌렀을 때 분석 근거를 전송한다. CLI 감사는 아래처럼 `--no-llm`을 지정하면 호출하지 않는다. |
| Open-Meteo | 전국 조회 모드에서 지도 중심의 기온, 습도, 풍속과 한국 시각을 받는다. 키가 필요 없다. 수신 실패 시 예시 조건임을 표시한다. |

## 검증과 재생성

이미 학습한 JSON과 압축 원자료를 포함한다. 아래 명령은 각각 독립적으로 실행할 수 있다. 모델을 갱신할 때는 먼저 서버를 종료하고 완료 후 다시 실행한다.

```sh
python scripts/dataset.py
python scripts/mine_pcy_bonferroni_rules.py
python scripts/validate_scores.py
python scripts/compare_mining.py
python scripts/benchmark.py
python fire_pipeline.py --max-k 2 --top 3 --no-llm
python -m unittest discover -s tests -v
node tests/test_scores.js
```

- [후보 441쌍](data/candidates.json)과 [지도 규칙](data/jochiwon_pcy_bonferroni_rules.json), [인명 트리](data/casualty_tree.json)는 6개년 전체 학습 결과다. 규칙 파일 이름은 기존 코드와의 호환을 위해 유지했다.
- [학습 후보와 시험 기간별 판정](data/holdout.json), [표본별 성능과 구간](data/validation_report.json)은 2020–2023년 학습 후 2024–2025년에 시험한 결과다.
- [빈발쌍 대조](data/mining.json)와 [LSH 고정 질의 25개](data/lsh_benchmark.json)는 측정 환경에 따라 시간이 달라진다. 통합 CLI와 두 단독 CLI는 사후 정보까지 포함한 과거 사건 분석용이다. 지도 학습 입력과 구분한다.
- 선택 사항인 브라우저 검증은 `python -m pip install playwright`, `python -m playwright install chromium` 후 `python tests/browser.py`로 실행한다. 기존 Chromium을 쓰면 `CHROME_PATH`를 지정할 수 있다.
- 보고서 화면은 검색한 규칙을 CSV로 내려받고 현재 규칙 페이지와 연구 결과를 인쇄한다. 한 건물의 인쇄 버튼은 선택한 카드와 상세 점수, 사례를 출력한다. 동봉 PDF와 영상은 검증 당시의 고정본이다.

## Windows 배포

Windows에서 `python -m pip install pyinstaller==6.16.0` 후 `python build_app.py`를 실행한다. 빌드한 `dist/FireRiskMap.exe`를 자동 실행해 지도, 모델, 보고서, 유사 사례 API를 점검하고 종료한다. 실인증 설정 파일은 실행 파일 옆에 따로 둔다. Linux에서는 같은 스크립트로 Linux 바이너리 빌드와 실행을 확인했다. Windows에서의 검증은 남아 있다. 이전 제출 EXE는 옛 점수식을 포함해 이 폴더에 넣지 않았다.

기준 소스는 [팀 저장소 main 339dd850의 final](https://github.com/minkipper/apriori-solar-fire-mining/tree/339dd8506e3b79610dbc18d044ca71686f0e3599/final)이다. 이 폴더는 독립 실행할 수 있다. 외부 폴더의 소스나 설정을 복사할 필요가 없다. [Leaflet 고지](static/leaflet/LICENSE.txt)를 포함한다.

추가 검증은 `python scripts/check_lsh.py`로 실행한다. [합성 질의 120건](data/lsh_check.json)에서 전수 보충 전후의 결과를 비교했다. 역사·터미널 사례를 인용할 때는 ‘전수 대조로 다시 검색’을 사용한다.
