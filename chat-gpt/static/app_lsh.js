/* 지도 화면. 점수는 score.js, 구역 경계는 regions.js가 계산한다. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const text = (id, value) => {$(id).textContent = value;};
  const show = (id, open) => $(id).classList.toggle("hidden", !open);
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const fmt = v => Number(v).toLocaleString("ko-KR");
  const pct = (v, digits = 1) => (100 * v).toFixed(digits) + "%";
  const points = (score, digits = 0) => (Math.floor(score * 10 ** digits) / 10 ** digits).toFixed(digits);  // 79.6점을 80점으로 올리면 B등급인데 A등급의 점수로 보인다
  const point = v => (v >= 0 ? "+" : "−") + Math.abs(100 * v).toFixed(1) + "%p";
  const names = items => items.map(i => i.slice(i.indexOf(":") + 1)).join(" + ");

  const NAMES = {prop: "재산피해", cas: "인명피해", burn: "대규모 소실"};
  // 피해마다 한 가지 색의 다섯 단계. 진할수록 위험하다.
  const RAMP = {
    prop: {A: "#640e02", B: "#8e2e00", C: "#b65103", D: "#db750b", E: "#eba259"},
    cas: {A: "#3e0185", B: "#611cbb", C: "#824ed7", D: "#a07de3", E: "#bea6eb"},
    burn: {A: "#023d38", B: "#06635a", C: "#088b7c", D: "#04ad98", E: "#47cbb2"}
  };
  const GRAY = "#8d99a8";
  const LEVELS = [["sido", 7, 7], ["sgg", 9, 9], ["emd", 12, 13], ["building", 16, 17]];  // 단계, 시작 배율, 단추를 눌렀을 때 배율
  const LEVEL_NAMES = {sido: "시도", sgg: "시군구", emd: "읍면동", building: "건물"};
  const EXAMPLE = {time: "시간대:주간(06-18)", season: "계절:봄", humidity: 50, wind: 2.5};
  const SCOPE_NOTES = {
    small: "소규모: 사상자 없음, 재산피해 100만 원 미만",
    quick: "소규모 가운데 신고 접수부터 완진까지 10분 이하. 실내 화재인지, 누가 껐는지는 자료에 없습니다."
  };

  let verification, keys = {}, demo = null, score = null, rules = null, stats = null, shapes = null;
  let mode = "prop", env = {...EXAMPLE}, live = true, weather = null, ready = false;
  let selected = null, region = null, cases = [], peers = null, features = [];
  let moveTimer, caseTimer, waiting = false, tiles, notices = [], plan;
  const failedTiles = new Set();

  // ───────────── 요청 ─────────────
  // 같은 종류의 앞선 요청은 끊는다. 늦게 온 옛 응답이 새 화면을 덮지 않게 하려는 것이다.
  const running = new Map();
  function cancel(...kinds) {
    for (const kind of kinds) {running.get(kind)?.abort(); running.delete(kind);}
  }
  async function request(kind, url, payload, success, failure) {
    cancel(kind);
    const control = new AbortController();
    running.set(kind, control);
    const options = payload ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)} : {};
    try {
      const resp = await fetch(url, {...options, signal: control.signal});
      const data = await resp.json().catch(() => null);
      if (control.signal.aborted) return;
      if (!resp.ok || !data) throw Error(data?.error || `서버가 답하지 않았습니다 (HTTP ${resp.status}).`);
      success(data);
    } catch (err) {
      if (!control.signal.aborted) failure(err instanceof TypeError ? "서버에 연결하지 못했습니다. 실행 창이 켜져 있는지 확인하세요." : err.message);
    } finally {
      if (running.get(kind) === control) running.delete(kind);
    }
  }

  // ───────────── 지도 ─────────────
  const map = L.map("map", {center: [36.4, 127.8], zoom: 7, minZoom: 7, maxZoom: 19, preferCanvas: true, zoomControl: false});
  L.control.zoom({position: "bottomright", zoomInTitle: "확대", zoomOutTitle: "축소"}).addTo(map);
  const regionLayer = L.layerGroup().addTo(map), labelLayer = L.layerGroup().addTo(map);
  const buildingLayer = L.layerGroup().addTo(map), stationLayer = L.layerGroup().addTo(map), route = L.layerGroup().addTo(map);
  const seen = new Map();  // 화면 범위 → 받은 건물
  let shown = null, results = new Map();
  const level = () => LEVELS.filter(([, from]) => map.getZoom() >= from).pop()[0];

  function resultOf(p, target = mode) {
    if (!score || waiting) return null;
    const key = target + "|" + p.static_basket.join("|");
    if (!results.has(key)) results.set(key, Scores.evaluate(score, target, p.static_basket, env));
    return results.get(key);
  }
  function buildingStyle(feature, hover = false) {
    const p = feature.properties, r = resultOf(p), active = selected === p;
    return {
      fillColor: r ? RAMP[mode][r.grade] : GRAY, fillOpacity: active || hover ? 1 : .9,
      color: active ? "#0f172a" : hover ? "#ffffff" : "#334155", weight: active ? 3 : hover ? 2 : .8,
      dashArray: r && r.lowGrade !== r.highGrade && !active ? "3 3" : null
    };
  }
  function buildingTip(p) {
    const r = resultOf(p);
    if (waiting) return "새 위치의 날씨 확인 중";
    return `<b>${esc(p.name)}</b><br>` + (r ? `${NAMES[mode]} ${points(r.score)}점 · ${r.grade}등급` : "확인된 건물 속성이 없어 판정하지 않음");
  }

  const rowsOf = lv => lv === "sido" ? stats.sido : stats.sgg;
  const valueOf = p => rowsOf(p.level).rows[p.level === "sido" ? p.sido : p.sgg];
  function regionStyle(feature, hover = false) {
    const p = feature.properties, row = valueOf(p), cut = rowsOf(p.level).cuts[mode].filter(c => row[mode].rate >= c).length;
    const active = region === p, faint = p.level === "emd";
    return {
      fillColor: RAMP[mode][Scores.GRADES[4 - cut]], fillOpacity: (faint ? .4 : .8) + (hover ? .15 : 0),
      color: active ? "#0f172a" : hover ? "#ffffff" : "#f8fafc", weight: active ? 3 : hover ? 2 : 1
    };
  }
  function drawRegions(lv) {
    regionLayer.clearLayers();
    labelLayer.clearLayers();
    if (!shapes || !stats) return;
    const view = map.getBounds().pad(.2);
    const visible = shapes[lv].filter(f => view.intersects(f.properties.box));
    L.geoJSON({type: "FeatureCollection", features: visible}, {
      style: f => regionStyle(f),
      onEachFeature: (f, l) => {
        const p = f.properties;
        l.bindTooltip(() => `<b>${esc(p.name)}</b><br>${NAMES[mode]} 비율 ${pct(valueOf(p)[mode].rate)}${p.level === "emd" ? " (시군구 값)" : ""}`, {sticky: true});
        l.on({mouseover: () => l.setStyle(regionStyle(f, true)), mouseout: () => l.setStyle(regionStyle(f)), click: () => selectRegion(p)});
      }
    }).addTo(regionLayer);
    // 이름표는 넓은 구역부터 놓고, 이미 놓은 이름표와 겹치면 건너뛴다.
    const placed = [];
    for (const {properties: p} of [...visible].sort((a, b) => b.properties.area - a.properties.area)) {
      const at = map.latLngToContainerPoint(p.label), half = p.short.length * 6 + 4;
      if (placed.some(q => Math.abs(q.x - at.x) < q.half + half && Math.abs(q.y - at.y) < 17)) continue;
      placed.push({x: at.x, y: at.y, half});
      L.marker(p.label, {interactive: false, icon: L.divIcon({className: "region-label", html: `<span>${esc(p.short)}</span>`, iconSize: [0, 0]})}).addTo(labelLayer);
    }
  }

  function resetBuildings() {
    demoLabels.clearLayers();
    features = [];
    shown = null;
    buildingLayer.clearLayers();
    stationLayer.clearLayers();
    if (selected) closeCards();
    $("btn-csv").disabled = true;
  }

  // 설명용 구획도는 가상 건물에만 표시하고 지도와 함께 이동시킨다.
  function demoPlan([lat, lon]) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "-1200 -950 2400 1900");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.innerHTML = `<defs>
      <pattern id="plots" width="146" height="132" x="-73" y="-66" patternUnits="userSpaceOnUse">
        <rect width="146" height="132" fill="#fff"/>
        <rect x="8" y="8" width="130" height="116" fill="#e7ecee" rx="9" stroke="#d5dfe4"/>
        <path d="M24 18h99M24 115h99" stroke="#f7f9fa" stroke-width="3"/>
        <g fill="#bcd9c8"><circle cx="18" cy="29" r="4"/><circle cx="18" cy="42" r="4"/><circle cx="129" cy="108" r="5"/></g>
      </pattern></defs>
      <rect x="-1200" y="-950" width="2400" height="1900" fill="url(#plots)"/>
      <path d="M-850 -950 Q-310 -410 -650 -80 T-500 950M430 -950 Q370 -514 830 -330 T880 950" fill="none" stroke="#d3e8d9" stroke-width="160"/>
      <path d="M-850 -950 Q-310 -410 -650 -80 T-500 950" fill="none" stroke="#b5dbec" stroke-width="85"/>
      <path d="M-1200 330H1200 M-1200 -330H1200 M511 -950V950" stroke="#fff" stroke-width="26"/>
      <path d="M-1200 330H1200 M-1200 -330H1200 M511 -950V950" stroke="#f8dfaa" stroke-width="16"/>
      <path d="M-1200 330H1200 M-1200 -330H1200 M511 -950V950" stroke="#fff" stroke-width="2" stroke-dasharray="10 8"/>
      <g text-anchor="middle" fill="#587180" font-size="12" font-weight="600">
      <text x="0" y="-62">시 연 로</text><text x="0" y="202">가 상 중 앙 길</text>
      <text x="0" y="-350" font-size="15">시연동 · 가상 구역</text></g>`;
    const dy = .00057 * 950 / 132, dx = .00078 * 1200 / 146;
    return L.svgOverlay(svg, [[lat-dy, lon-dx], [lat+dy, lon+dx]], {pane:"tilePane", interactive:false});
  }
  const demoLabels = L.layerGroup().addTo(map);
  function drawLabels() {
    demoLabels.clearLayers();
    if (!demo || map.getZoom() < 17) return;
    for (const f of features) {
      const p = f.properties, g = resultOf(p)?.grade;
      const name = p.name.replace(/^시연 | \d+동$/g, "");
      const detail = map.getZoom() >= 18 ? `<small>${esc(name)}</small>` : "";
      const cls = !g || "DE".includes(g) ? "dark" : "";
      const icon = L.divIcon({className:"plot-label "+cls, iconSize:[62,36], html:`<strong>${g || "–"}</strong>${detail}`});
      L.marker(L.geoJSON(f).getBounds().getCenter(), {icon, interactive:false, keyboard:false}).addTo(demoLabels);
    }
  }
  function drawBuildings(data) {
    regionLayer.clearLayers();
    labelLayer.clearLayers();
    buildingLayer.clearLayers();
    stationLayer.clearLayers();
    features = data.buildings.features;
    syncExport();
    shown = L.geoJSON(data.buildings, {
      style: f => buildingStyle(f),
      onEachFeature: (f, l) => {
        l.bindTooltip(() => buildingTip(f.properties), {sticky: true});
        l.on({mouseover: () => l.setStyle(buildingStyle(f, true)), mouseout: () => l.setStyle(buildingStyle(f)), click: () => {l.closeTooltip(); select(f.properties);}});
      }
    }).addTo(buildingLayer);
    for (const s of data.stations || []) {
      L.marker([s.lat, s.lon], {title: s.name, icon: L.divIcon({className: "station", html: esc(s.name), iconSize: null, iconAnchor: [45, 0]})}).bindPopup(`<b>${esc(s.name)}</b><br>${esc(s.address)}`).addTo(stationLayer);
    }
    if (selected && !features.some(f => f.properties === selected)) {
      const again = features.find(f => f.properties.id === selected.id);
      if (again) select(again.properties); else closeCards();
    }
    const unknown = features.filter(f => !f.properties.static_basket.length).length;
    text("status-text", (demo ? `가상 건물 ${features.length}동입니다. 건물을 눌러 보세요.` : `화면에 건물 ${fmt(features.length)}동이 있습니다.`) + (unknown ? ` 이 가운데 ${fmt(unknown)}동은 대장 정보가 없어 판정하지 않았습니다.` : ""));
    notices = data.meta?.notices || [];
    updateWarnings();
    drawLabels();
  }

  function refreshMap() {
    const lv = level();
    notices = [];
    updateWarnings();
    if (plan) {
      if (lv === "building") plan.addTo(map);
      else plan.remove();
    }
    document.querySelectorAll("[data-level]").forEach(b => b.classList.toggle("on", b.dataset.level === lv));
    legend();
    $("btn-csv").innerHTML = lv === "building" ? "<span>화면 </span>CSV" : lv === "sido" ? "시도 CSV" : "시군구 CSV";
    $("btn-csv").title = lv === "building" ? "조회한 건물 목록" : lv === "sido" ? "전국 시도 통계" : "전국 시군구 통계 · 읍면동 자료 없음";
    cancel("map");
    if (lv !== "building") {
      resetBuildings();
      drawRegions(lv);
      if (!stats || !shapes) return text("status-text", "구역 통계를 읽지 못했습니다. 새로고침 후 다시 시도하세요.");
      $("btn-csv").disabled = false;
      text("status-text", lv === "emd" ? "읍면동은 경계만 있습니다. 색은 그 시군구의 값입니다." : `${LEVEL_NAMES[lv]}를 누르면 2020–2025년 화재 통계를 봅니다.`);
      return;
    }
    if (demo) {
      const visible = demo.buildings.features.filter(f => map.getBounds().contains(L.geoJSON(f).getBounds().getCenter()));
      drawBuildings({...demo, buildings: {...demo.buildings, features: visible}});
      if (!visible.length) text("status-text", "건물 조회에는 브이월드 키가 필요합니다. 지금은 가상 구역의 건물만 볼 수 있습니다.");
      return;
    }
    resetBuildings();
    regionLayer.clearLayers();
    labelLayer.clearLayers();
    const b = map.getBounds(), box = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map(v => v.toFixed(4)).join(",");
    if (seen.has(box)) return drawBuildings(seen.get(box));
    text("status-text", "건물 정보를 불러오는 중입니다.");
    request("map", "/api/vworld/buildings?bbox=" + box, null, data => {
      if (data.too_many) {
        resetBuildings();
        return text("status-text", data.message);
      }
      if (!data.meta.notices.length) {
        seen.set(box, data);
        if (seen.size > 20) seen.delete(seen.keys().next().value);
      }
      drawBuildings(data);
    }, err => {
      resetBuildings();
      text("status-text", err);
    });
  }

  function legend() {
    const lv = level(), box = $("map-legend");
    show("toggle-legend", lv === "building" || !!stats);
    const row = (color, label, value) => `<div class="legend-row"><i style="background:${color}"></i><span>${label}</span><b>${value}</b></div>`;
    if (lv === "building") {
      const spec = score?.models[mode];
      const benchmark = spec && Number.isFinite(spec.checked_limit) && spec.checked_grades?.length === 5;
      const checkYears = score?.metadata.checked_on?.join("–");
      box.innerHTML = `<h2>${NAMES[mode]} · 화재 발생 시</h2><p class="map-cut">${esc(damage(mode))} 가능성</p>` +
        (benchmark ? `<div class="check-note">${checkYears}년 검증 · ${damage(mode, true, spec.checked_limit)} 비율</div>` : "") +
        (spec ? Scores.GRADES.map((g, i) => row(RAMP[mode][g], `${g} ${80 - 20 * i}–${100 - 20 * i}`, benchmark ? pct(spec.checked_grades[i].rate) : "")).join("") : "") +
        row(GRAY, "판정 보류", benchmark ? `시험 ${spec.held}건` : "") + `<div class="legend-row"><i class="dashed"></i><span>모르는 속성에 따라 등급이 달라짐</span></div>` +
        (mode === "burn" ? `<p class="check-note">옆 건물로 번질 확률은 알 수 없습니다.</p>` : "");
      return;
    }
    if (!stats) {box.innerHTML = ""; return;}
    const cuts = rowsOf(lv).cuts[mode];
    box.innerHTML = `<h2>${NAMES[mode]} 비율 · ${lv === "sido" ? "시도" : "시군구"}</h2>${lv === "emd" ? "<p class=check-note>읍면동은 경계만 표시합니다.</p>" : ""}<p class="muted">건축물 화재 가운데 ${esc(damage(mode, true))} 비율, 2020–2025년</p>` +
      Scores.GRADES.map((g, i) => row(RAMP[mode][g], i === 4 ? `${pct(cuts[0])} 미만` : `${pct(cuts[3 - i])} 이상`, "")).join("") +
      `<p class="muted">전국 ${pct(stats.nation[mode].rate)}. 건물 수로 나눈 화재 발생률이 아닙니다.</p>`;
  }
  // 피해의 기준을 문장에 넣을 모양으로. "불이 났을 때 (재산피해가 5,132만 원 이상일) 가능성"
  function damage(t, past = false, limit = score?.models[t].limit) {
    if (t === "cas") return past ? "사상자가 나온" : "사상자가 나올";
    if (!limit) return `${NAMES[t]}가 상위 5%에 ${past ? "든" : "들"}`;
    return t === "prop" ? `재산피해가 ${fmt(limit / 10)}만 원 이상${past ? "인" : "일"}` : `${fmt(limit)}㎡ 이상 ${past ? "탄" : "탈"}`;
  }
  function updateWarnings() {
    text("warning", [warning(), ...notices].filter(Boolean).join(" "));
    show("retry-tiles", failedTiles.size > 0);
  }
  const warning = () => [!score && "점수 자료를 읽지 못했습니다. python reproduce.py로 다시 만드세요.", !stats && "구역 통계를 읽지 못했습니다.", failedTiles.size > 0 && "배경 지도를 받지 못했습니다."].filter(Boolean).join(" ");

  // ───────────── 구역 카드 ─────────────
  function selectRegion(p) {
    closeCards();
    region = p;
    const row = valueOf(p), only = p.level === "emd";
    text("rg-name", p.name);
    text("rg-sub", `${only ? p.sgg + "의 통계 · " : ""}2020–2025년 건축물 화재 ${fmt(row.fires)}건`);
    $("rg-table").innerHTML = `<table><thead><tr><th>피해</th><th>비율 (건수)</th><th>전국</th><th>조건으로 예상</th></tr></thead><tbody>` + Scores.TARGETS.map(t => {
      const v = row[t], where = v.expected == null ? "보류" : v.expected < v.ci95[0] ? "예상보다 높음" : v.expected > v.ci95[1] ? "예상보다 낮음" : "예상과 비슷함";
      return `<tr><th>${NAMES[t]}</th><td><b>${pct(v.rate)}</b> (${fmt(v.hits)})<br><small>95% 구간 ${pct(v.ci95[0])}–${pct(v.ci95[1])}</small></td><td>${pct(stats.nation[t].rate)}</td><td>${v.expected == null ? "—" : pct(v.expected)}<br><small>${where}</small></td></tr>`;
    }).join("") + "</tbody></table>";
    text("rg-note", (only ? "소방청 자료에 읍면동이 없어 시군구 값을 보여 줍니다. " : "") + `이 지역 화재 중 ${fmt(row.predicted_n)}건의 건물·시간·날씨로 평균을 추정했습니다. 같은 기간을 학습에 썼습니다. 화재 발생률은 건물 수 자료가 없어 계산하지 않았습니다.`);
    show("region-card", true);
    if (!only || map.getZoom() < 13) regionLayer.eachLayer(g => g.setStyle(f => regionStyle(f)));
  }

  // ───────────── 건물 카드 ─────────────
  function closeCards() {
    clearTimeout(caseTimer);
    cancel("cases", "ai");
    route.clearLayers();
    selected = region = peers = null;
    cases = [];
    show("info-card", false);
    show("region-card", false);
    shown?.setStyle(f => buildingStyle(f));
    regionLayer.eachLayer(g => g.setStyle?.(f => regionStyle(f)));
  }

  function select(p) {
    cancel("cases", "ai");
    const other = selected !== p;
    if (other) {
      closeCards();
      selected = p;
      $("info-card").scrollTop = 0;
      if (matchMedia("(max-width: 900px)").matches) toggleEnv(false);
      shown?.setStyle(f => buildingStyle(f));
    }
    const r = resultOf(p), color = r ? RAMP[mode][r.grade] : GRAY;
    text("ic-sub", p.demo ? "가상 건물" : p.subdistrict || "위치 미상");
    text("ic-grade", waiting ? "날씨 확인 중" : r ? `${NAMES[mode]} ${r.grade}등급` : "판정하지 않음");
    $("ic-grade").style.background = color;
    text("ic-name", p.name);
    text("ic-addr", p.address + (p.lot_address && p.lot_address !== p.address ? ` · 지번 ${p.lot_address}` : ""));
    text("ic-score", r ? points(r.score) : "—");
    text("ic-summary", summary(r));
    const cohort = r && verification?.targets[mode].coverage.find(x => x.known === 5 - r.missing.length);
    show("caution", !!cohort && cohort.known <= 2);
    if (cohort && cohort.known <= 2) {
      text("caution", `해석 주의 · 속성 ${cohort.known}개를 확인한 시험 화재 ${fmt(cohort.n)}건의 ${NAMES[mode]} 비율은 평균 예측 ${pct(cohort.predicted)}, 실제 ${pct(cohort.hits / cohort.n)}입니다. 빠진 속성을 확인하세요.`);
    }
    $("btn-print").disabled = waiting;
    $("ic-grade").style.color = r && "DE".includes(r.grade) ? "#102338" : "#fff";
    const missing = Scores.missing(p.static_basket);
    text("known", `속성 ${5 - missing.length}/5 확인`);
    text("uncertain", (p.gis_held ? "GIS 연결 보류 · " : "") + (p.usage_conflict ? "용도 불일치 · " : "") +
      (missing.length ? `${missing.join("·")} 미확인` : "용도·구조·지붕·층수·연면적"));
    $("quality").classList.toggle("incomplete", !!missing.length);
    bars(p);
    text("ic-print-env", "조건: " + $("weather-text").textContent);
    why(p, r);
    ruleCards(r);
    official(p.official);
    facts(p);
    show("info-card", true);
    aiReady(false);
    text("ic-cases", "찾는 중입니다. 처음 한 번은 색인을 만드느라 10초쯤 걸립니다.");
    clearTimeout(caseTimer);
    caseTimer = setTimeout(() => findCases(p), 150);
  }

  function summary(r) {
    if (waiting) return "이 위치의 날씨를 확인한 뒤 점수와 저장 기능이 활성화됩니다.";
    if (!score) return "점수 자료를 읽지 못해 계산하지 않았습니다.";
    if (!r) return "건축물대장에서 용도·구조·지붕·층수·연면적을 하나도 확인하지 못했습니다. 위험이 낮다는 뜻이 아닙니다.";
    const base = score.models[mode].base_rate;
    let out = `화재가 났을 때 ${damage(mode)} 추정 비율은 ${pct(r.probability)}입니다. 과거 화재 평균 ${pct(base)}의 ${r.ratio.toFixed(1)}배입니다.`;
    if (mode === "burn") out += " 소실면적을 평가합니다. 화재가 번지는 속도나 인접 건물로의 전파를 예측하지 않습니다.";
    if (r.missing.length) out += ` 확인하지 못한 속성(${r.missing.join("·")})에 따라 점수가 ${points(r.low)}–${points(r.high)}점일 수 있습니다.`;
    return out;
  }

  function bars(p) {
    $("ic-bars").innerHTML = Scores.TARGETS.map(t => {
      const r = resultOf(p, t);
      const track = r ? `<i class="fill" style="width:${r.score}%;background:${RAMP[t][r.grade]}"></i>` + (r.high - r.low >= 1 ? `<i class="range" style="left:${r.low}%;width:${r.high - r.low}%"></i>` : "") : "";
      return `<button type="button" class="bar${t === mode ? " on" : ""}" data-pick="${t}"><span>${NAMES[t]}</span><span class="track">${track}</span><b>${r ? points(r.score) : "—"}</b><span class="rate">${r ? `${r.grade} · ${pct(r.probability)}` : ""}</span></button>`;
    }).join("") + `<p class="bar none"><span>화재 발생</span><span>계산하지 않음. 불이 나지 않은 건물의 자료가 없습니다.</span></p>
      <p class="note">점수 80은 과거 건축물 화재의 80%보다 예측이 높다는 뜻입니다. 20점씩 다섯 등급으로 나눴습니다.</p>`;
    $("ic-bars").querySelectorAll("[data-pick]").forEach(b => {b.onclick = () => setMode(b.dataset.pick);});
  }

  function why(p, r) {
    if (waiting) return text("ic-why", "날씨 확인 중");
    if (!r) {text("ic-why", "확인된 속성이 없습니다."); return;}
    const list = Scores.contributions(score, mode, p.static_basket, env), top = Math.max(...list.map(c => Math.abs(c.change)), 1e-9);
    $("ic-why").innerHTML = list.map(c => {
      const w = 50 * Math.abs(c.change) / top;
      return `<div class="why"><span>${c.name} <b>${esc(c.values.join(", "))}</b></span><span class="axis"><i style="${c.change >= 0 ? "left:50%" : `left:${50 - w}%`};width:${w}%;background:${c.change >= 0 ? RAMP[mode].C : GRAY}"></i></span><span class="num">${point(c.change)}</span></div>`;
    }).join("") + `<p class="note">그 조건을 몰랐을 때와 견준 예측 비율의 차이입니다. 조건끼리 겹치므로 더해도 전체와 같지 않습니다. 원인이라는 뜻은 아닙니다.</p>`;
  }

  function ruleCards(r) {
    if (waiting) return text("ic-rules", "날씨 확인 중");
    const found = r ? Scores.rulesFor(rules.pairs, mode, r.items) : [];
    const alone = rule => rule["alone_" + mode].map((v, k) => v == null ? "" : `${esc(names([rule.items[k]]))}만 맞으면 ${pct(v)}`).filter(Boolean).join(", ");
    const card = (rule, i) => `<div class="item" id="rule-R${i + 1}"><b>R${i + 1}. ${esc(names(rule.items))}</b>
      <span>${fmt(rule.total_fires)}건 가운데 ${fmt(rule["count_" + mode])}건 (${pct(rule["rate_" + mode])}), 평균의 ${rule["lift_" + mode].toFixed(2)}배</span>
      <span>${alone(rule)}. ${rule["above_each_" + mode] ? "두 조건이 함께일 때 더 잦습니다." : "조건 하나일 때와의 차이는 뚜렷하지 않습니다."}</span>
      <small>가장 많은 발화요인 ${esc(rule.top_cause)} · p ${rule["p_" + mode] < 1e-16 ? "&lt; 1e-16" : "= " + rule["p_" + mode].toExponential(1)}</small></div>`;
    $("ic-rules").innerHTML = found.slice(0, 3).map(card).join("") + (found.length > 3 ? `<details><summary>나머지 ${found.length - 3}개</summary>${found.slice(3).map((x, i) => card(x, i + 3)).join("")}</details>` : "") ||
      `<p class="note">${NAMES[mode]} 규칙 가운데 이 건물·조건에 맞는 것이 없습니다. 안전하다는 뜻은 아닙니다.</p>`;
  }

  function official(list) {
    const cls = {"해당": "yes", "해당 없음": "no", "확인 불가": "unknown"};
    $("ic-official").innerHTML = (list || []).map(o => `<div class="official"><span class="state ${cls[o.state]}">${o.state}</span><span><b>${esc(o.name)}</b><small>${esc(o.reason)} · ${esc(o.basis)}</small></span></div>`).join("") +
      `<p class="note">층수·면적·용도만 대조했습니다. 실제 지정이나 설치 여부는 관할 소방서와 건축물대장에서 확인하세요. 점수에는 넣지 않습니다.</p>`;
  }

  function facts(p) {
    const dl = rows => rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v ?? "확인 못 함")}</dd>`).join("");
    $("ic-list").innerHTML = dl([
      ["용도", p.usage && p.usage + (p.usage_detail ? ` (${p.usage_detail})` : "") + (p.usage_conflict ? `. 건축HUB의 용도(${p.usage_conflict})와 달라 확인이 필요합니다` : "")], ["구조", p.structure], ["지붕", p.roof], ["지상 층수", p.floors && p.floors + "층"],
      ["연면적", p.total_area_m2 && fmt(p.total_area_m2) + "㎡"], ["사용승인", p.built_year && p.built_year + "년"], ["대장 연결", p.ledger || "연결된 건축HUB 대장 없음"]
    ]);
    $("ic-reference").innerHTML = dl([
      ["20m 안 건물", fmt(p.neighbor_count_20m) + "동"],
      ["가까운 소방서", p.nearest_fire_station && `${p.nearest_fire_station}, 직선 ${fmt(p.dist_fire_station_m)}m`],
      ["불을 쓰는 업소", p.fire_poi_count == null ? null : p.fire_poi_count ? `${p.fire_poi_types.join(", ")} (검색된 주소 기준)` : "검색되지 않음"]
    ]);
    route.clearLayers();
    if (p.nearest_fire_station && map.hasLayer(stationLayer)) {
      stationLayer.eachLayer(m => {
        if (m.options.title === p.nearest_fire_station && shown) {
          shown.eachLayer(l => {if (l.feature.properties === p) L.polyline([l.getBounds().getCenter(), m.getLatLng()], {color: "#1d4ed8", weight: 2, dashArray: "6 5", interactive: false}).addTo(route);});
        }
      });
    }
  }

  // ───────────── 비슷한 과거 화재 ─────────────
  function findCases(p) {
    clearTimeout(caseTimer);
    cancel("ai");  // 점검표는 사례 번호를 근거로 드니, 사례를 다시 찾으면 점검표도 다시 만들어야 한다
    aiReady(false);
    if (waiting) return text("ic-cases", "날씨 확인 중");
    if (!p.static_basket.length) {text("ic-cases", "확인된 건물 속성이 없어 찾지 않았습니다."); return;}
    const scope = $("scope").value, exact = $("exact").checked;
    request("cases", "/api/fires/similar", {static_basket: p.static_basket, env_items: Scores.envItems(env), address: p.demo ? "" : p.address, target: mode, scope, exact, top_k: 3}, d => {
      const here = d.regional, s = d.stats;
      cases = [...here.cases, ...d.similar_cases];
      peers = d.peers;
      const card = (c, i) => `<div class="item" id="case-C${i + 1}"><b>C${i + 1}. ${esc(c.place)}</b>
        <span>${esc(c.date.slice(0, 10))} · ${esc(c.region)}${c.is_same_region && i >= here.cases.length ? " (같은 지역)" : ""}</span>
        <span>${esc(c.structure)}</span><span>${esc(c.cause)} · ${esc(c.property_display)} · ${esc(c.casualties)} · 소실 ${fmt(c.burnt_area)}㎡${c.minutes == null ? "" : ` · 접수에서 완진까지 ${fmt(c.minutes)}분`}</span>
        <small>자카드 유사도 ${c.jaccard.toFixed(2)} · 조건 ${c.conditions_total}개 가운데 ${c.conditions_matched}개 같음</small></div>`;
      const counts = Scores.TARGETS.map(t => `${NAMES[t]} ${fmt(here.counts[t])}건`).join(", ");
      $("ic-cases").innerHTML = `<p class="note">다른 건물의 화재입니다. 공개 자료에 번지가 없어 이 주소에 불이 난 적이 있는지는 알 수 없습니다. ${SCOPE_NOTES[scope] || ""}</p>` +
        (here.region_label ? `<h4>${esc(here.region_label)}의 ${esc(d.purpose_label || "모든 용도")} 화재 ${fmt(here.total_fires)}건</h4><p class="note">이 가운데 피해가 컸던 화재: ${counts}${here.top_cause ? `. 가장 많은 발화요인 ${esc(here.top_cause)}` : ""}</p>` + (here.cases.map(card).join("") || `<p class="note">조건에 맞는 화재가 없습니다.</p>`) : "") +
        `<h4>전국의 비슷한 화재</h4>` + (d.similar_cases.map((c, i) => card(c, i + here.cases.length)).join("") || `<p class="note">조건에 맞는 화재가 없습니다.</p>`) +
        (peers.n > d.similar_cases.length ? `<p class="peers">유사도 ${peers.least.toFixed(2)} 이상인 화재는 모두 ${fmt(peers.n)}건이고 위 사례는 그 일부입니다. ${fmt(peers.n)}건의 발화요인은 ${peers.causes.map(c => `${esc(c.cause)} ${peers.n < (score?.minMatch || 30) ? fmt(c.count) + "건" : pct(c.share, 0)}`).join(", ")}입니다.</p>` : "") +
        `<p class="note">${esc(s.method)}: 1차 ${fmt(s.first_sets)}조합 · 추가 전수 ${fmt(s.rescue_sets)}조합<br>지역 ${fmt(s.local_fires)}건 · 발화요인 집계 ${fmt(s.peer_sets)}조합<br>전국 순위 ${s.search_ms}ms · 전체 질의 ${s.total_ms}ms</p>`;
      aiReady(true);
    }, err => {
      cases = [];
      peers = null;
      text("ic-cases", err);
      aiReady(true);  // 사례가 없어도 규칙만으로 점검표를 만들 수 있다
    });
  }

  // ───────────── 예방 점검표 ─────────────
  function aiReady(can) {
    $("btn-ai").disabled = !(can && selected && resultOf(selected));
    $("ic-ai").innerHTML = keys.solar ? "" : `<p class="note">UPSTAGE_API_KEY가 없습니다. 누르면 AI 대신 규칙과 사례로 만든 기본 점검표를 보여 줍니다.</p>`;
  }
  function makeChecklist() {
    const p = selected, r = p && resultOf(p);
    if (!r) return;
    $("btn-ai").disabled = true;
    text("ic-ai", "점검표를 만드는 중입니다.");
    const found = Scores.rulesFor(rules.pairs, mode, r.items).slice(0, 3).map(x => ({items: x.items, total_fires: x.total_fires, count: x["count_" + mode], rate: x["rate_" + mode], lift: x["lift_" + mode], top_cause: x.top_cause}));
    const facts = Object.fromEntries(["usage", "usage_detail", "structure", "roof", "floors", "total_area_m2", "built_year", "static_basket"].map(k => [k, p[k]]));
    request("ai", "/api/ai/checklist", {target: mode, building: facts, result: {score: r.score, grade: r.grade}, environment: Scores.envItems(env), rules: found, cases: cases.slice(0, 4), peers}, d => {
      $("btn-ai").disabled = false;
      const link = {B: "건물 정보", R: "규칙", C: "사례", S: "비슷한 화재"}, anchor = x => x === "B" ? "ic-list" : x === "S" ? "ic-cases" : (x[0] === "R" ? "rule-" : "case-") + x;
      $("ic-ai").innerHTML = `<p class="summary">${esc(d.summary)}</p>` + d.items.map(i => `<label class="check"><input type="checkbox"><span><b>${esc(i.title)}</b> <em>${esc(i.priority)}</em><br>${esc(i.detail)} <a href="#${esc(anchor(i.source))}">근거 ${link[i.source[0]]} ${/\d/.test(i.source) ? esc(i.source) : ""}</a></span></label>`).join("") +
        `<p class="note">${d.source === "solar" ? `${esc(d.model)}이 썼고 근거 번호·숫자·용도·시설 단정을 검사했습니다. 그래도 사람이 확인해야 합니다.` : `기본 점검표입니다. AI 답을 쓰지 않은 이유: ${esc(d.reason)}`}</p>`;
    }, err => {$("btn-ai").disabled = false; text("ic-ai", err);});
  }

  // ───────────── 조건 ─────────────
  function controls() {
    $("slider-humidity").value = env.humidity;
    $("slider-wind").value = env.wind;
    text("val-humidity", env.humidity + "%");
    text("val-wind", env.wind + "m/s");
    document.querySelectorAll(".seg").forEach(b => b.classList.toggle("on", b.dataset.time === env.time || b.dataset.season === env.season));
    const now = `${env.time.slice(4, 6)} · ${env.season.slice(3)} · 습도 ${env.humidity}% · 풍속 ${env.wind}m/s`;
    text("weather-text", waiting ? "새 위치의 날씨 확인 중 · 저장 대기" : live && weather ? `${weather.observed_at.slice(5, 16).replace("T", " ")} 현재 ${weather.temperature_c}℃ · ${now}` : (live && !demo ? "날씨를 받지 못함, 예시 조건 · " : live ? "예시 조건 · " : "직접 정한 조건 · ") + now);
    show("btn-reset-live", !live || (!waiting && !weather && !demo));
    text("btn-reset-live", demo ? "초기 조건" : live ? "재시도" : "지금 날씨로");
  }
  function syncExport() {
    if (level() === "building") $("btn-csv").disabled = waiting || !features.length || !score;
  }
  function resetWeather() {
    waiting = live && !demo;
    if (waiting) {
      weather = null;
      env = {...EXAMPLE};
      cancel("ai", "cases", "weather");
      results.clear();
      controls();
      syncExport();
    }
  }
  function refresh() {
    results = new Map();
    syncExport();
    drawLabels();
    controls();
    legend();
    shown?.setStyle(f => buildingStyle(f));
    regionLayer.eachLayer(g => g.setStyle(f => regionStyle(f)));
    if (selected) select(selected);
    if (region) selectRegion(region);
  }
  function simulate(change) {
    cancel("weather");
    waiting = false;
    live = false;
    env = {...env, ...change};
    refresh();
  }
  function loadWeather() {
    if (!live || demo) return;
    const c = map.getCenter();
    request("weather", `/api/weather?lat=${c.lat.toFixed(3)}&lon=${c.lng.toFixed(3)}`, null, w => {
      if (!w.time_item || !w.season_item || !w.observed_at || !Number.isFinite(w.humidity) ||
          !(w.humidity > 0 && w.humidity <= 100) || !Number.isFinite(w.wind_ms) || w.wind_ms < 0 ||
          !Number.isFinite(w.temperature_c)) throw Error("날씨 응답 오류");
      waiting = false;
      weather = w;
      const next = {time: w.time_item, season: w.season_item, humidity: w.humidity, wind: w.wind_ms};
      env = next;
      refresh();
    }, () => {waiting = false; weather = null; env = {...EXAMPLE}; refresh();});
  }
  function toggleEnv(open = $("env-panel").classList.contains("hidden")) {
    show("env-panel", open);
    $("btn-toggle-env").setAttribute("aria-expanded", open);
  }
  function setMode(next) {
    mode = next;
    document.body.dataset.mode = mode;
    document.querySelectorAll("[data-mode]").forEach(b => {b.classList.toggle("on", b.dataset.mode === mode); b.setAttribute("aria-pressed", b.dataset.mode === mode);});
    refresh();
  }

  // ───────────── 검색 ─────────────
  function search() {
    const q = $("search-input").value.trim().replace(/\s+/g, " "), box = $("search-results");
    cancel("search");
    show("search-results", !!q);
    if (!q) return;
    box.replaceChildren();
    const add = (title, sub, go) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "result";
      b.innerHTML = `<b>${esc(title)}</b><span>${esc(sub)}</span>`;
      b.onclick = () => {show("search-results", false); closeCards(); go();};
      box.append(b);
    };
    const say = message => {const p = document.createElement("p"); p.className = "note"; p.textContent = message; box.append(p);};
    const last = q.split(" ").pop(), found = [];
    for (const lv of ["sido", "sgg", "emd"]) for (const f of shapes?.[lv] || []) if (f.properties.short.startsWith(last) && q.split(" ").every(w => f.properties.name.includes(w))) found.push(f.properties);
    found.slice(0, 5).forEach(p => add(p.name, LEVEL_NAMES[p.level], () => {map.fitBounds(p.box, {maxZoom: 16, animate: false}); selectRegion(p);}));
    if (demo) {
      const near = demo.buildings.features.filter(f => f.properties.name.includes(q));
      near.slice(0, 5).forEach(f => add(f.properties.name, "가상 건물", () => {map.setView(L.geoJSON(f).getBounds().getCenter(), 18, {animate: false}); select(f.properties);}));
      if (!found.length && !near.length) say("찾지 못했습니다. 키가 없을 때는 행정구역과 가상 건물만 찾습니다.");
      return;
    }
    request("search", "/api/vworld/search?q=" + encodeURIComponent(q), null, d => {
      d.items.forEach(i => add(i.title, i.address || i.category, () => map.setView([i.lat, i.lon], 17, {animate: false})));
      if (!found.length && !d.items.length) say("찾지 못했습니다.");
    }, say);
  }

  // ───────────── 내보내기 ─────────────
  const cellText = v => {
    const s = String(v ?? "");
    return '"' + (/^[=+\-@\t\r]/.test(s) && Number.isNaN(Number(s)) ? "'" + s : s).replaceAll('"', '""') + '"';  // 엑셀이 수식으로 읽지 않게
  };
  function saveCsv() {
    if ($("btn-csv").disabled) return;
    const lv = level();
    let head, rows;
    if (lv === "building") {
      if (!features.length) return text("status-text", "저장할 건물이 없습니다.");
      head = ["이름", "주소", "용도", "구조", "지붕", "지상층수", "연면적(㎡)", "사용승인", ...Scores.TARGETS.flatMap(t => [`${NAMES[t]} 점수`, `${NAMES[t]} 등급`, `${NAMES[t]} 예측비율`, `${NAMES[t]} 점수범위`]), "확인 못 한 속성", "확인 속성 수", "건축HUB 연결", "GIS 연결 보류", "용도 충돌", ...(features[0].properties.official || []).map(o => o.name), "조건"];
      rows = features.map(({properties: p}) => [p.name, p.address, p.usage, p.structure, p.roof, p.floors, p.total_area_m2, p.built_year,
        ...Scores.TARGETS.flatMap(t => {const r = resultOf(p, t); return r ? [points(r.score, 1), r.grade, r.probability.toFixed(4), `${points(r.low, 1)}~${points(r.high, 1)}`] : ["", "판정하지 않음", "", ""];}),
        Scores.missing(p.static_basket).join("·"), 5 - Scores.missing(p.static_basket).length, p.ledger, p.gis_held ? "예" : "", p.usage_conflict, ...(p.official || []).map(o => o.state), $("weather-text").textContent]);
    } else {
      if (!stats || !shapes) return text("status-text", "저장할 구역 통계가 없습니다.");
      head = [lv === "sido" ? "시도" : "시군구", "건축물 화재(2020–2025)", "예상 비율 산정 건수", ...Scores.TARGETS.flatMap(t => [`${NAMES[t]} 건수`, `${NAMES[t]} 비율`, `${NAMES[t]} 95% 구간`, `${NAMES[t]} 조건으로 예상`])];
      rows = Object.entries(rowsOf(lv).rows).map(([name, r]) => [name, r.fires, r.predicted_n, ...Scores.TARGETS.flatMap(t => [r[t].hits, r[t].rate, r[t].ci95.join("~"), r[t].expected])]);
    }
    const url = URL.createObjectURL(new Blob(["\ufeff" + [head, ...rows].map(r => r.map(cellText).join(",")).join("\r\n")], {type: "text/csv;charset=utf-8"}));
    const a = document.createElement("a");
    a.href = url;
    a.download = lv === "building" ? "건물_화재위험도.csv" : `${LEVEL_NAMES[lv === "emd" ? "sgg" : lv]}_화재통계.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // ───────────── 시작 ─────────────
  function bind() {
    $("toggle-legend").onclick = () => {
      const folded = $("legend-panel").classList.toggle("folded");
      $("toggle-legend").setAttribute("aria-expanded", !folded);
      text("toggle-legend", folded ? "범례 보기 ＋" : "−");
    };
    $("btn-search").onclick = search;
    $("search-input").oninput = () => {cancel("search"); show("search-results", false);};
    $("search-input").onkeydown = e => {if (e.key === "Enter" && !e.isComposing) search();};
    document.addEventListener("click", e => {if (!e.target.closest("#search-box")) show("search-results", false);});
    document.addEventListener("keydown", e => {if (e.key === "Escape") closeCards();});
    document.querySelectorAll("[data-close]").forEach(b => {b.onclick = closeCards;});
    $("btn-toggle-env").onclick = () => toggleEnv();
    $("btn-reset-live").onclick = () => {live = true; weather = null; env = {...EXAMPLE}; resetWeather(); refresh(); loadWeather();};
    document.querySelectorAll(".seg, .preset").forEach(b => {
      b.onclick = () => {
        const {time, season, humidity, wind} = b.dataset;
        simulate({...(time && {time}), ...(season && {season}), ...(humidity && {humidity: +humidity}), ...(wind && {wind: +wind})});
      };
    });
    $("slider-humidity").oninput = e => simulate({humidity: +e.target.value});
    $("slider-wind").oninput = e => simulate({wind: +e.target.value});
    document.querySelectorAll("[data-mode]").forEach(b => {b.onclick = () => setMode(b.dataset.mode);});
    document.querySelectorAll("[data-level]").forEach(b => {b.onclick = () => {
      const [name, , zoom] = LEVELS.find(([lv]) => lv === b.dataset.level);
      closeCards();
      if (name === "building" && demo) map.setView(demo.center, 18); else map.setZoom(zoom);
    };});
    $("btn-toggle-stations").onclick = e => {
      const on = !map.hasLayer(stationLayer);
      if (on) {stationLayer.addTo(map); if (selected) facts(selected);} else {stationLayer.remove(); route.clearLayers();}
      e.currentTarget.setAttribute("aria-pressed", on);
    };
    $("btn-csv").onclick = saveCsv;
    $("btn-open-report").onclick = () => window.open("report_lsh.html", "_blank", "noopener");
    $("btn-print").onclick = () => window.print();
    $("btn-ai").onclick = makeChecklist;
    $("rg-zoom").onclick = () => {const box = region.box; closeCards(); map.fitBounds(box, {maxZoom: 16});};
    for (const id of ["scope", "exact"]) $(id).onchange = () => {if (selected) findCases(selected);};
    // 이동 중과 다음 조회까지의 대기 시간에도 이전 화면을 저장하지 않는다.
    map.on("movestart", () => {
      if (!ready) return;
      clearTimeout(moveTimer);
      cancel("map", "weather");
      resetWeather();
      closeCards();
      resetBuildings();
    });
    map.on("moveend", () => {
      if (!ready) return;
      clearTimeout(moveTimer);
      moveTimer = setTimeout(() => {refreshMap(); loadWeather();}, level() === "building" && !demo ? 300 : 0);
    });
  }

  async function start() {
    const load = async url => {try {const r = await fetch(url); return r.ok ? await r.json() : null;} catch {return null;}};
    const [status, model, regionStats, topo] = await Promise.all([load("/api/status"), load("/data/score_model.json"), load("/data/regions.json"), load("/static/geo/regions.topo.json")]);
    bind();
    if (!status) return text("status-text", "서버에 연결하지 못했습니다. python server_lsh.py로 다시 여세요.");
    keys = status.keys;
    verification = model?.verification;
    const found = model?.map_rules;
    if (Scores.valid(model, found)) {score = Scores.prepare(model); rules = found;}
    if (regionStats?.sido?.rows && regionStats?.sgg?.rows && topo) {
      try {
        const decoded = Regions.decode(topo);
        if (["sido","sgg","emd"].every(lv => decoded[lv].every(({properties:p}) =>
            lv === "sido" ? regionStats.sido.rows[p.sido] : regionStats.sgg.rows[p.sgg]))) {
          shapes = decoded;
          stats = regionStats;
        }
      } catch { /* 경계 파일이 깨져도 건물 조회는 유지한다. */ }
    }
    if (keys.vworld) {
      tiles = L.tileLayer("/api/vworld/wmts/Base/{z}/{y}/{x}", {attribution: "배경 지도·건물 © 브이월드", maxZoom: 19}).addTo(map);
      tiles.on("tileerror", e => {if (e.tile.isConnected) failedTiles.add(e.tile); updateWarnings();});
      tiles.on("tileload tileunload", e => {if (failedTiles.delete(e.tile)) updateWarnings();});
      $("retry-tiles").onclick = () => {failedTiles.clear(); updateWarnings(); tiles.redraw();};
    } else {
      demo = await load("/api/demo");
      $("map").classList.add("plain");
      if (demo) plan = demoPlan(demo.center);
    }
    map.attributionControl.setPrefix("Leaflet").addAttribution("구역 경계 통계청(2018) · 화재 자료 소방청(2020–2025)");
    text("sources", keys.vworld ? `건축HUB ${keys.building_hub ? "키 설정" : "키 없음"} · Solar ${keys.solar ? "키 설정" : "키 없음"}` : "시연 모드");
    updateWarnings();
    const credit = map.attributionControl.getContainer();
    new ResizeObserver(() => document.documentElement.style.setProperty("--credit-height", credit.offsetHeight + "px")).observe(credit);
    setMode("prop");
    if (demo) map.setView(demo.center, matchMedia("(max-width: 900px)").matches ? 17 : 18, {animate: false}); else map.setView([37.5665, 126.978], 16, {animate: false});
    ready = true;
    resetWeather();
    refreshMap();
    loadWeather();
  }
  start();
})();
