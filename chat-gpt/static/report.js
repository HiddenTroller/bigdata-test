/* 분석 보고서. 모든 숫자는 data/의 결과 파일에서 읽는다. */
"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const fmt = v => Number(v).toLocaleString("ko-KR");
  const pct = (v, d = 1) => (100 * v).toFixed(d) + "%";
  const NAMES = {prop: "재산피해", cas: "인명피해", burn: "대규모 소실"}, TARGETS = ["prop", "cas", "burn"];
  const COLOR = {prop: "var(--prop)", cas: "var(--cas)", burn: "var(--burn)"};
  const html = (id, value) => {$(id).innerHTML = value;};
  const table = (id, head, rows, {now = [], text = false} = {}) => html(id, `<table${text ? ' class="text"' : ""}><thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((r, i) => `<tr${now.includes(i) ? ' class="now"' : ""}>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
  const sec = s => `${s.mean.toFixed(2)} ± ${s.sd.toFixed(2)}초`;
  const kb = b => b >= 1e6 ? (b / 1e6).toFixed(2) + "MB" : (b / 1e3).toFixed(1) + "KB";
  const won = v => fmt(v / 10) + "만 원";

  async function start() {
    const files = ["pcy_rules", "validation_report", "mining", "submission_check", "comparison", "sensitivity", "lsh_benchmark", "lsh_check", "small_fires", "audit", "score_model", "pair_checks", "place_patterns"];
    const [rules, v, m, sub, cmp, sens, lsh, check, small, audit, model, pairs, triple] = await Promise.all(files.map(async f => {
      const r = await fetch(`data/${f}.json`);
      if (!r.ok) throw Error(`data/${f}.json을 읽지 못했습니다. python reproduce.py로 다시 만드세요.`);
      return r.json();
    }));
    const meta = rules.metadata, T = v.targets, all = m.basic.all, bld = m.basic.building;
    if (!triple.verified || triple.buildings !== meta.n_fires || meta.n_fires !== v.n_train + v.n_test || meta.n_fires !== bld.n || meta.n_fires !== model.metadata.n_fires) throw Error("결과 파일들이 서로 다른 자료로 만들어졌습니다. python reproduce.py로 다시 만드세요.");

    if (TARGETS.some(t => model.targets[t].limit !== meta.limits[t] || model.targets[t].checked_limit !== v.limits[t])) {
      throw Error("지도 또는 검증의 피해 기준이 자료와 다릅니다. 모델과 보고서를 함께 갱신하세요.");
    }
    // 요약
    const V = model.verification, M = V.targets, kept = T.prop.retention.passed;
    if (TARGETS.some(t => JSON.stringify(M[t].common.grades) !== JSON.stringify(model.targets[t].checked_grades))) {
      throw Error("점수 범례와 시험 자료의 등급별 피해율이 다릅니다.");
    }
    html("key-results", TARGETS.map(t => `<div style="--tone:${COLOR[t]}"><span>${NAMES[t]} · 점수 AUC</span><b>${M[t].common.score_auc.toFixed(4)}</b><small>검증 A등급 피해율 ${pct(M[t].common.grades[0].rate, 2)}</small></div>`).join(""));
    const near = M.prop.near;
    table("score-audit", ["피해", "원기록", "결측 보완", "등급 변경¹", "지도 재학습", "확률 AUC", "Brier"],
      TARGETS.map(t => {const r = M[t]; return [NAMES[t], r.raw.score_auc.toFixed(4), r.imputed.score_auc.toFixed(4),
        fmt(r.changed)+"건", `<b>${r.common.score_auc.toFixed(4)}</b>`, r.common.auc.toFixed(4), r.common.brier.toFixed(5)];}));
    html("audit-note", `원기록·결측 보완·지도 재학습은 백분위 점수 AUC다. ¹앞 두 방식의 등급 차이다. 보완 분포는 학습 기간에만 만들었다. 세 방식 모두 건물 속성 5개가 전부 빈 ${M.prop.common.held}건을 보류하고 같은 ${fmt(M.prop.common.n)}건을 비교했다. 확률 AUC는 백분위 변환 전이라 동점 처리가 다르다.`);
    html("usage-note", `대장과 공통인 용도만 남겼다. 지도에서 만들 수 없는 용도 조합은 ${fmt(V.unsupported_before)}건에서 ${V.unsupported_after}건으로 줄었다. 이 중 ${fmt(V.dropped_use)}건은 용도 미상으로 바꿔 미상은 총 ${fmt(V.unknown_use)}건이다. 실제 주소 연결 정확도는 검증하지 못했다. 음식점 항목이 없는 근린생활시설 ${fmt(near.n)}건의 재산피해율은 실제 ${pct(near.observed,2)}, 기존 예측 ${pct(near.old,2)}, 상세 분류만 삭제하면 ${pct(near.stripped,2)}, 재학습 후 ${pct(near.new,2)}였다.`);
    table("coverage", ["확인 속성", "건수", ...TARGETS.map(t=>NAMES[t]+" 추정 / 관측")], M.prop.coverage.map(a =>
      [a.known+"/5", fmt(a.n), ...TARGETS.map(t => {const r=M[t].coverage.find(x => x.known===a.known);
        return (r.predicted == null ? "보류" : pct(r.predicted,2))+" / "+pct(r.hits/r.n,2);})]));
    html("summary", [
      `소방청 화재 ${fmt(meta.n_all_fires)}건 가운데 건축물 화재 ${fmt(meta.n_fires)}건을 썼다 (${meta.years.join("–")}년).`,
      `PCY는 후보 쌍을 ${fmt(all.possible_pairs)}개에서 ${fmt(all.pcy_candidates)}개로 ${pct(all.reduction)} 줄였고 결과는 A-Priori와 같았다. 시간은 오히려 더 걸렸다 (${all.seconds.apriori.mean.toFixed(1)}초 대 ${all.seconds.pcy.mean.toFixed(1)}초).`,
      `원기록에서 고른 재산피해 규칙 ${kept.n}개 중 2024–2025년을 합쳐 평균을 넘은 규칙은 ${kept.lift_above_1}개, 평균의 1.15배 이상은 ${kept.lift_at_least_115}개였다.`,
      `지도에서 확인 가능한 용도로 다시 학습하고 빈 속성을 보완하자 재산피해 점수 AUC가 ${M.prop.raw.score_auc.toFixed(4)}에서 ${M.prop.common.score_auc.toFixed(4)}로 낮아졌다. 인명피해 예측이 가장 약했다.`,
      `점수는 불이 났을 때 피해가 커질 가능성의 순위다. 불이 날 확률이나 공식 안전등급이 아니다.`
    ].map(s => `<li>${s}</li>`).join(""));

    // 발화요인과 최초착화물은 예측 변수에 넣지 않는다.
    const lead = triple.patterns[0];
    html("triple-note", `건축물 화재 ${fmt(triple.buildings)}건 중 미상·기타 등 ${fmt(triple.excluded)}건을 뺀 ${fmt(triple.used)}건을 분석했다. 최소 지지도 1%(${fmt(triple.minimum)}건 이상)를 충족한 조합은 ${triple.patterns.length}개다. Apriori와 PCY의 결과가 직접 집계와 일치했다. 아래는 빈도 상위 5개다.`);
    table("triples", ["장소 대분류","발화요인","최초착화물","건수","지지도","신뢰도","향상도"],
      triple.patterns.slice(0,5).map(x => [esc(x.place),esc(x.cause),esc(x.first),fmt(x.count),pct(x.support,2),pct(x.confidence,2),x.lift.toFixed(2)]));
    html("triple-read", `지지도는 분석 대상 전체 중 세 조건이 함께 나온 비율이다. ${esc(lead.place)}에서 ${esc(lead.cause)}으로 난 ${fmt(lead.pair_count)}건 중 최초착화물이 ‘${esc(lead.first)}’인 비율(신뢰도)은 ${pct(lead.confidence,2)}다. 전체에서 이 착화물이 차지한 비율(${pct(lead.base,2)})의 ${lead.lift.toFixed(2)}배(향상도)다. 이 값은 이미 일어난 화재를 설명한다.`);
    $("save-triples").onclick = () => downloadCsv("장소_발화요인_최초착화물.csv",
      ["장소 대분류","발화요인","최초착화물","세 항목 건수","장소·발화요인 건수","분석 대상","지지도","신뢰도","착화물 전체 비율","향상도"],
      triple.patterns.map(x=>[x.place,x.cause,x.first,x.count,x.pair_count,triple.used,x.support,x.confidence,x.base,x.lift]));

    // 1
    html("data", `화재유형이 ‘건축,구조물’인 화재만 분석했다. 전체 ${fmt(meta.n_all_fires)}건에는 차량·임야 화재도 들어 있다. 아래는 6개년을 이용한 지도 모형의 기준이다. 대규모 소실은 탄 면적으로 구분하며, 인접 건물 전파 여부나 확산 속도는 알 수 없다.`);
    table("targets", ["피해", "기준", "해당 화재", "비율"], TARGETS.map(t => [`<b>${NAMES[t]}</b>`, t === "cas" ? "사상자 1명 이상" : t === "prop" ? `재산피해 ${won(meta.limits.prop)} 이상 (상위 5%)` : `소실면적 ${fmt(meta.limits.burn)}㎡ 이상 (상위 5%)`, fmt(meta.positives[t]) + "건", pct(meta.base_rates[t], 2)]));
    const major = T.prop.official_major;
    html("official", `프로그램이 따로 집계한 대형화재는 사망 5명 이상, 사상자 10명 이상, 재산피해 50억 원 이상 중 하나에 해당한다. 시험 기간에 ${major.n}건이 있었고, 그중 ${major.by_grade.A}건이 원기록 모형의 재산피해 A등급이었다.`);

    // 2
    table("mining", ["자료", "가능한 쌍", "PCY 후보", "빈발 쌍", "시간 A-Priori", "시간 PCY", "2회차 메모리"],
      [all, bld].map(r => [`${r.label}<br><small>${fmt(r.n)}건, 최소 지지도 1%</small>`, fmt(r.possible_pairs), `${fmt(r.pcy_candidates)} <small>(−${pct(r.reduction)})</small>`, fmt(r.frequent_pairs), sec(r.seconds.apriori), sec(r.seconds.pcy), `${kb(r.apriori_bytes)} / ${kb(r.pcy_bytes)}`]));
    html("mining-note", `시간은 순서를 번갈아 5번씩 잰 평균과 표준편차다. 같은 장바구니를 묶어 세도록 고쳐 건축물 화재에서 A-Priori는 ${m.before.seconds.apriori.mean.toFixed(1)}초에서 ${bld.seconds.apriori.mean.toFixed(2)}초로, PCY는 ${m.before.seconds.pcy.mean.toFixed(1)}초에서 ${bld.seconds.pcy.mean.toFixed(2)}초로 줄었다. 고치기 전 문서의 시간은 메모리 추적기를 켜고 재서 실제보다 훨씬 길었다.`);
    table("detail", ["항목", "최소 지지도", "가능한 쌍", "PCY 후보", "메모리 A-Priori", "메모리 PCY", "시간 A-Priori", "시간 PCY"],
      m.details.map(r => [`${r.label}<br><small>${fmt(r.items)}종</small>`, pct(r.support), fmt(r.possible_pairs), fmt(r.pcy_candidates), kb(r.apriori_bytes), kb(r.pcy_bytes), sec(r.seconds.apriori), sec(r.seconds.pcy)]));

    // 3
    html("testing", `원기록에서 1% 이상 나온 쌍 ${fmt(meta.n_pairs)}개를 피해 세 가지로 검정하면 ${fmt(meta.n_tests)}번이다. 이렇게 많이 검정하면 우연히 유의해 보이는 쌍이 나오므로 유의수준을 0.05 ÷ ${fmt(meta.n_tests)}까지 낮췄다 (${meta.alpha_adjusted.toExponential(2)}). 어떤 쌍을 검정할지는 피해를 보지 않고 정했다. 전체 평균과 견준 피셔 검정과, 같은 해·같은 시도의 화재끼리 견준 층화 검정을 모두 통과해야 규칙으로 쓴다.`);
    table("rules-future", ["피해 · 학습 집단", "규칙 수 n", "평균 초과", "1.15배 이상", "매년 초과", "피셔", "피셔+층화"],
      TARGETS.flatMap(t => [["원기록 통과", T[t].retention.passed], ["원기록 미통과", T[t].retention.rejected],
        ["지도 통과", M[t].retention.passed]].map(([label,r]) => [NAMES[t]+" · "+label,r.n,r.lift_above_1,
          r.lift_at_least_115,r.above_1_each_year,r.significant_again,r.both_again])), {now:[2,5,8]});
    const sf = pairs.shuffled, f1 = sf.fisher.targets.prop, both = sf.both;
    html("shuffled", `시도마다 건물의 구성과 피해 비율이 함께 다르다. 그래서 전체 평균과만 견주면 건물 조건과 관계가 없어도 통과하는 쌍이 생긴다. 이를 확인하려고 같은 해·같은 시도 안에서 피해를 무작위로 섞고 똑같은 검정을 ${fmt(sf.repeats)}번 되풀이했다. 피셔 검정만 쓰면 섞은 자료에서도 재산피해 규칙이 평균 ${f1.mean.toFixed(0)}개, 많으면 ${f1.max}개 통과했다. 층화 검정을 더하면 세 피해를 합쳐 하나라도 통과한 것이 ${fmt(sf.repeats)}번 가운데 ${fmt(Math.round(both.all.share_with_any * sf.repeats))}번뿐이다. 실제 자료에서는 ${TARGETS.map(t => `${NAMES[t]} ${both.targets[t].observed}개`).join(", ")}가 통과했다. 층화 검정에서 ${TARGETS.map(t => meta.tally[t].only_by_region).reduce((a, b) => a + b)}개가 지역 차이로 걸러졌다.`);
    const together = rules.pairs.find(r => r.items.includes("구조(기둥벽):철골조") && r.items.includes("시간대:심야(00-06)"));
    table("together", ["피해", "규칙", "조건 하나일 때 각각보다 높음", "연도·시도·연면적·용도를 맞춰도 높음"], TARGETS.map(t => {const r = pairs.matched.targets[t]; return [NAMES[t], r.rules, `${r.above_each} (${pct(r.above_each / r.rules, 0)})`, `${r.above_each_matched} (${pct(r.above_each_matched / r.rules, 0)})`];}));
    html("together-note", `향상도는 전체 평균과 견준 값이라, 한 조건만으로 이미 위험하면 그 조건이 든 쌍도 높게 나온다. 두 조건이 함께일 때가 각각일 때보다 뚜렷하게 높은 규칙은 일부다. 철골조와 심야가 그런 예다. 둘 다 맞으면 ${pct(together.rate_prop)}, ${together.items.map((x, k) => `${esc(x.slice(x.indexOf(":") + 1).replace("(00-06)", ""))}만 맞으면 ${pct(together.alone_prop[k])}`).join(", ")}다. 나머지 규칙은 한 조건의 효과가 이어진 것으로 읽어야 한다.`);
    table("reproduce", ["실험 조건", "후보 쌍", "통과", "유지 (향상도 1.15 이상)", "다시 유의", "기각한 쌍의 유지"],
      Object.values(sub.steps).map(s => [s.label, s.pairs, s.passed, `${s.passed_kept}/${s.passed}`, s.passed_significant_again, `${s.rejected_kept}/${s.rejected}`]), {now: [0]});

    // 4
    html("split", `2020–2023년 화재 ${fmt(v.n_train)}건으로 피해 기준, 규칙, 가중치를 모두 정하고 2024–2025년 화재 ${fmt(v.n_test)}건에 매겼다. 검증 기준은 재산피해 ${won(v.limits.prop)} 이상, 사상자 1명 이상, 소실면적 ${v.limits.burn}㎡ 이상이다. 1절의 지도 기준은 6개년 자료로 다시 계산해 다르다.`);
    const top = Math.max(...TARGETS.flatMap(t => M[t].common.grades.map(x => x.rate)));  // 세 피해를 같은 눈금으로 그린다
    html("grades", TARGETS.map(t => {
      const g = M[t].common.grades, base = M[t].common.observed;
      return `<div><h4>${NAMES[t]}</h4><div class="average" style="--at:${base / top}">${g.map(x => `<div class="hbar" title="${x.grade}등급 ${fmt(x.n)}건 가운데 ${fmt(x.hits)}건, 95% 구간 ${pct(x.ci95[0])}–${pct(x.ci95[1])}"><span>${x.grade}</span><i style="width:${100 * x.rate / top}%;background:${COLOR[t]}"></i><b>${pct(x.rate)}</b></div>`).join("")}</div><p class="soft">점선 평균 ${pct(base)}, A는 E의 ${(g[0].rate / g[4].rate).toFixed(1)}배</p></div>`;
    }).join(""));
    const order = ["map", "items_only", "tree", "best_rule", "single", "team", "official"];
    table("methods", ["방법", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "상위 10%"]), "재산 Brier"],
      order.map(k => [k === "map" ? "원기록 PCY 회귀" : esc(T.prop.methods[k].label.replace(/ \(깊이.*\)/, "")), ...TARGETS.flatMap(t => [T[t].methods[k].auc.toFixed(3), pct(T[t].methods[k].top10_rate)]), T.prop.methods[k].brier.toFixed(4)]), {now: [0]});
    html("calibration", TARGETS.map(t => {
      const c = M[t].common.curve, top = Math.max(...c.flatMap(p => [p.predicted, p.observed])) * 1.08, W = 250, H = 170, L = 38, B = 28;
      const x = p => L + (W - L - 8) * p / top, y = p => H - B - (H - B - 8) * p / top, ticks = [0, .5, 1].map(k => k * top);
      return `<div><h4>${NAMES[t]}</h4><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${NAMES[t]} 예측 비율과 실제 비율">
        ${ticks.map(k => `<line x1="${L}" x2="${W - 8}" y1="${y(k)}" y2="${y(k)}" stroke="#e2e8f0"/><text x="${L - 5}" y="${y(k) + 4}" text-anchor="end">${pct(k, 0)}</text><text x="${k === top ? W - 2 : x(k)}" y="${H - B + 15}" text-anchor="${k === top ? "end" : "middle"}">${pct(k, 0)}</text>`).join("")}
        <line x1="${x(0)}" y1="${y(0)}" x2="${x(top)}" y2="${y(top)}" stroke="#94a3b8" stroke-dasharray="5 4"/>
        <polyline fill="none" stroke="${COLOR[t]}" stroke-width="2" points="${c.map(p => `${x(p.predicted)},${y(p.observed)}`).join(" ")}"/>
        ${c.map(p => `<circle cx="${x(p.predicted)}" cy="${y(p.observed)}" r="4" fill="${COLOR[t]}" stroke="#fff" stroke-width="1.5"><title>예측 ${pct(p.predicted)}, 실제 ${pct(p.observed)} (${fmt(p.n)}건)</title></circle>`).join("")}
        <text x="${W - 8}" y="${H - 1}" text-anchor="end">예측 비율</text></svg></div>`;
    }).join(""));
    const limits = audit.by_year.map(r => r.own_limit_prop);
    html("calibration-note", `예측이 낮은 화재부터 10묶음으로 나눠 묶음마다 예측(가로)과 실제(세로)를 찍었다. 점선에 가까울수록 잘 맞는다. 재산피해는 전체적으로 조금 낮게 예측한다. 상위 5%의 기준이 해마다 올라(2020년 ${won(limits[0])}, 2025년 ${won(limits.at(-1))}) 같은 기준을 넘는 화재가 늘었다.`);
    const Q = cmp.questions, VERSION = {main: "제출본", chatgpt: "1차 수정본", now: "원기록 분석"}, keys = Object.keys(VERSION).filter(k => Q.prop_now.rows[k]);
    table("versions", ["판", `재산피해 AUC<br><small>${won(Q.prop_now.label.match(/[\d,]+/)[0].replaceAll(",", ""))} 기준</small>`, "상위 10%", `재산피해 AUC<br><small>${won(Q.prop_old.label.match(/[\d,]+/)[0].replaceAll(",", ""))} 기준</small>`, "상위 10%", "인명피해 AUC", "상위 10%"],
      keys.map(k => [VERSION[k], ...["prop_now", "prop_old", "cas"].flatMap(q => [Q[q].rows[k].auc.toFixed(3), pct(Q[q].rows[k].top10_rate)])]), {now: [keys.length - 1]});

    // 5
    table("three-ways", ["평가", "재산피해 AUC", "인명피해 AUC", "대규모 소실 AUC", "원기록 점수와의 순위 상관"],
      [["map", "원기록 PCY 회귀"], ["team", "연구팀 배점 (PCY 60 + 구조 10)"], ["official", "공식 기준 해당 개수 (0~4)"]].map(([k, label]) => [label, ...TARGETS.map(t => T[t].methods[k].auc.toFixed(3)), k === "map" ? "" : T.prop.spearman[k].toFixed(2)]), {now: [0]});
    // 공식 기준 개수 × 지도 등급. 칸의 진하기는 실제로 재산피해가 컸던 비율
    const cross = T.prop.by_official_count, rates = cross.flatMap(r => Object.values(r.cells).filter(c => c.n >= 30).map(c => c.hits / c.n)), darkest = Math.max(...rates);
    table("cross", ["공식 기준에<br>해당하는 개수", ...["A", "B", "C", "D", "E"].map(g => `원기록 ${g}등급`)], cross.map(r => [`${r.count}개 <small>(${fmt(r.n)}건)</small>`, ...Object.values(r.cells).map(c => {
      if (c.n < 30) return `<small>${c.n ? `${c.n}건` : "없음"}</small>`;
      const rate = c.hits / c.n, share = rate / darkest;
      return `<span class="heat" style="--p:${Math.round(100 * share)}%;color:${share > .5 ? "#fff" : "inherit"}">${pct(rate)}<br><small>${fmt(c.n)}건</small></span>`;
    })]));
    const s30 = sens.targets.prop.unverified_30;
    html("three-note", `재산피해 비율은 공식 기준에 해당하는 개수가 ${cross.filter(r => r.n >= 300).map(r => `${r.count}개면 ${pct(Object.values(r.cells).reduce((a, c) => a + c.hits, 0) / r.n)}`).join(", ")}다. 개수가 많다고 피해가 더 크지 않았다. 공식 기준은 관리할 대상을 정하는 것이지 피해를 예측하려는 것이 아니다. 규모가 큰 건물은 소방시설을 갖춘 경우가 많겠지만, 화재 기록에 그 칸이 없어 확인하지 못했다. 예전 배점의 나머지 30점(노후도·밀집도·업소)은 화재 기록에 값이 없어 검증할 수 없었다. 그 30점만으로 화재의 ${pct(s30.changes_grade, 0)}에서 등급이 바뀔 수 있고 ${pct(s30.two_or_more, 0)}는 두 등급 이상 바뀔 수 있어 점수에서 뺐다.`);
    const sp = sens.targets.prop, sc = sens.targets.cas, sb = sens.targets.burn, spread = o => {const x = Object.values(o); return `${Math.min(...x).toFixed(3)}–${Math.max(...x).toFixed(3)}`;};
    table("sensitivity", ["바꿔 본 설정 (2020–2023년 교차검증 AUC)", "재산피해", "인명피해", "대규모 소실"], [
      ["<b>원기록 방식</b>", ...[sp, sc, sb].map(x => `<b>${x.now.toFixed(3)}</b>`)],
      ["최소 지지도 0.5–5%", ...[sp, sc, sb].map(x => spread(x.support))],
      ["유의수준 0.01–0.1, 층화 검정·보정·검정을 뺀 경우", ...[sp, sc, sb].map(x => spread(x.alpha))],
      ["예전 배점의 PCY 비중 0–100%", ...[sp, sc, sb].map(x => spread(x.weight))],
      ["예전 배점의 로그 계수 10–40", ...[sp, sc, sb].map(x => spread(x.coef))],
      ["시도를 조건으로 더함", ...[sp, sc, sb].map(x => x.with_sido.toFixed(3))]
    ]);
    const rec = Object.values(audit.recording_by_sido), zero = rec.map(r => r.zero_burnt_area), price = rec.map(r => r.damage_per_m2_thousand_krw);
    html("sensitivity-note", `예전 배점은 시험해 본 모든 값에서 원기록 방식에 못 미쳤다. 본페로니 검정은 예측 성능을 높이지 않았다. 검정을 하지 않고 모든 쌍을 넣어도 AUC는 거의 같다. 검정의 쓸모는 설명으로 보여 줄 규칙을 믿을 만한 것만 남기는 데 있다. 시도를 넣으면 성능이 오르지만 넣지 않았다. 소실면적을 0으로 적은 비율이 시도마다 ${pct(Math.min(...zero), 0)}에서 ${pct(Math.max(...zero), 0)}까지, ㎡당 피해액의 중앙값이 ${Math.min(...price).toFixed(0)}천 원에서 ${Math.max(...price).toFixed(0)}천 원까지 달라, 건물의 위험이 아니라 지역의 기록 방식을 배울 수 있기 때문이다.`);
    html("unknown", `건축물대장에는 빈칸이 있다. 기록에서 용도가 ‘기타’인 화재는 작은 부속건물이 많아 재산피해 비율이 ${pct(audit.missing["용도"].prop)}뿐이다. 용도를 모르는 건물을 이렇게 다루면 점수가 근거 없이 낮아진다. 그래서 나머지 조건이 같은 과거 화재에서 그 속성이 무엇이었는지의 비율대로 평균한다. 시험 기간 화재의 속성을 일부러 가리고 두 방법을 견줬다.`);
    table("hidden", ["가린 속성 (재산피해)", "없는 것으로 둠 AUC", "예측 평균", "비율로 평균 AUC", "예측 평균", "실제 비율"],
      Object.entries(T.prop.hidden).map(([k, r]) => [k, r.empty.auc.toFixed(3), pct(r.empty.mean_predicted), `<b>${r.average.auc.toFixed(3)}</b>`, `<b>${pct(r.average.mean_predicted)}</b>`, pct(r.average.observed)]));

    // 6
    const ch = lsh.chosen, st = check.previous_queries.by_use["역사·터미널"], nw = check.new_queries.overall, pv = check.previous_queries.overall;
    html("lsh", `화재 ${fmt(lsh.n_fires)}건은 조건이 같은 것끼리 묶으면 ${fmt(lsh.distinct_sets)}개의 집합이 된다. 집합을 MinHash 서명으로 줄이고 밴드로 나눠 한 밴드라도 같으면 후보로 삼는다. 건물에서 확인하지 못한 조건은 유사도를 잴 때 뺀다. 질의 ${fmt(lsh.n_queries)}개로 밴드 구성을 견줘, 후보가 25% 이하이면서 재현율이 가장 높은 ${ch.bands}밴드 × ${ch.rows}행을 골랐다.`);
    table("lsh-grid", ["밴드 × 행", "해시 수", "ID 재현율", "같은 용도 안 후보 비율", "질의 시간 중앙값"],
      [...lsh.grid.map(g => [`${g.bands} × ${g.rows}`, g.hashes, pct(g.recall), pct(g.candidate_share), g.median_ms.toFixed(2) + "ms"]), ["전수 비교", "", "100%", "100%", lsh.exact.median_ms.toFixed(2) + "ms"]], {now: [lsh.grid.findIndex(g => g.bands === ch.bands && g.rows === ch.rows)]});
    table("lsh-metrics", ["질의", "LSH만", "자동", "자동 중 전수", "자동 순서 일치", "자동 동점 허용"],
      [[nw,"새 질의"],[pv,"기존 조건"]].map(([x,label])=>[label+" "+x.n+"개",pct(x.lsh_only,2),pct(x.automatic,2),x.exact_searches+"개",x.identical+"개",pct(x.tie_automatic,2)]));
    html("lsh-check", `재현율은 전수 상위 3건과 같은 사례 ID를 찾은 비율의 질의별 평균이다. 동점 허용 열만 마지막 순위와 유사도가 같은 다른 사례를 인정한다. 새 질의 ${nw.generated}개 중 전수 결과도 없는 ${nw.no_match}개는 제외했다. 기존 조건에서 역사·터미널은 LSH만으로 ${pct(st.lsh_only,2)}였고 자동 검색은 ${st.exact_searches}개 모두 전수 비교했다. 기존 조건은 현재 용도 분류로 옮겼으므로 이전 버전과 직접 비교하기 어렵다.`);

    // 7
    const g = small.groups, cause = small.causes["발화요인"], first = small.arrival[0], last = small.arrival.at(-1);
    html("small", `사상자가 없고 재산피해가 100만 원 미만인 화재가 ${fmt(g.small.n)}건으로 ${pct(g.small.share, 0)}다. 접수부터 완진까지의 중앙값은 ${g.small.median_total_minutes.toFixed(0)}분이고, 재산피해가 상위 5%인 화재는 ${g.large.median_total_minutes.toFixed(0)}분이다. 주방 화재는 소규모의 ${pct(g.small.kitchen)}, 큰 피해의 ${pct(g.large.kitchen)}다. 전기 화재는 두 쪽이 비슷하다 (${pct(g.small.electric)}, ${pct(g.large.electric)}).`);
    const pair = r => esc(r.items.map(i => (i.startsWith("최초착화물") ? "착화물 " : "") + i.slice(i.indexOf(":") + 1)).join(" + ")), P = small.patterns, left = t => `<span class="left">${t}</span>`;
    table("small-causes", ["소규모에 몰린 쌍", "소규모", "큰 피해", left("큰 피해에 몰린 쌍"), "큰 피해", "소규모"],
      P.small.slice(0, 6).map((r, i) => [pair(r), pct(r.share), pct(r.other_share), left(pair(P.large[i])), pct(P.large[i].share), pct(P.large[i].other_share)]));
    html("arrival", `소방대가 ${first.to}분 안에 도착한 화재는 조건으로 예상한 것의 ${first.ratio.toFixed(2)}배만 큰 피해로 이어졌고, ${last.from}분이 넘은 화재는 ${last.ratio.toFixed(2)}배였다. 도착 시간과 피해가 함께 움직인다는 뜻이다. 먼 곳에 큰 공장이 많은 것 같은 다른 까닭이 남아 있을 수 있어 빨리 도착해서 피해가 줄었다고 단정하지는 않는다. 발화요인은 ${cause.slice(0, 3).map(c => `${esc(c.value)} ${pct(c.small)} 대 ${pct(c.large)}`).join(", ")} (소규모 대 큰 피해)였다.`);

    // 8
    html("limits", [
      "불이 날 확률은 알 수 없다. 불이 나지 않은 건물의 자료가 없다.",
      "조건과 피해의 관계는 상관이다. 조건을 바꾸면 피해가 준다는 뜻이 아니다.",
      `인명피해는 예측이 약하다 (AUC ${M.cas.common.score_auc.toFixed(4)}). 거주자의 나이나 대피 여건처럼 중요한 값이 자료에 없다.`,
      `원기록 실험에서 같은 용도끼리만 견주면 성능이 낮아진다. 재산피해 AUC가 공장 안에서는 ${(T.prop.groups.use.rows.find(r => r.group === "공장시설") || {auc: NaN}).auc.toFixed(3)}, 공동주택 안에서는 ${(T.prop.groups.use.rows.find(r => r.group === "공동주택") || {auc: NaN}).auc.toFixed(3)}이다.`,
      "2024–2025년 화재는 여러 판을 견주느라 되풀이해 썼다. 설정은 그 전 화재로만 골랐지만 처음 보는 자료라고 할 수는 없다. 2026년 자료가 나오면 다시 확인해야 한다.",
      "재산피해는 소방서가 추정한 값이라 시장 가격이나 보험금과 다르다.",
      "노후도, 건물 간격, 소방시설 작동 여부는 화재 기록에 없어 효과를 확인하지 못했다. 지도에는 참고 정보로만 보여 준다.",
      "실제 API 키로 전국을 조회하는 점검은 키가 있는 컴퓨터에서 python check_live.py로 해야 한다."
    ].map(x => `<li>${x}</li>`).join(""));

    // 4 (해마다)
    table("yearly", ["시험", "학습·설정 종료", "연면적 경계(㎡)", ...TARGETS.map(t=>NAMES[t]+" AUC (C)"), "보류"],
      V.yearly.map(y => [y.test_year, y.train_end, y.edges.join(" / "), ...TARGETS.map(t =>
        `${y.targets[t].auc.toFixed(4)} (${y.targets[t].c})`), y.targets.prop.held]));

    // 9
    html("explore-note", `2020–2025년 화재를 지도용으로 변환해 검정한 ${fmt(model.map_rules.pairs.length)}쌍이다. 향상도는 그 조건의 피해 비율을 전체 평균으로 나눈 값이다. ‘기각’은 관계가 없다는 증명이 아니라 우연과 구별하지 못했다는 뜻이고, ‘지역 차이’는 같은 해·시도끼리 견주면 뚜렷하지 않다는 뜻이다.`);
    let page = 0, found = [];
    const SIZE = 15, HEAD = ["조건 쌍", "피해 / 전체", "피해 비율", "첫째만 / 둘째만", "향상도", "p", "결과", "가장 많은 발화요인"];
    const alone = (r, t) => r["alone_" + t].map(x => x == null ? "–" : pct(x)).join(" / ");
    const verdict = (r, t) => r["pass_" + t] ? (r["above_each_" + t] ? "통과 · 함께일 때 더 높음" : "통과") : r["lift_" + t] > 1 && r["p_" + t] < model.map_rules.metadata.alpha_adjusted ? "기각 (지역 차이)" : "기각";
    const render = () => {
      const t = $("target").value, want = $("passed").value, words = $("query").value.trim().split(/\s+/);
      found = model.map_rules.pairs.filter(r => (want === "all" || (want === "each" ? r["above_each_" + t] : r["pass_" + t] === (want === "yes"))) && words.every(w => r.items.join(" ").includes(w))).sort((a, b) => b["lift_" + t] - a["lift_" + t])
        .map(r => [esc(r.items.map(i => i.slice(i.indexOf(":") + 1)).join(" + ")), `${fmt(r["count_" + t])} / ${fmt(r.total_fires)}`, pct(r["rate_" + t]), alone(r, t), r["lift_" + t].toFixed(2), r["p_" + t] < 1e-16 ? "&lt; 1e-16" : r["p_" + t].toExponential(1), verdict(r, t), esc(r.top_cause)]);
      page = Math.min(page, Math.max(0, Math.ceil(found.length / SIZE) - 1));
      html("count", `${NAMES[t]} ${found.length}쌍, ${page + 1}/${Math.max(1, Math.ceil(found.length / SIZE))}쪽`);
      table("rules", HEAD, found.slice(page * SIZE, page * SIZE + SIZE));
      $("prev").disabled = page === 0;
      $("next").disabled = (page + 1) * SIZE >= found.length;
    };
    for (const id of ["target", "passed", "query"]) $(id).oninput = () => {page = 0; render();};
    $("prev").onclick = () => {page--; render();};
    $("next").onclick = () => {page++; render();};
    function downloadCsv(filename, header, rows) {
      const plain = x => String(x).replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
      const url = URL.createObjectURL(new Blob(["\ufeff" + [header, ...rows].map(r => r.map(x => `"${plain(x).replaceAll('"', '""')}"`).join(",")).join("\r\n")], {type: "text/csv;charset=utf-8"}));
      const a = document.createElement("a");
      a.href = url; a.download = filename; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
    $("save").onclick = () => downloadCsv(`규칙_${NAMES[$("target").value]}.csv`, HEAD, found);
    render();
    document.body.dataset.ready = "yes";
  }
  start().catch(e => {$("failure").textContent = e.message;});
})();
