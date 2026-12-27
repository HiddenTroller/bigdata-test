// 화면 점수 계산(static/score.js) 확인: node tests/test_scores.js
"use strict";
const assert = require("node:assert/strict");
const S = require("../static/score.js");
const Regions = require("../static/regions.js");
const model = require("../data/score_model.json"), rules = require("../data/pcy_rules.json"), stats = require("../data/regions.json");
const topo = JSON.parse(require("node:fs").readFileSync(__dirname + "/../static/geo/regions.topo.json", "utf8"));

assert(S.valid(model, rules));
assert(!S.valid(model, {pairs: []}));
assert(!S.valid({...model, metadata: {...model.metadata, n_fires: 1}}, rules));  // 다른 자료로 만든 파일을 섞으면 쓰지 않는다
assert(!S.valid(model, {...rules, metadata: {...rules.metadata, limits: {...rules.metadata.limits, prop: 1}}}));  // 피해 기준이 달라도 마찬가지다
const ready = S.prepare(model), night = {time: "시간대:심야(00-06)", season: "계절:겨울", humidity: 20, wind: 9}, day = {time: "시간대:주간(06-18)", season: "계절:봄", humidity: 50, wind: 2};

// 경계
assert.equal(S.humidity(29.9), "습도:건조(<30)");
assert.equal(S.humidity(30), "습도:보통(30-60)");
assert.equal(S.humidity(60), "습도:습함(60+)");
assert.equal(S.humidity(0), null);
assert.equal(S.humidity(101), null);
assert.equal(S.wind(4.9), null);
assert.deepEqual([79.9, 80, 100, 0, 19.9].map(S.gradeOf), ["B", "A", "A", "E", "E"]);
assert.deepEqual([S.time(5), S.time(6), S.time(17), S.time(18)].map(t => t.slice(4, 6)), ["심야", "주간", "주간", "야간"]);

// 피해마다 그 피해의 규칙만 걸린다
for (const r of rules.pairs) for (const t of S.TARGETS) assert.equal(S.rulesFor(rules.pairs, t, r.items).length, Number(r["pass_" + t]));

// 확인된 속성이 없으면 점수를 만들지 않는다. 일부만 모르면 점수가 범위 안에 있다
const steel = ["장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조", "구조(지붕):샌드위치패널", "건물규모:저층(1~2)", "연면적:500-1000㎡"];
assert.equal(S.evaluate(ready, "prop", [], night), null);
for (let n = 1; n <= steel.length; n++) for (const t of S.TARGETS) {
  const r = S.evaluate(ready, t, steel.slice(0, n), night);
  assert(r.low <= r.score && r.score <= r.high && r.probability > 0 && r.probability < 1);
  assert.equal(r.missing.length, S.BUILDING.length - new Set(steel.slice(0, n).map(i => S.BUILDING.find(g => S.GROUPS[g].includes(S.dimension(i))))).size);
}
assert(S.evaluate(ready, "prop", steel, night).probability > S.evaluate(ready, "prop", steel, day).probability);

// 소방대가 얼마나 빨리 오는 동네인지는 건물의 속성이 아니다. 그것만으로는 점수를 만들지 않고, 모르면 다섯 구간을 똑같이 섞는다
const [quick, late] = ["소방대 도착 매우 빠름", "소방대 도착 매우 늦음"].map(v => "동네:" + v);
for (const t of S.TARGETS) assert.equal(S.evaluate(ready, t, [late], night), null);
const [fast, unknown, slow] = [[...steel, quick], steel, [...steel, late]].map(b => S.evaluate(ready, "burn", b, night));
assert(fast.probability < unknown.probability && unknown.probability < slow.probability);
assert(unknown.low < unknown.high && !unknown.missing.length && fast.low === fast.high);

// 설명: 알고 있는 조건마다 하나씩, 크기 순으로
const why = S.contributions(ready, "prop", [...steel, late], night);
assert.deepEqual(new Set(why.map(c => c.name)), new Set(Object.keys(S.GROUPS)));
assert(why.every((c, i) => !i || Math.abs(why[i - 1].change) >= Math.abs(c.change)));

// 구역 경계: 모든 구역에 통계가 있고 이름표가 구역의 네모 안에 있다
const levels = Regions.decode(topo);
assert.deepEqual(["sido", "sgg", "emd"].map(l => levels[l].length), [17, 250, 3504]);
for (const lv of ["sido", "sgg", "emd"]) for (const {properties: p} of levels[lv]) {
  assert((lv === "sido" ? stats.sido.rows[p.sido] : stats.sgg.rows[p.sgg]).fires > 0);
  if (lv === "emd") {
    const row = stats.emd.rows[stats.emd.of[p.index]];
    assert(row.sgg === p.sgg && S.TARGETS.every(t => row.shown.now[t] >= 0 && row.shown.year[t] >= 0), p.name);
  }
  const [[s, w], [n, e]] = p.box;
  assert(p.label[0] >= s && p.label[0] <= n && p.label[1] >= w && p.label[1] <= e, p.name);
}
console.log("화면 점수·구역 확인 완료");
