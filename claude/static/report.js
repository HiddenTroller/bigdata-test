/* 분석 보고서. 모든 숫자는 data/의 결과 파일에서 읽는다. */
"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const fmt = v => Number(v).toLocaleString("ko-KR");
  const pct = (v, d = 1) => (100 * v).toFixed(d) + "%";
  const NAMES = {prop: "재산피해", cas: "인명피해", burn: "확산"}, TARGETS = ["prop", "cas", "burn"];
  const COLOR = {prop: "var(--prop)", cas: "var(--cas)", burn: "var(--burn)"};
  const html = (id, value) => {$(id).innerHTML = value;};
  const table = (id, head, rows, {now = [], text = false} = {}) => html(id, `<table${text ? ' class="text"' : ""}><thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((r, i) => `<tr${now.includes(i) ? ' class="now"' : ""}>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
  const sec = s => `${s.mean.toFixed(2)} ± ${s.sd.toFixed(2)}초`;
  const kb = b => b >= 1e6 ? (b / 1e6).toFixed(2) + "MB" : (b / 1e3).toFixed(1) + "KB";
  const won = v => fmt(Math.floor(v / 10)) + "만 원";
  const man = v => fmt(Math.round(v / 1e4)) + "만";

  async function start() {
    const files = ["pcy_rules", "validation_report", "mining", "submission_check", "comparison", "sensitivity", "lsh_benchmark", "lsh_check", "small_fires", "audit", "score_model", "pair_checks", "occurrence", "building_links", "regions", "open_issues", "limits_check"];
    const [rules, v, m, sub, cmp, sens, lsh, check, small, audit, model, pairs, occ, links, regions, open, lim] = await Promise.all(files.map(async f => {
      const r = await fetch(`data/${f}.json`);
      if (!r.ok) throw Error(`data/${f}.json을 읽지 못했습니다. python reproduce.py로 다시 만드세요.`);
      return r.json();
    }));
    const meta = rules.metadata, T = v.targets, all = m.basic.all, bld = m.basic.building;
    if (meta.n_fires !== v.n_train + v.n_test || meta.n_fires !== bld.n || meta.n_fires !== model.metadata.n_fires || meta.n_fires !== occ.metadata.n_building_fires) throw Error("결과 파일들이 서로 다른 자료로 만들어졌습니다. python reproduce.py로 다시 만드세요.");

    // 요약
    const kept = T.prop.retention.passed, N = v.nation.targets, was = lim.methods.recorded, matched = lim.methods[lim.best], times = x => x.toFixed(2) + "배";
    html("summary", [
      `소방청 화재 ${fmt(meta.n_all_fires)}건 가운데 건축물 화재 ${fmt(meta.n_fires)}건을 썼다 (${meta.years.join("–")}년).`,
      `PCY는 후보 쌍을 ${fmt(all.possible_pairs)}개에서 ${fmt(all.pcy_candidates)}개로 ${pct(all.reduction)} 줄였고 결과는 A-Priori와 같았다. 시간은 오히려 더 걸렸다 (${all.seconds.apriori.mean.toFixed(1)}초 대 ${all.seconds.pcy.mean.toFixed(1)}초).`,
      `${fmt(meta.n_tests)}번의 검정에 본페로니 보정을 해 ${TARGETS.map(t => `${NAMES[t]} ${meta.tally[t].passed}개`).join(", ")}의 규칙을 남겼다. 2020–2023년에 통과한 재산피해 규칙 ${kept.n}개는 2024–2025년에도 ${kept.lift_above_1 === kept.n ? "모두" : kept.lift_above_1 + "개가"} 평균보다 위험했다.`,
      `재산피해는 물가와 시도마다의 기록 방식을 맞춘 금액으로 쟀다. 조건이 비슷한 화재인데도 시도마다 보통 ${times(was.confirmed_on.gap)}씩 어긋나던 차이가 ${times(matched.confirmed_on.gap)}로 줄었다 (2024–2025년).`,
      `지도 점수의 재산피해 AUC(${T.prop.methods.map.auc.toFixed(3)})는 조건 하나(${T.prop.methods.single.auc.toFixed(3)}), 결정 트리(${T.prop.methods.tree.auc.toFixed(3)}), 예전 배점(${T.prop.methods.team.auc.toFixed(3)})보다 높다. 인명피해는 어느 방법도 잘 맞히지 못한다 (AUC ${T.cas.methods.map.auc.toFixed(3)}).`,
      `건축물대장의 건물 ${man(links.register.total)} 동을 직접 세어 구한 발생률까지 곱하면, 2020–2023년으로 위험이 높다고 본 전국 건물 10%에서 2024–2025년 큰 재산피해의 ${pct(N.prop.ranking.both.capture["10%"], 0)}, 인명피해의 ${pct(N.cas.ranking.both.capture["10%"], 0)}, 확산의 ${pct(N.burn.ranking.both.capture["10%"], 0)}가 났다.`,
      `점수는 조건이 같은 건물들의 순위다. 건물 한 동에 불이 날 확률이나 공식 안전등급이 아니다. 고쳐도 남는 오류 ${open.n_data}가지는 9절에 원인과 없애는 방법을 적었다.`
    ].map(s => `<li>${s}</li>`).join(""));

    // 1
    html("data", `화재유형이 ‘건축,구조물’인 화재만 분석했다. 전체 ${fmt(meta.n_all_fires)}건에는 차량·임야 화재도 들어 있다. 피해는 세 가지로 나눠 따로 다룬다.`);
    const LIMIT = {prop: `상위 5% (2025년 가격으로 ${won(meta.limits.prop)} 이상)`, cas: "사상자 1명 이상", burn: "불이 난 층을 넘어 건물 전체나 옆 건물까지 번짐"};
    table("targets", ["피해", "기준", "해당 화재", "비율", "쓴 자료"], TARGETS.map(t => [`<b>${NAMES[t]}</b>`, LIMIT[t], fmt(meta.positives[t]) + "건", pct(meta.base_rates[t], 2), `${t === "burn" ? "2021–2025" : "2020–2025"}년 ${fmt(meta.n_known[t])}건`]));
    const major = T.prop.official_major;
    html("official", `소방청의 ‘대형화재’는 사망 5명, 사상자 10명, 재산피해 50억 원 가운데 하나를 넘은 화재로 이보다 훨씬 드물다. 시험 기간에 ${major.n}건이 있었고, 그중 ${major.by_grade.A}건이 재산피해 A등급이었다.`);
    const money = lim.price.years, up = lim.price.largest_over_smallest, rec = Object.values(audit.recording_by_sido), price = rec.map(r => r.damage_per_m2_thousand_krw), years = lim.chosen_on_years;
    html("price", `재산피해는 소방서가 적은 추정액이라 물가와 함께 오른다. 상위 5%에 드는 금액이 ${money[0].year}년 ${won(money[0].recorded)}에서 ${money.at(-1).year}년 ${won(money.at(-1).recorded)}으로 올랐다. 건설공사비지수로 모두 ${lim.price.base_year}년 가격으로 바꾸면 가장 큰 해가 가장 작은 해의 ${times(up.recorded)}이던 것이 ${times(up.real)}로 줄어든다.`);
    html("record", `적는 방식도 시도마다 다르다. 10㎡ 이상 탄 화재에서 ㎡당 피해액의 중앙값이 ${Math.min(...price).toFixed(0)}천 원인 곳도, ${Math.max(...price).toFixed(0)}천 원인 곳도 있다. 그래서 용도·연면적·번진 범위가 같은 화재라면 어느 시도에서나 같은 비율로 큰 피해가 되도록, 시도마다의 배율을 구해 금액을 맞췄다. 번진 범위는 소방서가 ‘발화지점만, 발화층만, 여러 층, 건물 전체, 옆 건물’ 가운데 하나로 적은 값이다.`);
    table("limit-methods", ["기준을 정한 방법", `남은 차이<br><small>${years[0]}–${years.at(-1)}년</small>`, "남은 차이<br><small>2024–2025년</small>", "진압이 오래 걸린<br>화재와의 상관"],
      Object.values(lim.methods).map(r => [esc(r.label), times(r.chosen_on.gap), times(r.confirmed_on.gap), r.confirmed_on.rank_60.toFixed(2)]), {now: [Object.keys(lim.methods).indexOf(lim.best)]});
    html("limit-note", `남은 차이는 용도·연면적과 불을 끄는 데 걸린 시간이 같은 화재끼리 견줘, 큰 피해의 비율이 시도마다 보통 몇 배 어긋나는지다. 1배면 차이가 없다. 끄는 데 걸린 시간은 배율을 구할 때 쓰지 않았다. 방법은 ${years[0]}–${years.at(-1)}년에서 한 해씩 빼며 골랐다. 마지막 칸은 큰 피해가 잦은 시도일수록 1시간 넘게 탄 화재도 많은지를 본 순위 상관이다. 시도마다 상위 5%를 잘라 내면 이 상관이 ${lim.methods.own.confirmed_on.rank_60.toFixed(2)}로 떨어진다. 불이 정말 크게 번지는 시도의 차이까지 지워 버리기 때문이다.`);
    table("limit-sido", ["시도", "화재", "배율", "기준 금액<br><small>2025년 가격</small>", "큰 피해 비율<br><small>맞추기 전 → 뒤</small>", "건물 전체·<br>옆 건물로 번짐", "1시간 넘게<br>탄 화재"],
      Object.entries(lim.sido).map(([s, r]) => [s, fmt(r.fires), times(r.ratio), won(r.limit), `${pct(r.before)} → <b>${pct(r.after)}</b>`, pct(r.wide), pct(r.over_hour)]));
    html("burn-note", `확산도 바꿨다. 전에는 소실면적(㎡) 상위 5%로 쟀는데, 소실면적을 0으로 적은 비율이 시도마다 ${pct(Math.min(...rec.map(r => r.zero_burnt_area)), 0)}에서 ${pct(Math.max(...rec.map(r => r.zero_burnt_area)), 0)}까지 달랐다. 그 비율은 1시간 넘게 탄 화재의 비율과 아무 관계가 없었고(순위 상관 ${lim.burn.area.confirmed_on.rank_60.toFixed(2)}), 번진 범위로 재면 ${lim.burn.reach.confirmed_on.rank_60.toFixed(2)}다. 그 대신 뜻이 달라졌다. ㎡는 큰 건물일수록 넓지만, 건물 전체나 옆 건물로 번지는 일은 작은 건물일수록 잦다. 연면적 ${lim.burn_by_area[0].label.replace("미만", " 미만")} 건물에서는 ${pct(lim.burn_by_area[0].reach, 0)}, ${lim.burn_by_area.at(-1).label.replace("이상", " 이상")} 건물에서는 ${pct(lim.burn_by_area.at(-1).reach, 0)}다. 맞추고도 시도의 차이가 다 없어지지는 않아, 시도끼리의 비율은 순위 정도로만 읽어야 한다.`);

    // 2
    table("mining", ["자료", "가능한 쌍", "PCY 후보", "빈발 쌍", "시간 A-Priori", "시간 PCY", "2회차 메모리"],
      [all, bld].map(r => [`${r.label}<br><small>${fmt(r.n)}건, 최소 지지도 1%</small>`, fmt(r.possible_pairs), `${fmt(r.pcy_candidates)} <small>(−${pct(r.reduction)})</small>`, fmt(r.frequent_pairs), sec(r.seconds.apriori), sec(r.seconds.pcy), `${kb(r.apriori_bytes)} / ${kb(r.pcy_bytes)}`]));
    html("mining-note", `시간은 순서를 번갈아 5번씩 잰 평균과 표준편차다. 같은 장바구니를 묶어 세도록 고쳐 건축물 화재에서 A-Priori는 ${m.before.seconds.apriori.mean.toFixed(1)}초에서 ${bld.seconds.apriori.mean.toFixed(2)}초로, PCY는 ${m.before.seconds.pcy.mean.toFixed(1)}초에서 ${bld.seconds.pcy.mean.toFixed(2)}초로 줄었다. 고치기 전 문서의 시간은 메모리 추적기를 켜고 재서 실제보다 훨씬 길었다.`);
    table("detail", ["항목", "최소 지지도", "가능한 쌍", "PCY 후보", "메모리 A-Priori", "메모리 PCY", "시간 A-Priori", "시간 PCY"],
      m.details.map(r => [`${r.label}<br><small>${fmt(r.items)}종</small>`, pct(r.support), fmt(r.possible_pairs), fmt(r.pcy_candidates), kb(r.apriori_bytes), kb(r.pcy_bytes), sec(r.seconds.apriori), sec(r.seconds.pcy)]));

    // 3
    html("testing", `건축물 화재에서 1% 이상 나온 쌍 ${fmt(meta.n_pairs)}개를 피해 세 가지로 검정하면 ${fmt(meta.n_tests)}번이다. 이렇게 많이 검정하면 우연히 유의해 보이는 쌍이 나오므로 유의수준을 0.05 ÷ ${fmt(meta.n_tests)}까지 낮췄다 (${meta.alpha_adjusted.toExponential(2)}). 어떤 쌍을 검정할지는 피해를 보지 않고 정했다. 전체 평균과 견준 피셔 검정과, 같은 해·같은 시도의 화재끼리 견준 층화 검정을 모두 통과해야 규칙으로 쓴다.`);
    table("rules-future", ["2020–2023년 검정", "쌍", "2024–2025년에도 평균 이상", "다시 유의", "평균 향상도"],
      TARGETS.flatMap(t => [["passed", "통과"], ["rejected", "기각"]].map(([k, label]) => {const r = T[t].retention[k]; return [`${NAMES[t]} ${label}`, r.n, `${r.lift_above_1} (${pct(r.lift_above_1 / r.n, 0)})`, r.significant_again, `${r.mean_lift_train.toFixed(2)} → ${r.mean_lift_test.toFixed(2)}`];})));
    const sf = pairs.shuffled, f1 = sf.fisher.targets.prop, both = sf.both;
    html("shuffled", `시도마다 건물의 구성과 피해 비율이 함께 다르다. 그래서 전체 평균과만 견주면 건물 조건과 관계가 없어도 통과하는 쌍이 생긴다. 이를 확인하려고 같은 해·같은 시도 안에서 피해를 무작위로 섞고 똑같은 검정을 ${fmt(sf.repeats)}번 되풀이했다. 피셔 검정만 쓰면 섞은 자료에서도 재산피해 규칙이 평균 ${f1.mean.toFixed(0)}개, 많으면 ${f1.max}개 통과했다. 층화 검정을 더하면 세 피해를 합쳐 하나라도 통과한 것이 ${fmt(sf.repeats)}번 가운데 ${fmt(Math.round(both.all.share_with_any * sf.repeats))}번뿐이다. 실제 자료에서는 ${TARGETS.map(t => `${NAMES[t]} ${both.targets[t].observed}개`).join(", ")}가 통과했다. 층화 검정에서 ${TARGETS.map(t => meta.tally[t].only_by_region).reduce((a, b) => a + b)}개가 지역 차이로 걸러졌다.`);
    const together = rules.pairs.find(r => r.items.includes("구조(기둥벽):철골조") && r.items.includes("시간대:심야(00-06)"));
    table("together", ["피해", "규칙", "조건 하나일 때 각각보다 높음", "연도·시도·연면적·용도를 맞춰도 높음"], TARGETS.map(t => {const r = pairs.matched.targets[t]; return [NAMES[t], r.rules, `${r.above_each} (${pct(r.above_each / r.rules, 0)})`, `${r.above_each_matched} (${pct(r.above_each_matched / r.rules, 0)})`];}));
    html("together-note", `향상도는 전체 평균과 견준 값이라, 한 조건만으로 이미 위험하면 그 조건이 든 쌍도 높게 나온다. 두 조건이 함께일 때가 각각일 때보다 뚜렷하게 높은 규칙은 일부다. 철골조와 심야가 그런 예다. 둘 다 맞으면 ${pct(together.rate_prop)}, ${together.items.map((x, k) => `${esc(x.slice(x.indexOf(":") + 1).replace("(00-06)", ""))}만 맞으면 ${pct(together.alone_prop[k])}`).join(", ")}다. 나머지 규칙은 한 조건의 효과가 이어진 것으로 읽어야 한다.`);
    table("reproduce", ["실험 조건", "후보 쌍", "통과", "유지 (향상도 1.15 이상)", "다시 유의", "기각한 쌍의 유지"],
      Object.values(sub.steps).map(s => [s.label, s.pairs, s.passed, `${s.passed_kept}/${s.passed}`, s.passed_significant_again, `${s.rejected_kept}/${s.rejected}`]), {now: [0]});

    // 4
    html("split", `2020–2023년 화재 ${fmt(v.n_train)}건으로 피해 기준(재산피해 ${won(v.limits.prop)}과 시도마다의 배율), 규칙, 가중치를 모두 정하고 2024–2025년 화재 ${fmt(v.n_test)}건에 매겼다. 규제 세기 같은 설정은 2020–2023년 안에서 한 해씩 빼 가며 골랐고 시험 기간은 보지 않았다. 확산은 번진 범위가 적힌 2021–2023년 ${fmt(T.burn.n_train)}건으로 배웠다.`);
    const top = Math.max(...TARGETS.flatMap(t => T[t].grades.map(x => x.rate)));  // 세 피해를 같은 눈금으로 그린다
    html("grades", TARGETS.map(t => {
      const g = T[t].grades, base = T[t].base_rate_test;
      return `<div><h4>${NAMES[t]}</h4><div class="average" style="--at:${base / top}">${g.map(x => `<div class="hbar" title="${x.grade}등급 ${fmt(x.n)}건 가운데 ${fmt(x.hits)}건, 95% 구간 ${pct(x.ci95[0])}–${pct(x.ci95[1])}"><span>${x.grade}</span><i style="width:${100 * x.rate / top}%;background:${COLOR[t]}"></i><b>${pct(x.rate)}</b></div>`).join("")}</div><p class="soft">점선 평균 ${pct(base)}, A는 E의 ${(g[0].rate / g[4].rate).toFixed(1)}배</p></div>`;
    }).join(""));
    const order = ["map", "with_region", "items_only", "tree", "best_rule", "single", "team", "official"];
    table("methods", ["방법", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "상위 10%"]), "재산 Brier"],
      order.map(k => [esc(T.prop.methods[k].label.replace(/ \(깊이.*\)/, "")), ...TARGETS.flatMap(t => [T[t].methods[k].auc.toFixed(3), pct(T[t].methods[k].top10_rate)]), T.prop.methods[k].brier.toFixed(4)]), {now: [0]});
    html("calibration", TARGETS.map(t => {
      const c = T[t].methods.map.curve, top = Math.max(...c.flatMap(p => [p.predicted, p.observed])) * 1.08, W = 250, H = 170, L = 38, B = 28;
      const x = p => L + (W - L - 8) * p / top, y = p => H - B - (H - B - 8) * p / top, ticks = [0, .5, 1].map(k => k * top);
      return `<div><h4>${NAMES[t]}</h4><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${NAMES[t]} 예측 비율과 실제 비율">
        ${ticks.map(k => `<line x1="${L}" x2="${W - 8}" y1="${y(k)}" y2="${y(k)}" stroke="#e2e8f0"/><text x="${L - 5}" y="${y(k) + 4}" text-anchor="end">${pct(k, 0)}</text><text x="${k === top ? W - 2 : x(k)}" y="${H - B + 15}" text-anchor="${k === top ? "end" : "middle"}">${pct(k, 0)}</text>`).join("")}
        <line x1="${x(0)}" y1="${y(0)}" x2="${x(top)}" y2="${y(top)}" stroke="#94a3b8" stroke-dasharray="5 4"/>
        <polyline fill="none" stroke="${COLOR[t]}" stroke-width="2" points="${c.map(p => `${x(p.predicted)},${y(p.observed)}`).join(" ")}"/>
        ${c.map(p => `<circle cx="${x(p.predicted)}" cy="${y(p.observed)}" r="4" fill="${COLOR[t]}" stroke="#fff" stroke-width="1.5"><title>예측 ${pct(p.predicted)}, 실제 ${pct(p.observed)} (${fmt(p.n)}건)</title></circle>`).join("")}
        <text x="${W - 8}" y="${H - 1}" text-anchor="end">예측 비율</text></svg></div>`;
    }).join(""));
    const guess = t => {const r = T[t].methods.map; return `${NAMES[t]} ${pct(r.mean_predicted)} 대 ${pct(r.observed)}`;}, B4 = cmp.versions.before.own_report.prop;
    html("calibration-note", `예측이 낮은 화재부터 10묶음으로 나눠 묶음마다 예측(가로)과 실제(세로)를 찍었다. 점선에 가까울수록 잘 맞는다. 전체 평균은 예측 대 실제로 ${TARGETS.map(guess).join(", ")}다. 물가를 맞추기 전에는 재산피해가 ${pct(B4.mean_predicted)} 대 ${pct(B4.observed)}로 더 크게 어긋났다.`);
    const Q = cmp.questions, VERSION = {main: "제출본", chatgpt: "1차 수정본", claude: "2차 수정본", revised: "3차 수정본", before: "4차 수정본", now: "지금"}, keys = Object.keys(VERSION).filter(k => Q.prop_now.rows[k]);
    table("versions", ["판", "재산피해<br><small>지금 기준</small>", "재산피해<br><small>4차 기준</small>", "재산피해<br><small>제출본 기준</small>", "인명피해", "확산<br><small>번진 범위</small>", "확산<br><small>소실면적</small>"],
      keys.map(k => [VERSION[k], ...["prop_now", "prop_before", "prop_old", "cas", "burn", "burn_before"].map(q => Q[q].rows[k]?.auc.toFixed(3) ?? "없음")]), {now: [keys.length - 1]});

    // 5
    const F = links.found, O = occ.metadata, G = occ.registered_share;
    html("year-intro", `4절의 점수는 이미 불이 난 화재끼리 견준 것이다. 그것만으로는 어느 건물에서 불이 자주 나는지 알 수 없다. 그래서 국토교통부 건축물대장의 건물 ${fmt(links.register.total)}동을 한 동씩 세어 발생률을 구하고, 여기에 4절의 피해율을 곱했다.`);
    html("linking", `화재 기록에는 번지가 없지만 층수·연면적·건축면적이 있다. 소방청의 다른 자료와 이어 2020–2023년 화재의 읍면동을 알아낸 뒤(${pct(links.emd.building_joined / links.emd.building_fires)}), 그 동네의 대장에서 값이 똑같은 건물을 찾았다. 층수와 연면적이 같은 건물이 있는 화재는 ${pct(F.here)}다. 비슷한 크기의 건물이 비슷하게 많은 엉뚱한 동네에서 찾으면 ${pct(F.elsewhere)}로 줄어든다. 건축면적까지 같은 건물이 딱 하나인 화재는 ${pct(F.exact)}이고 엉뚱한 동네에서는 ${pct(F.exact_elsewhere)}뿐이다. 이 차이만큼은 우연이 아니라 정말 그 건물에서 난 불이다.`);
    const sizes = ["50㎡ 미만", "50–100㎡", "100–200㎡", "200㎡ 이상"], EXAMPLE = {"가설": "컨테이너, 비닐하우스", "그 밖의 건물": "기타 건축물, 작업장"}, [one, two] = ["1층", "2층"].map(f => G.filter(r => r.floors === f || !r.floors));
    table("registered", ["대장에 있는 건물에서 난 비율", ...[["1층", one], ["2층", two]].flatMap(([f]) => sizes.slice(0, 3).map(x => `${f}<br>${x}`))],
      one.map((r, i) => [esc(r.group) + (EXAMPLE[r.group] ? `<br><small>${EXAMPLE[r.group]}</small>` : ""), ...[r, two[i]].flatMap(x => x.share.slice(0, 3).map(v => pct(v, 0)))]));
    html("registered-note", `장소와 층수가 같은 200–1,000㎡ 건물에 견준 값이다. 200㎡ 이상이거나 3층 이상인 건물은 모두 대장에 있다고 봤다. 작은 창고와 점포, 가설 건물의 화재는 대장에 없는 건물에서 난 것이 많다. 이런 화재까지 대장의 건물 수로 나누면 작은 건물이 실제보다 위험해 보인다. 그래서 건축물 화재 ${fmt(O.n_building_fires)}건 가운데 대장의 건물에서 난 몫 ${fmt(O.n_used)}건(${pct(O.n_used / O.n_building_fires, 0)})만 분자로 썼다. 모두 나누면 1만 동에서 해마다 ${O.recorded_rate.toFixed(1)}건, 대장의 건물만 보면 ${O.used_rate.toFixed(1)}건이다. 공장과 축사의 화재에는 단지 전체의 연면적이 적힐 때도 많다. 3,000–10,000㎡로 적힌 화재 가운데 그것이 건물 하나의 연면적인 비율은 점포 등 상업용에서 ${pct(occ.own_size["상업용"][6], 0)}, 공장에서 ${pct(occ.own_size["공장"][6], 0)}, 축사에서 ${pct(occ.own_size["동물및식물관련시설"][6], 0)}다. 나머지는 용도와 층수가 같은 더 작은 건물에 나눠 셌다. 거꾸로 4층 이상인데 100㎡가 안 되게 적힌 화재는 거의 다 불이 난 세대나 점포의 면적이라서 더 큰 건물에 넣었다.`);
    const plants = [0, 1, 2, 3, 4].map(u => Math.max(0, links.building_use["공장"].reduce((n, floor) => n + floor[3][u], 0)));
    html("uses-note", `화재 기록의 장소도 건물의 용도와 다를 때가 많다. 불이 난 곳의 쓰임을 적기 때문이다. 300–500㎡ 공장의 화재라고 적힌 것 가운데 대장에도 공장인 건물은 ${pct(plants[2] / plants.reduce((a, b) => a + b), 0)}뿐이고, 나머지는 대부분 근린생활시설이다. 그래서 화재를 대장의 용도에 나눠 셌다. 비율은 장소·층수·연면적마다 이어진 건물에서 구했다.`);
    const highest = Math.max(...Object.values(occ.direct).flat().map(r => r.rate)), bars = (name, key) => `<div><h4>${name}</h4>${occ.direct[key].map(r => `<div class="hbar wide" title="화재 ${fmt(r.fires)}건, 건물 ${fmt(r.buildings)}동, 95% 구간 ${r.ci95[0]}–${r.ci95[1]}"><span>${r.label.replace("이상", " 이상").replace("미만", " 미만")}</span><i style="width:${100 * r.rate / highest}%;background:var(--gray)"></i><b>${r.rate.toFixed(0)}</b></div>`).join("")}</div>`;
    html("occurrence", bars("용도별", "use") + bars("층수별", "floors") + bars("연면적별", "area"));
    const smallest = occ.direct.area[0].rate, largest = occ.direct.area.at(-1).rate, off = [...occ.official.floors, ...occ.official.area].map(r => r.ratio);
    html("occurrence-note", `2020–2025년의 평균이고 세 그림의 눈금은 같다. 큰 건물의 값이 높은 것은 한 동 안에 세대와 시설이 많기 때문이지 관리가 나쁘다는 뜻이 아니다. 면적으로 나누면 오히려 뒤집힌다. 100㎡ 미만 건물은 연면적 100만㎡마다 적어도 ${smallest.toFixed(0)}건, 1만㎡ 이상 건물은 많아야 ${(largest / 100).toFixed(1)}건이다.`);
    html("occurrence-check", `지도에는 용도·층수·연면적이 만나는 칸마다 전국의 발생률을 구하고 시도 배수를 곱해 쓴다. 연면적이 늘 때 화재가 느는 정도가 용도마다 달라서 배수를 따로 곱하면 1만㎡ 이상 공장이 실제의 ${occ.shapes[0].ratio[0].toFixed(2)}배로, 100㎡ 미만 창고와 축사는 ${occ.shapes[0].ratio[1].toFixed(2)}배로 나오기 때문이다. 계산에 쓰지 않은 값으로 두 가지를 확인했다. 대장에서 센 건물 수는 국토교통부가 따로 공표한 층수별·면적별 동수의 ${Math.min(...off).toFixed(2)}–${Math.max(...off).toFixed(2)}배였다. 2020–2023년의 발생률로 2024–2025년 화재 수를 예상하면 ${fmt(occ.future.expected)}건으로 실제 ${fmt(occ.future.actual)}건의 ${occ.future.ratio.toFixed(2)}배였다.`);
    const E = links.effects, X = links.looks, near = Object.fromEntries(E.near.era.map(r => [r.label, r])), far = Object.fromEntries(E.far.era.map(r => [r.label, r])), eras = E.near.era.map(r => r.label).filter(l => l !== "모름");
    html("looks-intro", `같은 동네에 층수·연면적·건축면적이 같은 건물이 없어서, 불이 나면 반드시 하나로 가려지는 건물만 모았다. 2020–2023년에는 ${man(E.near.homes)} 동에서 ${fmt(E.near.fires)}건, 읍면동을 모르는 2024–2025년에는 시군구 안에서 가려지는 ${man(E.far.homes)} 동에서 ${fmt(E.far.fires)}건이 났다. 아래는 시도·용도·층수·면적이 같은 건물의 평균에 견줘 몇 배인지다.`);
    table("eras", ["지은 때 (사용승인)", ...eras.map(l => l.replace("–", "–<br>"))], [["2020–2023년", near], ["2024–2025년", far]].map(([name, t]) => [name, ...eras.map(l => t[l] ? t[l].ratio.toFixed(2) + "배" : "")]));
    const laterUse = Object.fromEntries(E.far.use.map(r => [r.label, r])), firstUse = Object.fromEntries(E.near.use.map(r => [r.label, r])), uses = Object.entries(occ.use_averages).filter(([k]) => firstUse[k]?.fires >= 50);
    const frame = Object.fromEntries(["near", "far"].map(k => [k, Object.fromEntries(E[k].frame.map(r => [r.label, r.ratio.toFixed(2)]))]));
    html("looks-note", `오래된 건물에서 불이 더 자주 났고, 배우지 않은 2024–2025년에도 순서가 거의 같았다. 구조에서는 경량철골(${frame.near["경량철골"]}배, 뒤의 두 해 ${frame.far["경량철골"]}배)과 블록(${frame.near["블록"]}배, ${frame.far["블록"]}배)이 철근콘크리트보다 잦았다. 용도는 다섯 가지 안에서도 차이가 크다.`);
    table("looks", ["세부 용도", ...uses.slice(0, 5).map(([k]) => esc(k)), ...uses.slice(-3).map(([k]) => esc(k))], [["2020–2023년", firstUse], ["2024–2025년", laterUse]].map(([name, t]) => [name, ...[...uses.slice(0, 5), ...uses.slice(-3)].map(([k]) => t[k] ? t[k].ratio.toFixed(2) + "배" : "")]));
    const row = (...names) => X.rows.find(r => r.looks.length === names.length && names.every(n => r.looks.includes(n))), plus = v => (v > 0 ? "+" : "") + v.toFixed(0), chosen = row(...X.chosen), withFrame = row(...X.chosen, "frame"), withRoof = row(...X.chosen, "roof");
    html("looks-choice", `발생률에는 지은 때와 세부 용도를 넣었다. 넣을지는 2020–2023년에서 한 해씩 빼 보며 정하고, 2024–2025년에도 나아지는지 확인했다. 둘을 넣으면 맞히는 힘(로그 가능도)이 ${plus(chosen.chosen_on)}, 뒤의 두 해에서도 ${plus(chosen.confirmed_on)} 좋아졌다. 구조까지 더하면 앞의 네 해에서는 ${plus(withFrame.chosen_on)}까지 오르지만 뒤의 두 해에서는 거의 그대로였고(${plus(withFrame.confirmed_on)}), 지붕을 더해도 마찬가지였다(${plus(withRoof.confirmed_on)}). 그래서 구조와 지붕은 피해율에만 쓴다.`);
    html("nation-intro", `발생률과 피해율을 모두 2020–2023년 화재로 만들고, 대장의 건물 ${man(v.nation.buildings)} 동을 위험 순서로 놓았다. 점수는 지도처럼 대장에 적힌 값으로 매겼다. 2024–2025년 화재 ${fmt(v.nation.n_test)}건 가운데 층수·연면적·건축면적이 같은 건물을 찾은 ${fmt(v.nation.n_linked)}건을 그 건물의 자리에 놓고, 피해가 컸던 건물이 순서의 얼마나 앞쪽에 있었는지 쟀다.`);
    const WAYS = [["both", "<b>발생률 × 피해율</b>"], ["rate", "발생률만"], ["damage", "피해율만 (4절의 점수)"]], cells = r => [`${r.auc.toFixed(3)}`, pct(r.capture["10%"], 0)];
    table("nation", ["순서를 정한 방법", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "위쪽 10%의<br>몫"])],
      WAYS.map(([k, label]) => [label, ...TARGETS.flatMap(t => cells(N[t].ranking[k]))]), {now: [0]});
    html("nation-note", `‘위쪽 10%의 몫’은 위험이 높다고 본 건물 10%에서 난 피해의 비율이다. 인명피해가 가장 크게 달라졌다. 불이 났을 때의 피해율만 쓰면 전국 건물 속에서 전혀 구별하지 못하지만(AUC ${N.cas.ranking.damage.auc.toFixed(3)}), 발생률을 곱하면 ${N.cas.ranking.both.auc.toFixed(3)}까지 오른다. 확산은 덜 맞는다. 건물 전체로 번지는 불은 작은 건물에서 잦은데 작은 건물은 불이 드물게 나서, 두 값이 서로 반대로 움직이기 때문이다.`);
    const LEVEL = {A: "상위 1%", B: "상위 1–5%", C: "상위 5–20%", D: "상위 20–50%", E: "하위 50%"};
    table("year-grades", ["전국 건물 중", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>예상 → 실제`, "피해의 몫"])],
      ["A", "B", "C", "D", "E"].map((g, i) => [LEVEL[g], ...TARGETS.flatMap(t => {const r = N[t].grades[i]; return [`${r.expected.toFixed(1)} → <b>${r.observed.toFixed(1)}</b>`, pct(r.hit_share, 0)];})]));
    const over = r => (r.expected / r.observed).toFixed(2) + "배", was1 = t => N[t].correction.before.grades[0];
    html("year-grades-note", `건물 1만 동에서 해마다 난 건수다. 피해율은 화재 기록의 조건으로 배웠는데 지도는 대장의 조건으로 매긴다. 두 기록이 다르게 적힌 건물이 많아, 그대로 쓰면 상위 1% 건물의 예상이 실제보다 높게 나온다 (${TARGETS.map(t => `${NAMES[t]} ${over(was1(t))}`).join(", ")}). 그래서 2020–2023년에 대장과 이어진 화재로 피해율을 실제 비율에 맞췄고, 뒤의 두 해에서 ${TARGETS.map(t => over(N[t].grades[0])).join(", ")}로 줄었다. 순서는 거의 그대로다 (재산피해 AUC ${N.prop.correction.before.auc.toFixed(3)} → ${N.prop.ranking.both.auc.toFixed(3)}).`);
    table("nation-yearly", ["배운 해", "맞힌 해", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "위쪽 10%의<br>몫"])],
      v.yearly.map(y => [y.train_years.join("–"), y.test_year, ...TARGETS.flatMap(t => {const r = y.targets[t].nation.both; return [r.auc.toFixed(3), pct(r["capture_10%"], 0)];})]));
    const W = k => T.prop.methods[k];
    html("sido-note", `시도를 4절의 점수에 넣으면 전체 AUC는 조금 오른다 (재산피해 ${W("map").auc.toFixed(3)} → ${W("with_region").auc.toFixed(3)}). 그러나 같은 시도의 화재끼리만 견준 AUC는 그대로다 (${W("map").auc_within_sido.toFixed(3)} → ${W("with_region").auc_within_sido.toFixed(3)}). 건물을 더 잘 가려낸 것이 아니라 시도마다의 평균을 맞힌 것이다. 기록 방식을 맞추기 전에는 ${B4.map.toFixed(3)} → ${B4.with_region.toFixed(3)}로 훨씬 많이 올랐다. 그때 오른 몫의 대부분은 피해를 적는 방식의 차이였다. 그래서 피해율은 전국 공통으로 두고, 화재 수만 세면 되는 발생률에 시도를 넣었다.`);

    // 6
    table("three-ways", ["평가", "재산피해 AUC", "인명피해 AUC", "확산 AUC", "지도 점수와의 순위 상관"],
      [["map", "PCY 기반 점수 (지도)"], ["team", "연구팀 배점 (PCY 60 + 구조 10)"], ["official", "공식 기준 해당 개수 (0~4)"]].map(([k, label]) => [label, ...TARGETS.map(t => T[t].methods[k].auc.toFixed(3)), k === "map" ? "" : T.prop.spearman[k].toFixed(2)]), {now: [0]});
    // 공식 기준 개수 × 지도 등급. 칸의 진하기는 실제로 재산피해가 컸던 비율
    const cross = T.prop.by_official_count, rates = cross.flatMap(r => Object.values(r.cells).filter(c => c.n >= 30).map(c => c.hits / c.n)), darkest = Math.max(...rates);
    table("cross", ["공식 기준에<br>해당하는 개수", ...["A", "B", "C", "D", "E"].map(g => `지도 ${g}등급`)], cross.map(r => [`${r.count}개 <small>(${fmt(r.n)}건)</small>`, ...Object.values(r.cells).map(c => {
      if (c.n < 30) return `<small>${c.n ? `${c.n}건` : "없음"}</small>`;
      const rate = c.hits / c.n, share = rate / darkest;
      return `<span class="heat" style="--p:${Math.round(100 * share)}%;color:${share > .5 ? "#fff" : "inherit"}">${pct(rate)}<br><small>${fmt(c.n)}건</small></span>`;
    })]));
    const s30 = sens.targets.prop.unverified_30;
    html("three-note", `재산피해 비율은 공식 기준에 해당하는 개수가 ${cross.filter(r => r.n >= 300).map(r => `${r.count}개면 ${pct(Object.values(r.cells).reduce((a, c) => a + c.hits, 0) / r.n)}`).join(", ")}다. 개수가 많다고 피해가 더 크지 않았다. 공식 기준은 관리할 대상을 정하는 것이지 피해를 예측하려는 것이 아니다. 규모가 큰 건물은 소방시설을 갖춘 경우가 많겠지만, 화재 기록에 그 칸이 없어 확인하지 못했다. 예전 배점의 나머지 30점(노후도·밀집도·업소)은 화재 기록에 값이 없어 검증할 수 없었다. 그 30점만으로 화재의 ${pct(s30.changes_grade, 0)}에서 등급이 바뀔 수 있고 ${pct(s30.two_or_more, 0)}는 두 등급 이상 바뀔 수 있어 점수에서 뺐다.`);
    const sp = sens.targets.prop, sc = sens.targets.cas, sb = sens.targets.burn, spread = o => {const x = Object.values(o); return `${Math.min(...x).toFixed(3)}–${Math.max(...x).toFixed(3)}`;};
    table("sensitivity", ["바꿔 본 설정 (2020–2023년 교차검증 AUC)", "재산피해", "인명피해", "확산"], [
      ["<b>지금 방식</b>", ...[sp, sc, sb].map(x => `<b>${x.now.toFixed(3)}</b>`)],
      ["최소 지지도 0.5–5%", ...[sp, sc, sb].map(x => spread(x.support))],
      ["유의수준 0.01–0.1, 층화 검정·보정·검정을 뺀 경우", ...[sp, sc, sb].map(x => spread(x.alpha))],
      ["예전 배점의 PCY 비중 0–100%", ...[sp, sc, sb].map(x => spread(x.weight))],
      ["예전 배점의 로그 계수 10–40", ...[sp, sc, sb].map(x => spread(x.coef))],
      ...Object.keys(sp.conditions).filter(k => k !== "지금").map(k => [k, ...[sp, sc, sb].map(x => x.conditions[k].toFixed(3))])
    ]);
    html("sensitivity-note", `예전 배점은 시험해 본 모든 값에서 지금 방식에 못 미쳤다. 본페로니 검정은 예측 성능을 높이지 않았다. 검정을 하지 않고 모든 쌍을 넣어도 AUC는 거의 같다. 검정의 쓸모는 설명으로 보여 줄 규칙을 믿을 만한 것만 남기는 데 있다. 습도와 풍속은 빼도 거의 같아, 건물 화재에서는 날씨보다 시간대가 중요했다. 시도를 넣지 않은 까닭은 5절에 적었다.`);
    html("unknown", `건축물대장에는 빈칸이 있다. 기록에서 용도가 ‘기타’인 화재는 작은 부속건물이 많아 재산피해 비율이 ${pct(audit.missing["용도"].prop)}뿐이다. 용도를 모르는 건물을 이렇게 다루면 점수가 근거 없이 낮아진다. 그래서 나머지 조건이 같은 과거 화재에서 그 속성이 무엇이었는지의 비율대로 평균한다. 시험 기간 화재의 속성을 일부러 가리고 두 방법을 견줬다.`);
    table("hidden", ["가린 속성 (재산피해)", "없는 것으로 둠 AUC", "예측 평균", "비율로 평균 AUC", "예측 평균", "실제 비율"],
      Object.entries(T.prop.hidden).map(([k, r]) => [k, r.empty.auc.toFixed(3), pct(r.empty.mean_predicted), `<b>${r.average.auc.toFixed(3)}</b>`, `<b>${pct(r.average.mean_predicted)}</b>`, pct(r.average.observed)]));

    // 7
    const ch = lsh.chosen, st = check.previous_queries.by_use["역사·터미널"], nw = check.new_queries.overall, pv = check.previous_queries.overall;
    html("lsh", `화재 ${fmt(lsh.n_fires)}건은 조건이 같은 것끼리 묶으면 ${fmt(lsh.distinct_sets)}개의 집합이 된다. 집합을 MinHash 서명으로 줄이고 밴드로 나눠 한 밴드라도 같으면 후보로 삼는다. 건물에서 확인하지 못한 조건은 유사도를 잴 때 뺀다. 질의 ${fmt(lsh.n_queries)}개로 밴드 구성을 견줘, 후보가 25% 이하이면서 재현율이 가장 높은 ${ch.bands}밴드 × ${ch.rows}행을 골랐다.`);
    table("lsh-grid", ["밴드 × 행", "해시 수", "재현율", "번호까지 일치", "같은 용도 안 후보 비율", "질의 시간 중앙값"],
      [...lsh.grid.map(g => [`${g.bands} × ${g.rows}`, g.hashes, pct(g.recall), pct(g.same_id), pct(g.candidate_share), g.median_ms.toFixed(2) + "ms"]), ["전수 비교", "", "100%", "100%", "100%", lsh.exact.median_ms.toFixed(2) + "ms"]], {now: [lsh.grid.findIndex(g => g.bands === ch.bands && g.rows === ch.rows)]});
    html("lsh-check", `재현율은 찾은 상위 3건 가운데 전수 비교의 3위보다 유사도가 낮지 않은 것의 비율이다. 유사도가 똑같은 화재가 많아 그 가운데 어느 것이든 맞은 것으로 셌고, 전수 비교가 고른 바로 그 화재인지로 센 값은 ‘번호까지 일치’에 적었다. 고치기 전의 20밴드 × 2행은 같은 용도 화재의 대부분을 후보로 뽑아 전수 비교보다 느렸다. 역사·터미널은 ‘운수시설’ 항목이 없어 LSH만으로 ${pct(st.before_lsh_only)}, 보충을 해도 ${pct(st.before_automatic, 0)}만 찾았다. 항목을 더하고, 기록이 적은 용도는 처음부터 모두 비교하게 해 ${pct(st.automatic, 0)}가 됐다. 밴드를 고를 때 쓰지 않은 새 질의 ${fmt(nw.n)}개에서는 LSH만으로 ${pct(nw.lsh_only)}, 자동 방식으로 ${pct(nw.automatic)}를 찾았다 (번호까지 일치 ${pct(nw.automatic_same_id)}). 1차 수정본을 점검하던 질의 ${pv.n}개에서는 ${pct(pv.automatic)}다.`);

    // 8
    const S = small.scenes, name = r => esc(r.items.map(i => i.slice(i.indexOf(":") + 1)).join(" + ")), most = k => S.rows.reduce((a, b) => b[k] > a[k] ? b : a), food = S.rows.find(r => r.items[0].endsWith("공동주택") && r.items[2].endsWith("식품"));
    html("scenes-intro", `여기서는 불이 난 뒤에 아는 발화요인과 처음 불붙은 물건까지 넣어, 어떤 장면의 불이 잦은지 본다. A-Priori와 PCY를 세 항목까지 돌렸고 두 결과와 바로 센 값이 모두 같았다 (후보 쌍 ${S.pair_candidates[0]}개 → ${S.pair_candidates[1]}개). 용도·발화요인·물건을 모두 아는 화재 ${fmt(S.n)}건에서 1% 이상 나온 조합은 ${S.rows.length}가지다.`);
    table("scenes", ["용도 + 발화요인 + 처음 불붙은 물건", "화재", "지지도", "신뢰도", "재산피해가<br>큰 비율", "사상자가<br>난 비율"], S.rows.slice(0, 10).map(r => [name(r), fmt(r.n), pct(r.share), pct(r.confidence, 0), pct(r.prop), pct(r.cas)]));
    html("scenes-note", `신뢰도는 그 용도에서 그 요인으로 난 화재 가운데 그 물건에 불이 붙은 비율이다. 셋을 모두 아는 화재의 평균은 재산피해 ${pct(S.prop)}, 사상자 ${pct(S.cas)}다. 잦은 불과 크게 번지는 불은 다르다. ${food ? `공동주택에서 부주의로 음식물에 붙은 불은 ${fmt(food.n)}건이나 되지만 재산피해가 큰 비율은 ${pct(food.prop)}뿐이고, ` : ""}재산피해가 가장 잦은 장면은 ${name(most("prop"))} (${pct(most("prop").prop)}), 사상자가 가장 잦은 장면은 ${name(most("cas"))} (${pct(most("cas").cas)})다. 불이 나기 전에는 알 수 없는 값이라 점수에는 쓰지 않는다.`);
    const g = small.groups, cause = small.causes["발화요인"], first = small.arrival[0], last = small.arrival.at(-1);
    html("small", `사상자가 없고 재산피해가 100만 원 미만인 화재가 ${fmt(g.small.n)}건으로 ${pct(g.small.share, 0)}다. 접수부터 완진까지의 중앙값은 ${g.small.median_total_minutes.toFixed(0)}분이고, 재산피해가 상위 5%인 화재는 ${g.large.median_total_minutes.toFixed(0)}분이다. 주방 화재는 소규모의 ${pct(g.small.kitchen)}, 큰 피해의 ${pct(g.large.kitchen)}다. 전기 화재는 두 쪽이 비슷하다 (${pct(g.small.electric)}, ${pct(g.large.electric)}).`);
    const pair = r => esc(r.items.map(i => (i.startsWith("최초착화물") ? "착화물 " : "") + i.slice(i.indexOf(":") + 1)).join(" + ")), P = small.patterns, left = t => `<span class="left">${t}</span>`;
    table("small-causes", ["소규모에 몰린 쌍", "소규모", "큰 피해", left("큰 피해에 몰린 쌍"), "큰 피해", "소규모"],
      P.small.slice(0, 6).map((r, i) => [pair(r), pct(r.share), pct(r.other_share), left(pair(P.large[i])), pct(P.large[i].share), pct(P.large[i].other_share)]));
    html("arrival", `소방대가 ${first.to}분 안에 도착한 화재는 조건으로 예상한 것의 ${first.ratio.toFixed(2)}배만 큰 피해로 이어졌고, ${last.from}분이 넘은 화재는 ${last.ratio.toFixed(2)}배였다. 도착 시간과 피해가 함께 움직인다는 뜻이다. 먼 곳에 큰 공장이 많은 것 같은 다른 까닭이 남아 있을 수 있어 빨리 도착해서 피해가 줄었다고 단정하지는 않는다. 발화요인은 ${cause.slice(0, 3).map(c => `${esc(c.value)} ${pct(c.small)} 대 ${pct(c.large)}`).join(", ")} (소규모 대 큰 피해)였다.`);
    const aid = small.first_aid, none = aid.rows.at(-1), ext = aid.rows[0];
    table("first-aid", ["소방대가 오기 전에 쓴 것", "화재", "건물 전체·옆 건물로 번짐", "조건이 같은 빈칸 화재", "도착했을 때 꺼져 있음", "조건이 같은 빈칸 화재"],
      aid.rows.map(r => [r.name, `${fmt(r.n)} <small>(${pct(r.share, 0)})</small>`, pct(r.wide), r === none ? "" : pct(r.wide_alike), pct(r.out_on_arrival), r === none ? "" : pct(r.out_alike)]));
    html("first-aid-note", `소방대가 오기 전의 초기소화는 ${aid.years[0]}년부터 적혀 있다 (${fmt(aid.n)}건). 소화기를 쓴 화재가 건물 전체나 옆 건물로 번진 비율은 ${pct(ext.wide)}로, 용도와 연면적이 같은 빈칸 화재의 ${pct(ext.wide_alike)}보다 낮다. 불이 작아서 소화기로 끌 수 있었던 것일 수도 있어 소화기의 효과라고 부르지는 않는다. ${pct(none.share, 0)}는 빈칸인데, 하지 않은 것인지 적지 않은 것인지 구별할 수 없다. 불이 난 곳이 실내인지 적는 칸은 없어서, 일찍 꺼진 불을 실내 화재나 자체 진압으로 부르지 않았다.`);

    // 9
    html("issues-intro", `코드를 고쳐서 없앨 수 없는 것들이다. 자료에서 오는 오류가 ${open.n_data}가지이고, 오류는 아니지만 알고 써야 하는 방법의 성질이 ${open.n_method}가지다. 무엇이 있으면 없어지는지를 함께 적었다.`);
    html("issues", open.issues.map(k => `<h3>${esc(k.kind)}</h3><div class="scroll"><table class="text"><thead><tr><th>남는 오류</th><th>원인</th><th>지금 프로그램의 처리</th><th>없애는 방법</th></tr></thead><tbody>${k.rows.map(r => `<tr><td><b>${esc(r.problem)}</b></td><td>${esc(r.why)}</td><td>${esc(r.now)}</td><td>${esc(r.fix)}</td></tr>`).join("")}</tbody></table></div>`).join(""));
    html("definition", `이 과제의 ‘건물 화재 위험도’는 <b>1년 동안의 발생률 × 불이 났을 때 피해가 큰 비율</b>이다. 한 건물의 미래를 맞히는 값이 아니라 조건이 같은 건물들의 순위다. 믿을 수 있는 범위는 배우지 않은 해의 화재, 피해를 무작위로 섞은 자료, 계산에 쓰지 않은 공식 통계로 확인했다.`);

    // 4 (해마다)
    table("yearly", ["배운 해", "맞힌 해", "재산피해 AUC", "상위 10%", "규칙 유지", "인명피해 AUC", "상위 10%", "확산 AUC", "상위 10%"],
      v.yearly.map(y => [y.train_years.join("–"), y.test_year, ...["prop", "cas", "burn"].flatMap(t => {const r = y.targets[t]; return [r.map.auc.toFixed(3), pct(r.map.top10_rate), ...(t === "prop" ? [`${r.rules.lift_above_1}/${r.rules.n}`] : [])];})]));

    // 10
    html("explore-note", `2020–2025년 화재 전체로 검정한 ${fmt(rules.pairs.length)}쌍이다. 향상도는 그 조건의 피해 비율을 전체 평균으로 나눈 값이다. ‘기각’은 관계가 없다는 증명이 아니라 우연과 구별하지 못했다는 뜻이고, ‘지역 차이’는 같은 해·시도끼리 견주면 뚜렷하지 않다는 뜻이다.`);
    let page = 0, found = [];
    const SIZE = 15, HEAD = ["조건 쌍", "피해 / 전체", "피해 비율", "첫째만 / 둘째만", "향상도", "p", "결과", "가장 많은 발화요인"];
    const alone = (r, t) => r["alone_" + t].map(x => x == null ? "–" : pct(x)).join(" / ");
    const verdict = (r, t) => r["pass_" + t] ? (r["above_each_" + t] ? "통과 · 함께일 때 더 높음" : "통과") : r["lift_" + t] > 1 && r["p_" + t] < meta.alpha_adjusted ? "기각 (지역 차이)" : "기각";
    const render = () => {
      const t = $("target").value, want = $("passed").value, words = $("query").value.trim().split(/\s+/);
      found = rules.pairs.filter(r => (want === "all" || (want === "each" ? r["above_each_" + t] : r["pass_" + t] === (want === "yes"))) && words.every(w => r.items.join(" ").includes(w))).sort((a, b) => b["lift_" + t] - a["lift_" + t])
        .map(r => [esc(r.items.map(i => i.slice(i.indexOf(":") + 1)).join(" + ")), `${fmt(r["count_" + t])} / ${fmt(r["n_" + t])}`, pct(r["rate_" + t]), alone(r, t), r["lift_" + t].toFixed(2), r["p_" + t] < 1e-16 ? "&lt; 1e-16" : r["p_" + t].toExponential(1), verdict(r, t), esc(r.top_cause)]);
      page = Math.min(page, Math.max(0, Math.ceil(found.length / SIZE) - 1));
      html("count", `${NAMES[t]} ${found.length}쌍, ${page + 1}/${Math.max(1, Math.ceil(found.length / SIZE))}쪽`);
      table("rules", HEAD, found.slice(page * SIZE, page * SIZE + SIZE));
      $("prev").disabled = page === 0;
      $("next").disabled = (page + 1) * SIZE >= found.length;
    };
    for (const id of ["target", "passed", "query"]) $(id).oninput = () => {page = 0; render();};
    $("prev").onclick = () => {page--; render();};
    $("next").onclick = () => {page++; render();};
    $("save").onclick = () => {
      const plain = x => String(x).replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
      const url = URL.createObjectURL(new Blob(["\ufeff" + [HEAD, ...found].map(r => r.map(x => `"${plain(x).replaceAll('"', '""')}"`).join(",")).join("\r\n")], {type: "text/csv;charset=utf-8"}));
      const a = document.createElement("a");
      a.href = url; a.download = `규칙_${NAMES[$("target").value]}.csv`; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
    render();
    document.body.dataset.ready = "yes";
  }
  start().catch(e => {$("failure").textContent = e.message;});
})();
