(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const text = (id, value) => $(id).textContent = value;
  const show = (id, open) => $(id).classList.toggle("hidden", !open);
  const esc = value => String(value ?? "").replace(/[&<>"']/g,
    c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
  const fmt = x => x == null ? "미확인" : x.toLocaleString("ko-KR");
  const pct = v => (100*v).toFixed(1) + "%";
  const modeName = () => mode === "prop" ? "재산피해" : "인명피해";
  const example = () => ({time:"시간대:주간(06-18)", season:"계절:봄", humidity:50, wind:2.5});
  const models = {};
  let config = {}, demo, mode = "prop", env = example(), live = true, selected, cases, ready = false;
  let moveTimer, caseTimer, tileError = false;
  const requests = new Map();
  function cancel(...keys) {
    for (const key of keys) {
      requests.get(key)?.abort();
      requests.delete(key);
    }
  }
  // Each channel owns its response, including error and cache paths.
  async function request(key, url, payload, success, failure) {
    cancel(key);
    const controller = new AbortController();
    requests.set(key, controller);
    const options = payload ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)} : {};
    try {
      const resp = await fetch(url, {...options, signal:controller.signal});
      if (controller.signal.aborted) return;
      const data = await resp.json();
      if (!resp.ok || data.error) throw Error(data.error || "조회 오류");
      if (!controller.signal.aborted) success(data);
    } catch (err) {
      if (!controller.signal.aborted) failure(err.message);
    } finally {
      if (requests.get(key) === controller) requests.delete(key);
    }
  }

  const map = L.map("map", {center:[37.5665,126.978], zoom:17, minZoom:7, maxZoom:19, preferCanvas:true});
  const buildings = L.layerGroup().addTo(map);
  const stations = L.layerGroup().addTo(map);
  const route = L.layerGroup().addTo(map);
  const cache = new Map();
  let layer, values = new WeakMap();
  function result(p) {
    if (!values.has(p)) values.set(p, Scores.evaluate(p, env, mode, models));
    return values.get(p);
  }
  function style(feature, hover = false) {
    const p = feature.properties, active = selected === p;
    return {fillColor:result(p).color, fillOpacity:active || hover ? .95 : .74,
      color: active ? "#122536" : hover ? "#fff" : "#2e4256", weight:active ? 3 : hover ? 2 : .65};
  }
  function legend() {
    const unit = mode === "prop" ? "점" : "배";
    $("map-legend").innerHTML = `<h4>${modeName()} · ${mode === "prop" ? "연구 지수" : "CART 평균 대비"}</h4>` +
      Scores.levels[mode].map(([min, label, color], i, arr) =>
        `<div class="lg-row"><span class="lg-swatch" style="background:${color}"></span><strong>${label}</strong> ${min}${unit} 이상 ${i ? arr[i-1][0] + unit + " 미만" : ""}</div>`).join("") +
      '<div class="lg-row"><span class="lg-swatch" style="background:#8896a7"></span>정보 부족 · 산정 보류</div>' +
      '<div class="lg-note">화재 발생 후 피해 비교용입니다. 발생 확률이나 공식 등급으로 해석할 수 없습니다.</div>';
  }
  function warning() {
    text("warning", [!models.rules && "PCY 규칙 사용 불가", !models.tree && "인명 트리 사용 불가",
      tileError && "배경지도 수신 오류"].filter(Boolean).join(" · "));
  }
  function clearCard() {
    clearTimeout(caseTimer);
    cancel("case","ai");
    route.clearLayers();
    const old = selected;
    selected = cases = null;
    if (old) layer?.eachLayer(l => { if(l.feature.properties === old) l.setStyle(style(l.feature)); });
    show("info-card", false);
  }
  function invalidate() {
    clearTimeout(moveTimer);
    moveTimer=null;
    cancel("map","weather");
    clearCard();
    buildings.clearLayers();
    stations.clearLayers();
    layer = null;
    if (live) {
      env = example();
      controls();
    }
  }
  function draw(data) {
    if (data.too_many) return text("status-text", "표시 한도를 넘었습니다. 더 확대하세요.");
    const features = data.buildings.features;
    buildings.clearLayers();
    stations.clearLayers();
    values = new WeakMap();
    layer = L.geoJSON(data.buildings, {style: f => style(f), onEachFeature: (f,l) => {
      l.on({mouseover: () => l.setStyle(style(f,true)), mouseout: () => l.setStyle(style(f)),
        click: () => select(f.properties)});
      if (demo && f.properties.id === 18) l.bindTooltip("시연 역사", {permanent:true, direction:"top", interactive:false});
    }}).addTo(buildings);
    for (const s of data.stations || []) {
      L.marker([s.lat,s.lon], {icon:L.divIcon({className:"station-pin",html:"🚒 "+esc(s.name),iconSize:null})})
        .bindPopup(esc(s.address || s.name)).addTo(stations);
    }
    text("status-text", demo ? "가상 건물 35동 · 건물을 눌러 보세요. 전국 조회는 V-World 키가 필요합니다." :
      `화면 ${fmt(features.length)}동 · 대장 속성 ${fmt(data.meta?.ledger_matched)}동 · 소방거점 ${data.stations?.length || "미확인"}`);
  }
  function loadMap() {
    if (demo) return draw(demo);
    if (map.getZoom() < 16) return text("status-text", "건물을 보려면 16단계 이상 확대하세요.");
    const b = map.getBounds();
    const box = [b.getWest(),b.getSouth(),b.getEast(),b.getNorth()].map(n=>n.toFixed(4)).join(",");
    if (cache.has(box)) return draw(cache.get(box));
    text("status-text","건물과 주변 정보를 불러오고 있습니다…");
    request("map","/api/vworld/buildings?bbox="+box,null,data=>{
      if (!data.too_many && data.stations?.length && data.buildings.features.every(f => f.properties.score_poi != null)) {
        cache.set(box,data);
        if(cache.size>16) cache.delete(cache.keys().next().value);
      }
      draw(data);
    },err=>text("status-text",err));
  }
  function search() {
    cancel("search");
    const q = $("search-input").value.trim();
    show("search-results",!!q);
    if (!q) return;
    const box = $("search-results");
    box.textContent = "조회 중…";
    function render(data) {
      box.textContent = data.items.length ? "" : (demo ? "시연 구역 안에서 역사, 공장, 공동주택 등을 검색하세요." : "검색 결과가 없습니다.");
      for (const item of data.items.slice(0,8)) {
        const btn = document.createElement("button");
        btn.className = "sr-item";
        btn.innerHTML = `<strong>${esc(item.title)}</strong><span>${esc(item.address || item.category)}</span>`;
        btn.onclick = () => {
          show("search-results",false);
          invalidate();
          map.setView([item.lat,item.lon], demo ? 18 : 17, {animate:false});
          if (!layer && !moveTimer) {loadMap(); loadWeather();}
          if (item.p) select(item.p);
        };
        box.append(btn);
      }
    }
    if (demo) {
      const items = demo.buildings.features.map(f=>f.properties).filter(p=>(p.name+p.address).includes(q))
        .map(p=>({title:p.name,address:p.address,lat:p.centroid_lat,lon:p.centroid_lon,p}));
      render({items});
    } else request("search","/api/vworld/search?q="+encodeURIComponent(q),null,render,e=>box.textContent=e);
  }
  function controls() {
    $("slider-humidity").value = env.humidity;
    $("slider-wind").max = Math.max(60,env.wind);
    $("slider-wind").value = env.wind;
    text("env-hum-badge",Scores.humidity(env.humidity));
    text("val-humidity",env.humidity+"%");
    text("val-wind",env.wind+" m/s");
    document.querySelectorAll(".seg-btn").forEach(b=>b.classList.toggle("active",
      b.dataset.time === env.time || b.dataset.season === env.season));
    const prefix = env.at ? `Open-Meteo ${env.at.replace("T"," ")} KST · ${env.temp}°C` :
      live ? "기상 조회 중 · 예시 조건" : env.failed ? "기상 수신 실패 · 예시 조건" : "시뮬레이션";
    text("weather-text", `${prefix} · ${env.time.slice(4,6)} · ${env.season.slice(3)} · ${env.humidity}% · ${env.wind} m/s`);
    show("btn-reset-live", !live && !demo);
  }
  function refresh() {
    values = new WeakMap();
    controls();
    layer?.setStyle(f=>style(f));
    if (selected) select(selected);
  }
  function loadWeather() {
    if (!live || demo) return;
    const c = map.getCenter();
    request("weather",`/api/weather?lat=${c.lat}&lon=${c.lng}`,null,w=>{
      if (![w.wind_ms,w.humidity,w.temperature_c].every(Number.isFinite) || !w.observed_at || !w.time_item || !w.season_item)
        throw Error("기상 응답 불완전");
      env = {temp:w.temperature_c,wind:w.wind_ms,humidity:w.humidity,time:w.time_item,season:w.season_item,at:w.observed_at};
      refresh();
    },()=>{live=false;env={...example(),failed:true};refresh();});
  }
  function simulate(change) {
    cancel("weather");
    live=false;
    env={...env,...change,at:null,temp:null,failed:false};
    refresh();
  }
  const renderCase = (c, i) => `<div class="lsh-case-card">
    <div class="lsh-case-top"><b>C${i+1} · ${esc(c.region)}</b><span class="lsh-sim-badge">자카드 ${pct(c.jaccard)}${c.jaccard < .3 ? " · 낮음" : ""}</span></div>
    <div class="lsh-case-title">${esc(c.place)}</div>
    <div class="lsh-case-meta">${esc(c.date)} · ${esc(c.structure)}<br>${esc(c.cause)} · ${esc(c.property_display)} · ${esc(c.casualties)}
    ${c.minutes == null ? "" : " · 완진 " + c.minutes + "분"}${c.expanded ? " · 지역 범위 확대" : ""}</div></div>`;
  function fetchCases(p) {
    const scope = $("scope").value, exact = $("exact").checked;
    if(!p.static_basket.length){text("ic-lsh-box","건물 속성 부족 · 유사 사례 산정 보류");return;}
    const payload = {static_basket:p.static_basket,env_items:Scores.items(env),scope,exact,
      usage:p.usage,building_name:p.has_real_name===false ? "" : p.name,address:p.demo ? "" : p.address,
      subdistrict:p.demo ? "" : p.subdistrict,fire_poi_types:p.fire_poi_types,
      prefer_casualty:mode==="cas"};
    request("case","/api/fires/similar",payload,d=>{
      const r=d.regional, stats=d.lsh_stats;
      cases=[...r.cases,...d.lsh_similar_cases];
      const searchType=exact ? "전수" : stats.used_fallback ? "전수 보충" : "LSH 근사";
      const note = scope==="quick" ? "접수~완진 0분 초과 10분 이하. 실내 여부와 자체 진압은 확인되지 않습니다." :
        scope==="major" ? "대형 재산 또는 중대 인명피해" + (mode==="cas"?" · 모든 사상 사건 포함":"") : "";
      $("ic-lsh-box").innerHTML = `<div class="lsh-region-banner">2020–2025 · ${esc(d.purpose_label)} · ${esc(r.region_label)}<br>
        ${p.demo ? "가상 주소로 전국 사례만 표시" : "지역 내 전 규모 " + fmt(r.total_fires_6yr) + "건 · 대형 재산 또는 사상 " + fmt(r.heavy_or_casualty_fires) + "건"}<br>
        선택 건물 자체의 화재 기록으로 볼 수 없습니다. ${note}</div>
        ${!exact && d.purpose_label==="역사·터미널" ? '<p class="lsh-region-banner">역사·터미널은 근사 검색에서 더 유사한 사례를 놓칠 수 있습니다. 인용 전 전수 대조를 권장합니다. <button type="button" id="compare-station">전수 대조로 다시 검색</button></p>' : ""}
        <div class="lsh-case-list">${r.cases.length ? "<b>지역 사례</b>"+r.cases.map(renderCase).join("") : ""}
        <b>전국 유사 사례 · ${searchType}</b>${d.lsh_similar_cases.map((c,i)=>renderCase(c,i+r.cases.length)).join("") || "해당 사례 없음"}</div>
        <p class="muted-note">전국 후보 ${fmt(stats.lsh_candidate_fires)} / ${fmt(stats.total_indexed_fires)}건 · ${stats.candidate_reduction_pct}% 절감 · ${stats.query_ms}ms</p>`;
      $("compare-station")?.addEventListener("click", () => {
        if (!$("exact").checked) $("exact").click();
      });
      aiStatus();
    },err=>{text("ic-lsh-box",err);text("ic-ai-result","사례 조회 실패로 생성 보류");});
  }
  function aiStatus() {
    const can = config.solar && cases?.length && selected.usage!=="미확인" && result(selected).score!=null;
    $("btn-gen-ai-checklist").disabled=!can;
    text("ic-ai-result", !config.solar ? "UPSTAGE_API_KEY 미설정 · 아래 속성과 위 사례는 로컬에서 확인할 수 있습니다." :
      can ? "생성 결과는 검토가 필요한 AI 초안입니다." : "사례, 용도 또는 점수 근거 부족");
  }
  function generate() {
    if(!selected || !cases?.length) return;
    const r=result(selected);
    $("btn-gen-ai-checklist").disabled=true;
    text("ic-ai-result","근거가 있는 질문을 작성하는 중…");
    request("ai","/api/ai/checklist",{building:selected,target:mode,score:r.score,environment:env,
      scope:$("scope").value,matched_rules:r.matched.slice(0,3),similar_cases:cases.slice(0,4)},d=>{
      aiStatus();
      $("ic-ai-result").innerHTML=`<p class="ai-summary">${esc(d.summary)}</p>`+
        d.items.map(it=>`<label class="ai-check-item"><input type="checkbox"><span class="ai-check-content"><b>${esc(it.source)} · ${esc(it.title)}</b><p>${esc(it.detail)}</p></span></label>`).join("")+
        `<small>${esc(d.model)} · AI 초안 · B 건물 속성, R 규칙, C 사례</small>`;
    },err=>{aiStatus();text("ic-ai-result",err);});
  }
  function select(p) {
    const changed = selected !== p;
    clearTimeout(caseTimer);
    cancel("case","ai");
    cases=null;
    selected=p;
    if (changed) {
      if(matchMedia("(max-width: 900px)").matches) show("env-panel",false);
      $("info-card").scrollTop=0;
      show("ic-score-detail",false);
      text("btn-toggle-score-detail","상세 점수 보기");
      layer?.setStyle(f=>style(f));
    }
    const r=result(p), top=r.matched[0], cas=mode==="cas";
    const rows = [
      ["자료",p.data_source], ["주용도",(p.usage || "미확인")+(!p.demo && !p.has_real_usage && p.usage !== "미확인" ? " (명칭 추정 · 채점 제외)" : "")],
      ["주구조",p.structure],["지붕",p.roof_type],["사용승인",p.built_year ? p.built_year+"년" : null],
      ["지상층",p.floors ? p.floors+"층":null], ["연면적",p.total_area_m2 ? fmt(p.total_area_m2)+"㎡":null],
      ["주변 20m",fmt(p.neighbor_count_20m)+"동"], ["스프링클러",p.sprinkler_status],
      ["소방거점",p.nearest_fire_station ? p.nearest_fire_station+" · 직선 "+fmt(p.dist_fire_station_m)+"m":null]
    ];
    text("ic-sub",p.demo ? "가상 시연" : p.subdistrict);
    text("ic-grade",modeName()+" · "+r.label);
    $("ic-grade").style.background=r.color;
    $("ic-grade").style.color=["낮음","매우 낮음","주의 C"].includes(r.label) ? "#11253d" : "white";
    text("ic-name",p.name);
    if(cas && r.leaf?.path.some(x=>x.includes("미확인"))) text("ic-grade","인명피해 · "+r.label+" · 결측 포함");
    text("ic-addr",(p.demo||p.address_exact?"":"위치 참고 · ")+p.address);
    text("ic-score",r.display);
    const lead = r.score==null ? r.bounds ? "일부 물리 항목이 없어 가능한 점수 범위를 표시합니다." : "산정에 필요한 자료가 부족합니다." : "";
    const summary = cas ? (r.leaf ? `같은 분기의 과거 화재 ${fmt(r.leaf.n)}건 중 ${fmt(r.leaf.pos)}건에서 사상자가 발생했습니다. 평균의 ${r.leaf.lift.toFixed(2)}배입니다.` : "") :
      (top ? `과거 ‘${top.items.map(x=>x.split(":")[1]).join(" + ")}’ 화재의 대형 재산피해율은 평균의 ${top.lift_prop.toFixed(2)}배였습니다.` :
        models.rules ? "일치한 재산 규칙이 없습니다. 무위험을 뜻하지 않습니다." : "");
    text("ic-summary",[lead,summary].filter(Boolean).join(" "));
    const bounds=r.bounds || (r.score!=null?[r.score,r.score]:null);
    $("ic-indicator").innerHTML=`<div class="track">${bounds ? `<i style="width:${bounds[0]}%;background:${r.color}"></i><i class="gap" style="width:${bounds[1]-bounds[0]}%"></i>` : ""}</div>
      <small>${modeName()} · ${esc($("weather-text").textContent)}<br>2020–2025년 사건 기반 연구 지수 · 발생 확률 및 공식 등급과 구분</small>`;
    const missing = rows.slice(2,7).filter(x=>!x[1] || x[1]==="미확인").map(x=>x[0]);
    const detail=cas ? r.leaf ? `CART 잎 피해율 ${pct(r.leaf.rate)} / 학습 평균 ${pct(models.base)}. 평균의 3배에서 100점으로 제한합니다.<br>${esc(r.leaf.path.join(" → "))}` : r.label :
      r.bounds ? `PCY ${r.bonus}/60점 · 물리 항목 ${p.observed_parts}/4개 확인<br>노후 ${fmt(p.score_age)} · 구조 ${fmt(p.score_structure)} · 밀집 ${fmt(p.score_spread)} · 업소 ${fmt(p.score_poi)}<br>
      참고용 기상 보정 ${r.delta>0?"+":""}${r.delta}점 적용 시 ${[...new Set(r.bounds.map(x=>Scores.clip(x+r.delta)))].join("–")}점. 기본 점수에는 가산하지 않습니다.<br>규칙 가점, 물리 배점, 등급은 연구팀이 설정했습니다.` : r.label;
    $("ic-score-detail").innerHTML=detail+(missing.length ? "<br>미확인 항목 · "+missing.join(", ") : "");
    show("ic-casualty-section",cas);
    text("ic-casualty-box","점수는 인명피해 전용 결정 트리로 산출합니다. 아래 PCY 규칙은 해석 참고용입니다. 누락 항목은 미매칭 분기로 이동합니다.");
    show("ic-poi-section",true);
    text("ic-poi-box", p.fire_poi_count==null ? "업소 데이터 수신 불완전" :
      p.fire_poi_count ? [...p.fire_poi_types,...p.fire_poi_names].join(" · ")+" (입점 여부 미확인)" : "매칭된 업소 없음");
    $("ic-pcy-rules").innerHTML=r.matched.slice(0,3).map((rule,i)=>{
      const hits=rule["count_"+mode], prob=rule["p_"+mode];
      return `<div class="pcy-rule-card"><strong>R${i+1} · ${esc(rule.items.join(" + "))}</strong>
      <span>${modeName()} ${fmt(hits)}/${fmt(rule.total_fires)}건 · ${pct(hits/rule.total_fires)} · Lift ${rule["lift_"+mode].toFixed(2)}배</span>
      <small>단측 p ${prob<1e-16?"&lt; 1e-16":prob.toExponential(2)} · 전체 일치 사건 최빈 발화요인 ${esc(rule.top_cause)}</small></div>`;
    }).join("") || (models.rules ? "이 유형에 일치한 통과 규칙 없음" : "규칙 데이터 누락");
    if(r.matched.length>3) $("ic-pcy-rules").insertAdjacentHTML("beforeend",`<small>총 ${r.matched.length}개 중 상위 3개 표시</small>`);
    $("ic-list").innerHTML=rows.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v||"미확인")}</dd>`).join("");
    route.clearLayers();
    if(p.nearest_fire_station && map.hasLayer(stations)) L.polyline([[p.centroid_lat,p.centroid_lon],
      [p.nearest_station_lat,p.nearest_station_lon]],{color:"#325b96",dashArray:"6,5",weight:2,interactive:false}).addTo(route);
    show("info-card",true);
    aiStatus();
    text("ic-lsh-box","유사 사례 조회 중 · 최초 실행 시 색인을 생성합니다.");
    caseTimer=setTimeout(()=>fetchCases(p),180);
  }

  function bind() {
    $("btn-search").onclick=search;
    $("search-input").oninput=()=>{cancel("search");show("search-results",false);};
    $("search-input").onkeydown=e=>{if(e.key==="Enter" && !e.isComposing) search();};
    document.addEventListener("click",e=>{if(!e.target.closest("#search-box")) show("search-results",false);});
    document.addEventListener("keydown",e=>{if(e.key==="Escape") clearCard();});
    $("btn-toggle-env").onclick=()=> $("env-panel").classList.toggle("hidden");
    $("btn-reset-live").onclick=()=>{live=true;env=example();refresh();loadWeather();};
    document.querySelectorAll(".seg-btn,.preset-btn").forEach(b=>b.onclick=()=>{
      const changes={...b.dataset};
      for(const key of ["humidity","wind"]) if(key in changes) changes[key]=Number(changes[key]);
      simulate(changes);
    });
    for(const key of ["humidity","wind"]) $("slider-"+key).oninput=e=>simulate({[key]:Number(e.target.value)});
    $("btn-toggle-risk-mode").onclick=()=>{
      mode=mode==="prop"?"cas":"prop";
      text("btn-toggle-risk-mode",(mode==="prop"?"🔥 ":"🚑 ")+modeName());
      $("btn-toggle-risk-mode").classList.toggle("active",mode==="cas");
      legend(); refresh();
    };
    $("btn-open-pcy-modal").onclick=()=>window.open("report_lsh.html","_blank","noopener");
    $("btn-toggle-stations").onclick=()=>{
      if(map.hasLayer(stations)) map.removeLayer(stations); else stations.addTo(map);
      $("btn-toggle-stations").classList.toggle("active",map.hasLayer(stations));
      if(selected) select(selected);
    };
    $("btn-close-info").onclick=clearCard;
    $("btn-toggle-score-detail").onclick=()=>text("btn-toggle-score-detail",
      $("ic-score-detail").classList.toggle("hidden")?"상세 점수 보기":"상세 점수 닫기");
    $("btn-gen-ai-checklist").onclick=generate;
    $("print-card").onclick=()=>window.print();
    for(const id of ["scope","exact"]) $(id).onchange=()=>{if(selected) select(selected);};
    map.on("movestart",()=>{if(ready) invalidate();});
    map.on("moveend",()=>{
      if (!ready) return;
      clearTimeout(moveTimer);
      if(demo) return draw(demo);
      moveTimer=setTimeout(()=>{moveTimer=null;loadMap();loadWeather();},220);
    });
  }
  async function init() {
    const load = async url => {try {const r=await fetch(url); return r.ok ? await r.json() : null;} catch {return null;}};
    const [status,rules,tree]=await Promise.all([load("/api/vworld/status"),
      load("/data/jochiwon_pcy_bonferroni_rules.json"),load("/data/casualty_tree.json")]);
    if (!status) throw Error("설정 확인 실패 · Python 서버에서 다시 여세요.");
    config=status;
    if (Scores.validRules(rules)) models.rules=rules.rules;
    if (tree?.version===2 && tree.base_rate>0 && Scores.validTree(tree.tree)) {
      models.tree=tree.tree;
      models.base=tree.base_rate;
    }
    if (!config.configured) {
      live=false;
      demo=await load("/api/demo");
      if(!demo?.demo) throw Error("시연 구역 로드 실패");
      $("map").classList.add("demo");
      map.setView([36.6,127.3],18);
      map.setMinZoom(17);
      map.setMaxBounds([[36.597,127.295],[36.603,127.305]]);
      const roads=L.layerGroup().addTo(map);
      const paintRoads=()=>{
        roads.clearLayers();
        const road=coords=>L.polyline(coords, {interactive:false,color:"#fff",
          weight:15*Math.pow(2,map.getZoom()-18),opacity:.95}).addTo(roads);
        for(let i=-3.5;i<=3.5;i++) {
          const lon=127.3+i*.00078;
          road([[36.596,lon],[36.604,lon]]);
        }
        for(let i=-2.5;i<=2.5;i++) {
          const lat=36.6+i*.00057;
          road([[lat,127.294],[lat,127.306]]);
        }
      };
      paintRoads(); map.on("zoomend",paintRoads);
      $("search-input").placeholder="가상 구역 검색 · 역사, 공장, 공동주택";
      show("btn-toggle-stations",false);
    } else {
      L.tileLayer("/api/vworld/wmts/Base/{z}/{y}/{x}", {maxZoom:19, attribution:"© 국토교통부 브이월드"})
        .on("tileerror",()=>{tileError=true;warning();}).addTo(map);
    }
    text("sources",`${demo?"시연 모드":"V-World"} · HUB ${config.hub?"설정":"미설정"} · Solar ${config.solar?"설정":"미설정"}`);
    bind(); ready=true;
    warning(); legend(); controls(); loadMap(); loadWeather();
    setInterval(()=>{if(live && !document.hidden) loadWeather();},600000);
  }
  init().catch(e=>text("warning",e.message));
})();
