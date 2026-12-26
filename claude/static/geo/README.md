# 행정구역 경계

`regions.topo.json`은 통계청 2018년 센서스 경계(시도 17, 시군구 250, 읍면동 3,504)를 단순화한 것입니다.
원본은 [southkorea/southkorea-maps](https://github.com/southkorea/southkorea-maps)의 `kostat/2018` 변환본이고, 그 저장소는 KOSTAT 자료를 "Free to share or remix"로 안내합니다.

- 이름은 화재 기록과 맞게 고쳤습니다: 인천 남구 → 미추홀구, 강원특별자치도, 전북특별자치도, 군위군은 대구광역시.
- 2024년 이후에 바뀐 구(부천·화성의 일반구, 2026년 7월 개편)는 옛 경계로 그립니다.
- 읍면동을 16%로 단순화한 뒤 시군구와 시도로 합쳐서, 세 단계의 경계선이 서로 어긋나지 않습니다.

```bash
npx mapshaper emd.json -simplify 16% keep-shapes -clean \
  -dissolve sgg copy-fields=sido + name=sgg -dissolve sido + name=sido \
  -o regions.topo.json format=topojson quantization=60000 target=emd,sgg,sido
```
