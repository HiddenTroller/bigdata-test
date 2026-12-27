/* 시도·시군구·읍면동 경계 (static/geo/regions.topo.json, 통계청 2018년 센서스 경계). TopoJSON을 GeoJSON으로 풀어 준다. */
"use strict";
const Regions = (() => {
  // 시도 이름을 지도에 쓸 두 글자로
  const SHORT = {"충청북도": "충북", "충청남도": "충남", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남"};
  const LABEL_AT = {"경기도": [37.25, 127.35]};  // 무게중심이 서울 바로 옆이라 이름표가 겹친다
  function decode(topo) {
    const {scale: [kx, ky], translate: [dx, dy]} = topo.transform;
    const arcs = topo.arcs.map(arc => {
      let x = 0, y = 0;
      return arc.map(([a, b]) => [(x += a) * kx + dx, (y += b) * ky + dy]);
    });
    const ring = indexes => {
      const out = [];
      for (const i of indexes) {
        const arc = i < 0 ? arcs[~i].slice().reverse() : arcs[i];
        for (let k = out.length ? 1 : 0; k < arc.length; k++) out.push(arc[k]);
      }
      return out;
    };
    const levels = {};
    for (const [level, object] of Object.entries(topo.objects)) {
      levels[level] = object.geometries.map((g, index) => {
        const polygons = (g.type === "Polygon" ? [g.arcs] : g.arcs).map(p => p.map(ring));
        const p = g.properties;
        const name = level === "sido" ? p.sido : level === "sgg" ? p.sgg : `${p.sgg} ${p.name}`;
        return {type: "Feature", properties: {level, index, name, sido: p.sido, sgg: p.sgg || p.sido, short: level === "sido" ? SHORT[p.sido] || p.sido.slice(0, 2) : level === "sgg" ? p.sgg.slice(p.sido.length + 1) || p.sido : p.name, ...place(polygons), ...(level === "sido" && LABEL_AT[p.sido] && {label: LABEL_AT[p.sido]})},
          geometry: {type: "MultiPolygon", coordinates: polygons}};
      });
    }
    return levels;
  }
  // 이름표 자리: 가장 넓은 조각의 무게중심. 범위: 화면에 걸치는지 보는 네모
  function place(polygons) {
    let best = 0, label = null, w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
    for (const [outer] of polygons) {
      let area = 0, cx = 0, cy = 0;
      for (let i = 0; i < outer.length - 1; i++) {
        const [x0, y0] = outer[i], [x1, y1] = outer[i + 1], cross = x0 * y1 - x1 * y0;
        area += cross; cx += (x0 + x1) * cross; cy += (y0 + y1) * cross;
        w = Math.min(w, x0); e = Math.max(e, x0); s = Math.min(s, y0); n = Math.max(n, y0);
      }
      if (Math.abs(area) > best) {best = Math.abs(area); label = [cy / (3 * area), cx / (3 * area)];}
    }
    return {label, area: best, box: [[s, w], [n, e]]};
  }
  return {decode};
})();
if (typeof module !== "undefined") module.exports = Regions;
