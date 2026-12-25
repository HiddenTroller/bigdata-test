"use strict";
const $ = id=>document.getElementById(id);
const fmt = v=>v.toLocaleString("ko-KR");
const pct = (v,d=2)=>(100*v).toFixed(d)+"%";
function table(id, labels, rows) {
  const t=document.createElement("table");
  const head=t.createTHead().insertRow();
  for(const label of labels) {
    const th=document.createElement("th");
    th.textContent=label;head.append(th);
  }
  const body=t.createTBody();
  for (const values of rows) {
    const tr=body.insertRow();
    for (const value of values) tr.insertCell().textContent=value;
  }
  $(id).replaceChildren(t);
}
function cards(id, pairs) {
  $(id).innerHTML=pairs.map(([num,label])=>`<div><b>${num}</b>${label}</div>`).join("");
}
async function init() {
  const [rules,candidates,v,b,m]=await Promise.all(
    ["jochiwon_pcy_bonferroni_rules","candidates","validation_report","lsh_benchmark","mining"].map(async name=>{
      const res=await fetch(`data/${name}.json`);
      if(!res.ok) throw Error(name);
      return res.json();
    }));
  const meta=rules.metadata;
  if(meta.n_building!==b.n || meta.n_building!==m.map.n || candidates.length!==meta.m_candidates ||
    v.n_train+v.n_test!==b.n) throw Error("표본 불일치");
  cards("cards",[[fmt(meta.n_total_fires),"전국 전체 화재"],[fmt(b.n),"수정 지도 분석 사건"],[meta.rule_count,"한 유형 이상 통과한 쌍"]]);
  const pairs=[["제출 표본",m.submission],["수정 표본",m.map]];
  table("steel",["철골조·심야","조건부 대형 피해율","평균 대형 피해율","Lift"],
    pairs.map(([name,row])=>{
      const s=row.steel_night;
      return [name,`${fmt(s.hits)} / ${fmt(s.pair)} (${pct(s.hits/s.pair)})`,`${fmt(s.heavy)} / ${fmt(row.n)} (${pct(s.heavy/row.n)})`,(s.hits/s.pair/(s.heavy/row.n)).toFixed(2)+"배"];
    }));
  table("mining",["표본","사건","이론 후보","출현 후보","PCY 후보","빈발쌍","이론 대비 감소"],
    [["전체 화재",m.all],...pairs].map(([name,k])=>[name,fmt(k.n),fmt(k.apriori.candidates),fmt(k.observed),
      fmt(k.pcy.candidates),fmt(k.frequent),pct(1-k.pcy.candidates/k.apriori.candidates)]));
  const cost=x=>`${x.seconds.toFixed(2)}초, ${(x.peak_bytes/1024).toFixed(1)} KiB`;
  $("cost").textContent=`수정 표본의 실행 시간과 피크 메모리는 Apriori ${cost(m.map.apriori)}, PCY ${cost(m.map.pcy)}였다. 이 환경의 단일 실행에서 후보 감소가 실행 속도 향상으로 이어지지 않았다. 동일 입력을 준비한 뒤 tracemalloc으로 채굴 구간만 쟀다.`;
  const a=v.targets.property,c=v.targets.casualty;
  $("split").textContent=`건축물 화재 ${fmt(v.n_train)}건으로 학습했다. 학습 기간 전체 화재 재산피해액의 95백분위수 ${fmt(v.p95_property_damage_thousand_krw_train)}천원을 기준으로 정했다. 시험 ${fmt(v.n_test)}건 중 대형 재산피해는 ${fmt(a.n_test_positive)}건, 인명피해는 ${fmt(c.n_test_positive)}건이다. 아래 표에서는 개별 방법을 비교했다.`;
  const scores=(t,id)=>{
    const r=t.methods[id];
    return [`${r.auc.toFixed(3)} (${r.auc_ci95.map(x=>x.toFixed(3)).join("–")})`,pct(r.top10_hit_rate,1)];
  };
  table("metrics",["점수","재산 AUC","상위 10%","인명 AUC","상위 10%"],
    [["pcy_target_only","유형별 PCY"],["pcy_plus_weather","PCY + 기상 가점"],["mix_current","PCY·구조 60/40"],
      ["mix_tuned","PCY·구조 90/10"],["baseline_struct","구조"],["baseline_night","심야"],
      ["baseline_single_item","단일 품목"],["tree","CART 깊이 4 / 6"]].map(([id,label])=>[label,...scores(a,id),...scores(c,id)]));
  const d=v.top10_prop_minus_single;
  $("diff").textContent=`재산 PCY의 상위 10% 피해율은 단일 품목보다 ${pct(d.difference)}p 높았다. 같은 사건을 짝지어 ${d.repeats}회 재표집한 95% 구간은 ${d.ci95.map(x=>pct(x)+"p").join(" ~ ")}다. 지역·시간 군집은 고려하지 않았다. 이 표본에서는 재산 CART가 두 지표 모두 더 높았다. 90/10은 2023년 재산 AUC로 고른 구조 혼합 실험이다.`;
  $("protocol").textContent=`학습 후보 ${v.candidate_count}쌍에 두 유형을 따로 검정했다. 통과한 ${v.rule_count_train}쌍을 고정하고 시험 기간에 같은 유형의 Lift가 1.15 이상이면 유지로 셌다. 시험 미출현은 유지 건수에 넣지 않았다.`;
  const rate=r=>`${r.maintained} / ${r.total}`;
  table("hold",["시험 기간","재산피해","인명피해"],Object.entries(v.retention).map(([y,r])=>[y==="combined"?"두 해 합산":y,rate(r.prop),rate(r.cas)]));
  cards("lsh",[[pct(b.recall,1),"전수 결과 대비 Recall@3"],[b.reduction+"%","평균 후보 감소율"],[b.median_ms+" ms","질의 중앙값"]]);
  $("speed").textContent=`고정 질의 ${b.queries.length}개 중 ${b.fallbacks}개에서 전수 보충을 포함했다. 색인 ${b.build_sec}초, 첫 질의 ${b.first_query_ms}ms, 전수 대조 중앙값 ${b.exact_median_ms}ms였다. 질의마다 세 번 측정한 중앙값을 사용했다. 반환한 사례에서 MinHash와 실제 자카드 유사도의 평균 절대오차는 ${b.returned_mae}였다. 전수 대조는 동일 필터로 고유 패턴 ${fmt(b.patterns)}개를 모두 비교한다.`;
  $("deploy").textContent=`전체 ${fmt(meta.n_building)}건에 대한 대형 재산피해 기준은 ${fmt(meta.p95_property_damage_thousand_krw)}천원이다. 후보 ${candidates.length}쌍에서 각 p < 0.05 / (2 × ${candidates.length}) ≈ ${meta.bonferroni_alpha.toExponential(3)}를 적용했다. 재산 ${rules.rules.filter(r=>r.pass_prop).length}쌍, 인명 ${rules.rules.filter(r=>r.pass_cas).length}쌍이 통과했다. 두 유형에 중복된 쌍이 있다.`;
  let page=0, rows=[];
  const limit=12, columns=["조건 쌍","피해 / 전체","Lift","비율 배수","단측 p","결과"];
  function render() {
    const key=$("target").value, filter=$("passed").value, tokens=$("query").value.trim().split(/\s+/);
    rows=candidates.filter(r=> (filter==="all" || r["pass_"+key]===(filter==="yes")) &&
      tokens.every(token=>r.items.join(" ").includes(token))).sort((x,y)=>y["lift_"+key]-x["lift_"+key])
      .map(r=>[r.items.join(" + "),fmt(r["count_"+key])+" / "+fmt(r.total_fires),r["lift_"+key].toFixed(2),
        r["ratio_"+key].toFixed(2),r["p_"+key]<1e-16?"<1e-16":r["p_"+key].toExponential(2),r["pass_"+key]?"통과":"미통과"]);
    $("count").textContent=`${$("target").selectedOptions[0].text} · ${$("passed").selectedOptions[0].text} · ${rows.length}개 중 ${page+1} / ${Math.max(1,Math.ceil(rows.length/limit))}쪽`;
    table("rules",columns,rows.slice(page*limit,page*limit+limit));
    $("prev").disabled=!page;
    $("next").disabled=(page+1)*limit>=rows.length;
  }
  for(const id of ["target","passed","query"]) $(id).oninput=()=>{page=0;render();};
  $("prev").onclick=()=>{page--;render();};
  $("next").onclick=()=>{page++;render();};
  $("save").onclick=()=>{
    const csv=[columns,...rows].map(row=>row.map(x=>'"'+String(x).replaceAll('"','""')+'"').join(",")).join("\r\n");
    const url=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"}));
    const a=document.createElement("a");a.href=url;a.download="rules-"+$("target").value+".csv";a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  render();
  $("failure").hidden=true;
}
init().catch(e=>$("failure").textContent="검증 데이터 로드 실패 · "+e.message);
