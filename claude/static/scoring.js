/* 점수 계산. scripts/scoring.py와 같은 계산이며 tests/test_scoring_parity.py가 두 결과를 맞춰 본다.
   브라우저에서는 window.FireScoring, Node에서는 require로 쓴다. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.FireScoring = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const WIND_ITEM = "풍속:5m/s이상";

  function humidityItem(hum) {
    if (hum === null || hum === undefined || !(hum > 0 && hum <= 100)) return null;
    return hum < 30 ? "습도:건조(<30)" : hum < 60 ? "습도:보통(30-60)" : "습도:습함(60+)";
  }

  function windItem(wind) {
    return wind !== null && wind !== undefined && wind >= 5 ? WIND_ITEM : null;
  }

  function timeItem(hour) {
    return hour < 6 ? "시간대:심야(00-06)" : hour < 18 ? "시간대:주간(06-18)" : "시간대:야간(18-24)";
  }

  function seasonItem(month) {
    if (month === 12 || month <= 2) return "계절:겨울";
    return month <= 5 ? "계절:봄" : month <= 8 ? "계절:여름" : "계절:가을";
  }

  function areaItem(gfa) {
    const a = Number(gfa);
    if (!Number.isFinite(a) || a <= 0) return null;
    return a < 100 ? "연면적:100㎡미만" : a < 330 ? "연면적:100-330㎡" : a < 1000 ? "연면적:330-1000㎡" : "연면적:1000㎡이상";
  }

  function environmentItems(env) {
    return [env.timeItem, env.seasonItem, humidityItem(env.humidity), windItem(env.wind)].filter(Boolean);
  }

  // target: "prop"(대형 재산피해) 또는 "cas"(인명피해). 그 피해의 검정을 통과한 규칙만 본다.
  function matchedRules(items, rules, target) {
    const has = new Set(items);
    return rules
      .filter((r) => r["pass_" + target] && has.has(r.items[0]) && has.has(r.items[1]))
      .sort((a, b) => b["lift_" + target] - a["lift_" + target] || b.total_fires - a.total_fires);
  }

  // 재산피해: 가장 큰 향상도 규칙의 백분위와 등급. 걸린 규칙이 없으면 0점 · E.
  function propertyScore(items, rules) {
    const matched = matchedRules(items, rules, "prop");
    if (!matched.length) return { score: 0, grade: "E", matched };
    return { score: matched[0].score_prop, grade: matched[0].grade_prop, matched };
  }

  // 인명피해: 결정 트리를 따라 내려가 도착한 잎.
  function casualtyLeaf(items, tree) {
    const has = new Set(items);
    const path = [];
    let node = tree;
    while (node.item) {
      const yes = has.has(node.item);
      path.push({ item: node.item, yes });
      node = yes ? node.yes : node.no;
    }
    return { score: node.score, grade: node.grade, rate: node.rate, lift: node.lift, n: node.n, pos: node.pos, path };
  }

  return { WIND_ITEM, humidityItem, windItem, timeItem, seasonItem, areaItem, environmentItems, matchedRules, propertyScore, casualtyLeaf };
});
