(async () => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const num = (v) => Number(v).toLocaleString();
  const pct = (v, d = 1) => `${(v * 100).toFixed(d)}%`;
  const pval = (p) => (p < 1e-300 ? "< 1e-300" : p < 0.001 ? p.toExponential(1) : p.toFixed(4));
  const tags = (items) => items.map((i) => `<span class="item-tag">${esc(i)}</span>`).join("");
  const load = async (name) => {
    const r = await fetch(`/data/${name}.json`);
    if (!r.ok) throw new Error(`data/${name}.json을 읽지 못했습니다 (HTTP ${r.status})`);
    return r.json();
  };

  $("btn-print").addEventListener("click", () => window.print());
  let rules, tree, val, bench, lsh;
  try {
    [rules, tree, val, bench, lsh] = await Promise.all(["pcy_bonferroni_rules", "casualty_tree", "validation_report", "mining_benchmark", "lsh_benchmark"].map(load));
  } catch (err) {
    $("load-error").hidden = false;
    $("load-error").textContent = err.message;
    return;
  }
  const m = rules.metadata;
  const b = m.bonferroni;
  const prop = val.targets.prop;
  const cas = val.targets.cas;
  const kept = (t) => `${t.retention.passed.future_lift_above_1}/${t.retention.passed.n}`;

  const kpi = (label, value, desc) => `<div class="kpi-card"><div class="label">${label}</div><div class="value">${value}</div><div class="desc">${desc}</div></div>`;
  $("kpis").innerHTML =
    kpi("건축물 화재 (2020–2025)", `${num(m.n_building_fires)}건`, `전체 화재 ${num(m.n_total_fires)}건 중 화재유형이 '건축,구조물'`) +
    kpi("PCY 후보 쌍", `−${pct(bench.chosen.reduction_vs_possible)}`, `${num(bench.possible_pairs)} → ${num(bench.chosen.c2_candidates)}쌍, A-Priori와 결과 ${bench.chosen.identical_to_apriori ? "일치" : "불일치"}`) +
    kpi("본페로니 통과 규칙", `${b.rules_adopted}개`, `재산 ${b.prop.passed} · 인명 ${b.cas.passed} (둘 다 ${b.rules_passing_both}) · 미래 유지 ${kept(prop)}, ${kept(cas)}`) +
    kpi("비슷한 화재 검색", `${lsh.lsh.median_ms}ms`, `중앙값. 화재 ${lsh.skipped_pct_mean}%를 건너뜀, 재현율@3 ${pct(lsh.recall_at_k)}`);

  $("population").textContent =
    `대형 재산피해 = 건축물 화재 피해액 상위 5% (${num(m.large_damage_threshold_thousand_krw)}천원 이상, ${num(m.n_large_damage)}건). ` +
    `인명피해 = 사상자 1명 이상 (${num(m.n_casualty)}건, ${pct(m.casualty_rate, 2)}). ${m.time_basis}.`;

  const stage = (cls, badge, title, text, list) =>
    `<article class="stage-card ${cls}"><span class="stage-badge">${badge}</span><h3>${title}</h3><p>${text}</p><div class="stage-metrics"><ul>${list.map((x) => `<li>${x}</li>`).join("")}</ul></div></article>`;
  $("stages").innerHTML =
    stage("s1", "1단계 · 빈발 쌍", "PCY (k=2)", `건물의 용도·구조·지붕·층수와 시간대·계절·습도·풍속을 항목으로 바꾸고, 해시 버킷 ${num(bench.chosen_n_buckets)}개로 후보를 미리 걸러 최소 지지도 ${pct(m.min_support, 0)} 이상인 쌍을 찾습니다.`, [
      `빈발 항목 ${m.pcy.l1_frequent_items}개 → 가능한 쌍 ${num(bench.possible_pairs)} → 후보 ${num(bench.chosen.c2_candidates)} → 빈발 쌍 ${num(bench.frequent_pairs)}`,
      `시간: A-Priori ${bench.apriori.seconds}초 / PCY ${bench.chosen.seconds}초`,
      `2회차 메모리(교재 방식): A-Priori ${num(bench.apriori.pass2_bytes)}바이트 / PCY ${num(bench.chosen.pass2_bytes)}바이트`,
      `항목 수가 적은 이 자료에서 PCY는 A-Priori보다 메모리를 ${bench.pcy_saves_memory ? "덜" : "더"} 쓰고, 시간도 ${bench.chosen.seconds < bench.apriori.seconds ? "덜" : "더"} 걸립니다.`,
    ]) +
    stage("s2", "2단계 · 우연 거르기", "본페로니 보정", `용도와 용도처럼 겹치는 조합을 뺀 ${b.n_pairs}쌍을 두 가지 피해로 검정해 모두 ${b.n_tests}번입니다. 유의수준은 0.05 ÷ ${b.n_tests} = ${b.alpha_adjusted.toExponential(2)}입니다. 전체 평균과 견준 피셔 검정과, 같은 해·시도의 화재끼리 견준 층화 검정을 모두 통과해야 합니다.`, [
      `대형 재산피해: 향상도 > 1인 ${b.prop.lift_above_1}쌍 중 통과 ${b.prop.passed}, 기각 ${b.prop.rejected}`,
      `인명피해: 향상도 > 1인 ${b.cas.lift_above_1}쌍 중 통과 ${b.cas.passed}, 기각 ${b.cas.rejected}`,
      `기각 가운데 ${b.prop.only_by_region + b.cas.only_by_region}쌍은 시도마다 건물과 피해 비율이 달라서 높아 보인 것입니다.`,
      "통과한 규칙은 골라내지 않고 모두 씁니다.",
    ]) +
    stage("s3", "3단계 · 실제 사례", "MinHash · LSH + Solar AI", `항목에 '걸린 규칙' 표시를 더해 ${lsh.hashes}개 해시로 요약하고 ${lsh.bands}밴드 × ${lsh.rows}행 버킷에서 비슷한 화재를 찾습니다. 찾은 사례는 Solar AI 체크리스트의 근거로 씁니다.`, [
      `화재 ${num(lsh.indexed_fires)}건, 서로 다른 조건 ${num(lsh.unique_patterns)}가지`,
      `중앙값: 화재 전수 ${lsh.full_scan_fires.median_ms}ms → 조건별 전수 ${lsh.full_scan_patterns.median_ms}ms → LSH ${lsh.lsh.median_ms}ms`,
      `무작위 질의 ${lsh.n_queries}개 기준 재현율@3 ${pct(lsh.recall_at_k)}, MinHash 평균 오차 ${lsh.minhash_mae}`,
    ]);

  $("score-rules").innerHTML = `
    <div class="model-box"><h3>🔥 대형 재산피해</h3><ul>
      <li>건물과 지금 조건에 걸린 재산피해 규칙 중 <strong>향상도가 가장 큰 것</strong>을 봅니다.</li>
      <li><strong>점수</strong> = 과거 건축물 화재 가운데 그보다 향상도가 낮은 화재의 비율(%). 걸린 규칙이 없으면 0점입니다(과거 화재의 ${pct(m.score.unmatched_share)}).</li>
      <li><strong>등급</strong> = 규칙에 걸린 화재를 향상도 순으로 4등분해 A–D, 걸린 규칙이 없으면 E.</li></ul></div>
    <div class="model-box"><h3>🚑 인명피해</h3><ul>
      <li>깊이 ${tree.max_depth}의 결정 트리(잎 ${tree.n_leaves}개)로 과거 화재를 나누고, 건물이 도착한 잎의 <strong>인명피해 비율</strong>을 봅니다.</li>
      <li><strong>점수</strong> = 과거 건축물 화재 가운데 비율이 더 낮은 잎에 든 화재의 비율(%).</li>
      <li><strong>등급</strong> = 모든 화재를 비율 순으로 5등분해 A–E.</li></ul></div>`;

  $("validation-lead").textContent =
    `${val.train_years[0]}–${val.train_years.at(-1)}년 ${num(val.n_train)}건으로 기준·규칙·점수표를 만들고, ${val.test_years[0]}–${val.test_years.at(-1)}년 ${num(val.n_test)}건에 그대로 적용했습니다. ` +
    "ROC-AUC는 0.5가 무작위, 1.0이 완벽입니다. 상위 10%는 점수가 가장 높은 10% 화재 중 실제로 피해가 난 비율입니다.";
  const table = (head, rows) => `<div class="table-wrap"><table><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
  $("validation").innerHTML = Object.values(val.targets)
    .map((t) => {
      const ci = t.methods.map;
      const methods = Object.entries(t.methods).map(
        ([k, r]) => `<tr class="${k === "map" ? "highlight" : ""}"><td>${esc(r.label)}</td><td>${r.auc.toFixed(4)}</td><td>${r.pr_auc.toFixed(4)}</td><td>${pct(r.top10_rate)} (평균의 ${r.top10_vs_base.toFixed(2)}배)</td></tr>`
      );
      const grades = t.grades.map((g) => `<tr><td>${g.grade}</td><td>${num(g.n)}</td><td>${pct(g.rate, 2)}</td><td>${g.vs_base.toFixed(2)}배</td></tr>`);
      const keep = [["passed", "본페로니 통과"], ["rejected", "본페로니 기각 (향상도 > 1)"]].map(([k, name]) => {
        const r = t.retention[k];
        return `<tr><td>${name}</td><td>${r.n}</td><td>${r.future_lift_above_1} (${pct(r.future_lift_above_1 / r.n)})</td><td>${r.future_significant_again} (${pct(r.future_significant_again / r.n)})</td><td>${r.mean_lift_train} → ${r.mean_lift_future}</td></tr>`;
      });
      return `
        <h3 class="sub">${esc(t.name)} · 시험 기간 평균 ${pct(t.base_rate, 2)}</h3>
        ${table(["방법", "ROC-AUC", "PR-AUC", "상위 10% 실제 피해"], methods)}
        <p class="muted">지도 점수 AUC 95% 구간 ${ci.auc_ci95.map((x) => x.toFixed(3)).join("–")}. 단순 기준과의 차이 95% 구간: AUC ${ci.auc_diff_ci95.map((x) => x.toFixed(4)).join(" ~ ")}, 상위 10% ${ci.top10_diff_ci95.map((x) => pct(x)).join(" ~ ")}p.</p>
        <div class="two-col">${table(["등급", "시험 화재", "실제 피해 비율", "평균 대비"], grades)}${table(["규칙 묶음", "규칙 수", "미래에도 향상도 > 1", "미래에 다시 유의", "평균 향상도"], keep)}</div>`;
    })
    .join("");

  const propTree = prop.methods.tree;
  const clear = (range) => (range[0] > 0 ? "뚜렷하게 높습니다" : range[1] < 0 ? "뚜렷하게 낮습니다" : "차이가 뚜렷하지 않습니다(95% 구간에 0이 들어감)");
  const versus = (t) => `${t.name}: 전체 순위(AUC)는 ${clear(t.methods.map.auc_diff_ci95)}, 상위 10% 적중률은 ${clear(t.methods.map.top10_diff_ci95)}.`;
  $("limits").innerHTML = [
    `재산피해를 결정 트리로 예측하면 AUC ${propTree.auc.toFixed(4)}, 지도에 쓰는 PCY 규칙은 ${prop.methods.map.auc.toFixed(4)}입니다. 지도는 과제 주제이고 근거를 조건 두 개로 바로 설명할 수 있는 PCY 규칙을 씁니다.`,
    `조건 하나만 보는 단순 기준과 견준 결과 — ${versus(prop)} ${versus(cas)}`,
    "규칙은 '함께 나타난다'는 뜻이지 원인이라는 뜻이 아닙니다.",
    "사용승인일, 주변 건물 수, 불을 쓰는 업소는 화재 기록에 없어 효과를 확인할 수 없으므로 점수에 넣지 않고 참고로만 보여 줍니다.",
    "화재가 난 건물의 기록만 있어서, 불이 날 확률은 이 자료로 계산할 수 없습니다.",
  ].map((x) => `<li>${esc(x)}</li>`).join("");

  // ───── 규칙 표 ─────
  let target = "prop";
  const lists = {
    prop: rules.rules.filter((r) => r.pass_prop).sort((x, y) => y.lift_prop - x.lift_prop),
    cas: rules.rules.filter((r) => r.pass_cas).sort((x, y) => y.lift_cas - x.lift_cas),
    rejected: rules.rejected,
  };
  Object.entries(lists).forEach(([k, v]) => ($(`cnt-${k}`).textContent = v.length));
  function draw() {
    const q = $("rule-search").value.trim();
    const rows = lists[target].filter((r) => !q || [...r.items, r.top_cause || ""].join(" ").includes(q));
    const rejected = target === "rejected";
    const head = ["#", "조건 쌍", rejected ? "피해 종류" : null, "향상도", "피해 / 전체", "p값 (두 검정 중 큰 값)", target === "prop" ? "점수 · 등급" : null, rejected ? null : "가장 많은 발화요인"].filter(Boolean);
    $("rules-head").innerHTML = `<tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr>`;
    $("rules-body").innerHTML =
      rows
        .map((r, i) => {
          const lift = rejected ? r.lift : r[`lift_${target}`];
          const count = rejected ? r.count : r[`count_${target}`];
          const p = rejected ? Math.max(r.p, r.p_same) : Math.max(r[`p_${target}`], r[`p_same_${target}`]);
          const cells = [i + 1, tags(r.items)];
          if (rejected) cells.push(r.target === "prop" ? "대형 재산피해" : "인명피해");
          cells.push(`<span class="pill ${rejected ? "pill-rej" : target === "prop" ? "pill-prop" : "pill-cas"}">${lift.toFixed(2)}배</span>`, `${num(count)} / ${num(r.total_fires)}`, `<code>${pval(p)}</code>`);
          if (target === "prop") cells.push(`${r.score_prop.toFixed(1)} · ${r.grade_prop}`);
          if (!rejected) cells.push(esc(r.top_cause));
          return `<tr>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`;
        })
        .join("") || `<tr><td colspan="${head.length}" class="muted">조건에 맞는 규칙이 없습니다.</td></tr>`;
  }
  $("rule-tabs").addEventListener("click", (e) => {
    const button = e.target.closest(".tab-btn");
    if (!button) return;
    document.querySelectorAll("#rule-tabs .tab-btn").forEach((x) => x.classList.toggle("active", x === button));
    target = button.dataset.target;
    draw();
  });
  $("rule-search").addEventListener("input", draw);
  draw();
})();
