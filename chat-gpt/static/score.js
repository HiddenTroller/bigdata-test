"use strict";
const Scores = (() => {
  const levels = {
    prop: [[75, "위험 A", "#dc4541"], [60, "경고 B", "#ee8328"], [45, "주의 C", "#e9bd27"],
      [30, "보통 D", "#369dc8"], [0, "낮음 E", "#3baa80"]],
    cas: [[2, "매우 높음", "#511878"], [1.5, "높음", "#8d38c3"], [1, "보통", "#b06ce2"],
      [.6, "낮음", "#d6b3f5"], [0, "매우 낮음", "#ece2fd"]]
  };
  const band = (mode, value) => levels[mode].find(([min]) => value >= min);
  const clip = v => Math.min(100, Math.max(0, v));
  const humidity = h => "습도:" + (h < 30 ? "건조(<30)" : h < 60 ? "보통(30-60)" : "습함(60+)");
  const items = e => [e.time, e.season, humidity(e.humidity)];
  function rulesFor(rules, basket, mode) {
    return rules.filter(r => r["pass_" + mode] === true && r["lift_" + mode] > 1 &&
        r.items.every(item => basket.has(item)))
      .sort((a, b) => b["lift_" + mode] - a["lift_" + mode] || b.total_fires - a.total_fires);
  }
  function points(matches) {
    if (!matches.length) return 0;
    const boost = Math.min(matches.length - 1, 2) * 3;
    return Math.min(60, Math.round(Math.log2(matches[0].lift_prop) * 23 + boost));
  }
  function weather(p, e) {
    let delta = Math.max(0, 45 - e.humidity) * .14 - Math.max(0, e.humidity - 65) * .12 +
      Math.max(0, e.wind - 4) * .75;
    if (delta > 0) delta *= 1 + (p.neighbor_count_20m >= 4 ? .15 : 0) +
      (["일반목구조", "경량철골조(샌드위치패널)"].includes(p.structure) ? .15 : 0);
    return Math.round(delta);
  }
  function predict(tree, basket, area) {
    if (area > 0) basket.add("연면적:" + (area < 100 ? "100㎡미만" : area < 330 ? "100-330㎡" :
      area < 1000 ? "330-1000㎡" : "1000㎡이상"));
    const path = [];
    let node = tree;
    while (node.item) {
      const match = basket.has(node.item);
      const field = node.item.split(":")[0] + ":";
      const known = [...basket].some(x => x.startsWith(field));
      path.push(node.item + (match ? " ✓" : known ? " ×" : " (미확인 → 미매칭)"));
      node = match ? node.yes : node.no;
    }
    return {...node, path};
  }
  function validTree(node, depth = 0) {
    if (!node || depth > 6 || !(node.n > 0)) return false;
    return node.item ? typeof node.item === "string" && validTree(node.yes, depth+1) && validTree(node.no, depth+1)
      : Number.isFinite(node.rate) && node.rate >= 0 && node.rate <= 1 && Number.isFinite(node.lift) && node.lift >= 0;
  }
  function validRules(data) {
    return data?.metadata?.version === 2 && data.rules?.length > 0 &&
      data.rules.length === data.metadata.rule_count && data.rules.every(r =>
        Array.isArray(r.items) && r.items.length === 2 && ["prop","cas"].every(t =>
          typeof r["pass_" + t] === "boolean" && Number.isFinite(r["lift_" + t]) &&
          (!r["pass_" + t] || r["p_" + t] < data.metadata.bonferroni_alpha)));
  }
  function evaluate(p, e, mode, models) {
    const basket = new Set([...(p.static_basket || []), ...items(e)]);
    const matched = rulesFor(models.rules || [], basket, mode);
    const empty = reason => ({matched, label: reason, color: "#8896a7", score: null, display: "—"});
    if (mode === "prop" ? !models.rules : !models.tree) return empty("모델 없음");
    if (!p.static_basket?.length && !(mode === "cas" && p.total_area_m2 > 0)) return empty("정보 부족");
    if (mode === "cas") {
      const leaf = predict(models.tree, basket, p.total_area_m2);
      const score = clip(Math.round(leaf.lift / 3 * 100));
      const [, label, color] = band(mode, leaf.lift);
      return {matched, score, display: String(score), label, color, leaf};
    }
    const bonus = points(matched);
    const bounds = p.spatial_bounds.map(value => clip(value + bonus));
    const delta = weather(p, e);
    if (bounds[0] !== bounds[1]) return {...empty("일부 자료 누락"), display: bounds.join("–"), bonus, delta, bounds};
    const score = bounds[0];
    const [, label, color] = band(mode, score);
    return {matched, bonus, score, display: String(score), label, color, delta, bounds};
  }
  return {levels, band, items, humidity, rulesFor, points, weather, evaluate, validTree, validRules, clip};
})();
if (typeof module !== "undefined") module.exports = Scores;
