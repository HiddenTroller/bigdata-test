/* 분석 보고서. 모든 숫자는 data/의 결과 파일에서 읽는다. */
"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const fmt = v => Number(v).toLocaleString("ko-KR");
  const pct = (v, d = 1) => (100 * v).toFixed(d) + "%";
  const NAMES = {prop: "재산피해", cas: "인명피해", burn: "확산"}, TARGETS = ["prop", "cas", "burn"];
  const RAMP = {A: "#650a12", B: "#b3230f", C: "#d9560f", D: "#e88e3e", E: "#ffffff"};  // 지도의 등급과 같은 색
  const html = (id, value) => {$(id).innerHTML = value;};
  const table = (id, head, rows, {now = [], text = false} = {}) => html(id, `<table${text ? ' class="text"' : ""}><thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((r, i) => `<tr${now.includes(i) ? ' class="now"' : ""}>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
  const sec = s => `${s.mean.toFixed(2)} ± ${s.sd.toFixed(2)}초`;
  const kb = b => b >= 1e6 ? (b / 1e6).toFixed(2) + "MB" : (b / 1e3).toFixed(1) + "KB";
  const won = v => fmt(Math.floor(v / 10)) + "만 원";
  const man = v => fmt(Math.round(v / 1e4)) + "만";
  /** 숫자 뒤의 '로/으로'. 영, 삼, 육으로 끝나면 '으로'다. */
  const ro = v => v + (/[036]$/.test(v) ? "으로" : "로");

  async function start() {
    const files = ["pcy_rules", "validation_report", "mining", "submission_check", "comparison", "sensitivity", "lsh_benchmark", "lsh_check", "small_fires", "audit", "score_model", "pair_checks", "occurrence", "building_links", "regions", "scope", "limits_check", "more_conditions", "outside_check"];
    const [rules, v, m, sub, cmp, sens, lsh, check, small, audit, model, pairs, occ, links, regions, scope, lim, more, outside] = await Promise.all(files.map(async f => {
      const r = await fetch(`data/${f}.json`);
      if (!r.ok) throw Error(`data/${f}.json을 읽지 못했습니다. python reproduce.py로 다시 만드세요.`);
      return r.json();
    }));
    const meta = rules.metadata, T = v.targets, all = m.basic.all, bld = m.basic.building;
    if (meta.n_fires !== v.n_train + v.n_test || meta.n_fires !== bld.n || meta.n_fires !== model.metadata.n_fires || meta.n_fires !== occ.metadata.n_building_fires) throw Error("결과 파일들이 서로 다른 자료로 만들어졌습니다. python reproduce.py로 다시 만드세요.");

    // 요약
    const kept = T.prop.retention.passed, N = v.nation.targets, M = v.map.targets, matched = lim.methods[lim.best], times = x => x.toFixed(2) + "배";
    html("summary", [
      `소방청 화재 ${fmt(meta.n_all_fires)}건 가운데 건축물 화재 ${fmt(meta.n_fires)}건을 썼다 (${meta.years.join("–")}년).`,
      `PCY는 후보 쌍을 ${fmt(all.possible_pairs)}개에서 ${fmt(all.pcy_candidates)}개로 ${pct(all.reduction)} 줄였고 결과는 A-Priori와 같았다. 시간은 오히려 더 걸렸다 (${all.seconds.apriori.mean.toFixed(1)}초 대 ${all.seconds.pcy.mean.toFixed(1)}초).`,
      `${fmt(meta.n_tests)}번의 검정에 본페로니 보정을 해 ${TARGETS.map(t => `${NAMES[t]} ${meta.tally[t].passed}개`).join(", ")}의 규칙을 남겼다. 2020–2023년에 통과한 재산피해 규칙 ${kept.n}개는 2024–2025년에도 ${kept.lift_above_1 === kept.n ? "모두" : kept.lift_above_1 + "개가"} 평균보다 위험했고, ${kept.both_again}개는 두 검정을 다시 통과했다.`,
      `재산피해는 물가와 시도마다의 기록 방식을 맞춘 금액으로 쟀다. 조건이 같은 화재인데도 시도마다 보통 ${times(lim.map.before.all)}씩 어긋나던 차이가 ${times(lim.map.after.all)}가 됐다 (1이면 차이가 없다). 배율을 구하지 않은 해에서는 ${times(lim.methods.recorded.confirmed_on.all)}이던 것이 ${times(matched.confirmed_on.all)}로 줄었다.`,
      `찾은 조건과 규칙으로 만든 PCY 점수의 재산피해 AUC(${T.prop.methods.pcy.auc.toFixed(3)})는 조건 하나(${T.prop.methods.single.auc.toFixed(3)}), 결정 트리(${T.prop.methods.tree.auc.toFixed(3)}), 예전 배점(${T.prop.methods.team.auc.toFixed(3)})보다 높다. 인명피해는 어느 방법도 잘 맞히지 못한다 (AUC ${T.cas.methods.pcy.auc.toFixed(3)}).`,
      `지도의 건물은 건축물대장에 적힌 조건으로 매기는데, 같은 건물도 화재 기록에는 다르게 적힌 때가 많다. 그래서 지도의 가중치는 화재를 대장의 건물에 이어 대장의 조건으로 다시 배웠다. 확산 A등급에서 예상 ${pct(M.burn.recorded.grades[0].predicted, 0)}, 추정한 실제 ${pct(M.burn.recorded.grades[0].rate, 0)}로 어긋나던 것이 ${pct(M.burn.grades[0].predicted, 0)}와 ${pct(M.burn.grades[0].rate, 0)}로 맞는다.`,
      `지도를 만드는 데 쓰지 않은 2015년 화재 ${fmt(outside.fires2015.fires)}건으로도 확인했다. 그 자료에 있는 장소와 읍면동만 쓰는 모형의 재산피해 AUC가 2024–2025년 ${outside.fires2015.targets.prop.later.auc.toFixed(3)}, 2015년 ${outside.fires2015.targets.prop.before.auc.toFixed(3)}이다.`,
      `동네마다 소방대가 보통 얼마나 빨리 오는지를 조건에 새로 넣었다. 용도와 크기가 같은 건물이라도 가장 늦게 오는 동네의 불은 가장 빨리 오는 동네보다 ${(more.arrival.at(-1).burn.ratio / more.arrival[0].burn.ratio).toFixed(1)}배 자주 여러 층이나 건물 전체, 옆 건물로 번졌다.`,
      `건축물대장의 건물 ${man(links.register.total)} 동을 직접 세어 구한 발생률까지 곱하면, 2020–2023년으로 위험이 높다고 본 전국 건물 10%에서 2024–2025년 큰 재산피해의 ${pct(N.prop.ranking.both.capture["10%"], 0)}, 인명피해의 ${pct(N.cas.ranking.both.capture["10%"], 0)}, 확산의 ${pct(N.burn.ranking.both.capture["10%"], 0)}가 난 것으로 추정된다.`,
      `2024–2025년 화재는 배우고 고르는 데 쓰지 않았다. 다만 여러 판을 만들며 그 결과를 되풀이해 봤으므로, 이 보고서의 성능은 처음 보는 자료의 시험이 아니라 내부 비교다. 독립된 시험은 2026년 화재로 해야 한다.`,
      `점수는 조건이 같은 건물들의 평균과 순위다. 공식 안전등급이 아니다. 앞의 판에 남아 있던 오류를 어떻게 없앴는지와 이 지도가 답하지 않는 것 ${scope.beyond.length}가지는 9절에 적었다.`
    ].map(s => `<li>${s}</li>`).join(""));

    // 1
    html("data", `화재유형이 ‘건축,구조물’인 화재만 분석했다. 전체 ${fmt(meta.n_all_fires)}건에는 차량·임야 화재도 들어 있다. 피해는 세 가지로 나눠 따로 다룬다.`);
    const LIMIT = {prop: `상위 5% (2025년 가격으로 ${won(meta.limits.prop)} 이상)`, cas: "사상자 1명 이상", burn: "불이 여러 층이나 건물 전체, 옆 건물로 번짐"};
    table("targets", ["피해", "기준", "해당 화재", "비율", "쓴 자료"], TARGETS.map(t => [`<b>${NAMES[t]}</b>`, LIMIT[t], fmt(meta.positives[t]) + "건", pct(meta.base_rates[t], 2), `${t === "burn" ? "2021–2025" : "2020–2025"}년 ${fmt(meta.n_known[t])}건`]));
    const major = T.prop.official_major;
    html("official", `소방청의 ‘대형화재’는 사망 5명, 사상자 10명, 재산피해 50억 원 가운데 하나를 넘은 화재로 이보다 훨씬 드물다. 시험 기간에 ${major.n}건이 있었고, 그중 ${major.by_grade.A}건이 재산피해 A등급이었다.`);
    const money = lim.price.years, up = lim.price.largest_over_smallest, rec = Object.values(audit.recording_by_sido), price = rec.map(r => r.damage_per_m2_thousand_krw), years = lim.chosen_on_years;
    html("price", `재산피해는 소방서가 적은 추정액이라 물가와 함께 오른다. 상위 5%에 드는 금액이 ${money[0].year}년 ${won(money[0].recorded)}에서 ${money.at(-1).year}년 ${won(money.at(-1).recorded)}으로 올랐다. 건설공사비지수로 모두 ${lim.price.base_year}년 가격으로 바꾸면 가장 큰 해가 가장 작은 해의 ${times(up.recorded)}이던 것이 ${times(up.real)}로 줄어든다.`);
    html("record", `적는 방식도 시도마다 다르다. 10㎡ 이상 탄 화재에서 ㎡당 피해액의 중앙값이 ${Math.min(...price).toFixed(0)}천 원인 곳도, ${Math.max(...price).toFixed(0)}천 원인 곳도 있다. 그래서 용도, 연면적, 번진 범위, 불을 끄는 데 걸린 시간이 모두 같은 화재라면 어느 시도에서나 같은 비율로 큰 피해가 되도록, 시도마다의 배율을 구해 금액을 맞췄다. 번진 범위는 소방서가 ‘발화지점만, 발화층만, 여러 층, 건물 전체, 옆 건물’ 가운데 하나로 적은 값이다.`);
    const three = r => ["all", "reach", "minutes"].map(k => times(r[k]));
    table("limit-methods", ["기준을 정한 방법", `네 가지가 모두<br>같은 화재끼리<br><small>${years[0]}–${years.at(-1)}년</small>`, "네 가지가 모두<br>같은 화재끼리<br><small>2024–2025년</small>", "번진 범위만<br>같은 화재끼리", "끈 시간만<br>같은 화재끼리", "오래 탄 화재와의<br>상관"],
      Object.values(lim.methods).map(r => [esc(r.label), times(r.chosen_on.all), ...three(r.confirmed_on), r.confirmed_on.rank_60.toFixed(2)]), {now: [Object.keys(lim.methods).indexOf(lim.best)]});
    html("limit-note", `조건이 같은 화재끼리 견줘 큰 피해의 비율이 시도마다 보통 몇 배 어긋나는지다. 화재 수가 적어 우연히 벗어나는 만큼은 뺐고, 1배면 차이가 없다. 배율은 늘 채점하지 않는 해의 화재로 구했다. 방법은 ${years[0]}–${years.at(-1)}년에서 한 해씩 빼며 골랐다. 번진 범위나 시간 하나만 맞춘 칸에는 소방서까지의 거리처럼 시도마다의 실제 차이가 섞여 있다. 마지막 칸은 큰 피해가 잦은 시도일수록 1시간 넘게 탄 화재도 많은지를 본 순위 상관이다. 시도마다 상위 5%를 잘라 내면 이 상관이 ${ro(lim.methods.own.confirmed_on.rank_60.toFixed(2))} 떨어진다. 불이 정말 크게 번지는 시도의 차이까지 지워 버리기 때문이다.`);
    const gone = lim.moved, swing = Object.entries(lim.sido).sort((a, b) => Math.abs(b[1].hits_after - b[1].hits_price) - Math.abs(a[1].hits_after - a[1].hits_price)).slice(0, 2);
    html("limit-moved", `이렇게 맞춘 금액으로 정한 큰 피해를 ‘시도 보정 재산피해’라고 부른다. 물가만 맞춘 전국 한 기준과 견주면 화재 ${fmt(gone.out)}건이 큰 피해에서 빠지고 ${fmt(gone.in)}건이 새로 들어온다. ${swing.map(([s, r]) => `${s} ${fmt(r.hits_price)} → ${fmt(r.hits_after)}건`).join(", ")}으로 가장 크게 바뀐다. 이 방법에는 네 가지가 같은 화재라면 큰 피해의 비율도 같다는 가정이 들어 있다. 시도마다 건물에 든 자산이나 재고의 값이 정말 다르다면 그 차이까지 지워질 수 있다.`);
    html("limit-now", `지도에는 ${lim.known_years[0]}–${lim.known_years.at(-1)}년 화재 전부로 구한 배율을 쓴다. 그 화재들에서 조건이 같은데도 시도마다 어긋나는 정도는 맞추기 전 ${times(lim.map.before.all)}에서 ${times(lim.map.after.all)}로 바뀌었다. 적는 방식은 해가 지나면 조금씩 달라지므로(배율을 구하지 않은 2024–2025년에는 ${times(matched.confirmed_on.all)}), 새 해의 화재를 넣을 때마다 배율을 다시 구해야 한다.`);
    table("limit-sido", ["시도", "화재", "배율", "기준 금액<br><small>2025년 가격</small>", "큰 피해 비율<br><small>맞추기 전 → 뒤</small>", "큰 피해 건수<br><small>물가만 → 시도까지</small>", "여러 층·건물 전체·<br>옆 건물로 번짐", "1시간 넘게<br>탄 화재"],
      Object.entries(lim.sido).map(([s, r]) => [s, fmt(r.fires), times(r.ratio), won(r.limit), `${pct(r.before)} → <b>${pct(r.after)}</b>`, `${fmt(r.hits_price)} → ${fmt(r.hits_after)}`, pct(r.wide), pct(r.over_hour)]));
    html("burn-note", `확산도 바꿨다. 전에는 소실면적(㎡) 상위 5%로 쟀는데, 소실면적을 0으로 적은 비율이 시도마다 ${pct(Math.min(...rec.map(r => r.zero_burnt_area)), 0)}에서 ${pct(Math.max(...rec.map(r => r.zero_burnt_area)), 0)}까지 달랐다. 그 비율은 1시간 넘게 탄 화재의 비율과 아무 관계가 없었고(순위 상관 ${lim.burn.area.confirmed_on.rank_60.toFixed(2)}), 번진 범위로 재면 ${lim.burn.reach.confirmed_on.rank_60.toFixed(2)}이다. 그 대신 뜻이 달라졌다. ㎡는 큰 건물일수록 넓지만, 여러 층이나 건물 전체, 옆 건물로 번지는 일은 작은 건물일수록 잦다. 연면적 ${lim.burn_by_area[0].label.replace("미만", " 미만")} 건물에서는 ${pct(lim.burn_by_area[0].reach, 0)}, ${lim.burn_by_area.at(-1).label.replace("이상", " 이상")} 건물에서는 ${pct(lim.burn_by_area.at(-1).reach, 0)}다.`);
    const A = links.arrival, slow = more.arrival.at(-1), fast = more.arrival[0], edge = [0, ...A.edges, null], cas = Object.fromEntries(more.targets.cas.map(r => [r.name, r.auc])), next = more.reasons.next_door, narrow = p => p.reasons.find(r => r.reason.includes("이격거리")).share, cond = t => sens.targets[t].conditions;
    html("crew", `화재 한 건의 도착 시간은 불이 난 뒤에 정해지는 값이라 쓸 수 없다. 그러나 그 동네에 소방대가 보통 얼마나 빨리 오는지는 미리 안다. 읍면동 구역마다 2020–2023년 화재의 신고 접수부터 도착까지 걸린 시간을 평균해, 화재 수가 같은 다섯 구간으로 나눴다. 전국 평균은 ${A.mean.toFixed(1)}분이다. 늦게 오는 동네에는 공장과 창고가 많아서, 용도·연면적·벽이 같은 전국 화재와 견줘 몇 배인지도 구했다.`);
    table("crew-table", ["동네의 평균 도착 시간", "화재", ...TARGETS.flatMap(t => [NAMES[t], "같은 건물의<br>몇 배"])],
      more.arrival.map((r, i) => [`${edge[i] ? edge[i].toFixed(1) + "분" : ""}${edge[i + 1] ? (i ? "–" : "") + edge[i + 1].toFixed(1) + "분" + (i ? "" : " 미만") : " 이상"}`, fmt(r.fires), ...TARGETS.flatMap(t => [pct(r[t].rate), times(r[t].ratio)])]));
    html("more", `가장 늦게 오는 동네에서는 같은 건물이라도 여러 층이나 건물 전체, 옆 건물로 번진 화재가 ${times(slow.burn.ratio)}, 가장 빨리 오는 동네에서는 ${times(fast.burn.ratio)}였다. 이 조건을 빼면 교차검증 AUC가 재산피해 ${cond("prop")["지금"].toFixed(3)}에서 ${cond("prop")["소방대 도착을 뺌"].toFixed(3)}, 확산 ${cond("burn")["지금"].toFixed(3)}에서 ${ro(cond("burn")["소방대 도착을 뺌"].toFixed(3))} 낮아진다. 소방서가 적은 번진 사유에서 ‘이격거리 협소’는 번진 화재의 ${pct(narrow(more.reasons.spread), 0)}, 옆 건물까지 번진 화재의 ${pct(narrow(next), 0)}였다. 건물 사이의 거리는 화재 기록에 없어 점수에 넣지 못하고, 지도에서 건물의 모양으로 재어 보여 주기만 한다. 다른 칸을 더 넣으면 나아지는지도 봤다. 인명피해는 화재 기록에 있는 칸을 모두 넣어도, 어느 시군구인지를 그대로 넣어도 조금밖에 나아지지 않는다.`);
    table("more-table", ["더 넣은 조건 (2020–2023년 교차검증 AUC)", ...TARGETS.map(t => NAMES[t])], more.targets.cas.map(r => [r.name === "지금" ? "<b>지금의 조건</b>" : esc(r.name === more.region ? "어느 시군구인지" : r.name), ...TARGETS.map(t => {const x = more.targets[t].find(q => q.name === r.name); return x ? x.auc.toFixed(3) : "–";})]));


    // 2
    table("mining", ["자료", "가능한 쌍", "PCY 후보", "빈발 쌍", "시간 A-Priori", "시간 PCY", "2회차 메모리"],
      [all, bld].map(r => [`${r.label}<br><small>${fmt(r.n)}건, 최소 지지도 1%</small>`, fmt(r.possible_pairs), `${fmt(r.pcy_candidates)} <small>(−${pct(r.reduction)})</small>`, fmt(r.frequent_pairs), sec(r.seconds.apriori), sec(r.seconds.pcy), `${kb(r.apriori_bytes)} / ${kb(r.pcy_bytes)}`]));
    html("mining-note", `시간은 순서를 번갈아 5번씩 잰 평균과 표준편차다. 같은 장바구니를 묶어 세도록 고쳐 건축물 화재에서 A-Priori는 ${m.before.seconds.apriori.mean.toFixed(1)}초에서 ${bld.seconds.apriori.mean.toFixed(2)}초로, PCY는 ${m.before.seconds.pcy.mean.toFixed(1)}초에서 ${bld.seconds.pcy.mean.toFixed(2)}초로 줄었다. 고치기 전 문서의 시간은 메모리 추적기를 켜고 재서 실제보다 훨씬 길었다.`);
    table("detail", ["항목", "최소 지지도", "가능한 쌍", "PCY 후보", "메모리 A-Priori", "메모리 PCY", "시간 A-Priori", "시간 PCY"],
      m.details.map(r => [`${r.label}<br><small>${fmt(r.items)}종</small>`, pct(r.support), fmt(r.possible_pairs), fmt(r.pcy_candidates), kb(r.apriori_bytes), kb(r.pcy_bytes), sec(r.seconds.apriori), sec(r.seconds.pcy)]));

    // 3
    html("testing", `건축물 화재에서 1% 이상 나온 쌍 ${fmt(meta.n_pairs)}개를 피해 세 가지로 검정하면 ${fmt(meta.n_tests)}번이다. 이렇게 많이 검정하면 우연히 유의해 보이는 쌍이 나오므로 유의수준을 0.05 ÷ ${fmt(meta.n_tests)}까지 낮췄다 (${meta.alpha_adjusted.toExponential(2)}). 어떤 쌍을 검정할지는 피해를 보지 않고 정했다. 전체 평균과 견준 피셔 검정과, 같은 해·같은 시도의 화재끼리 견준 층화 검정을 모두 통과해야 규칙으로 쓴다.`);
    table("rules-future", ["2020–2023년 검정", "쌍", "2024–2025년에도<br>평균보다 높음", "피셔 검정만<br>다시 통과", "두 검정 모두<br>다시 통과", "평균 향상도"],
      TARGETS.flatMap(t => [["passed", "통과"], ["rejected", "기각"]].map(([k, label]) => {const r = T[t].retention[k]; return [`${NAMES[t]} ${label}`, r.n, `${r.lift_above_1} (${pct(r.lift_above_1 / r.n, 0)})`, r.fisher_again, `<b>${r.both_again}</b>`, `${r.mean_lift_train.toFixed(2)} → ${r.mean_lift_test.toFixed(2)}`];})));
    const sf = pairs.shuffled, f1 = sf.fisher.targets.prop, both = sf.both;
    html("shuffled", `시도마다 건물의 구성과 피해 비율이 함께 다르다. 그래서 전체 평균과만 견주면 건물 조건과 관계가 없어도 통과하는 쌍이 생긴다. 이를 확인하려고 같은 해·같은 시도 안에서 피해를 무작위로 섞고 똑같은 검정을 ${fmt(sf.repeats)}번 되풀이했다. 피셔 검정만 쓰면 섞은 자료에서도 재산피해 규칙이 평균 ${f1.mean.toFixed(0)}개, 많으면 ${f1.max}개 통과했다. 층화 검정을 더하면 세 피해를 합쳐 하나라도 통과한 것이 ${fmt(sf.repeats)}번 가운데 ${fmt(Math.round(both.all.share_with_any * sf.repeats))}번뿐이다. 실제 자료에서는 ${TARGETS.map(t => `${NAMES[t]} ${both.targets[t].observed}개`).join(", ")}가 통과했다. 층화 검정에서 ${TARGETS.map(t => meta.tally[t].only_by_region).reduce((a, b) => a + b)}개가 지역 차이로 걸러졌다.`);
    const together = rules.pairs.find(r => r.items.includes("구조(기둥벽):철골조") && r.items.includes("시간대:심야(00-06)"));
    table("together", ["피해", "규칙", "조건 하나일 때 각각보다 높음", "연도·시도·연면적·용도를 맞춰도 높음"], TARGETS.map(t => {const r = pairs.matched.targets[t]; return [NAMES[t], r.rules, `${r.above_each} (${pct(r.above_each / r.rules, 0)})`, `${r.above_each_matched} (${pct(r.above_each_matched / r.rules, 0)})`];}));
    html("together-note", `향상도는 전체 평균과 견준 값이라, 한 조건만으로 이미 위험하면 그 조건이 든 쌍도 높게 나온다. 두 조건이 함께일 때가 각각일 때보다 뚜렷하게 높은 규칙은 일부다. 철골조와 심야가 그런 예다. 둘 다 맞으면 ${pct(together.rate_prop)}, ${together.items.map((x, k) => `${esc(x.slice(x.indexOf(":") + 1).replace("(00-06)", ""))}만 맞으면 ${pct(together.alone_prop[k])}`).join(", ")}다. 나머지 규칙은 한 조건의 효과가 이어진 것으로 읽어야 한다.`);
    table("reproduce", ["실험 조건", "후보 쌍", "통과", "유지 (향상도 1.15 이상)", "피셔 검정 다시 통과", "기각한 쌍의 유지"],
      Object.values(sub.steps).map(s => [s.label, s.pairs, s.passed, `${s.passed_kept}/${s.passed}`, s.passed_significant_again, `${s.rejected_kept}/${s.rejected}`]), {now: [0]});

    // 4
    html("split", `2020–2023년 화재 ${fmt(v.n_train)}건으로 피해 기준(재산피해 ${won(v.limits.prop)}과 시도마다의 배율), 규칙, 가중치를 모두 정하고 2024–2025년 화재 ${fmt(v.n_test)}건에 매겼다. 규제 세기 같은 설정도 2020–2023년 안에서 한 해씩 빼 가며 골랐다. 2024–2025년의 값으로는 아무것도 고르지 않았다. 그 두 해의 화재를 뒤섞어 넣고 다시 골라도 고른 값은 그대로였다. 그래도 여러 판을 만들며 그 두 해의 결과를 되풀이해 봤다. 그래서 아래의 성능은 처음 보는 자료의 시험이 아니라 내부 비교다. 확산은 번진 범위가 적힌 2021–2023년 ${fmt(T.burn.n_train)}건으로 배웠다.`);
    const top = Math.max(...TARGETS.flatMap(t => T[t].grades.map(x => x.rate)));  // 세 피해를 같은 눈금으로 그린다
    html("grades", TARGETS.map(t => {
      const g = T[t].grades, base = T[t].base_rate_test;
      return `<div><h4>${NAMES[t]}</h4><div class="average" style="--at:${base / top}">${g.map(x => `<div class="hbar" title="${x.grade}등급 ${fmt(x.n)}건 가운데 ${fmt(x.hits)}건, 95% 구간 ${pct(x.ci95[0])}–${pct(x.ci95[1])}"><span>${x.grade}</span><i style="width:${100 * x.rate / top}%;background:${RAMP[x.grade]}"></i><b>${pct(x.rate)}</b></div>`).join("")}</div><p class="soft">점선 평균 ${pct(base)}, A는 E의 ${(g[0].rate / g[4].rate).toFixed(1)}배</p></div>`;
    }).join(""));
    const order = ["pcy", "with_region", "items_only", "tree", "best_rule", "single", "team", "official"];
    table("methods", ["방법", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "상위 10%"]), "재산 Brier"],
      order.map(k => [esc(T.prop.methods[k].label.replace(/ \(깊이.*\)/, "")), ...TARGETS.flatMap(t => [T[t].methods[k].auc.toFixed(3), pct(T[t].methods[k].top10_rate)]), T.prop.methods[k].brier.toFixed(4)]), {now: [0]});
    html("calibration", TARGETS.map(t => {
      const c = T[t].methods.pcy.curve, top = Math.max(...c.flatMap(p => [p.predicted, p.observed])) * 1.08, W = 250, H = 170, L = 38, B = 28;
      const x = p => L + (W - L - 8) * p / top, y = p => H - B - (H - B - 8) * p / top, ticks = [0, .5, 1].map(k => k * top);
      return `<div><h4>${NAMES[t]}</h4><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${NAMES[t]} 예측 비율과 실제 비율">
        ${ticks.map(k => `<line x1="${L}" x2="${W - 8}" y1="${y(k)}" y2="${y(k)}" stroke="#d3d8d6"/><text x="${L - 5}" y="${y(k) + 4}" text-anchor="end">${pct(k, 0)}</text><text x="${k === top ? W - 2 : x(k)}" y="${H - B + 15}" text-anchor="${k === top ? "end" : "middle"}">${pct(k, 0)}</text>`).join("")}
        <line x1="${x(0)}" y1="${y(0)}" x2="${x(top)}" y2="${y(top)}" stroke="#8d9591" stroke-dasharray="5 4"/>
        <polyline fill="none" stroke="#000" stroke-width="2" points="${c.map(p => `${x(p.predicted)},${y(p.observed)}`).join(" ")}"/>
        ${c.map(p => `<circle cx="${x(p.predicted)}" cy="${y(p.observed)}" r="4" fill="#c4141c" stroke="#fff" stroke-width="1.5"><title>예측 ${pct(p.predicted)}, 실제 ${pct(p.observed)} (${fmt(p.n)}건)</title></circle>`).join("")}
        <text x="${W - 8}" y="${H - 1}" text-anchor="end">예측 비율</text></svg></div>`;
    }).join(""));
    const guess = t => {const r = T[t].methods.pcy; return `${NAMES[t]} ${pct(r.mean_predicted)} 대 ${pct(r.observed)}`;}, B4 = cmp.versions.before.own_report.prop;
    html("calibration-note", `예측이 낮은 화재부터 10묶음으로 나눠 묶음마다 예측(가로)과 실제(세로)를 찍었다. 점선에 가까울수록 잘 맞는다. 전체 평균은 예측 대 실제로 ${TARGETS.map(guess).join(", ")}다. 물가를 맞추기 전에는 재산피해가 ${pct(B4.mean_predicted)} 대 ${pct(B4.observed)}로 더 크게 어긋났다.`);
    const RATE = r => `${pct(r.predicted)} → <b>${pct(r.rate)}</b>`, tested = y => y.test_year + (y.tuned ? "*" : "");
    html("on-map", `여기까지는 같은 화재 기록에 적힌 조건으로 배우고 채점했다. 그런데 지도의 건물은 건축물대장에 적힌 조건으로 매긴다. 대장의 근린생활시설이 화재 기록에는 음식점이나 공동주택으로 적히는 것처럼, 같은 건물도 두 자료에 다르게 적힌 때가 많다. 앞의 가중치를 대장의 조건에 그대로 쓰면 등급의 뜻이 달라진다. 확산 A등급은 예상이 ${pct(M.burn.recorded.grades[0].predicted)}인데 실제는 ${pct(M.burn.recorded.grades[0].rate)}로 추정된다. 그래서 지도의 가중치는 화재를 대장의 건물에 이어 놓고(5절) 대장의 조건으로 다시 배운다. 조건과 규칙은 PCY와 본페로니로 고른 것 그대로다. 아래는 대장의 건물에 이은 2024–2025년 화재로 잰 결과다. 표의 ‘추정’은 이어지지 않은 화재의 몫을 조건이 비슷한 화재로 채워 구한 가중 추정 비율이다.`);
    table("on-map-table", ["대장에 이은 시험 화재를 매긴 방법", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "A등급<br>예상 → 추정"])],
      [["화재 기록의 조건, 화재 기록으로 배움", "by_record"], ["대장의 조건, 화재 기록으로 배움", "recorded"], ["<b>대장의 조건, 대장의 조건으로 배움 (지도)</b>", null]].map(([name, k]) => [name, ...TARGETS.flatMap(t => {const r = k ? M[t][k] : M[t]; return [r.auc.toFixed(3), RATE(r.grades[0])];})]), {now: [2]});
    html("on-map-note", `같은 화재라도 대장의 조건으로 매기면 화재 기록의 조건보다 조금 덜 맞는다. 화재 기록에는 불이 난 곳의 쓰임이 적혀 있고 대장에는 건물 전체의 용도가 적혀 있기 때문이다. 대장의 조건으로 다시 배우면 재산피해와 확산에서 잃은 것의 일부를 되찾고, 인명피해는 그대로다. 지도의 범례에는 아래 표의 추정 비율을 적었다.`);
    table("on-map-grades", ["지도의 등급", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>예상 → 추정`, "표준오차<br><small>이어진 화재</small>"])], ["A", "B", "C", "D", "E"].map((g, i) => [g, ...TARGETS.flatMap(t => {const r = M[t].grades[i]; return [RATE(r), `±${(100 * r.error).toFixed(1)}%p<br><small>${fmt(r.fires)}건</small>`];})]));
    const swapped = TARGETS.flatMap(t => M[t].grades.slice(1).flatMap((r, i) => r.rate > M[t].grades[i].rate ? [`${NAMES[t]}의 ${M[t].grades[i].grade}와 ${r.grade}`] : []));
    html("on-map-errors", `예상은 2020–2023년으로 배운 모형의 평균이고 추정은 2024–2025년 화재로 구한 가중 추정 비율이다. 표준오차는 화재가 적어 우연히 흔들리는 폭이고, 채우는 방법에서 오는 차이는 들어 있지 않다. 번진 화재의 비율은 2021–2023년 ${pct(T.burn.base_rate_train)}에서 2024–2025년 ${pct(T.burn.base_rate_test)}로 낮아졌고, 확산의 C와 D등급은 예상보다 적게 번졌다.${swapped.length ? ` ${swapped.join(", ")}는 추정 비율의 순서가 뒤바뀌었지만 그 차이가 흔들리는 폭 안에 있다. 두 등급은 위험이 비슷하게 낮다고 읽어야 한다.` : ""}`);
    const WAY = {apart: "<b>피해가 큰 화재와 아닌 화재를 따로 채움 (지도)</b>", together: "피해를 구별하지 않고 채움", linked: "채우지 않고 이어진 화재만 셈", one: "건물이 하나로 가려진 화재만 셈"}, P0 = M.prop.ways;
    html("on-map-ways-intro", `이 추정은 채우는 방법에 따라 달라진다. 피해가 큰 화재는 건물에 덜 이어져서, 이어진 화재만 세면 큰 피해가 실제보다 드물어 보인다. 2020–2023년으로 배운 모형을 그대로 두고 2024–2025년 화재의 무게만 바꿔 다시 쟀다.`);
    table("on-map-ways", ["재산피해, 불이 났을 때", "이어진 화재", "전체의 피해율", "AUC", "상위 10%", "A등급"], Object.entries(P0).map(([k, r]) => [WAY[k], fmt(r.n) + "건", pct(r.observed, 2), r.auc.toFixed(4), pct(r.top10_rate), `<b>${pct(r.grades[0].rate)}</b>`]), {now: [0]});
    html("on-map-ways-note", `대장의 건물에서 난 화재의 피해율은 건물에 잇지 않아도 셀 수 있다 (재산피해 ${pct(M.prop.registered_rate, 2)}). 전체의 피해율이 이 값과 맞는 것은 지도의 방법뿐이라 그것을 썼다. 그러나 등급마다의 비율까지 맞는지는 확인할 자료가 없다. A등급의 비율은 ${pct(Math.min(...Object.values(P0).map(r => r.grades[0].rate)), 0)}에서 ${pct(Math.max(...Object.values(P0).map(r => r.grades[0].rate)), 0)} 사이의 추정값으로 읽어야 한다.`);
    const F15 = outside.fires2015, tried = t => F15.targets[t];
    html("outside", `2024–2025년 화재는 배우는 데 쓰지 않았지만 여러 판을 견주느라 되풀이해 봤다. 그래서 지도를 만드는 데 쓰지 않은 2015년 전국 건물 화재 ${fmt(F15.fires)}건으로 다시 쟀다. 이 자료에는 구조와 면적이 없고 장소와 읍면동만 있다. 장소와 소방대 도착 시간만으로 모형을 새로 만들어 두 시기에 똑같이 매겼다. 5년 넘게 앞선 화재에서도 비슷하게 맞았다. 구조와 면적까지 쓰는 지금의 점수를 확인한 것은 아니다.`);
    table("outside-table", ["장소와 소방대 도착만 아는 모형", "화재", "재산피해 AUC", "95% 구간", "인명피해 AUC", "95% 구간"], [["2024–2025년", "later"], ["2015년", "before"]].map(([name, k]) => [name, fmt(tried("prop")[k].fires), ...["prop", "cas"].flatMap(t => [`<b>${tried(t)[k].auc.toFixed(3)}</b>`, tried(t)[k].ci95.map(x => x.toFixed(3)).join("–")])]));
    const Q = cmp.questions, VERSION = {main: "제출본", chatgpt: "1차 수정본", claude: "2차 수정본", revised: "3차 수정본", before: "4차 수정본", linked: "5차 수정본", now: "지금"}, keys = Object.keys(VERSION).filter(k => Q.prop_now.rows[k]);
    table("versions", ["판", "재산피해<br><small>지금 기준</small>", "재산피해<br><small>4차 기준</small>", "재산피해<br><small>제출본 기준</small>", "인명피해", "확산<br><small>번진 범위</small>", "확산<br><small>소실면적</small>"],
      keys.map(k => [VERSION[k], ...["prop_now", "prop_before", "prop_old", "cas", "burn", "burn_before"].map(q => Q[q].rows[k]?.auc.toFixed(3) ?? "없음")]), {now: [keys.length - 1]});

    // 5
    const F = links.found, O = occ.metadata, G = occ.registered_share;
    html("year-intro", `4절의 점수는 이미 불이 난 화재끼리 견준 것이다. 그것만으로는 어느 건물에서 불이 자주 나는지 알 수 없다. 그래서 국토교통부 건축물대장의 건물 ${fmt(links.register.total)}동을 한 동씩 세어 발생률을 구하고, 여기에 불이 났을 때 피해가 클 비율을 곱했다.`);
    html("linking", `화재 기록에는 번지가 없지만 층수·연면적·건축면적이 있다. 소방청의 다른 자료와 이어 2020–2023년 화재의 읍면동을 알아낸 뒤(${pct(links.emd.building_joined / links.emd.building_fires)}), 그 동네의 대장에서 값이 똑같은 건물을 찾았다. 이 네 해의 화재 가운데 층수와 연면적이 같은 건물이 있는 것은 ${pct(F.here)}다. 비슷한 크기의 건물이 비슷하게 많은 엉뚱한 동네에서 찾으면 ${pct(F.elsewhere)}로 줄어든다. 건축면적까지 같은 건물이 딱 하나인 화재는 ${pct(F.exact)}이고 엉뚱한 동네에서는 ${pct(F.exact_elsewhere)}뿐이다. 이 차이만큼은 우연이 아니라 정말 그 건물에서 난 불이다. 다만 이어진 화재가 모두 건물 하나로 가려지는 것은 아니다. 값이 같은 건물이 여럿이면 화재 기록의 장소와 구조에 맞는 정도로 나눠 놓는다. 읍면동을 아는 화재 ${fmt(links.check_places.n)}건을 모르는 셈 치고 2024–2025년과 똑같이 이어 보면, 하나로 가려진 화재는 무게의 ${pct(links.check_places.one.right_unit, 0)}가 진짜 읍면동에 놓이고 여러 건물로 나뉜 화재는 ${pct(links.check_places.several.right_unit, 0)}가 놓인다.`);
    const PART = [["one", "건물 하나로<br>가려짐"], ["alike", "조건이 같은<br>여러 건물"], ["several", "조건이 다른<br>여러 건물"], ["none", "못 이음"]];
    table("linked", ["층수·연면적·건축면적이 모두 같은 건물을 찾으면", ...PART.map(([, label]) => label), "모두"], [["2020–2023년 <small>(읍면동 안에서 찾음)</small>", "known"], ["2024–2025년 <small>(시군구 안에서 찾음)</small>", "recent"]].map(([name, k]) => {const r = links.linked[k], all = PART.reduce((a, [p]) => a + r[p], 0); return [name, ...PART.map(([p]) => `${fmt(r[p])} <small>(${pct(r[p] / all, 0)})</small>`), fmt(all)];}));
    const I = links.inferred, V = links.several, R2 = links.linked.recent, some = R2.one + R2.alike + R2.several, size = I.counts.by_size;
    html("towns", `2024년부터의 화재는 읍면동이 공개되지 않는다. 대신 어느 119안전센터가 몇 km를 달려갔는지 적혀 있다. 센터가 늘 가는 동네, 거리가 맞는 동네, 값이 같은 건물이 있는 동네에 확률을 더 줘서 읍면동마다의 확률을 구했다. ${I.learned_on.join("–")}년 화재로 배워 답을 아는 ${I.tried_on.join("–")}년 화재 ${fmt(I.n)}건에 시험하니 ${pct(I.right)}를 맞혔다. 거리와 건물을 얼마나 믿을지는 채점하지 않는 해로 골랐다. 센터만 보면 ${pct(I.center_only)}, 거리까지 보면 ${pct(I.no_homes)}다. 준 확률과 실제로 맞은 비율도 비슷하다. 화재 한 건을 확률만큼 나눠 세면 구역마다의 건수가 실제와 보통 ${size[1].off}–${size.at(-1).off}건 어긋난다. 화재가 많은 구역에서는 작은 차이지만 화재가 몇 건뿐인 구역에서는 크다. 그래서 화재가 적은 읍면동은 시군구의 값에 가깝게 칠하고, 95% 구간에 이 흔들림을 넣었다. 값이 같은 건물이 여럿일 때 진짜 건물에 놓인 무게는 고르게 나눌 때의 ${pct(V.even.home, 0)}에서 ${pct(V.kind_and_unit.home, 0)}로 올랐다.`);
    table("towns-table", ["가장 높은 읍면동에 준 확률", "화재", "준 확률의 평균", "실제로 맞은 비율"], I.by_confidence.map(r => [r.label, fmt(r.n), pct(r.sure), `<b>${pct(r.right)}</b>`]));
    table("towns-size", ["두 해 동안 실제로 난 화재", ...I.counts.by_size.map(r => r.label)], [["구역", ...I.counts.by_size.map(r => fmt(r.units))], ["건수가 어긋난 정도 (중앙값)", ...I.counts.by_size.map(r => `${r.off}건${r.off_share == null ? "" : ` <small>(${pct(r.off_share, 0)})</small>`}`)]]);
    const sizes = ["50㎡ 미만", "50–100㎡", "100–200㎡", "200㎡ 이상"], EXAMPLE = {"가설": "컨테이너, 비닐하우스", "그 밖의 건물": "기타 건축물, 작업장"}, [one, two] = ["1층", "2층"].map(f => G.filter(r => r.floors === f || !r.floors));
    table("registered", ["대장에 있는 건물에서 난 비율", ...[["1층", one], ["2층", two]].flatMap(([f]) => sizes.slice(0, 3).map(x => `${f}<br>${x}`))],
      one.map((r, i) => [esc(r.group) + (EXAMPLE[r.group] ? `<br><small>${EXAMPLE[r.group]}</small>` : ""), ...[r, two[i]].flatMap(x => x.share.slice(0, 3).map(v => pct(v, 0)))]));
    html("registered-note", `장소와 층수가 같은 200–1,000㎡ 건물에 견준 값이다. 200㎡ 이상이거나 3층 이상인 건물은 모두 대장에 있다고 봤다. 작은 창고와 점포, 가설 건물의 화재는 대장에 없는 건물에서 난 것이 많다. 이런 화재까지 대장의 건물 수로 나누면 작은 건물이 실제보다 위험해 보인다. 그래서 건축물 화재 ${fmt(O.n_building_fires)}건 가운데 대장의 건물에서 난 몫 ${fmt(O.n_used)}건(${pct(O.n_used / O.n_building_fires, 0)})만 분자로 썼다. 모두 나누면 1만 동에서 해마다 ${O.recorded_rate.toFixed(1)}건, 대장의 건물만 보면 ${O.used_rate.toFixed(1)}건이다. 공장과 축사의 화재에는 단지 전체의 연면적이 적힐 때도 많다. 3,000–10,000㎡로 적힌 화재 가운데 그것이 건물 하나의 연면적인 비율은 점포 등 상업용에서 ${pct(occ.own_size["상업용"][6], 0)}, 공장에서 ${pct(occ.own_size["공장"][6], 0)}, 축사에서 ${pct(occ.own_size["동물및식물관련시설"][6], 0)}다. 나머지는 용도와 층수가 같은 더 작은 건물에 나눠 셌다. 거꾸로 4층 이상인데 100㎡가 안 되게 적힌 화재는 거의 다 불이 난 세대나 점포의 면적이라서 더 큰 건물에 넣었다.`);
    const plants = [0, 1, 2, 3, 4].map(u => Math.max(0, links.building_use["공장"].reduce((n, floor) => n + floor[3][u], 0)));
    html("uses-note", `화재 기록의 장소도 건물의 용도와 다를 때가 많다. 불이 난 곳의 쓰임을 적기 때문이다. 300–500㎡ 공장의 화재라고 적힌 것 가운데 대장에도 공장인 건물은 ${pct(plants[2] / plants.reduce((a, b) => a + b), 0)}뿐이고, 나머지는 대부분 근린생활시설이다. 그래서 화재를 대장의 용도에 나눠 셌다. 비율은 장소·층수·연면적마다 이어진 건물에서 구했다.`);
    const highest = Math.max(...Object.values(occ.direct).flat().map(r => r.rate)), bars = (name, key) => `<div><h4>${name}</h4>${occ.direct[key].map(r => `<div class="hbar wide" title="화재 ${fmt(r.fires)}건, 건물 ${fmt(r.buildings)}동, 95% 구간 ${r.ci95[0]}–${r.ci95[1]}"><span>${r.label.replace("이상", " 이상").replace("미만", " 미만")}</span><i style="width:${100 * r.rate / highest}%;background:var(--bar)"></i><b>${r.rate.toFixed(0)}</b></div>`).join("")}</div>`;
    html("occurrence", bars("용도별", "use") + bars("층수별", "floors") + bars("연면적별", "area"));
    const smallest = occ.direct.area[0].rate, largest = occ.direct.area.at(-1).rate, off = [...occ.official.floors, ...occ.official.area].map(r => r.ratio);
    html("occurrence-note", `2020–2025년의 평균이고 세 그림의 눈금은 같다. 큰 건물의 값이 높은 것은 한 동 안에 세대와 시설이 많기 때문이지 관리가 나쁘다는 뜻이 아니다. 면적으로 나누면 오히려 뒤집힌다. 100㎡ 미만 건물은 연면적 100만㎡마다 적어도 ${smallest.toFixed(0)}건, 1만㎡ 이상 건물은 많아야 ${(largest / 100).toFixed(1)}건이다.`);
    html("occurrence-check", `지도에는 용도·층수·연면적이 만나는 칸마다 전국의 발생률을 구하고 시도 배수를 곱해 쓴다. 연면적이 늘 때 화재가 느는 정도가 용도마다 달라서 배수를 따로 곱하면 1만㎡ 이상 공장이 실제의 ${occ.shapes[0].ratio[0].toFixed(2)}배로, 100㎡ 미만 창고와 축사는 ${occ.shapes[0].ratio[1].toFixed(2)}배로 나오기 때문이다. 계산에 쓰지 않은 값으로 두 가지를 확인했다. 대장에서 센 건물 수는 국토교통부가 따로 공표한 층수별·면적별 동수의 ${Math.min(...off).toFixed(2)}–${Math.max(...off).toFixed(2)}배였다. 2020–2023년의 발생률로 2024–2025년 화재 수를 예상하면 ${fmt(occ.future.expected)}건으로 실제 ${fmt(occ.future.actual)}건의 ${occ.future.ratio.toFixed(2)}배였다.`);
    const E = links.effects, X = links.looks, near = Object.fromEntries(E.near.era.map(r => [r.label, r])), far = Object.fromEntries(E.far.era.map(r => [r.label, r])), eras = E.near.era.map(r => r.label).filter(l => l !== "모름");
    html("looks-intro", `같은 동네에 층수·연면적·건축면적이 같은 건물이 없어서, 불이 나면 반드시 하나로 가려지는 건물만 모았다. 읍면동이 공개된 2020–2023년에는 ${man(E.near.homes)} 동에서 ${fmt(E.near.fires)}건, 그렇지 않은 2024–2025년에는 시군구 안에서 하나로 가려지는 ${man(E.far.homes)} 동에서 ${fmt(E.far.fires)}건이 났다. 아래는 시도·용도·층수·면적이 같은 건물의 평균에 견줘 몇 배인지다.`);
    table("eras", ["지은 때 (사용승인)", ...eras.map(l => l.replace("–", "–<br>"))], [["2020–2023년", near], ["2024–2025년", far]].map(([name, t]) => [name, ...eras.map(l => t[l] ? t[l].ratio.toFixed(2) + "배" : "")]));
    const laterUse = Object.fromEntries(E.far.use.map(r => [r.label, r])), firstUse = Object.fromEntries(E.near.use.map(r => [r.label, r])), uses = Object.entries(occ.use_averages).filter(([k]) => firstUse[k]?.fires >= 50);
    const frame = Object.fromEntries(["near", "far"].map(k => [k, Object.fromEntries(E[k].frame.map(r => [r.label, r.ratio.toFixed(2)]))]));
    html("looks-note", `오래된 건물에서 불이 더 자주 났고, 배우지 않은 2024–2025년에도 순서가 거의 같았다. 구조에서는 경량철골(${frame.near["경량철골"]}배, 뒤의 두 해 ${frame.far["경량철골"]}배)과 블록(${frame.near["블록"]}배, ${frame.far["블록"]}배)이 철근콘크리트보다 잦았다. 용도는 다섯 가지 안에서도 차이가 크다.`);
    table("looks", ["세부 용도", ...uses.slice(0, 5).map(([k]) => esc(k)), ...uses.slice(-3).map(([k]) => esc(k))], [["2020–2023년", firstUse], ["2024–2025년", laterUse]].map(([name, t]) => [name, ...[...uses.slice(0, 5), ...uses.slice(-3)].map(([k]) => t[k] ? t[k].ratio.toFixed(2) + "배" : "")]));
    const row = (...names) => X.rows.find(r => r.looks.length === names.length && names.every(n => r.looks.includes(n))), plus = v => (v > 0 ? "+" : "") + v.toFixed(0), chosen = row(...X.chosen), eraUse = row("era", "use"), withRoof = row(...X.chosen, "roof");
    html("looks-choice", `발생률에는 지은 때, 세부 용도, 골조를 넣었다. 무엇을 넣을지는 2020–2023년에서 한 해씩 빼 보며 정했다. 맞히는 힘(로그 가능도)이 지은 때와 세부 용도로 ${plus(eraUse.chosen_on)}, 골조까지 넣어 ${plus(chosen.chosen_on)} 좋아졌다. 지붕은 더해도 ${ro(plus(withRoof.chosen_on))} 거의 그대로라 넣지 않았다. 2024–2025년에는 골조를 넣은 이득이 ${plus(eraUse.confirmed_on)}에서 ${ro(plus(chosen.confirmed_on))} 아주 작았다. 앞의 판은 이것을 보고 골조를 뺐는데, 그러면 시험할 해를 보고 고른 셈이 된다. 그래서 이번에는 뒤의 두 해의 값을 적기만 했다.`);
    html("nation-intro", `발생률과 피해율을 모두 2020–2023년 화재로 만들고, 2024–2025년에 서 있던 건물 ${man(v.nation.buildings)} 동(대장의 건물에 그사이 헐린 건물의 몫을 더한 두 해 평균)을 위험 순서로 놓았다. 피해율도 4절의 지도 점수처럼 화재를 대장의 건물에 이어 놓고 대장에 적힌 조건으로 배웠다. 1년의 평균이 되도록 시간과 날씨를 빼고, 대장의 세부 용도와 지은 때를 더했다. 2024–2025년 화재 ${fmt(v.nation.n_test)}건 가운데 층수·연면적·건축면적이 같은 건물을 찾은 ${fmt(v.nation.n_linked)}건을 그 건물의 자리에 놓고, 피해가 컸던 건물이 순서의 얼마나 앞쪽에 있었는지 쟀다. 건물마다의 값은 지도와 똑같은 함수로 매겼다. 대장에 빈칸인 속성은 조건이 같은 건물에서 난 화재의 비율대로 평균했고, 용도·층수·연면적을 하나도 몰라 값을 낼 수 없는 ${fmt(v.nation.excluded.buildings)}동은 순서에서 뺐다.`);
    const WAYS = [["both", "<b>발생률 × 피해율</b>"], ["rate", "발생률만"], ["damage", "피해율만"]], cells = r => [`${r.auc.toFixed(3)}`, pct(r.capture["10%"], 0)];
    table("nation", ["순서를 정한 방법", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "위쪽 10%의<br>몫"])],
      WAYS.map(([k, label]) => [label, ...TARGETS.flatMap(t => cells(N[t].ranking[k]))]), {now: [0]});
    html("nation-note", `‘위쪽 10%의 몫’은 위험이 높다고 본 건물 10%에서 난 피해의 비율이다. 인명피해가 가장 크게 달라졌다. 불이 났을 때의 피해율만 쓰면 전국 건물 속에서 거의 구별하지 못하지만(AUC ${N.cas.ranking.damage.auc.toFixed(3)}), 발생률을 곱하면 ${N.cas.ranking.both.auc.toFixed(3)}까지 오른다. 확산은 덜 맞는다. 여러 층이나 건물 전체, 옆 건물로 번지는 불은 작은 건물에서 잦은데 작은 건물은 불이 드물게 나서, 두 값이 서로 반대로 움직이기 때문이다.`);
    table("nation-linked", ["발생률 × 피해율의 AUC", ...TARGETS.flatMap(t => [NAMES[t], "피해가 컸던<br>화재"])], [["<b>이어지지 않은 몫을 채움 (지도)</b>", r => [r.ranking.both.auc, r.n_used]], ["채우지 않고 이어진 화재만", r => [r.linked_only.auc, r.linked_only.n]], ["건물이 하나로 가려진 화재만", r => [r.one_home.auc, r.one_home.n]], ["모든 건물의 지붕과 음식점인지를 모를 때", r => [r.no_ledger.auc, r.n_used]]].map(([name, get]) => [name, ...TARGETS.flatMap(t => {const [auc, n] = get(N[t]); return [auc.toFixed(3), fmt(n) + "건"];})]), {now: [0]});
    html("nation-linked-note", `이 성능도 채우는 방법에 기대고 있다. 이어진 ${fmt(some)}건(2024–2025년) 가운데 ${pct(R2.several / some, 0)}는 조건이 다른 여러 건물에 나눠 놓은 것이다. 채우지 않고 이어진 화재만 세면 인명피해의 AUC가 ${N.cas.ranking.both.auc.toFixed(3)}에서 ${ro(N.cas.linked_only.auc.toFixed(3))} 낮아진다. 불이 드물게 나는 작은 집이 잘 이어지기 때문이다. 반대로 건물이 하나로 가려진 화재는 크기가 남다른 큰 건물에 치우쳐 있어 높게 나온다. 셋 가운데 어느 것이 참값에 가장 가까운지는 번지가 적힌 화재 자료가 있어야 알 수 있다. 마지막 줄은 지도에서 건축물대장이 붙지 않아 지붕을 모르는 건물의 경우다.`);
    const LEVEL = {A: "상위 1%", B: "상위 1–5%", C: "상위 5–20%", D: "상위 20–50%", E: "하위 50%"};
    table("year-grades", ["전국 건물 중", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>예상 → 추정`, "피해의 몫"])],
      ["A", "B", "C", "D", "E"].map((g, i) => [LEVEL[g], ...TARGETS.flatMap(t => {const r = N[t].grades[i]; return [`${r.expected.toFixed(1)} → <b>${r.observed.toFixed(1)}</b> <small>±${r.error.toFixed(1)}</small>`, pct(r.hit_share, 0)];})]));
    const over = r => (r.expected / r.observed).toFixed(2) + "배", was1 = t => N[t].recorded.grades[0], Y = v.selection.year_c;
    html("year-grades-note", `건물 1만 동에서 해마다 난 건수다. 뒤의 건수는 2024–2025년 화재에서 이어지지 않은 몫을 채워 구한 추정값이고, ± 뒤는 건물에 이어진 화재가 적어 우연히 흔들리는 폭(표준오차)이다. 확산이 위쪽 등급에서 예상보다 적은 것은 번진 화재의 비율이 2021–2023년 ${pct(T.burn.base_rate_train)}에서 2024–2025년 ${pct(T.burn.base_rate_test)}로 낮아졌고, 위험을 높게 매긴 건물에서 더 많이 줄었기 때문이다. 지도의 값은 2021–2025년을 모두 써서 배운다. 화재 기록으로 배운 PCY 점수의 가중치를 대장의 조건에 그대로 쓰면 상위 1% 건물의 예상이 실제의 ${TARGETS.map(t => `${over(was1(t))}(${NAMES[t]})`).join(", ")}로 나온다. 대장의 조건으로 새로 배우고, 가장 위험하게 매긴 건물의 값이 부풀려지는 만큼을 당겨 ${TARGETS.map(t => over(N[t].grades[0])).join(", ")}로 줄였다. 높게 매긴 건물에는 우연히 높게 나온 것이 섞이기 마련이라, 2020–2023년에서 한 해씩 빼고 재어 보니 값이 ${TARGETS.map(t => Y[t].slope.toFixed(2)).join(", ")}제곱에 비례했다. 순서를 맞히는 힘(AUC)은 ${ro(TARGETS.map(t => `${NAMES[t]} ${N[t].recorded.auc.toFixed(4)} → ${N[t].ranking.both.auc.toFixed(4)}`).join(", "))}, 확산에서 가장 많이 올랐다.`);
    table("nation-yearly", ["배운 해", "맞힌 해", ...TARGETS.flatMap(t => [`${NAMES[t]}<br>AUC`, "위쪽 10%의<br>몫"])],
      v.yearly.map(y => [y.train_years.join("–"), tested(y), ...TARGETS.flatMap(t => {const r = y.targets[t].nation.both; return [r.auc.toFixed(3), pct(r["capture_10%"], 0)];})]));
    const L = outside.gyeongnam;
    const gap = L.auc_gap.ci95.map(x => (x > 0 ? "+" : "") + x.toFixed(3)).join("에서 ");
    html("lots", `소방청 기록에는 번지가 없지만, 경상남도에는 대지마다 불이 났는지를 적은 자료가 있다 (LH COMPAS 경진대회, 2014–2018년). 건물 수가 1로 적힌 대지 ${fmt(L.single)}곳에서, 연면적이 늘 때 불이 얼마나 잦아지는지를 이 지도의 발생률과 견줬다. 이 자료는 지도를 만드는 데 쓰지 않았다. 불이 난 대지는 모두, 나지 않은 대지는 일부만 뽑은 표본이라 발생률은 알 수 없다. 그래서 (불이 난 대지 ÷ 뽑힌 불이 나지 않은 대지)가 표본 전체의 몇 배인지를 적었다. 100㎡ 미만 건물은 예상보다 잦았고 나머지는 비슷하게 움직였다. 순위의 AUC는 ${L.auc.toFixed(3)}, 연면적만 쓰면 ${L.auc_area_only.toFixed(3)}이다. 차이의 95% 구간이 ${L.auc_gap.ci95[0] <= 0 ? ro(gap) + " 0을 포함해서, 이 자료에서는 지도의 발생률이 연면적 하나보다 낫다고 말할 수 없다." : gap + "이다."}`);
    table("lots-table", ["표본 전체의 몇 배인가", ...L.by_area.map(r => r.label.replace("이상", "<br>이상").replace("미만", "<br>미만"))], [["불이 난 대지 ÷ 나지 않은 대지 (2014–2018년)", "actual"], ["이 지도의 발생률", "expected"]].map(([name, k]) => [name, ...L.by_area.map(r => r[k].toFixed(2))]));
    const W = k => T.prop.methods[k];
    html("sido-note", `시도를 4절의 점수에 넣으면 전체 AUC는 조금 오른다 (재산피해 ${W("pcy").auc.toFixed(3)} → ${W("with_region").auc.toFixed(3)}). 그러나 같은 시도의 화재끼리만 견준 AUC는 그대로다 (${W("pcy").auc_within_sido.toFixed(3)} → ${W("with_region").auc_within_sido.toFixed(3)}). 건물을 더 잘 가려낸 것이 아니라 시도마다의 평균을 맞힌 것이다. 기록 방식을 맞추기 전에는 ${B4.map.toFixed(3)} → ${ro(B4.with_region.toFixed(3))} 훨씬 많이 올랐다. 그때 오른 몫의 대부분은 피해를 적는 방식의 차이였다. 그래서 피해율은 전국 공통으로 두고, 화재 수만 세면 되는 발생률에 시도를 넣었다.`);

    // 6
    table("three-ways", ["평가", "재산피해 AUC", "인명피해 AUC", "확산 AUC", "PCY 점수와의 순위 상관"],
      [["pcy", "PCY 점수"], ["team", "연구팀 배점 (PCY 60 + 구조 10)"], ["official", "공식 기준 해당 개수 (0~4)"]].map(([k, label]) => [label, ...TARGETS.map(t => T[t].methods[k].auc.toFixed(3)), k === "pcy" ? "" : T.prop.spearman[k].toFixed(2)]), {now: [0]});
    // 공식 기준 개수 × PCY 점수의 등급. 칸의 진하기는 실제로 재산피해가 컸던 비율
    const cross = T.prop.by_official_count, rates = cross.flatMap(r => Object.values(r.cells).filter(c => c.n >= 30).map(c => c.hits / c.n)), darkest = Math.max(...rates);
    table("cross", ["공식 기준에<br>해당하는 개수", ...["A", "B", "C", "D", "E"].map(g => `PCY 점수<br>${g}등급`)], cross.map(r => [`${r.count}개 <small>(${fmt(r.n)}건)</small>`, ...Object.values(r.cells).map(c => {
      if (c.n < 30) return `<small>${c.n ? `${c.n}건` : "없음"}</small>`;
      const rate = c.hits / c.n, share = rate / darkest;
      return `<span class="heat" style="--p:${Math.round(100 * share)}%;color:${share > .5 ? "#fff" : "inherit"}">${pct(rate)}<br><small>${fmt(c.n)}건</small></span>`;
    })]));
    const s30 = sens.targets.prop.unverified_30;
    html("three-note", `재산피해 비율은 공식 기준에 해당하는 개수가 ${cross.filter(r => r.n >= 300).map(r => `${r.count}개면 ${pct(Object.values(r.cells).reduce((a, c) => a + c.hits, 0) / r.n)}`).join(", ")}다. 개수가 많다고 피해가 더 크지 않았다. 공식 기준은 관리할 대상을 정하는 것이지 피해를 예측하려는 것이 아니다. 규모가 큰 건물은 소방시설을 갖춘 경우가 많겠지만, 화재 기록의 소화설비 칸이 대부분 비어 있어 확인하지 못했다. 예전 배점의 나머지 30점(노후도·밀집도·업소)은 화재 기록에 값이 없어 검증할 수 없었다. 그 30점만으로 화재의 ${pct(s30.changes_grade, 0)}에서 등급이 바뀔 수 있고 ${pct(s30.two_or_more, 0)}는 두 등급 이상 바뀔 수 있어 점수에서 뺐다.`);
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
    const HID = M.prop.hidden, blind = HID["용도·구조·지붕"];
    html("unknown", `브이월드의 건물 자료에는 지붕이 없고, 대장을 찾지 못해 아무것도 모르는 칸이 생기기도 한다. 모르는 속성을 빈칸으로 두면 ‘대장에도 적혀 있지 않은 건물’로 다루는 셈이다. 그래서 과거 화재가 난 대장의 건물 가운데 나머지 조건이 같은 것의 비율대로 평균한다. 시험 기간 화재의 속성을 일부러 가리고 두 방법을 견줬다. 용도, 구조, 지붕을 모두 가려도 AUC가 ${blind.average.auc.toFixed(3)}이다. 대장부터 비어 있는 건물도 똑같이 평균한다. 그런 건물에서 난 화재로 두 방법을 견주면(2020–2023년, 한 해씩 빼고) 로그 손실이 ${TARGETS.map(t => {const b = v.selection.blank[t].now; return `${NAMES[t]} ${b.empty.toFixed(4)} / ${b.average.toFixed(4)}`;}).join(", ")}(빈칸으로 둘 때 / 평균할 때)로 거의 같아서, 전국 건물과 지도의 건물을 한 방법으로 매길 수 있다.`);
    table("hidden", ["가린 속성 (지도 점수, 재산피해)", "빈칸으로 둠 AUC", "예측 평균", "비율로 평균 AUC", "예측 평균", "실제 비율"],
      [["가리지 않음", {average: M.prop}], ...Object.entries(HID)].map(([k, r]) => [k, r.empty ? r.empty.auc.toFixed(3) : "", r.empty ? pct(r.empty.mean_predicted) : "", `<b>${r.average.auc.toFixed(3)}</b>`, `<b>${pct(r.average.mean_predicted)}</b>`, pct(r.average.observed)]));

    // 7
    const ch = lsh.chosen, st = check.previous_queries.by_use["역사·터미널"], nw = check.new_queries.overall, pv = check.previous_queries.overall;
    html("lsh", `화재 ${fmt(lsh.n_fires)}건은 조건이 같은 것끼리 묶으면 ${fmt(lsh.distinct_sets)}개의 집합이 된다. 집합을 MinHash 서명으로 줄이고 밴드로 나눠 한 밴드라도 같으면 후보로 삼는다. 건물에서 확인하지 못한 조건은 유사도를 잴 때 뺀다. 질의 ${fmt(lsh.n_queries)}개로 밴드 구성을 견줘, 후보가 25% 이하이면서 재현율이 가장 높은 ${ch.bands}밴드 × ${ch.rows}행을 골랐다.`);
    table("lsh-grid", ["밴드 × 행", "해시 수", "재현율", "번호까지 일치", "같은 용도 안 후보 비율", "질의 시간 중앙값"],
      [...lsh.grid.map(g => [`${g.bands} × ${g.rows}`, g.hashes, pct(g.recall), pct(g.same_id), pct(g.candidate_share), g.median_ms.toFixed(2) + "ms"]), ["전수 비교", "", "100%", "100%", "100%", lsh.exact.median_ms.toFixed(2) + "ms"]], {now: [lsh.grid.findIndex(g => g.bands === ch.bands && g.rows === ch.rows)]});
    html("lsh-check", `재현율은 찾은 상위 3건 가운데 전수 비교의 3위보다 유사도가 낮지 않은 것의 비율이다. 유사도가 똑같은 화재가 많아 그 가운데 어느 것이든 맞은 것으로 셌고, 전수 비교가 고른 바로 그 화재인지로 센 값은 ‘번호까지 일치’에 적었다. 고치기 전의 20밴드 × 2행은 같은 용도 화재의 대부분을 후보로 뽑아 전수 비교보다 느렸다. 역사·터미널은 ‘운수시설’ 항목이 없어 LSH만으로 ${pct(st.before_lsh_only)}, 보충을 해도 ${pct(st.before_automatic, 0)}만 찾았다. 항목을 더하고, 기록이 적은 용도는 처음부터 모두 비교하게 해 ${pct(st.automatic, 0)}가 됐다. 밴드를 고를 때 쓰지 않은 새 질의 ${fmt(nw.n)}개에서는 LSH만으로 ${pct(nw.lsh_only)}, 자동 방식으로 ${pct(nw.automatic)}를 찾았다 (번호까지 일치 ${pct(nw.automatic_same_id)}). 자동 방식은 기록이 적은 용도를 전수로 비교하므로, 실제로 LSH를 쓴 질의는 ${fmt(nw.through_lsh.n)}개이고 그것만으로는 ${pct(nw.through_lsh.automatic)}(번호까지 일치 ${pct(nw.through_lsh.automatic_same_id)})다. 1차 수정본을 점검하던 질의 ${pv.n}개에서는 ${pct(pv.automatic)}다.`);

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
    const early = small.self_out, own = early.damage.self, crew = early.damage.crew, by = early.by_sido.map(r => r.ratio);
    html("self-out", `소방청의 ‘화재 정보’에는 2021년부터 불이 어떻게 끝났는지가 적혀 있다. ‘자체진화’는 소방대가 끄기 전에 꺼진 불이고, 건물 화재 ${fmt(early.n)}건 가운데 ${pct(early.share)}가 그랬다. 이런 불이 큰 재산피해로 이어진 것은 ${pct(own.prop.rate)}, 여러 층이나 건물 전체, 옆 건물로 번진 것은 ${pct(own.burn.rate)}뿐이다. 소방대가 끈 불은 ${pct(crew.prop.rate)}와 ${pct(crew.burn.rate)}다. 일찍 꺼진 불은 아파트처럼 피해가 작은 건물에 몰려 있지만, 용도와 연면적이 같은 화재와 견줘도 각각 ${times(own.prop.ratio)}, ${times(own.burn.ratio)}다. 사상자가 난 비율은 ${pct(own.cas.rate)}로 덜 줄어든다 (${times(own.cas.ratio)}).`);
    table("self-table", ["용도", ...early.by_use.map(r => esc(r.name))], [["자체진화", ...early.by_use.map(r => pct(r.share, 0))], ["화재", ...early.by_use.map(r => fmt(r.n))]]);
    html("self-note", `저절로 꺼졌는지 사람이 껐는지는 적혀 있지 않다. 불이 작아서 일찍 꺼진 것일 수도 있으므로, 일찍 끄면 피해가 그만큼 준다는 증거는 아니다. 적는 비율도 시도마다 달라(같은 건물에 견줘 ${times(Math.min(...by))}에서 ${times(Math.max(...by))}) 시도끼리는 견주지 않았다. 앞의 판은 소방대가 도착한 시각과 불이 다 꺼진 시각이 같으면 ‘도착했을 때 꺼져 있던 불’로 어림했다. 이 기록과 맞춰 보니 자체진화의 ${pct(early.guess.found, 0)}만 찾아냈고, 찾아낸 것도 ${pct(early.guess.right, 0)}만 맞아서 그 어림을 버렸다.`);
    const aid = small.first_aid, none = aid.rows.at(-1), ext = aid.rows[0];
    table("first-aid", ["초기소화에 쓴 것", "화재", "소방대가 끄기<br>전에 꺼짐", "조건이 같은<br>빈칸 화재", "여러 층·건물 전체·<br>옆 건물로 번짐", "조건이 같은<br>빈칸 화재"],
      aid.rows.map(r => [r.name, `${fmt(r.n)} <small>(${pct(r.share, 0)})</small>`, pct(r.self_out), r === none ? "" : pct(r.self_alike), pct(r.wide), r === none ? "" : pct(r.wide_alike)]));
    html("first-aid-note", `소화기를 쓴 화재는 ${pct(ext.self_out, 0)}가 소방대가 끄기 전에 꺼졌다. 용도와 연면적이 같은 빈칸 화재는 ${pct(ext.self_alike, 0)}다. 불이 작아서 소화기로 끌 수 있었던 것일 수도 있어 소화기의 효과라고 부르지는 않는다. ${pct(none.share, 0)}는 빈칸인데, 하지 않은 것인지 적지 않은 것인지 구별할 수 없다. 불이 난 곳이 실내인지 적는 칸은 어느 자료에도 없어서, 일찍 꺼진 불을 실내 화재라고 부르지 않았다.`);

    // 9
    html("scope-intro", `앞의 판은 고쳐도 남는 오류를 열네 가지 적었다. 하나씩 다시 따져 ${scope.removed.length}가지를 없앴다. ${scope.beyond.length}가지는 지금 자료로는 답할 수 없는 질문이라, 틀린 값을 보여 주는 대신 답하지 않는다. 나머지 ${scope.reading.length}가지는 오류가 아니라 실험의 결과다. 둘로 나뉜 것이 있어 더하면 열넷보다 많다. 그 뒤에 받은 검토에서 짚은 ${scope.review.length}가지도 하나씩 재현해 보고 모두 고쳤다. 목록은 저장소의 docs/없앤_오류와_범위.md에 있다.`);
    const part = (title, head, rows) => `<h3>${title}</h3><div class="scroll"><table class="text"><thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td>${i ? esc(c) : `<b>${esc(c)}</b>`}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    html("scope", part("없앤 오류", ["앞의 판에 남아 있던 것", "어떻게 없앴나", "없어졌는지 확인한 것"], scope.removed.map(r => [r.problem, r.how, r.check])) +
      part("이 지도가 답하지 않는 것", ["질문", "왜 답할 수 없나", "지도에서는", "답하려면 있어야 하는 자료"], scope.beyond.map(r => [r.question, r.why, r.here, r.needs])) +
      part("오류가 아닌 결과를 읽는 법", ["결과", "까닭", "읽는 법"], scope.reading.map(r => [r.result, r.why, r.how])));
    html("definition", `이 과제의 ‘건물 화재 위험도’는 <b>1년 동안의 발생률 × 불이 났을 때 피해가 큰 비율</b>이다. 한 건물의 미래를 맞히는 값이 아니라 조건이 같은 건물들의 평균과 순위다. 믿을 수 있는 범위는 배우지 않은 해의 화재(내부 비교), 피해를 무작위로 섞은 자료, 만드는 데 쓰지 않은 2015년 화재와 번지까지 아는 자료로 확인했다. 처음 보는 해의 화재로 하는 시험은 2026년 자료가 나오면 할 일로 남아 있다.`);

    // 4 (해마다)
    table("yearly", ["배운 해", "맞힌 해", "재산피해 AUC", "상위 10%", "규칙 유지", "인명피해 AUC", "상위 10%", "확산 AUC", "상위 10%"],
      v.yearly.map(y => [y.train_years.join("–"), tested(y), ...["prop", "cas", "burn"].flatMap(t => {const r = y.targets[t]; return [r.pcy.auc.toFixed(3), pct(r.pcy.top10_rate), ...(t === "prop" ? [`${r.rules.lift_above_1}/${r.rules.n}`] : [])];})]));
    html("yearly-note", `전해까지의 화재로 기준, 규칙, 가중치를 새로 만들고 다음 해 화재를 맞힌 PCY 점수다. ‘규칙 유지’는 배운 기간에 통과한 규칙 가운데 다음 해에도 피해 비율이 평균보다 높은 규칙 수다. 지도의 모형도 해마다 새로 배우면 재산피해 AUC가 ${v.yearly.map(y => y.targets.prop.map.auc.toFixed(3)).join(", ")}이다. * 규제 세기와 동네의 도착 시간은 2020–2023년으로 정한 값이라, 2022년과 2023년은 한 번도 보지 않은 해가 아니다.`);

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
