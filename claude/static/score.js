/* 점수 계산. scripts/scoring.py와 같은 계산이며 tests/test_scoring.py가 두 결과를 맞춰 본다.
   계수·경계·조합은 모두 data/score_model.json에서 읽는다. 여기에 배점이나 가중치를 적지 않는다. */
"use strict";
const Scores = (() => {
  const GRADES = ["A", "B", "C", "D", "E"];
  const TARGETS = ["prop", "cas", "burn"];
  const dimension = item => item.split(":")[0];
  const order = (a, b) => a < b ? -1 : a > b ? 1 : 0;
  // 화면에 보이는 조건 이름 → 항목의 앞부분
  const GROUPS = {
    "용도": ["장소대", "장소중", "건물용도"], "구조": ["구조(기둥벽)"], "지붕": ["구조(지붕)"], "층수": ["건물규모"], "연면적": ["연면적"],
    "소방대 도착": ["동네"], "시간대": ["시간대"], "계절": ["계절"], "습도": ["습도"], "풍속": ["풍속"]
  };
  const BUILDING = ["용도", "구조", "지붕", "층수", "연면적"], ARRIVAL = "소방대 도착";
  const ARRIVALS = ["매우 빠름", "빠름", "보통", "늦음", "매우 늦음"].map(v => "동네:소방대 도착 " + v);
  const inGroup = (basket, name) => basket.filter(i => GROUPS[name].includes(dimension(i)));
  const hasBuilding = basket => BUILDING.some(name => inGroup(basket, name).length);

  const humidity = h => h == null || !(h > 0 && h <= 100) ? null : h < 30 ? "습도:건조(<30)" : h < 60 ? "습도:보통(30-60)" : "습도:습함(60+)";
  const wind = w => w != null && w >= 5 ? "풍속:5m/s이상" : null;
  const time = hour => hour < 6 ? "시간대:심야(00-06)" : hour < 18 ? "시간대:주간(06-18)" : "시간대:야간(18-24)";
  const season = month => month === 12 || month <= 2 ? "계절:겨울" : month <= 5 ? "계절:봄" : month <= 8 ? "계절:여름" : "계절:가을";
  const envItems = e => [e.time, e.season, humidity(e.humidity), wind(e.wind)].filter(Boolean);

  // ───── 준비: JSON을 찾기 쉬운 모양으로 바꾼다 ─────
  function prepare(data) {
    const models = {};
    for (const t of TARGETS) {
      const spec = data.targets[t];
      models[t] = {...spec, itemWeight: new Map(Object.entries(spec.items)), pairWeight: new Map(spec.pairs.map(([a, b, w]) => [a + "|" + b, w]))};
    }
    const {values, rows, blank} = data.combos;
    return {
      models, blank, metadata: data.metadata, annual: data.annual, envShares: data.env_shares, minMatch: data.min_match, range: data.range, values, rows,
      index: values.map(column => new Map(column.map((v, i) => [v.join("|"), i]))), tables: new Map(), options: new Map()
    };
  }

  // ───── 모르는 건물 속성: 과거 화재가 난 건물에서 나머지 조건이 같은 것의 비율대로 채운다 (scoring.Combos) ─────
  function matches(ready, parts, known, missing) {
    const key = known.join() + "/" + missing.join();
    let table = ready.tables.get(key);
    if (!table) {
      table = new Map();
      const empty = ready.index.map(m => m.get(""));
      for (const row of ready.rows) {
        if (!ready.blank && missing.some(k => row[k] === empty[k])) continue;  // blank이면 대장에도 적혀 있지 않은 것을 한 가지 값으로 친다
        const have = known.map(k => row[k]).join(), value = missing.map(k => row[k]).join();
        if (!table.has(have)) table.set(have, new Map());
        const counts = table.get(have);
        counts.set(value, (counts.get(value) || 0) + row[5]);
      }
      ready.tables.set(key, table);
    }
    return table.get(known.map(k => ready.index[k].get(parts[k])).join()) || new Map();
  }
  const total = counts => {let n = 0; for (const v of counts.values()) n += v; return n;};

  function optionsFor(ready, basket) {
    const parts = BUILDING.map(name => inGroup(basket, name).sort(order).join("|")), key = parts.join("/");
    if (ready.options.has(key)) return ready.options.get(key);
    const missing = [], out = [];
    let known = [];
    parts.forEach((v, k) => (v ? known : missing).push(k));
    if (missing.length) {
      let found = matches(ready, parts, known, missing);
      while (total(found) < ready.minMatch && known.length) {
        // 화재가 가장 많이 남는 쪽으로 조건 하나를 뺀다. 같으면 앞의 조건을 뺀다.
        let best = null, most = -1;
        for (const drop of known) {
          const fewer = known.filter(k => k !== drop), n = total(matches(ready, parts, fewer, missing));
          if (n > most) {most = n; best = fewer;}
        }
        known = best;
        found = matches(ready, parts, known, missing);
      }
      const all = total(found);
      for (const [value, n] of found) out.push({items: value.split(",").flatMap((i, j) => ready.values[missing[j]][+i]), share: n / all});
    } else out.push({items: [], share: 1});
    ready.options.set(key, out);
    return out;
  }
  // 소방대가 얼마나 빨리 오는 동네인지 모르면 다섯 구간을 똑같이 섞는다 (화재 수가 같게 나눈 구간이다)
  const withArrival = (options, basket) => inGroup(basket, ARRIVAL).length ? options :
    options.flatMap(o => ARRIVALS.map(item => ({items: [...o.items, item], share: o.share / ARRIVALS.length})));

  // ───── 예측 ─────
  function linear(model, items) {
    const known = [...new Set(items)].sort(order);
    let z = model.intercept;
    for (let i = 0; i < known.length; i++) {
      z += model.itemWeight.get(known[i]) ?? 0;
      for (let j = i + 1; j < known.length; j++) z += model.pairWeight.get(known[i] + "|" + known[j]) ?? 0;
    }
    return Math.round(z * 1e6) / 1e6;
  }
  const probability = z => 1 / (1 + Math.exp(-z));
  // 과거 화재의 몇 %보다 예측 피해율이 높은가
  function percentile(model, z) {
    let lo = 0, hi = model.cuts.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (model.cuts[mid] <= z) lo = mid + 1; else hi = mid;
    }
    return lo * 100 / (model.cuts.length + 1);
  }
  const gradeOf = score => GRADES[4 - Math.min(4, Math.floor(score / 20))];
  const cases = (ready, model, items) => withArrival(optionsFor(ready, items), items).map(o => ({z: linear(model, [...items, ...o.items]), share: o.share}));
  const mean = list => list.reduce((sum, c) => sum + c.share * probability(c.z), 0);
  const missing = basket => BUILDING.filter(name => !inGroup(basket, name).length);

  function evaluate(ready, target, basket, env) {
    if (!hasBuilding(basket)) return null;  // 확인된 건물 속성이 하나도 없으면 낮은 점수가 아니라 '판정 불가'
    const model = ready.models[target], items = [...basket, ...envItems(env)];
    const list = cases(ready, model, items).sort((a, b) => a.z - b.z), p = mean(list);
    const z = list.length === 1 ? list[0].z : Math.round(Math.log(p / (1 - p)) * 1e6) / 1e6;
    const score = percentile(model, z);
    const [low, high] = ready.range.map(at => {
      let reached = 0;
      for (const c of list) {
        reached += c.share;
        if (reached >= at - 1e-9) return percentile(model, c.z);
      }
      return percentile(model, list[list.length - 1].z);
    });
    const from = Math.min(low, score), to = Math.max(high, score);
    return {score, grade: gradeOf(score), probability: p, ratio: p / model.base_rate, low: from, high: to, lowGrade: gradeOf(from), highGrade: gradeOf(to), items, missing: missing(basket)};
  }

  // 그 조건을 알고 나서 예측 피해율이 얼마나 달라졌나. 건물과 동네의 속성은 '모를 때'와, 시간·날씨는 '평균적인 때'와 견준다.
  function contributions(ready, target, basket, env) {
    const model = ready.models[target], items = [...basket, ...envItems(env)], full = mean(cases(ready, model, items));
    return Object.keys(GROUPS).flatMap(name => {
      const mine = inGroup(items, name);
      if (!mine.length) return [];
      const rest = items.filter(i => !mine.includes(i));
      if (!hasBuilding(rest)) return [];  // 하나뿐인 속성은 견줄 것이 없다
      const usual = BUILDING.includes(name) || name === ARRIVAL ? mean(cases(ready, model, rest)) :
        ready.envShares[name].reduce((sum, [values, share]) => sum + share * mean(cases(ready, model, [...rest, ...values])), 0);
      return [{name, values: mine.map(i => i.slice(i.indexOf(":") + 1)), change: full - usual}];
    }).sort((a, b) => Math.abs(b.change) - Math.abs(a.change));
  }

  // 그 피해의 본페로니 검정을 통과한 규칙 가운데 이 건물·조건에 걸린 것. 조건 하나일 때보다 둘이 함께일 때 뚜렷이 잦은 규칙을 먼저 놓는다.
  function rulesFor(pairs, target, items) {
    const has = new Set(items);
    return pairs.filter(r => r["pass_" + target] && has.has(r.items[0]) && has.has(r.items[1]))
      .sort((a, b) => b["above_each_" + target] - a["above_each_" + target] || b["lift_" + target] - a["lift_" + target] || b.total_fires - a.total_fires);
  }

  function valid(data, rules) {
    return !!data?.metadata && data.combos?.rows?.length > 0 && Array.isArray(rules?.pairs) && rules.pairs.length > 0 && data.metadata.n_fires === rules.metadata?.n_fires &&
      data.metadata.limits?.prop > 0 && JSON.stringify(data.metadata.limits) === JSON.stringify(rules.metadata.limits) &&  // 피해의 기준이 같아야 규칙과 점수를 나란히 보여 줄 수 있다
      data.annual?.checked_grades && TARGETS.every(t => data.targets?.[t]?.cuts?.length > 0 && Number.isFinite(data.targets[t].intercept) && data.targets[t].base_rate > 0);
  }
  return {GRADES, TARGETS, GROUPS, BUILDING, ARRIVAL, dimension, hasBuilding, humidity, wind, time, season, envItems, prepare, linear, probability, percentile, gradeOf,
    missing, evaluate, contributions, rulesFor, valid};
})();
if (typeof module !== "undefined") module.exports = Scores;
