/* 지도 화면.
   '불이 났을 때' 점수는 시간·날씨에 따라 달라지므로 여기서(score.js) 계산하고,
   '1년 동안'의 값은 서버(scripts/annual.py)가 건물마다 붙여 준 것을 그대로 쓴다. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const text = (id, value) => {$(id).textContent = value;};
  const show = (id, open) => $(id).classList.toggle("hidden", !open);
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const fmt = v => Number(v).toLocaleString("ko-KR");
  const pct = (v, digits = 1) => (100 * v).toFixed(digits) + "%";
  const points = (score, digits = 0) => (Math.floor(score * 10 ** digits) / 10 ** digits).toFixed(digits);  // 79.6점을 80점으로 올리면 B등급인데 A등급의 점수로 보인다
  const change = v => (v >= 0 ? "+" : "−") + Math.abs(100 * v).toFixed(1) + "%p";
  const count = v => v >= 10 ? v.toFixed(0) : v >= 1 ? v.toFixed(1) : v.toFixed(2);  // 1만 동당 건수
  const list = names => names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + "과 " + names[names.length - 1];
  const short = item => item.slice(item.indexOf(":") + 1);
  const topShare = score => {const rest = 100 - score; return "상위 " + (rest < 1 ? "1% 안" : `${Math.ceil(rest)}%`);};

  const NAMES = {prop: "재산피해", cas: "인명피해", burn: "확산"};
  const GRADE_NAMES = {
    now: {A: "80–100점", B: "60–80점", C: "40–60점", D: "20–40점", E: "0–20점"},
    year: {A: "상위 1%", B: "상위 1–5%", C: "상위 5–20%", D: "상위 20–50%", E: "하위 50%"}
  };
  // 위험의 색. 가장 낮은 등급은 색이 없고, 위험할수록 진하다. 세 피해가 같은 색을 쓴다.
  const RAMP = {A: "#650a12", B: "#b3230f", C: "#d9560f", D: "#e88e3e", E: "#ffffff"}, NONE = "#bcc4c0", INK = "#000000";
  const LEVELS = [["sido", 7, 7], ["sgg", 9, 9], ["emd", 12, 13], ["building", 16, 17]];  // 단계, 시작 배율, 단추를 눌렀을 때 배율
  const LEVEL_NAMES = {sido: "시도", sgg: "시군구", emd: "읍면동", building: "건물"};
  const EXAMPLE = {time: "시간대:주간(06-18)", season: "계절:봄", humidity: 50, wind: 2.5};
  const WEATHER_REACH = 5000;  // 이보다 멀리(m) 옮기면 앞 자리의 날씨를 쓰지 않는다
  const SCOPE_NOTES = {
    small: "소규모는 사상자가 없고 재산피해가 100만 원 미만인 화재입니다.",
    quick: "소규모 가운데 신고 접수부터 완진까지 10분 이하인 화재입니다. 실내에서 난 불인지는 자료에 없습니다.",
    self: "진압결과가 ‘자체진화’로 적힌 화재입니다(2021년부터). 저절로 꺼졌는지 사람이 껐는지는 구별하지 않습니다."
  };
  const FIELDS = {"용도": ["usage", "용도"], "구조": ["structure", "구조"], "지붕": ["roof", "지붕"], "층수": ["floors", "지상 층수"], "연면적": ["total_area_m2", "연면적(㎡)"]};
  const NO_YEAR = {  // 1년 위험을 낼 수 없는 까닭 (annual.Annual.why_not)
    sido: "주소의 시도를 확인하지 못했습니다", size: "용도, 층수, 연면적을 하나도 확인하지 못했습니다", alike: "용도, 층수, 연면적이 같은 건물이 전국에 없습니다"
  };

  let keys = {}, choices = {}, demo = null, score = null, rules = null, stats = null, shapes = null, rates = null;
  let mode = "prop", basis = "year", only = null, env = {...EXAMPLE}, live = true, weather = null, waiting = false, ready = false;
  let selected = null, region = null, cases = [], peers = null, features = [];
  let moveTimer, caseTimer, tileError = false;
  const edits = new Map();  // 건물 → 사용자가 채운 속성으로 다시 계산한 값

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
  L.control.zoom({position: "topleft", zoomInTitle: "확대", zoomOutTitle: "축소"}).addTo(map);
  const regionLayer = L.layerGroup().addTo(map), labelLayer = L.layerGroup().addTo(map);
  const buildingLayer = L.layerGroup().addTo(map), stationLayer = L.layerGroup().addTo(map), route = L.layerGroup().addTo(map);
  const seen = new Map();  // 화면 범위 → 받은 건물
  let shown = null, results = new Map();
  const hovers = matchMedia("(hover: hover)").matches;  // 손가락으로 누르는 화면에서는 말풍선이 카드와 같은 말을 되풀이한다
  const level = () => LEVELS.filter(([, from]) => map.getZoom() >= from).pop()[0];

  /** 불이 났을 때의 결과. 확인된 건물 속성이 없으면 null. */
  function nowOf(p, target = mode) {
    if (!score) return null;
    const key = target + "|" + p.static_basket.join("|");
    if (!results.has(key)) results.set(key, Scores.evaluate(score, target, p.static_basket, env));
    return results.get(key);
  }
  /** 1년 동안의 결과. 주소의 시도를 모르거나 확인된 속성이 없으면 null. */
  const yearOf = (p, target = mode) => score && p.annual ? {...p.annual[target], fires: p.annual.fires} : null;
  const resultOf = (p, target = mode) => basis === "now" ? nowOf(p, target) : yearOf(p, target);
  /** 결과가 없는 까닭. */
  const whyNot = p => basis === "year" && p.annual_missing ? NO_YEAR[p.annual_missing] : "확인된 건물 속성이 없습니다";
  /** 계산에 쓴 값. 사용자가 넣은 값이 있으면 그것이고, 없으면 대장의 값이다. 카드, 표(CSV), 점검 목록이 모두 이것을 읽는다. */
  const used = (p, key) => p.given?.[key] ?? p[key];
  const sourceOf = (p, key) => p.given?.[key] != null ? "직접 입력" + (p[key] ? ` (대장에는 ${p[key]})` : "") : p[key] != null ? "건축물대장" : "모름";
  /** 지금 화면에 보이는 건물. 시연 모드에서는 지도를 옮겨도 자료가 그대로라서, 보이는 것만 세고 저장한다. */
  const inView = () => {
    const view = map.getBounds();
    return features.filter(f => view.intersects(f.box ??= L.geoJSON(f).getBounds()));
  };
  const colorOf = r => r ? RAMP[r.grade] : NONE;
  const gradeOf = r => r ? r.grade : "none";
  const faded = grade => only && only !== grade;  // 눈금자에서 다른 등급만 보기로 했을 때

  function buildingStyle(feature, hover = false) {
    const p = feature.properties, r = resultOf(p), active = selected === p, away = faded(gradeOf(r)) && !active;
    return {
      fillColor: colorOf(r), fillOpacity: away ? .12 : .94, color: INK, opacity: away ? .3 : 1, weight: active ? 4.5 : hover ? 2.5 : .9,
      dashArray: basis === "now" && r && r.lowGrade !== r.highGrade && !active ? "4 3" : null
    };
  }
  function buildingTip(p) {
    const r = resultOf(p);
    const line = !r ? whyNot(p) : basis === "now" ? `불이 났을 때 ${NAMES[mode]} ${points(r.score)}점` : `1년 ${NAMES[mode]} 위험 전국 ${topShare(r.score)}`, floors = used(p, "floors");
    return `<strong>${esc(p.name)}</strong><br>${line}<br>${[used(p, "usage") || "용도 미확인", floors ? floors + "층" : "층수 미확인", p.built_year && p.built_year + "년 승인"].filter(Boolean).map(esc).join(", ")}`;
  }

  // ───────────── 구역 ─────────────
  // 읍면동은 법정동과 행정동이 똑같이 나뉘는 가장 작은 구역으로 묶여 있어서, 경계 여러 개가 한 줄(같은 값)을 가리킬 수 있다
  const valueOf = p => p.level === "emd" ? stats.emd.rows[stats.emd.of[p.index]] : stats[p.level].rows[p.level === "sido" ? p.sido : p.sgg];
  const nameOf = p => p.level === "emd" ? `${valueOf(p).sgg} ${valueOf(p).name}` : p.name;
  // 칠하는 값. 읍면동은 화재가 적으면 비율이 우연히 크게 흔들려서, 적을수록 시군구 값에 가깝게 당긴 값(shown)으로 칠한다.
  // 화재 기록이 없거나 대장에 건물이 없는 읍면동은 null이고 칠하지 않는다
  const regionValue = row => row.shown ? row.shown[basis][mode] : basis === "now" ? row[mode].rate : row.year[mode];
  const regionCuts = lv => basis === "now" ? stats[lv].cuts[mode] : stats[lv].year_cuts[mode];
  // 읍면동의 화재 수는 확률로 나눠 센 추정값이라 소수로 적는다. 반올림해 '0건'이라고 적으면 비율과 어긋난다
  const guessed = v => v === 0 ? "0건" : v < .05 ? "0.1건 미만" : `${v < 100 ? v.toFixed(1) : fmt(Math.round(v))}건`;
  const casesIn = (town, v) => town ? "추정 " + guessed(v) : fmt(v) + "건";
  const regionText = v => basis === "now" ? pct(v) : count(v) + "건";
  const sameRegion = (a, b) => !!a && !!b && (a === b || a.level === "emd" && b.level === "emd" && stats.emd.of[a.index] === stats.emd.of[b.index]);
  const span = () => stats.years.map((y, i) => i || mode !== "burn" ? y : 2021).join("–");
  const regionGrade = p => {const v = regionValue(valueOf(p)); return v == null ? "none" : Scores.GRADES[4 - regionCuts(p.level).filter(c => v >= c).length];};
  function regionStyle(feature, hover = false) {
    const p = feature.properties, grade = regionGrade(p), active = sameRegion(region, p), away = faded(grade) && !active;
    return {fillColor: RAMP[grade] || NONE, fillOpacity: away ? .1 : .86, color: INK, opacity: away ? .25 : active || hover ? 1 : .5, weight: active ? 4 : hover ? 2.5 : .7};
  }
  const noValue = row => basis === "year" && !row.homes ? "대장에 건물이 없습니다" : "화재 기록이 없습니다";
  function regionTip(p) {
    const row = valueOf(p), v = row[mode], value = regionValue(row);
    return `<strong>${esc(nameOf(p))}</strong><br>${value == null ? noValue(row) : `${basis === "now" ? `불이 난 건물 가운데 ${damage(mode, true)} 비율` : `건물 1만 동에서 해마다 ${damage(mode, true)} 화재`} ${regionText(value)}`}` +
      (p.level === "emd" ? `<br>${span()}년 화재 추정 ${guessed(v.n)} 가운데 ${guessed(v.hits)}` : "");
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
        if (hovers) l.bindTooltip(() => regionTip(p), {sticky: true, className: "tip"});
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

  const DAMAGED = {prop: "큰 재산피해", cas: "사상자", burn: "여러 층·건물 전체·옆 건물로 번짐"};
  function selectRegion(p) {
    closeCards();
    region = p;
    const row = valueOf(p), all = stats.nation, town = p.level === "emd", near = town && stats.sgg.rows[row.sgg], none = v => v == null;
    text("rg-name", nameOf(p));
    text("rg-sub", `${stats.years.join("–")}년 건축물 화재 ${casesIn(town, row.fires)}, 대장의 건물 ${fmt(row.homes)}동` + (town && row.shapes > 1 ? `. 지도의 동 ${row.shapes}곳을 묶은 값입니다` : ""));
    const value = regionValue(row), nation = regionValue(all);
    $("rg-main").innerHTML = `<p>${basis === "now" ? `불이 난 건물 가운데 ${esc(damage(mode, true))} 비율` : `건물 1만 동에서 해마다 ${esc(damage(mode, true))} 화재`}</p><p class="big">${none(value) ? "—" : regionText(value)}</p><p>${none(value) ? `${noValue(row)}. ${near ? `참고로 ${esc(row.sgg)} 전체는 ${regionText(regionValue(near))}입니다.` : ""}` : `전국 평균 ${regionText(nation)}의 ${(value / nation).toFixed(1)}배입니다.`}</p>`;
    const line = (name, get, unit) => `<tr><th>${name}</th><td><b>${none(get(row)) ? "—" : unit(get(row))}</b></td>${near ? `<td>${unit(get(near))}</td>` : ""}<td>${unit(get(all))}</td></tr>`, each = v => count(v) + "건", part = v => pct(v, 0);
    $("rg-year").innerHTML = `<table class="table"><thead><tr><th>건물 1만 동에서</th><th>여기</th>${near ? "<th>시군구</th>" : ""}<th>전국</th></tr></thead><tbody>` +
      line("모든 화재", r => r.year.fires, each) + Scores.TARGETS.map(t => line(DAMAGED[t], r => r.year[t], each)).join("") +
      (town ? "" : line("인구 10만 명당", r => r.per_100k, each) + line("연면적 100만㎡당", r => r.per_million, each)) + line("30년 넘은 건물", r => r.old_share, part) + line("소방대 도착", r => r.arrive, v => v.toFixed(1) + "분") + "</tbody></table>";
    $("rg-table").innerHTML = `<table class="table"><thead><tr><th>불이 난 건물 가운데</th><th>여기</th><th>조건으로 예상</th><th>전국</th></tr></thead><tbody>` + Scores.TARGETS.map(t => {
      const v = row[t];
      if (!v.n) return `<tr><th>${DAMAGED[t]}</th><td>화재 없음</td><td>—</td><td>${pct(all[t].rate)}</td></tr>`;
      const where = v.expected < v.ci95[0] ? "예상보다 높음" : v.expected > v.ci95[1] ? "예상보다 낮음" : "예상과 비슷함";
      return `<tr><th>${DAMAGED[t]}<small>${casesIn(town, v.hits)}, 95% 구간 ${pct(v.ci95[0])}–${pct(v.ci95[1])}</small></th><td><b>${pct(v.rate)}</b></td><td>${pct(v.expected)}<small>${where}</small></td><td>${pct(all[t].rate)}</td></tr>`;
    }).join("") + "</tbody></table>";
    text("rg-note", (town ? "화재가 적은 읍면동은 비율이 우연히 크게 흔들립니다. 그래서 지도의 색과 맨 위의 값은 화재가 적을수록 시군구 값에 가깝게 당겼고, 표의 값은 당기지 않은 것입니다. " : "") +
      (town ? "2024년부터의 화재는 읍면동이 공개되지 않아, 출동한 119안전센터와 거리, 값이 같은 건물이 있는 곳으로 구한 확률만큼 나눠 셌습니다. 그래서 건수가 소수로 나오는 추정값이고, 95% 구간에는 이렇게 나눈 데서 오는 흔들림도 넣었습니다. " : "") +
      "소방대 도착은 신고 접수부터 도착까지 걸린 시간의 평균입니다. 1년 값은 건축물대장의 건물에서 난 화재 수를 2026년 11월의 건물 수로 나눈 것입니다. ‘조건으로 예상’은 이 지역 화재의 건물, 시간, 날씨만 보고 계산한 비율입니다.");
    showSheet("region-card");
    paintRegions();
    pointer();
  }
  /** 구역의 색을 다시 칠한다. 고른 구역은 테두리가 이웃에 덮이지 않게 맨 위로 올린다. */
  function paintRegions() {
    regionLayer.eachLayer(g => {
      g.setStyle(f => regionStyle(f));
      g.eachLayer(l => {if (sameRegion(region, l.feature.properties)) l.bringToFront();});
    });
  }

  // ───────────── 건물 그리기 ─────────────
  /** 건물 자료를 모두 비운다. 조회에 실패하거나 단계를 바꿨을 때 앞 화면의 카드와 표가 남지 않게 한다. */
  function clearBuildings() {
    features = [];
    shown = null;
    buildingLayer.clearLayers();
    stationLayer.clearLayers();
    if (selected) closeCards();
  }
  const allowCsv = on => {$("btn-csv").disabled = !on;};
  function drawBuildings(data) {
    regionLayer.clearLayers();
    labelLayer.clearLayers();
    buildingLayer.clearLayers();
    stationLayer.clearLayers();
    features = data.buildings.features;
    for (const {properties: p} of features) if (edits.has(p.id) && !p.edited) applyEdit(p, edits.get(p.id));
    shown = L.geoJSON(data.buildings, {
      style: f => buildingStyle(f),
      onEachFeature: (f, l) => {
        if (hovers) l.bindTooltip(() => buildingTip(f.properties), {sticky: true, className: "tip"});
        l.on({mouseover: () => {l.setStyle(buildingStyle(f, true)); pointer(f.properties);}, mouseout: () => {l.setStyle(buildingStyle(f)); pointer();}, click: () => select(f.properties)});
      }
    }).addTo(buildingLayer);
    for (const s of data.stations || []) {
      L.marker([s.lat, s.lon], {title: s.name, icon: L.divIcon({className: "", html: `<div class="station-pin"><b>119</b><span>${esc(s.name)}</span></div>`, iconSize: [0, 0]})}).bindPopup(`<b>${esc(s.name)}</b><br>${esc(s.address)}`).addTo(stationLayer);
    }
    if (selected && !features.some(f => f.properties === selected)) {  // 옮긴 화면에도 그 건물이 있으면 카드를 그대로 두고, 없으면 닫는다
      const again = features.find(f => f.properties.id === selected.id);
      if (again) {selected = again.properties; select(selected, true);} else closeCards();
    }
    legend();
    status();
    text("warning", [warning(), ...(data.meta?.notices || [])].filter(Boolean).join(" "));
  }
  function status() {
    if (level() !== "building" || !shown) return;
    const here = inView(), graded = here.map(f => resultOf(f.properties)), none = graded.filter(r => !r).length, high = graded.filter(r => r && (r.grade === "A" || r.grade === "B")).length;
    allowCsv(here.length);
    if (demo && !here.length) return text("status-text", "건물 조회에는 브이월드 키가 필요합니다. 지금은 가상 구역의 건물만 볼 수 있고, 이 화면에는 건물이 없습니다.");
    text("status-text", `이 화면에 ${demo ? "가상 " : ""}건물 ${fmt(here.length)}동이 있습니다. ${basis === "now" ? "60점이 넘는 건물이" : "전국 상위 5%에 드는 건물이"} ${fmt(high)}동입니다.` + (none ? ` ${fmt(none)}동은 자료가 부족합니다.` : ""));
  }

  function refreshMap() {
    const lv = level();
    document.querySelectorAll("[data-level]").forEach(b => b.classList.toggle("active", b.dataset.level === lv));
    legend();
    cancel("map");
    $("btn-csv").title = lv === "building" ? "지금 화면에 보이는 건물을 표로 저장" : `전국 ${LEVEL_NAMES[lv]} 통계를 표로 저장`;
    if (lv !== "building") {
      clearBuildings();
      drawRegions(lv);
      allowCsv(stats);
      text("status-text", !stats ? "구역 통계를 읽지 못해 색을 칠하지 못했습니다. 건물 단계는 그대로 쓸 수 있습니다." : `${LEVEL_NAMES[lv]}${lv === "emd" ? "을" : "를"} 누르면 ${stats.years.join("–")}년 화재 통계를 봅니다.`);
      return;
    }
    if (demo) return drawBuildings(demo);
    const b = map.getBounds(), box = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map(v => v.toFixed(4)).join(",");
    if (seen.has(box)) return drawBuildings(seen.get(box));
    text("status-text", "건물 정보를 불러오는 중입니다. 처음 보는 동은 건축물대장을 받느라 30초쯤 걸리기도 합니다.");
    allowCsv(false);  // 새 자료가 올 때까지는 앞 화면의 건물이 보인다
    regionLayer.clearLayers();
    labelLayer.clearLayers();
    request("map", "/api/vworld/buildings?bbox=" + box, null, data => {
      if (data.too_many) {
        clearBuildings();
        return text("status-text", data.message);
      }
      if (!data.meta.notices.length) {
        seen.set(box, data);
        if (seen.size > 20) seen.delete(seen.keys().next().value);
      }
      drawBuildings(data);
    }, err => {
      clearBuildings();
      text("status-text", err);
    });
  }

  // ───────────── 범례 ─────────────
  // 피해의 기준을 문장에 넣을 모양으로. "불이 났을 때 (재산피해가 상위 5%에 들) 가능성"
  const DAMAGE = {prop: ["재산피해가 상위 5%에 들", "재산피해가 상위 5%에 든"], cas: ["사상자가 나올", "사상자가 나온"], burn: ["여러 층이나 건물 전체, 옆 건물로 번질", "여러 층이나 건물 전체, 옆 건물로 번진"]};
  const damage = (t, past = false) => DAMAGE[t][past ? 1 : 0];
  /** 그 피해를 어떻게 쟀는지. 등급마다의 비율은 2023년까지의 화재로 배운 모형으로 쟀고, 그때의 상위 5% 기준은 지금 지도의 기준과 조금 다르다. */
  function measure(t, tested = false) {
    if (t === "cas" || !score) return "";
    if (t === "burn") return "확산은 소방서가 적은 번진 범위(여러 층, 건물 전체, 옆 건물)로 잽니다.";
    const man = v => fmt(Math.floor(v / 10)) + "만 원", {limits, checked_limits: before} = score.metadata;
    return `재산피해는 2025년 가격으로 바꾸고 시도마다 다른 기록 방식을 맞춘 금액(시도 보정)이고, 상위 5%는 ${man(limits.prop)}${tested ? `(비율을 구할 때는 ${man(before.prop)})` : ""}부터입니다.`;
  }
  /** 눈금자. 등급마다의 색, 배우지 않은 해의 화재로 추정한 비율, 이 화면에 몇 동인지. 누르면 그 등급만 진하게 남긴다. */
  function legend() {
    const lv = level(), building = lv === "building", box = $("map-legend"), grades = [...Scores.GRADES].reverse();
    if (building ? !score : !stats) {box.innerHTML = ""; return;}
    // 대장의 건물에 이어진 화재만으로는 전체를 대신할 수 없어, 이어지지 않은 몫을 비슷한 화재로 채운 추정값이다
    const tested = (n, which = "") => `${mode === "burn" ? 2021 : 2020}–2023년 화재로 배운 뒤, 2024–2025년의 ${which}화재 ${fmt(n)}건을 대장의 건물에 이어 추정한`;
    let title, note, names, real = {}, tally = null;
    if (building) {
      tally = {};
      for (const f of inView()) {const g = gradeOf(resultOf(f.properties)); tally[g] = (tally[g] || 0) + 1;}
      names = GRADE_NAMES[basis];
      if (basis === "now") {
        const {checked_grades: checked, checked_fires: n} = score.models[mode], wide = checked.map(g => 100 * g.error);
        title = `불이 났을 때 ${NAMES[mode]} 점수`;
        for (const g of checked) real[g.grade] = `추정 ${pct(g.rate)}`;
        note = `과거 화재의 몇 %보다 위험한지입니다. 비율은 ${tested(n)} 값이고 ±${Math.min(...wide).toFixed(1)}–${Math.max(...wide).toFixed(1)}%p쯤 우연히 흔들립니다. ${measure(mode, true)}`;
      } else {
        title = `1년 ${NAMES[mode]} 위험, 전국 순위`;
        for (const g of score.annual.checked_grades[mode]) real[g.grade] = `1만 동에 ${count(g.observed)}건`;
        note = `건수는 ${tested(score.annual.checked_fires[mode], damage(mode, true) + " ")}, 그 등급 건물 1만 동의 한 해 값입니다. ${measure(mode, true)}`;
      }
    } else {
      if (lv === "emd") {
        tally = {};
        for (const row of stats.emd.rows) if (regionValue(row) == null) tally.none = (tally.none || 0) + 1;
      }
      const cuts = regionCuts(lv);
      title = basis === "now" ? `불이 난 건물 가운데 ${esc(damage(mode, true))} 비율, ${LEVEL_NAMES[lv]}마다` : `건물 1만 동에서 해마다 ${esc(damage(mode, true))} 화재, ${LEVEL_NAMES[lv]}마다`;
      names = Object.fromEntries(Scores.GRADES.map((g, i) => [g, i === 4 ? `${regionText(cuts[0])} 미만` : i === 0 ? `${regionText(cuts[3])} 이상` : `${regionText(cuts[3 - i])}부터`]));
      note = `${span()}년 화재. 전국은 ${regionText(regionValue(stats.nation))}입니다. ${measure(mode)}`;
    }
    const cell = (g, name, color) => `<button type="button" data-only="${g}" class="${g === "none" ? "none " : ""}${faded(g) ? "off" : only === g ? "only" : ""}" aria-pressed="${only === g}" title="누르면 이 등급만 봅니다"><i${color ? ` style="background:${color}"` : ""}></i><b>${name}</b>${real[g] ? `<span>${real[g]}</span>` : ""}${building ? `<small>이 화면 ${fmt(tally[g] || 0)}동</small>` : g === "none" ? `<small>전국 ${fmt(tally.none)}곳</small>` : ""}</button>`;
    const blank = building || tally?.none;
    box.innerHTML = `<p class="scale-head"><b>${title}</b><span>${note}</span></p><div class="scale${blank ? " with-none" : ""}">${grades.map(g => cell(g, names[g], RAMP[g])).join("")}${blank ? cell("none", building ? "자료 부족" : "값 없음", "") : ""}<span class="pointer hidden" id="here"></span><span class="pointer passing hidden" id="passing"></span></div>`;
    box.querySelectorAll("[data-only]").forEach(b => {b.onclick = () => {only = only === b.dataset.only ? null : b.dataset.only; repaint();};});
    pointer();
  }
  /** 눈금자에서의 자리(0–1). 등급마다 칸의 폭이 같아서, 칸 안에서는 점수에 비례해 놓는다. */
  function placeOf(r) {
    if (basis === "now") return r.score / 100;
    const edges = [0, 50, 80, 95, 99, 100], k = Math.max(0, edges.findLastIndex(e => r.score >= e));
    return k > 4 ? 1 : (k + (r.score - edges[k]) / (edges[k + 1] - edges[k])) / 5;
  }
  function point(id, name, at) {
    const mark = $(id);
    if (!mark) return;
    show(id, at != null);
    if (at == null) return;
    mark.textContent = name;
    const last = document.querySelector("#map-legend .none");  // '자료 부족' 칸은 눈금이 아니다
    mark.style.left = last ? `calc((100% - ${last.offsetWidth + parseFloat(getComputedStyle(last).marginLeft)}px) * ${at.toFixed(4)})` : `${(100 * at).toFixed(2)}%`;
    mark.classList.toggle("near-left", at < .1);
    mark.classList.toggle("near-right", at > .85);
  }
  function pointer(p = null) {
    const chosen = selected && resultOf(selected), over = p && p !== selected && resultOf(p), grade = region ? Scores.GRADES.indexOf(regionGrade(region)) : -1;
    point("here", selected ? selected.name : region ? region.short : "", chosen ? placeOf(chosen) : grade >= 0 ? (4 - grade + .5) / 5 : null);
    point("passing", p?.name, over ? placeOf(over) : null);
  }
  const warning = () => [!score && "점수 자료를 읽지 못했습니다. python reproduce.py로 다시 만드세요.", !stats && "구역 통계를 읽지 못했습니다.", tileError && "배경 지도를 받지 못했습니다."].filter(Boolean).join(" ");
  function repaint() {
    legend();
    status();
    shown?.setStyle(f => buildingStyle(f));
    paintRegions();
    if (selected) select(selected, true);
    if (region) selectRegion(region);
  }

  // ───────────── 건물 카드 ─────────────
  const SHEETS = ["guide", "region-card", "info-card"];
  function showSheet(id) {
    for (const name of SHEETS) show(name, name === id);
    const above = $("search-box");
    if (id !== "guide") $("board").scrollTo({top: above.offsetTop + above.offsetHeight});  // 카드의 첫 줄이 보이게
  }
  function closeCards() {
    clearTimeout(caseTimer);
    cancel("cases", "ai", "fill");
    route.clearLayers();
    selected = region = peers = null;
    cases = [];
    showSheet("guide");
    shown?.setStyle(f => buildingStyle(f));
    paintRegions();
    pointer();
  }

  /** same: 고른 건물과 조건이 그대로이고 보는 방법만 바뀌었을 때. 사례와 체크리스트는 다시 만들지 않는다. */
  function select(p, same = false) {
    const first = selected !== p;
    if (first) {
      closeCards();
      selected = p;
      toggleEnv(false);
      shown?.setStyle(f => buildingStyle(f));
    }
    const now = nowOf(p), r = resultOf(p);
    text("ic-name", p.name);
    text("ic-addr", p.address + (p.lot_address && p.lot_address !== p.address ? `, 지번 ${p.lot_address}` : ""));
    text("ic-tag", p.demo ? "연습용으로 만든 가상 건물입니다. 실제 건물이 아닙니다." : "");
    text("ic-score-unit", basis === "now" ? `지금 불이 난다면 ${NAMES[mode]} 점수` : `1년 ${NAMES[mode]} 위험, 전국 건물 ${stats ? fmt(Math.round(stats.nation.homes / 1e4)) + "만 동 " : ""}가운데`);
    $("ic-score").innerHTML = r ? basis === "now" ? `${points(r.score)}<small>점 / 100점</small>` : topShare(r.score) : "자료 부족";
    text("ic-summary", summary(p, now));
    fillBox(p, now);
    detail(p, now);
    bars(p);
    yearBox(p);
    text("ic-print-env", $("weather-text").textContent);
    ruleCards(now);
    official(p.official);
    facts(p);
    if (first) showSheet("info-card");
    pointer();
    if (same) return;
    cancel("cases", "ai");
    aiReady(false);
    text("sum-cases", "");
    text("ic-cases", "찾는 중입니다. 처음 한 번은 색인을 만드느라 10초쯤 걸립니다.");
    clearTimeout(caseTimer);
    caseTimer = setTimeout(() => findCases(p), 150);
  }

  function summary(p, r) {
    if (!score) return "점수 자료를 읽지 못해 계산하지 않았습니다.";
    if (basis === "year") {
      const y = yearOf(p);
      if (!y) return `${whyNot(p)}. 그래서 1년 위험을 계산하지 않았습니다. 위험이 낮다는 뜻이 아닙니다.`;
      return `이 건물과 조건이 같은 건물 1만 동에서 한 해에 ${damage(mode, true)} 화재가 ${count(y.count)}건 날 것으로 예상합니다. 전국 평균 ${count(score.annual.mean[mode])}건의 ${(y.count / score.annual.mean[mode]).toFixed(1)}배입니다.`;
    }
    if (!r) return "건축물대장에서 용도, 구조, 지붕, 층수, 연면적을 하나도 확인하지 못했습니다. 위험이 낮다는 뜻이 아닙니다.";
    const base = score.models[mode].base_rate;
    return `지금 이 건물에 불이 나면 ${damage(mode)} 가능성은 ${pct(r.probability)}입니다. 대장의 건물에서 난 과거 화재 평균 ${pct(base)}의 ${r.ratio.toFixed(1)}배입니다.`;
  }

  /** 세 피해를 한 줄씩. 점의 자리는 눈금자와 같다. */
  function bars(p) {
    $("ic-bars").innerHTML = Scores.TARGETS.map(t => {
      const r = resultOf(p, t), range = basis === "now" && r && r.high - r.low >= 1;
      const track = r ? (range ? `<i class="range" style="left:${r.low}%;width:${r.high - r.low}%"></i>` : "") + `<i class="dot" style="left:${100 * placeOf(r)}%;background:${colorOf(r)}"></i>` : "";
      return `<button type="button" class="bar${t === mode ? " on" : ""}" data-pick="${t}" aria-pressed="${t === mode}"><span>${NAMES[t]}</span><span class="track">${track}</span><b>${r ? basis === "now" ? points(r.score) + "점" : topShare(r.score) : "—"}</b><small>${r ? basis === "now" ? pct(r.probability) : count(r.count) + "건" : ""}</small></button>`;
    }).join("");
    $("ic-bars").querySelectorAll("[data-pick]").forEach(b => {b.onclick = () => setMode(b.dataset.pick);});
  }

  /** 1년 위험이 나온 계산을 영수증처럼 위에서 아래로. */
  function yearBox(p) {
    const a = p.annual, y = yearOf(p);
    if (!a || !score) {$("ic-year").innerHTML = `<p class="note">${esc(NO_YEAR[p.annual_missing] || "점수 자료를 읽지 못했습니다")}. 그래서 계산하지 않았습니다.</p>`; return;}
    const row = (name, value, cls = "") => `<tr class="${cls}"><th>${esc(name)}</th><td>${value}</td></tr>`, times = v => "× " + v.toFixed(v < 2 ? 2 : 1);
    const now = rates?.hourly?.[env.time]?.[env.season];
    $("ic-year").innerHTML = `<table class="sum">${row(`전국의 ${a.parts[0][0].replaceAll(" · ", ", ")} 건물 1만 동에서 한 해에 나는 불의 기준값`, count(a.parts[0][1]) + "건")}${[a.parts[1], ...a.looks].map(([name, v]) => row(name, times(v))).join("")}
      ${row("이런 건물 1만 동에서 한 해에 예상되는 불", count(a.fires) + "건", "step")}${row(`그 가운데 ${damage(mode, true)} 비율`, "× " + pct(y.share))}
      ${row(`한 해에 예상되는, ${damage(mode, true)} 화재`, `1만 동에 ${count(y.count)}건`, "last")}</table>
      <p class="note">기준값은 세부 용도, 지은 때, 골조의 배수를 곱하기 전의 값입니다. 건수는 조건이 같은 건물들에서 예상되는 화재 수의 평균이고, 이 건물의 관리 상태는 들어 있지 않습니다. 한 건물에서 여러 번 날 수도 있어서 이 건물에 불이 날 확률과는 다릅니다.${a.unknown.length ? ` ${list(a.unknown)} 자료가 없어 나머지 조건이 같은 건물의 평균을 썼습니다.` : ""}${p.demo ? " 가상 건물이라 세종시 조치원읍에 있다고 보고 계산했습니다." : ""}${now && basis === "now" ? ` 지금 시간대와 계절에는 건축물 화재가 평균의 ${now.toFixed(1)}배로 자주 납니다.` : ""}</p>`;
  }

  /** 어떤 조건이 점수를 올리고 내렸나. */
  function detail(p, r) {
    text("sum-why", "");
    if (!r) {$("ic-score-detail").innerHTML = `<p class="note">확인된 속성이 없습니다.</p>`; return;}
    const each = Scores.contributions(score, mode, p.static_basket, env), top = Math.max(...each.map(c => Math.abs(c.change)), 1e-9);
    text("sum-why", `불이 났을 때 ${points(r.score)}점`);
    $("ic-score-detail").innerHTML = each.map(c => {
      const w = 50 * Math.abs(c.change) / top;
      return `<div class="why"><span>${c.name} <b>${esc(c.values.map(v => v.replace(c.name + " ", "")).join(", "))}</b></span><span class="axis"><i style="${c.change >= 0 ? "left:50%" : `left:${50 - w}%`};width:${w}%;background:${c.change >= 0 ? RAMP.B : "#8d9591"}"></i></span><span class="num">${change(c.change)}</span></div>`;
    }).join("") + `<p class="note">그 조건을 몰랐을 때와 견줘, 불이 났을 때 ${damage(mode)} 가능성이 얼마나 달라지는지입니다. 조건끼리 겹쳐서 더해도 전체와 같지 않고, 원인이라는 뜻도 아닙니다.</p>`;
  }

  // ───── 모르는 속성 채우기 ─────
  // 여러 번에 나눠 넣어도 늘 대장의 값(before)에서 다시 계산한다. 그래야 먼저 넣은 값이 빠지지 않는다.
  // 넣은 값은 given에 따로 두고 대장의 값은 고치지 않는다. 되돌리면 given이 사라져 카드, 표, 점검 목록이 함께 돌아간다.
  const COMPUTED = ["static_basket", "annual", "annual_missing", "official"];
  const pick = (p, keys) => Object.fromEntries(keys.map(k => [k, p[k]]));
  function applyEdit(p, d) {
    p.before ??= pick(p, COMPUTED);
    Object.assign(p, pick(d, COMPUTED), {edited: d.filled, given: d.values});
  }
  function undoEdit(p) {
    Object.assign(p, p.before, {before: null, edited: null, given: null});
    edits.delete(p.id);
  }
  function fillBox(p, r) {
    // 대장에 값이 없는 것과, 값은 있지만 화재 통계에 그런 분류가 없는 것(위험물저장및처리시설, 강파이프구조)은 다르다. 뒤의 것은 바꿔 넣지 않는다
    const unknown = Scores.missing(p.static_basket), written = name => used(p, FIELDS[name][0]), open = unknown.filter(name => p.fillable.includes(name)), blank = unknown.filter(name => written(name) == null), odd = unknown.filter(name => written(name) != null);
    show("ic-fill", unknown.length > 0 || !!p.edited);
    const mine = p.edited ? `<p>직접 넣은 값: <b>${p.edited.map(name => `${name} ${esc(written(name))}`).join(", ")}</b>. 건축물대장의 값이 아니고 창을 닫으면 사라집니다. <button type="button" class="plain" id="btn-undo">되돌리기</button></p>` : "";
    const field = name => {
      const [key, label] = FIELDS[name];
      return `<label>${label} ${choices[key] ? `<select data-fill="${key}"><option value="">모름</option>${choices[key].map(c => `<option>${esc(c)}</option>`).join("")}</select>` : `<input data-fill="${key}" type="number" min="1" step="1" placeholder="모름">`}</label>`;
    };
    const effect = !r ? "" : basis === "now" ? ` 모르는 값에 따라 점수가 ${points(r.low)}–${points(r.high)}점일 수 있습니다.` : " 나머지 조건이 같은 건물들의 평균으로 계산했습니다.";
    const why = (blank.length ? `대장에서 확인하지 못한 속성: <b>${blank.join(", ")}</b>. ` : "") + (odd.length ? `화재 통계에 같은 분류가 없는 값: <b>${odd.map(name => `${name}(${esc(written(name))})`).join(", ")}</b>. ` : "");
    $("ic-fill").innerHTML = mine + (unknown.length ? `<p>${why}${effect.trim()}</p>` : "") + (open.length ? `
      <details><summary>아는 값을 넣어 다시 계산하기</summary><div class="fill-form">${open.map(field).join("")}<button type="button" class="solid" id="btn-fill">다시 계산</button></div><p class="note" id="fill-note"></p></details>` : "");
    if (p.edited) $("btn-undo").onclick = () => {undoEdit(p); shown?.setStyle(f => buildingStyle(f)); legend(); status(); select(p);};
    if (!open.length) return;
    $("btn-fill").onclick = () => {
      const given = {};
      $("ic-fill").querySelectorAll("[data-fill]").forEach(e => {if (e.value) given[e.dataset.fill] = e.type === "number" ? Number(e.value) : e.value;});
      if (!Object.keys(given).length) return text("fill-note", "값을 하나 이상 넣으세요.");
      const ledger = {...pick(p, ["use_class", "use_name", "frame", "sido", "built_year", ...Object.values(FIELDS).map(([key]) => key)]), static_basket: (p.before || p).static_basket};
      request("fill", "/api/attributes", {...ledger, given: {...p.given, ...given}}, d => {
        edits.set(p.id, d);
        applyEdit(p, d);
        shown?.setStyle(f => buildingStyle(f));
        legend();
        status();
        if (selected === p) select(p);
      }, err => text("fill-note", err));
    };
  }

  function ruleCards(r) {
    const found = r ? Scores.rulesFor(rules.pairs, mode, r.items) : [];
    // 두 조건이 함께라서 위험한지, 한 조건만으로도 위험한지 견줄 수 있게 조건 하나일 때의 비율을 붙인다
    const alone = rule => rule["alone_" + mode].map((v, k) => v == null ? "" : `${esc(short(rule.items[k]))}만 맞으면 ${pct(v)}`).filter(Boolean).join(", ");
    const card = (rule, i) => `<div class="rule" id="rule-R${i + 1}"><div class="rule-top"><span>${rule.items.map(x => esc(short(x))).join(" + ")}</span><b>평균의 ${rule["lift_" + mode].toFixed(1)}배</b></div>
      <p>소방청 ${fmt(rule["n_" + mode])}건 가운데 ${fmt(rule["count_" + mode])}건, ${pct(rule["rate_" + mode])}. ${alone(rule)}. ${rule["above_each_" + mode] ? "둘이 함께일 때 더 잦습니다." : "조건 하나일 때와 뚜렷이 다르지 않습니다."} 가장 많은 발화요인은 ${esc(rule.top_cause)}입니다.</p></div>`;
    $("ic-rules").innerHTML = found.slice(0, 3).map(card).join("") + (found.length > 3 ? `<details class="more"><summary>나머지 규칙 ${found.length - 3}개</summary>${found.slice(3).map((x, i) => card(x, i + 3)).join("")}</details>` : "") ||
      `<p class="note">지금 조건에서 본페로니 검정을 통과한 ${NAMES[mode]} 규칙이 걸리지 않았습니다. 안전하다는 뜻은 아닙니다.</p>`;
  }

  function official(each) {
    const yes = (each || []).filter(o => o.state === "해당").length;
    text("sum-official", each?.length ? `${each.length}개 가운데 ${yes}개 해당` : "");
    $("ic-official").innerHTML = (each || []).map(o => `<div class="official"><span class="state${o.state === "해당" ? " yes" : ""}">${o.state}</span><span><b>${esc(o.name)}</b><small>${esc(o.reason)} (${esc(o.basis)})</small></span></div>`).join("") +
      `<p class="note">층수, 면적, 용도만 대조했고 점수에는 넣지 않습니다. 안전등급이 아니며, 실제 지정이나 설치 여부는 관할 소방서와 건축물대장에서 확인하세요.</p>`;
  }

  function facts(p) {
    const value = (key, unit = "") => {const v = used(p, key); return v == null ? null : (unit ? fmt(v) + unit : v) + (p.given?.[key] == null ? "" : `, ${sourceOf(p, key)}`);};
    const rows = [
      ["용도", value("usage") && value("usage") + (p.usage_detail ? ` (${p.usage_detail})` : "") + (p.usage_conflict ? `. 브이월드에는 ${p.usage_conflict}(으)로 적혀 있어 확인이 필요합니다` : "")], ["구조", value("structure")], ["지붕", value("roof")], ["지상 층수", value("floors", "층")],
      ["연면적", value("total_area_m2", "㎡")], ["사용승인", p.built_year && `${p.built_year}년, ${p.age}년 지남`], ["이어진 대장", p.ledger || "없음"],
      ["소방대 도착", p.arrival_min && `이 동네 평균 ${p.arrival_min.toFixed(1)}분`],
      ["옆 건물", p.neighbor_count_20m ? `가장 가까운 것까지 ${p.nearest_building_m < 1 ? "1m 안" : p.nearest_building_m.toFixed(0) + "m"}, 20m 안에 ${fmt(p.neighbor_count_20m)}동` : "20m 안에 없음"], ["가까운 소방서", p.nearest_fire_station && `${p.nearest_fire_station}, 직선 ${fmt(p.dist_fire_station_m)}m`],
      ["불을 쓰는 업소", p.fire_poi_count == null ? null : p.fire_poi_count ? `${p.fire_poi_types.join(", ")} (검색된 주소 기준)` : "검색되지 않음"]
    ];
    text("sum-facts", [used(p, "usage"), used(p, "floors") && used(p, "floors") + "층"].filter(Boolean).join(", "));
    $("ic-list").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v ?? "모름")}</dd>`).join("") + `<dd class="note">소방대 도착은 이 동네에서 2020–2023년에 난 화재의 신고 접수부터 도착까지이고, 점수에 들어갑니다. 사용승인 연대와 골조(경량철골, 블록 등)는 ‘1년 동안’에만 들어갑니다. 옆 건물까지의 거리와 업소는 화재 기록에 값이 없어 효과를 확인할 수 없으므로 점수에 넣지 않습니다.</dd>`;
    route.clearLayers();
    if (p.nearest_fire_station && map.hasLayer(stationLayer)) {
      stationLayer.eachLayer(m => {
        if (m.options.title === p.nearest_fire_station && shown) {
          shown.eachLayer(l => {if (l.feature.properties === p) L.polyline([l.getBounds().getCenter(), m.getLatLng()], {color: INK, weight: 2, dashArray: "2 6", interactive: false}).addTo(route);});
        }
      });
    }
  }

  // ───────────── 비슷한 과거 화재 ─────────────
  function findCases(p) {
    clearTimeout(caseTimer);
    cancel("ai");  // 체크리스트는 사례 번호를 근거로 드니, 사례를 다시 찾으면 체크리스트도 다시 만들어야 한다
    aiReady(false);
    if (!Scores.hasBuilding(p.static_basket)) {text("ic-cases", "확인된 건물 속성이 없어 찾지 않았습니다."); return;}
    const scope = $("scope").value, exact = $("exact").checked;
    request("cases", "/api/fires/similar", {static_basket: p.static_basket, env_items: Scores.envItems(env), address: p.demo ? "" : p.address, target: mode, scope, exact, top_k: 3}, d => {
      const here = d.regional, s = d.stats, use = esc(d.purpose_label || "모든 용도");
      cases = [...here.cases, ...d.similar_cases];
      peers = d.peers;
      const card = (c, i) => `<div class="case" id="case-C${i + 1}"><div class="case-top"><span>${esc(c.date)}, ${esc(c.region)}</span><span>${esc(c.property_display)}</span></div>
        <p>${esc(c.place)}, ${esc(c.structure)}. 발화요인은 ${esc(c.cause)}, 확산은 ${esc(c.spread)}${c.reach ? ` (${esc(c.reach)})` : ""}. <b class="${c.has_casualty ? "hurt" : ""}">${esc(c.casualties)}</b>. ${fmt(c.burnt_area)}㎡ 소실${c.minutes == null ? "" : `, 접수에서 완진까지 ${fmt(c.minutes)}분`}.${c.self_out ? " 소방대가 끄기 전에 꺼졌습니다." : ""}</p>
        <small>유사도 ${Math.round(100 * c.jaccard)}%, 조건 ${c.conditions_total}개 가운데 ${c.conditions_matched}개가 같음</small></div>`;
      const counts = Scores.TARGETS.map(t => `${NAMES[t]} ${fmt(here.counts[t])}건`).join(", ");
      const banner = !here.region_label ? "" : here.total_fires
        ? `<b>${esc(here.region_label)}</b>에서 같은 용도(${use})의 건물에 난 화재는 6년 동안 <b>${fmt(here.total_fires)}건</b>입니다. 피해가 컸던 화재는 ${counts}입니다.${here.top_cause ? ` 가장 많은 발화요인은 ${esc(here.top_cause)}입니다.` : ""}`
        : `<b>${esc(here.region_label)}</b>에서 같은 용도(${use})의 건물에 난 화재는 6년 동안 없었습니다.`;
      const early = peers.self_out, earlyText = early.share == null ? "" : `<p>조건이 가장 비슷한 화재 ${fmt(early.n)}건 가운데 <b>${pct(early.share, 0)}</b>는 소방대가 끄기 전에 꺼졌습니다.</p>`;
      text("sum-cases", `${fmt(peers.n)}건`);
      $("ic-cases").innerHTML = (banner ? `<p>${banner}</p>` : "") + earlyText + here.cases.map(card).join("") +
        `<h4>전국에서 가장 비슷한 화재</h4>` + (d.similar_cases.map((c, i) => card(c, i + here.cases.length)).join("") || `<p class="note">조건에 맞는 화재가 없습니다.</p>`) +
        (peers.n > d.similar_cases.length ? `<p class="note peers">이만큼(${Math.round(100 * peers.least)}% 이상) 비슷한 화재는 모두 ${fmt(peers.n)}건이고 위 사례는 그 일부입니다. 발화요인은 ${peers.causes.map(c => `${esc(c.cause)} ${peers.n < (score?.minMatch || 30) ? fmt(c.count) + "건" : pct(c.share, 0)}`).join(", ")}입니다.</p>` : "") +
        `<p class="note">다른 건물의 화재입니다. 공개 자료에 번지가 없어 이 주소에 불이 난 적이 있는지는 알 수 없습니다. ${SCOPE_NOTES[scope] || ""} ${esc(s.method)}으로 화재 ${fmt(s.indexed_fires)}건을 조건이 같은 것끼리 묶은 ${fmt(s.distinct_sets)}가지 가운데 ${fmt(s.compared_sets)}가지를 견줘 사례를 찾았습니다(${s.search_ms}ms). 발화요인과 일찍 꺼진 비율은 용도가 같은 ${fmt(s.counted_sets)}가지를 모두 견줘 셌고, 다 합쳐 ${s.total_ms}ms 걸렸습니다.</p>`;
      aiReady(true);
    }, err => {
      cases = [];
      peers = null;
      text("ic-cases", err);
      aiReady(true);  // 사례가 없어도 규칙만으로 체크리스트를 만들 수 있다
    });
  }

  // ───────────── Solar 체크리스트 ─────────────
  function aiReady(can) {
    $("btn-ai").disabled = !(can && selected && nowOf(selected));
    text("btn-ai", "점검 목록 만들기");
    $("ic-ai").innerHTML = `<p class="note">${keys.solar ? "규칙과 비슷한 화재, 건물의 속성에서 점검할 것을 뽑고 AI가 먼저 볼 것을 고릅니다. 주소와 건물 이름은 AI에 보내지 않습니다." : "규칙과 비슷한 화재, 건물의 속성에서 점검할 것을 뽑습니다. UPSTAGE_API_KEY가 없어 정해진 순서로 보여 줍니다."}</p>`;
  }
  function makeChecklist() {
    const p = selected, r = p && nowOf(p);
    if (!r) return;
    $("btn-ai").disabled = true;
    $("ic-ai").innerHTML = `<p>만드는 중입니다.</p>`;
    const found = Scores.rulesFor(rules.pairs, mode, r.items).slice(0, 3).map(x => ({items: x.items, total_fires: x["n_" + mode], count: x["count_" + mode], rate: x["rate_" + mode], lift: x["lift_" + mode], top_cause: x.top_cause}));
    const known = {...pick(p, ["usage_detail", "built_year", "arrival_min", "static_basket"]), ...Object.fromEntries(Object.values(FIELDS).map(([key]) => [key, used(p, key)])), given: p.edited || []};
    request("ai", "/api/ai/checklist", {target: mode, building: known, result: {score: r.score, grade: r.grade}, environment: Scores.envItems(env), rules: found, cases: cases.slice(0, 4), peers}, d => {
      $("btn-ai").disabled = false;
      text("btn-ai", "점검 목록 다시 만들기");
      const link = {B: "건물 정보", R: "규칙", C: "사례", S: "비슷한 화재", E: "비슷한 화재"}, anchor = x => x === "B" ? "ic-list" : x === "S" || x === "E" ? "ic-cases" : (x[0] === "R" ? "rule-" : "case-") + x;
      $("ic-ai").innerHTML = `<p>${esc(d.summary)}</p>` + d.items.map(i => `<label class="check"><input type="checkbox"><span><strong>${esc(i.title)}</strong>${esc(i.detail)} <a href="#${esc(anchor(i.source))}" data-open="${esc(anchor(i.source))}">근거: ${link[i.source[0]]} ${/\d/.test(i.source) ? esc(i.source) : ""}</a></span></label>`).join("") +
        `<p class="note">${d.source === "solar" ? `문장은 자료의 값으로 정해진 틀에서 만들었고, ${esc(d.model)}은 무엇을 먼저 볼지만 골랐습니다.` : `정해진 순서로 보여 주는 목록입니다. AI가 고르지 않은 이유: ${esc(d.reason)}`} 법정 점검을 대신하지 않습니다.</p>`;
      // 근거가 접힌 부분에 있으면 펼친 뒤에 옮겨 간다
      $("ic-ai").querySelectorAll("[data-open]").forEach(a => {a.onclick = () => {const part = $(a.dataset.open)?.closest("details.part"); if (part) part.open = true;};});
    }, err => {$("btn-ai").disabled = false; $("ic-ai").innerHTML = `<p class="caution">${esc(err)}</p>`;});
  }

  // ───────────── 환경 시뮬레이터 ─────────────
  function controls() {
    $("slider-humidity").value = env.humidity;
    $("slider-wind").value = env.wind;
    text("val-humidity", env.humidity + "%");
    text("val-wind", env.wind + "m/s");
    document.querySelectorAll(".env-block [data-time]:not(.preset-btn), .env-block [data-season]:not(.preset-btn)").forEach(b => b.classList.toggle("active", b.dataset.time === env.time || b.dataset.season === env.season));
    const now = `${env.season.slice(3)} ${env.time.slice(4, 6)}, 습도 ${env.humidity}%, 바람 ${env.wind}m/s`;
    text("weather-text", live && weather ? `실시간: ${weather.temperature_c}℃, ${now}` : (!live ? "바꾼 조건: " : demo ? "예시 조건: " : waiting ? "이곳의 날씨를 받는 중, 그동안 예시 조건: " : "날씨를 받지 못해 예시 조건: ") + now);
    $("weather-row").classList.toggle("sim-mode", !live);
    show("weather-row", basis === "now");
    const again = live && !weather && !waiting && !demo;
    show("btn-reset-live", !live || again);
    text("btn-reset-live", again ? "날씨 다시 받기" : demo ? "예시 조건으로" : "실시간으로");
    text("env-note", (live && weather ? `날씨는 Open-Meteo의 ${weather.observed_at.slice(11, 16)} 값입니다. ` : "") + "시간대의 영향이 크고 습도와 바람의 영향은 작습니다. ‘1년 동안’은 시간과 날씨를 모두 평균한 값이라 달라지지 않습니다.");
  }
  function refresh() {
    results = new Map();
    controls();
    legend();
    status();
    shown?.setStyle(f => buildingStyle(f));
    paintRegions();
    if (selected) select(selected);
    if (region) selectRegion(region);
  }
  function simulate(next) {
    cancel("weather");
    live = waiting = false;
    env = {...env, ...next};
    refresh();
  }
  function loadWeather() {
    if (!live || demo) return;
    const c = map.getCenter(), far = !weather || c.distanceTo(weather.at) > WEATHER_REACH;
    if (far) {  // 앞 자리의 날씨를 이곳의 것처럼 보여 주지 않는다
      waiting = true;
      weather = null;
      const same = JSON.stringify(env) === JSON.stringify(EXAMPLE);
      env = {...EXAMPLE};
      if (same) controls(); else refresh();
    }
    request("weather", `/api/weather?lat=${c.lat.toFixed(3)}&lon=${c.lng.toFixed(3)}`, null, w => {
      weather = {...w, at: c};
      waiting = false;
      const next = {time: w.time_item, season: w.season_item, humidity: w.humidity, wind: w.wind_ms};
      if (JSON.stringify(next) === JSON.stringify(env)) return controls();
      env = next;
      refresh();
    }, () => {waiting = false; controls();});  // 가까이 옮긴 것이면 앞에 받은 날씨를 그대로 쓴다
  }
  function toggleEnv(open = $("env-panel").classList.contains("hidden")) {
    show("env-panel", open);
    $("btn-toggle-env").classList.toggle("active", open);
    $("btn-toggle-env").setAttribute("aria-expanded", open);
  }
  const press = (name, value) => document.querySelectorAll(`[data-${name}]`).forEach(b => {const on = b.dataset[name] === value; b.classList.toggle("active", on); b.setAttribute("aria-pressed", on);});
  function setMode(next) {
    mode = next;
    only = null;
    press("mode", mode);
    refresh();
  }
  function setBasis(next) {
    basis = next;
    only = null;
    press("basis", basis);
    controls();
    repaint();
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
      b.className = "sr-item";
      b.innerHTML = `<strong>${esc(title)}</strong><span>${esc(sub)}</span>`;
      b.onclick = () => {show("search-results", false); closeCards(); go();};
      box.append(b);
    };
    const say = message => {const p = document.createElement("p"); p.className = "sr-item muted"; p.textContent = message; box.append(p);};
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
    const lv = level();
    let head, rows;
    if (lv === "building") {
      const here = inView();
      if (!here.length) return text("status-text", "이 화면에는 저장할 건물이 없습니다.");
      // 값은 계산에 쓴 것이고, 옆의 출처에 대장의 값인지 직접 넣은 값인지 적는다. '계산에 쓴 조건'과 '시간과 날씨'로 점수를 그대로 다시 낼 수 있다
      const keys = Object.values(FIELDS).map(([key]) => key), names = ["용도", "구조", "지붕", "지상층수", "연면적(㎡)"];
      head = ["이름", "주소", "시도", ...names.flatMap(name => [name, `${name} 출처`]), "세부 용도", "골조", "사용승인", "소방대 도착(분)", "가장 가까운 옆 건물(m)", ...Scores.TARGETS.flatMap(t => [`${NAMES[t]} 점수`, `${NAMES[t]} 등급`, `${NAMES[t]} 예측비율`, `${NAMES[t]} 점수범위`]),
        "1년: 1만 동당 예상 화재", ...Scores.TARGETS.flatMap(t => [`1년: 1만 동당 예상 ${NAMES[t]}`, `1년: ${NAMES[t]} 전국 백분위`]), "1년 값을 내지 못한 까닭", "점수에 쓰지 못한 속성", "직접 넣은 속성", ...(here[0].properties.official || []).map(o => o.name), "계산에 쓴 조건", "시간과 날씨"];
      rows = here.map(({properties: p}) => [p.name, p.address, p.sido, ...keys.flatMap(key => [used(p, key), sourceOf(p, key)]), p.usage_detail, p.frame, p.built_year, p.arrival_min, p.nearest_building_m,
        ...Scores.TARGETS.flatMap(t => {const r = nowOf(p, t); return r ? [points(r.score, 1), r.grade, r.probability.toFixed(4), `${points(r.low, 1)}~${points(r.high, 1)}`] : ["", "자료 부족", "", ""];}),
        p.annual?.fires, ...Scores.TARGETS.flatMap(t => p.annual ? [p.annual[t].count, points(p.annual[t].score, 1)] : ["", ""]),
        NO_YEAR[p.annual_missing], Scores.missing(p.static_basket).join("·"), (p.edited || []).join("·"), ...(p.official || []).map(o => o.state), p.static_basket.join(" | "), Scores.envItems(env).join(" | ")]);
    } else {
      if (!stats) return text("status-text", "저장할 구역 통계가 없습니다.");
      const town = lv === "emd";
      head = [LEVEL_NAMES[lv], `건축물 화재${town ? " 추정 건수" : ""}(${stats.years.join("–")})`, "건물 수(2026년 11월)", "건물 1만 동당 연간 화재", ...(town ? [] : ["연면적 100만㎡당 연간 화재", "인구 10만 명당 연간 화재"]), "30년 이상 건물 비율", "소방대 도착 평균(분)",
        ...Scores.TARGETS.flatMap(t => [`${NAMES[t]} ${town ? "추정 건수" : "건수"}`, `${NAMES[t]} 비율`, `${NAMES[t]} 95% 구간`, `${NAMES[t]} 조건으로 예상`, `건물 1만 동당 연간 ${NAMES[t]}`, ...(town ? [`${NAMES[t]} 비율(칠한 값)`, `1만 동당 연간 ${NAMES[t]}(칠한 값)`] : [])]),
        "피해의 뜻"];
      const all = town ? stats.emd.rows.map(r => [`${r.sgg} ${r.name}`, r]) : Object.entries(stats[lv].rows);
      rows = all.map(([name, r]) => [name, r.fires, r.homes, r.year.fires, ...(town ? [] : [r.per_million, r.per_100k]), r.old_share, r.arrive,
        ...Scores.TARGETS.flatMap(t => [r[t].hits, r[t].rate, r[t].n ? r[t].ci95.join("~") : "", r[t].expected, r.year[t], ...(town ? [r.shown.now[t], r.shown.year[t]] : [])]),
        Scores.TARGETS.map(t => `${NAMES[t]}: ${score ? score.models[t].definition : damage(t, true)}`).join(" / ")]);
    }
    const url = URL.createObjectURL(new Blob(["\ufeff" + [head, ...rows].map(r => r.map(cellText).join(",")).join("\r\n")], {type: "text/csv;charset=utf-8"}));
    const a = document.createElement("a");
    a.href = url;
    a.download = lv === "building" ? "건물_화재위험도.csv" : `${LEVEL_NAMES[lv]}_화재통계.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // ───────────── 시작 ─────────────
  function bind() {
    $("btn-search").onclick = search;
    $("search-input").oninput = () => {cancel("search"); show("search-results", false);};
    $("search-input").onkeydown = e => {if (e.key === "Enter" && !e.isComposing) search();};
    document.addEventListener("click", e => {if (!e.target.closest("#search-box")) show("search-results", false);});
    document.addEventListener("keydown", e => {if (e.key === "Escape") closeCards();});
    document.querySelectorAll("[data-close]").forEach(b => {b.onclick = closeCards;});
    $("btn-toggle-env").onclick = () => toggleEnv();
    $("btn-reset-live").onclick = () => {live = true; weather = null; env = {...EXAMPLE}; refresh(); loadWeather();};
    document.querySelectorAll(".env-block button").forEach(b => {
      b.onclick = () => {
        const {time, season, humidity, wind} = b.dataset;
        simulate({...(time && {time}), ...(season && {season}), ...(humidity && {humidity: +humidity}), ...(wind && {wind: +wind})});
      };
    });
    $("slider-humidity").oninput = e => simulate({humidity: +e.target.value});
    $("slider-wind").oninput = e => simulate({wind: +e.target.value});
    document.querySelectorAll("[data-mode]").forEach(b => {b.onclick = () => setMode(b.dataset.mode);});
    document.querySelectorAll("[data-basis]").forEach(b => {b.onclick = () => setBasis(b.dataset.basis);});
    document.querySelectorAll("[data-level]").forEach(b => {b.onclick = () => {
      const [name, , zoom] = LEVELS.find(([lv]) => lv === b.dataset.level);
      closeCards();
      if (name === "building" && demo) map.setView(demo.center, 18); else if (name === "sido") map.setView([35.95, 127.8], zoom); else map.setZoom(zoom);  // 시도 단계는 전국이 한눈에 보이게
    };});
    $("btn-toggle-stations").onclick = e => {
      const on = !map.hasLayer(stationLayer);
      if (on) stationLayer.addTo(map); else {stationLayer.remove(); route.clearLayers();}
      e.currentTarget.classList.toggle("active", on);
      e.currentTarget.setAttribute("aria-pressed", on);
    };
    $("btn-csv").onclick = saveCsv;
    $("btn-open-report").onclick = () => window.open("report_lsh.html", "_blank", "noopener");
    $("btn-print").onclick = () => window.print();
    // 인쇄할 때는 접힌 부분을 모두 펼치고, 끝나면 되돌린다
    let folded = [];
    window.addEventListener("beforeprint", () => {folded = [...document.querySelectorAll("details.part:not([open])")]; folded.forEach(d => {d.open = true;});});
    window.addEventListener("afterprint", () => folded.forEach(d => {d.open = false;}));
    $("btn-ai").onclick = makeChecklist;
    $("rg-zoom").onclick = () => {const box = region.box; closeCards(); map.fitBounds(box, {maxZoom: 16});};
    for (const id of ["scope", "exact"]) $(id).onchange = () => {if (selected) findCases(selected);};
    map.on("moveend", () => {
      if (!ready) return;
      clearTimeout(moveTimer);
      moveTimer = setTimeout(() => {refreshMap(); loadWeather();}, level() === "building" && !demo ? 300 : 0);
    });
  }

  // 자료를 불러오는 동안 누른 단추는 모아 뒀다가 준비가 끝나면 차례로 누른다. 그대로 두면 첫 화면을 그리면서 사라진다.
  const early = [];
  function hold(e) {
    const button = e.type === "click" ? e.target.closest("button") : e.key === "Enter" && !e.isComposing && e.target.id === "search-input" ? $("btn-search") : null;
    if (!button) return;
    e.stopPropagation();
    early.push(button);
  }
  const holding = on => ["click", "keydown"].forEach(type => document[on ? "addEventListener" : "removeEventListener"](type, hold, true));
  function release() {
    holding(false);
    early.splice(0).forEach(b => b.click());
  }

  async function start() {
    holding(true);
    const load = async url => {try {const r = await fetch(url); return r.ok ? await r.json() : null;} catch {return null;}};
    const [state, model, found, regionStats, topo, occurrence] = await Promise.all([load("/api/status"), load("/data/score_model.json"), load("/data/pcy_rules.json"), load("/data/regions.json"), load("/static/geo/regions.topo.json"), load("/data/occurrence.json")]);
    bind();
    if (!state) {
      holding(false);
      return text("status-text", "서버에 연결하지 못했습니다. python server_lsh.py로 다시 여세요.");
    }
    keys = state.keys;
    choices = state.choices;
    rates = occurrence;
    if (Scores.valid(model, found)) {score = Scores.prepare(model); rules = found;}
    if (["sido", "sgg", "emd"].every(lv => regionStats?.[lv]?.year_cuts) && topo) {
      try {shapes = Regions.decode(topo); stats = regionStats;} catch {shapes = null;}  // 경계 파일이 깨져도 건물은 볼 수 있다
    }
    if (keys.vworld) {
      const tiles = L.tileLayer("/api/vworld/wmts/Base/{z}/{y}/{x}", {attribution: "배경 지도·건물 © 국토교통부 브이월드", maxZoom: 19}).addTo(map);
      tiles.on("tileerror", () => {if (!tileError) {tileError = true; text("warning", warning());}});
      tiles.on("load", () => {if (tileError) {tileError = false; text("warning", warning());}});
    } else {
      demo = await load("/api/demo");
      $("map").classList.add("plain");
    }
    map.attributionControl.setPrefix("Leaflet").addAttribution("화재 소방청(2020–2025) · 건물 수 국토교통부 · 경계 통계청(2018)");
    text("warning", warning());
    $("source").classList.toggle("on", !demo);
    $("source-text").innerHTML = demo ? "시연 모드 <br>가상 건물" : "실제 <br>건물 자료";
    if (stats) {
      const y = stats.nation.year, row = (name, v) => `<tr><th>${name}</th><td>${count(v)}건</td></tr>`;
      $("guide-nation").innerHTML = `<h3>전국 평균</h3><table class="sum">${row("건물 1만 동에서 해마다 나는 불", y.fires)}${Scores.TARGETS.map(t => row(`그 가운데 ${damage(t, true)} 불`, y[t])).join("")}</table><p class="note">건축물대장의 건물 ${fmt(stats.nation.homes)}동과 ${stats.years.join("–")}년 화재로 구했습니다.</p>`;
    }
    press("basis", basis);
    setMode("prop");
    if (demo) map.setView(demo.center, matchMedia("(max-width: 900px)").matches ? 17 : 18, {animate: false}); else map.setView([37.5665, 126.978], 16, {animate: false});
    legend();  // 눈금자의 높이에 따라 지도의 크기가 달라진다. 크기를 맞춘 다음에 건물을 조회한다
    map.invalidateSize({animate: false});
    new ResizeObserver(() => map.invalidateSize({debounceMoveend: true})).observe($("map"));
    ready = true;
    refreshMap();
    loadWeather();
    release();
  }
  start();
})();
