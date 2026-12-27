/* 지도 화면.
   '불이 났을 때' 점수는 시간·날씨에 따라 달라지므로 여기서(score.js) 계산하고,
   '1년 동안'의 값은 서버(scripts/scoring.py의 Annual)가 건물마다 붙여 준 것을 그대로 쓴다. */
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
  const short = item => item.slice(item.indexOf(":") + 1);
  const topShare = score => {const rest = 100 - score; return "상위 " + (rest < 1 ? "1% 안" : `${Math.ceil(rest)}%`);};

  const NAMES = {prop: "재산피해", cas: "인명피해", burn: "확산"}, ICONS = {prop: "🔥", cas: "🚑", burn: "🧱"};
  const LABELS = {
    now: {A: "위험(A)", B: "경고(B)", C: "주의(C)", D: "보통(D)", E: "낮음(E)"},
    year: {A: "상위 1%", B: "상위 1–5%", C: "상위 5–20%", D: "상위 20–50%", E: "하위 50%"}
  };
  const RAMP = {
    prop: {A: "#ef4444", B: "#f97316", C: "#eab308", D: "#38bdf8", E: "#22c55e"},
    cas: {A: "#581c87", B: "#9333ea", C: "#c084fc", D: "#ddd6fe", E: "#f5f3ff"},
    burn: {A: "#134e4a", B: "#0f766e", C: "#14b8a6", D: "#99f6e4", E: "#ecfdf5"}
  };
  const SHADES = {A: "#640e02", B: "#8e2e00", C: "#b65103", D: "#db750b", E: "#f3c08a"};  // 재산피해를 한 가지 색의 진하기로 (색을 가려 보기 어려울 때)
  const GRAY = "#94a3b8", LIGHT = new Set(["#c084fc", "#ddd6fe", "#f5f3ff", "#99f6e4", "#ecfdf5", "#f3c08a"]);
  const LEVELS = [["sido", 7, 7], ["sgg", 9, 9], ["emd", 12, 13], ["building", 16, 17]];  // 단계, 시작 배율, 단추를 눌렀을 때 배율
  const LEVEL_NAMES = {sido: "시도", sgg: "시군구", emd: "읍면동", building: "건물"};
  const EXAMPLE = {time: "시간대:주간(06-18)", season: "계절:봄", humidity: 50, wind: 2.5};
  const SCOPE_NOTES = {
    small: "소규모: 사상자 없음, 재산피해 100만 원 미만",
    quick: "소규모 가운데 신고 접수부터 완진까지 10분 이하. 실내 화재인지, 누가 껐는지는 자료에 없습니다."
  };
  const FIELDS = {"용도": ["usage", "용도"], "구조": ["structure", "구조"], "지붕": ["roof", "지붕"], "층수": ["floors", "지상 층수"], "연면적": ["total_area_m2", "연면적(㎡)"]};

  let keys = {}, choices = {}, demo = null, score = null, rules = null, stats = null, shapes = null, rates = null;
  let mode = "prop", basis = "now", shades = false, env = {...EXAMPLE}, live = true, weather = null, ready = false;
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
  const level = () => LEVELS.filter(([, from]) => map.getZoom() >= from).pop()[0];
  const ramp = t => t === "prop" && shades ? SHADES : RAMP[t];
  const ink = color => LIGHT.has(color) ? "#3b0764" : "#ffffff";

  /** 불이 났을 때의 결과. 확인된 건물 속성이 없으면 null. */
  function nowOf(p, target = mode) {
    if (!score) return null;
    const key = target + "|" + p.static_basket.join("|");
    if (!results.has(key)) results.set(key, Scores.evaluate(score, target, p.static_basket, env));
    return results.get(key);
  }
  /** 1년 동안의 결과. 주소의 시도를 모르거나 확인된 속성이 없으면 null. */
  const yearOf = (p, target = mode) => p.annual ? {...p.annual[target], fires: p.annual.fires} : null;
  const resultOf = (p, target = mode) => basis === "now" ? nowOf(p, target) : yearOf(p, target);
  const colorOf = (r, target = mode) => r ? ramp(target)[r.grade] : GRAY;

  function buildingStyle(feature, hover = false) {
    const p = feature.properties, r = resultOf(p), active = selected === p;
    return {
      fillColor: colorOf(r), fillOpacity: active || hover ? .95 : r ? .75 : .35,
      color: active ? "#0f172a" : hover ? "#ffffff" : "#1e293b", weight: active ? 3 : hover ? 2 : .7,
      dashArray: basis === "now" && r && r.lowGrade !== r.highGrade && !active ? "3 3" : null
    };
  }
  function buildingTip(p) {
    const r = resultOf(p);
    const line = !r ? (p.static_basket.length ? "주소의 시도를 확인하지 못함" : "확인된 건물 속성이 없어 판정하지 않음") :
      basis === "now" ? `${NAMES[mode]} ${points(r.score)}점 · ${LABELS.now[r.grade]}` : `${NAMES[mode]} 1년 위험 전국 ${topShare(r.score)}`;
    return `<strong>${esc(p.name)}</strong><br>${line}<br>${[p.usage || "용도 미확인", p.floors ? p.floors + "층" : "층수 미확인", p.built_year && p.built_year + "년"].filter(Boolean).map(esc).join(" · ")}`;
  }

  // ───────────── 구역 ─────────────
  // 읍면동은 법정동과 행정동이 똑같이 나뉘는 가장 작은 구역으로 묶여 있어서, 경계 여러 개가 한 줄(같은 값)을 가리킬 수 있다
  const valueOf = p => p.level === "emd" ? stats.emd.rows[stats.emd.of[p.index]] : stats[p.level].rows[p.level === "sido" ? p.sido : p.sgg];
  const nameOf = p => p.level === "emd" ? `${valueOf(p).sgg} ${valueOf(p).name}` : p.name;
  // 칠하는 값. 읍면동은 화재가 적으면 비율이 우연히 크게 흔들려서, 적을수록 시군구 값에 가깝게 당긴 값(shown)으로 칠한다
  const regionValue = row => row.shown ? row.shown[basis][mode] : basis === "now" ? row[mode].rate : row.year[mode];
  const regionCuts = lv => basis === "now" ? stats[lv].cuts[mode] : stats[lv].year_cuts[mode];
  const regionText = v => basis === "now" ? pct(v) : count(v) + "건";
  const sameRegion = (a, b) => !!a && !!b && (a === b || a.level === "emd" && b.level === "emd" && stats.emd.of[a.index] === stats.emd.of[b.index]);
  const span = lv => (lv === "emd" ? stats.emd.years : stats.years).map((y, i) => i || mode !== "burn" ? y : 2021).join("–");
  function regionStyle(feature, hover = false) {
    const p = feature.properties, cut = regionCuts(p.level).filter(c => regionValue(valueOf(p)) >= c).length;
    const active = sameRegion(region, p);
    return {
      fillColor: ramp(mode)[Scores.GRADES[4 - cut]], fillOpacity: .7 + (hover ? .2 : 0),
      color: active ? "#0f172a" : hover ? "#ffffff" : "#f8fafc", weight: active ? 3 : hover ? 2 : 1
    };
  }
  function regionTip(p) {
    const row = valueOf(p), v = row[mode];
    return `<strong>${esc(nameOf(p))}</strong><br>${NAMES[mode]} ${basis === "now" ? "비율" : "1만 동당 해마다"} ${regionText(regionValue(row))}` +
      (p.level === "emd" ? `<br>${span("emd")}년 화재 ${fmt(v.n)}건 가운데 ${fmt(v.hits)}건` : "");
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
        l.bindTooltip(() => regionTip(p), {sticky: true, className: "bldg-tooltip"});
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

  function selectRegion(p) {
    closeCards();
    region = p;
    const row = valueOf(p), y = row.year, all = stats.nation, town = p.level === "emd", near = town && stats.sgg.rows[row.sgg];
    text("rg-name", nameOf(p));
    text("rg-sub", `${(town ? stats.emd : stats).years.join("–")}년 건축물 화재 ${fmt(row.fires)}건 · 건물 ${fmt(row.homes)}동` + (town && row.shapes > 1 ? ` · 지도의 동 ${row.shapes}곳을 묶은 값` : ""));
    const usual = (v, other) => (near ? `시군구 ${v(near)} · ` : "") + `전국 ${v(other)}`;
    const line = (name, value, v) => `<dt>${name}</dt><dd>${value} <small>${usual(v, all)}</small></dd>`;
    const kinds = {prop: "재산피해가 큰 화재", cas: "사상자가 나온 화재", burn: "건물 전체로 번진 화재"};
    $("rg-year").innerHTML = line("건물 1만 동당 화재", y.fires == null ? "—" : count(y.fires) + "건", r => count(r.year.fires) + "건") +
      Scores.TARGETS.map(t => line(kinds[t], y[t] == null ? "—" : count(y[t]) + "건", r => count(r.year[t]) + "건")).join("") +
      (town ? "" : line("연면적 100만㎡당 화재", count(row.per_million) + "건", r => count(r.per_million) + "건") + line("인구 10만 명당 화재", count(row.per_100k) + "건", r => count(r.per_100k) + "건")) +
      line("30년 이상 된 건물", row.old_share == null ? "—" : pct(row.old_share, 0), r => pct(r.old_share, 0));
    $("rg-table").innerHTML = `<table><thead><tr><th>피해</th><th>비율 (건수)</th><th>${town ? "시군구 · 전국" : "전국"}</th><th>조건으로 예상</th></tr></thead><tbody>` + Scores.TARGETS.map(t => {
      const v = row[t], other = `${near ? pct(near[t].rate) + " · " : ""}${pct(all[t].rate)}`;
      if (!v.n) return `<tr><th>${NAMES[t]}</th><td>화재 없음</td><td>${other}</td><td>—</td></tr>`;
      const where = v.expected < v.ci95[0] ? "예상보다 높음" : v.expected > v.ci95[1] ? "예상보다 낮음" : "예상과 비슷함";
      return `<tr><th>${NAMES[t]}</th><td><b>${pct(v.rate)}</b> (${fmt(v.hits)})<br><small>95% 구간 ${pct(v.ci95[0])}–${pct(v.ci95[1])}</small></td><td>${other}</td><td>${pct(v.expected)}<br><small>${where}</small></td></tr>`;
    }).join("") + "</tbody></table>";
    text("rg-note", (town ? `읍면동은 소방청이 ${stats.emd.years.join("–")}년 화재만 공개합니다. 지도의 색은 화재가 적을수록 시군구 값에 가깝게 당긴 값(${NAMES[mode]} ${regionText(regionValue(row))})이고, 위의 숫자는 기록 그대로입니다. ` : "") +
      "1년 값은 건축물대장의 건물에서 난 화재 수를 2026년 11월의 건물 수로 나눈 것입니다. 컨테이너·비닐하우스처럼 대장에 없는 건물의 화재는 뺐습니다. ‘조건으로 예상’은 이 지역 화재의 건물·시간·날씨만 보고 계산한 비율입니다. 재산피해는 시도마다의 기록 방식을 맞춘 값이지만, 맞추고도 남은 차이가 실제와 예상의 차이에 섞여 있을 수 있습니다.");
    show("region-card", true);
    paintRegions();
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
        l.bindTooltip(() => buildingTip(f.properties), {sticky: true, className: "bldg-tooltip"});
        l.on({mouseover: () => l.setStyle(buildingStyle(f, true)), mouseout: () => l.setStyle(buildingStyle(f)), click: () => select(f.properties)});
      }
    }).addTo(buildingLayer);
    for (const s of data.stations || []) {
      L.marker([s.lat, s.lon], {title: s.name, icon: L.divIcon({className: "", html: `<div class="station-pin">🚒 ${esc(s.name)}</div>`, iconSize: null, iconAnchor: [45, 12]})}).bindPopup(`<b>${esc(s.name)}</b><br>${esc(s.address)}`).addTo(stationLayer);
    }
    if (selected && !features.some(f => f.properties === selected)) {  // 옮긴 화면에도 그 건물이 있으면 카드를 그대로 두고, 없으면 닫는다
      const again = features.find(f => f.properties.id === selected.id);
      if (again) {selected = again.properties; select(selected, true);} else closeCards();
    }
    allowCsv(features.length);
    status();
    text("warning", [warning(), ...(data.meta?.notices || [])].filter(Boolean).join(" "));
  }
  function status() {
    if (level() !== "building" || !shown) return;
    const graded = features.map(f => resultOf(f.properties)), none = graded.filter(r => !r).length, high = graded.filter(r => r && (r.grade === "A" || r.grade === "B")).length;
    text("status-text", (demo ? `가상 건물 ${features.length}동입니다. 건물을 눌러 보세요.` : `이 화면 ${fmt(features.length)}동`) + ` · ${basis === "now" ? "위험(A)·경고(B)" : "전국 상위 5% 안"} ${fmt(high)}동` + (none ? ` · 자료 부족 ${fmt(none)}동` : ""));
  }

  function refreshMap() {
    const lv = level();
    document.querySelectorAll("[data-level]").forEach(b => b.classList.toggle("active", b.dataset.level === lv));
    legend();
    cancel("map");
    $("btn-csv").title = lv === "building" ? "화면에 보이는 건물을 표로 저장" : `전국 ${LEVEL_NAMES[lv]} 통계를 표로 저장`;
    if (lv !== "building") {
      clearBuildings();
      drawRegions(lv);
      allowCsv(stats);
      text("status-text", !stats ? "구역 통계를 읽지 못해 색을 칠하지 못했습니다. 건물 단계는 그대로 쓸 수 있습니다." : `${LEVEL_NAMES[lv]}${lv === "emd" ? "을" : "를"} 누르면 ${(lv === "emd" ? stats.emd : stats).years.join("–")}년 화재 통계를 봅니다.`);
      return;
    }
    if (demo) {
      drawBuildings(demo);
      if (!map.getBounds().intersects(shown.getBounds())) text("status-text", "건물 조회에는 브이월드 키가 필요합니다. 지금은 가상 구역의 건물만 볼 수 있습니다.");
      return;
    }
    const b = map.getBounds(), box = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map(v => v.toFixed(4)).join(",");
    if (seen.has(box)) return drawBuildings(seen.get(box));
    text("status-text", "건물 정보를 불러오는 중입니다.");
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
  const DAMAGE = {prop: ["재산피해가 상위 5%에 들", "재산피해가 상위 5%에 든"], cas: ["사상자가 나올", "사상자가 나온"], burn: ["건물 전체나 옆 건물까지 번질", "건물 전체나 옆 건물까지 번진"]};
  const damage = (t, past = false) => DAMAGE[t][past ? 1 : 0];
  /** 그 피해를 어떻게 쟀는지. */
  function measure(t) {
    if (t === "cas" || !score) return "";
    if (t === "burn") return "소방서가 적은 번진 범위(여러 층·건물 전체·옆 건물)로 잽니다. 2021년 화재부터 적혀 있습니다.";
    const {prop, ratio} = score.metadata.limits, each = Object.values(ratio);
    return `상위 5%는 2025년 가격으로 ${fmt(Math.floor(prop / 10))}만 원입니다. 피해액을 적는 방식이 시도마다 ${Math.min(...each).toFixed(1)}~${Math.max(...each).toFixed(1)}배로 달라 맞춘 금액입니다.`;
  }
  function legend() {
    const lv = level(), box = $("map-legend"), colors = ramp(mode);
    const row = (color, label, value) => `<div class="lg-row"><i class="lg-swatch" style="background:${color}"></i><span>${label}</span><b>${value}</b></div>`;
    const head = title => `<h2>${ICONS[mode]} ${title}</h2>`, note = t => `<p class="lg-note">${t}</p>`;
    // 실제 비율은 2023년까지의 화재로 배운 모형으로 쟀고, 그때의 상위 5% 기준은 지금 지도의 기준과 조금 다르다
    const tested = `${mode === "burn" ? 2021 : 2020}–2023년으로 배워 2024–2025년에 잰 값` + (mode === "prop" && score ? ` (그때의 기준 ${fmt(Math.floor(score.metadata.checked_limits.prop / 10))}만 원)` : "");
    const how = measure(mode) && note(measure(mode));
    let out = "";
    if (lv === "building" && score) {
      const spec = score.models[mode], checked = score.annual.checked_grades[mode];
      if (basis === "now") {
        out = head(`${NAMES[mode]} 위험`) + note(`불이 났을 때 ${esc(damage(mode))} 가능성의 순위`) + `<div class="lg-head"><span>점수</span><span>실제 비율</span></div>` +
          spec.checked_grades.map((g, i) => row(colors[g.grade], `${LABELS.now[g.grade]} ${80 - 20 * i}–${100 - 20 * i}`, pct(g.rate))).join("") +
          row(GRAY, "자료 부족", "") + `<div class="lg-row"><i class="lg-swatch dashed"></i><span>모르는 속성에 따라 등급이 달라짐</span></div>` + note(`실제 비율은 ${tested}`) + how;
      } else {
        out = head(`${NAMES[mode]} 1년 위험`) + note(`건물 1만 동에서 해마다 ${esc(damage(mode, true))} 화재가 나는 수의 전국 순위`) + `<div class="lg-head"><span>전국 건물 중</span><span>1만 동당 실제</span></div>` +
          checked.map(g => row(colors[g.grade], LABELS.year[g.grade], count(g.observed) + "건")).join("") + row(GRAY, "자료 부족", "") +
          note(`실제 건수는 ${tested}. 상위 5% 건물에서 이런 화재의 ${pct(checked[0].hit_share + checked[1].hit_share, 0)}가 났습니다.`) + how;
      }
    } else if (lv !== "building" && stats) {
      const cuts = regionCuts(lv);
      out = head(basis === "now" ? `${NAMES[mode]} 비율` : `${NAMES[mode]} 1년 발생`) +
        note(basis === "now" ? `건축물 화재 가운데 ${esc(damage(mode, true))} 비율` : `건물 1만 동에서 해마다 ${esc(damage(mode, true))} 화재`) +
        Scores.GRADES.map((g, i) => row(colors[g], i === 4 ? `${regionText(cuts[0])} 미만` : `${regionText(cuts[3 - i])} 이상`, "")).join("") + note(`${span(lv)}년. 전국 ${regionText(regionValue(stats.nation))}${lv === "emd" ? ". 화재가 적은 곳은 시군구 값에 가깝게 당겨 칠했습니다" : ""}`) + how;
    }
    box.innerHTML = out + (mode === "prop" ? `<label class="lg-note"><input type="checkbox" id="shades"${shades ? " checked" : ""}> 색 대신 진하기로 구분</label>` : "");
    if ($("shades")) $("shades").onchange = e => {shades = e.target.checked; repaint();};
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
  function closeCards() {
    clearTimeout(caseTimer);
    cancel("cases", "ai", "fill");
    route.clearLayers();
    selected = region = peers = null;
    cases = [];
    show("info-card", false);
    show("region-card", false);
    shown?.setStyle(f => buildingStyle(f));
    paintRegions();
  }

  /** same: 고른 건물과 조건이 그대로이고 보는 방법만 바뀌었을 때. 사례와 체크리스트는 다시 만들지 않는다. */
  function select(p, same = false) {
    if (selected !== p) {
      closeCards();
      selected = p;
      openDetail(false);
      $("info-card").scrollTop = 0;
      if (matchMedia("(max-width: 900px)").matches) toggleEnv(false);
      shown?.setStyle(f => buildingStyle(f));
    }
    const now = nowOf(p), r = resultOf(p), color = colorOf(r);
    text("ic-sub", p.demo ? "가상 건물" : p.subdistrict || "위치 미상");
    text("ic-grade", r ? `${NAMES[mode]} ${LABELS[basis][r.grade]}` : "자료 부족");
    $("ic-grade").style.cssText = `background:${color};color:${ink(color)}`;
    text("ic-name", p.name);
    text("ic-addr", p.address + (p.lot_address && p.lot_address !== p.address ? ` · 지번 ${p.lot_address}` : ""));
    text("ic-score", r ? basis === "now" ? points(r.score) : topShare(r.score).replace("상위 ", "") : "—");
    text("ic-score-unit", basis === "now" ? "/ 100" : "전국 상위");
    $("ic-score-box").style.borderColor = $("ic-score").style.color = LIGHT.has(color) ? "#475569" : color;
    text("ic-summary", summary(p, now));
    fillBox(p, now);
    detail(p, now);
    bars(p);
    yearBox(p);
    text("ic-print-env", $("weather-text").textContent);
    ruleCards(now);
    official(p.official);
    facts(p);
    show("info-card", true);
    if (same) return;
    cancel("cases", "ai");
    aiReady(false);
    text("ic-cases", "찾는 중입니다. 처음 한 번은 색인을 만드느라 10초쯤 걸립니다.");
    clearTimeout(caseTimer);
    caseTimer = setTimeout(() => findCases(p), 150);
  }

  function summary(p, r) {
    if (!score) return "점수 자료를 읽지 못해 계산하지 않았습니다.";
    if (!r) return "건축물대장에서 용도·구조·지붕·층수·연면적을 하나도 확인하지 못했습니다. 위험이 낮다는 뜻이 아닙니다.";
    if (basis === "year") {
      const y = yearOf(p);
      if (!y) return "주소의 시도를 확인하지 못해 1년 위험을 계산하지 못했습니다.";
      return `조건이 이 건물과 같은 ${p.sido}의 건물 1만 동에서는 해마다 ${damage(mode, true)} 화재가 ${count(y.count)}건쯤 납니다. 전국 건물 평균 ${count(score.annual.mean[mode])}건의 ${(y.count / score.annual.mean[mode]).toFixed(1)}배입니다.`;
    }
    const base = score.models[mode].base_rate;
    return `지금 조건에서 이 건물에 불이 났을 때 ${damage(mode)} 가능성은 ${pct(r.probability)}입니다. 과거 건축물 화재 평균 ${pct(base)}의 ${r.ratio.toFixed(1)}배입니다.`;
  }

  function bars(p) {
    $("ic-bars").innerHTML = Scores.TARGETS.map(t => {
      const r = resultOf(p, t), range = basis === "now" && r && r.high - r.low >= 1;
      const track = r ? `<i class="fill" style="width:${r.score}%;background:${ramp(t)[r.grade]}"></i>` + (range ? `<i class="range" style="left:${r.low}%;width:${r.high - r.low}%"></i>` : "") : "";
      return `<button type="button" class="bar${t === mode ? " on" : ""}" data-pick="${t}"><span>${NAMES[t]}</span><span class="track">${track}</span><b>${r ? basis === "now" ? points(r.score) : topShare(r.score) : "—"}</b><small>${r ? basis === "now" ? pct(r.probability) : count(r.count) + "건" : ""}</small></button>`;
    }).join("");
    $("ic-bars").querySelectorAll("[data-pick]").forEach(b => {b.onclick = () => setMode(b.dataset.pick);});
  }

  /** 발생률 × 피해율을 풀어서 보여 준다. */
  function yearBox(p) {
    const a = p.annual, y = yearOf(p);
    if (!a || !score) {$("ic-year").innerHTML = `<p class="muted-note">${p.static_basket.length ? "주소의 시도를 확인하지 못해 계산하지 못했습니다." : "확인된 건물 속성이 없어 계산하지 못했습니다."}</p>`; return;}
    const mean = score.annual.mean, times = (v, usual) => `전국 평균의 ${(v / usual).toFixed(1)}배`;
    const now = rates?.hourly?.[env.time]?.[env.season];
    $("ic-year").innerHTML = `<div class="year-steps">
        <div><small>① 1만 동당 화재</small><b>${count(a.fires)}건</b><small>${times(a.fires, mean.fires)}</small></div><span>×</span>
        <div><small>② ${esc(damage(mode, true))} 비율</small><b>${pct(y.share)}</b><small>시간·날씨 평균</small></div><span>=</span>
        <div class="on"><small>1만 동당 해마다</small><b>${count(y.count)}건</b><small>전국 ${topShare(y.score)}</small></div>
      </div>
      <p class="year-parts">① 전국의 ${esc(a.parts[0][0])} 건물 ${count(a.parts[0][1])}건 × ${[a.parts[1], ...a.looks].map(([name, v]) => `${esc(name)} ${v.toFixed(v < 2 ? 2 : 1)}배`).join(" × ")}</p>
      <p class="muted-note">①은 2020–2025년 화재 수를 건축물대장에서 한 동씩 센 건물 수로 나눠 구했습니다. 배수는 나머지 조건이 같은 건물과 견준 것입니다.${a.unknown.length ? ` ${a.unknown.join("·")} 자료가 없어 나머지 조건이 같은 건물의 평균을 썼습니다.` : ""} ②는 대장에 이어진 과거 화재의 실제 비율에 맞춘 값입니다.${p.demo ? " 가상 건물이라 세종에 있다고 보고 계산했습니다." : ""} 이 건물 한 동의 확률이 아니라 조건이 같은 건물들의 평균이며, 관리 상태나 소방시설은 들어 있지 않습니다.${now ? ` 지금 시간대·계절에는 건축물 화재가 한 시간에 평균의 ${now.toFixed(1)}배로 납니다.` : ""}</p>`;
  }

  /** 상세 점수: 어떤 조건이 점수를 올리고 내렸나. */
  function detail(p, r) {
    if (!r) {$("ic-score-detail").innerHTML = `<p class="muted-note">확인된 속성이 없습니다.</p>`; return;}
    const list = Scores.contributions(score, mode, p.static_basket, env), top = Math.max(...list.map(c => Math.abs(c.change)), 1e-9);
    $("ic-score-detail").innerHTML = `<div class="sd-head"><span>${basis === "year" ? "불이 났을 때의 " : ""}${NAMES[mode]} 점수를 올리고 내린 조건</span><strong>${points(r.score, 1)} / 100</strong></div>` + list.map(c => {
      const w = 50 * Math.abs(c.change) / top;
      return `<div class="why"><span>${c.name} <b>${esc(c.values.join(", "))}</b></span><span class="axis"><i style="${c.change >= 0 ? "left:50%" : `left:${50 - w}%`};width:${w}%;background:${c.change >= 0 ? "#dc2626" : "#64748b"}"></i></span><span class="num">${change(c.change)}</span></div>`;
    }).join("") + `<p class="muted-note">그 조건을 몰랐을 때와 견준 예측 비율의 차이입니다. 조건끼리 겹치므로 더해도 전체와 같지 않고, 원인이라는 뜻도 아닙니다. 점수는 과거 건축물 화재의 몇 %보다 예측이 높은지를 뜻하고, 20점씩 다섯 등급으로 나눴습니다. 배점이나 가중치를 사람이 정하지 않았습니다.</p>`;
  }
  function openDetail(open = $("ic-score-detail").classList.contains("hidden")) {
    show("ic-score-detail", open);
    text("btn-toggle-score-detail", open ? "상세 점수 닫기" : "상세 점수 보기");
    $("btn-toggle-score-detail").setAttribute("aria-expanded", open);
  }

  // ───── 모르는 속성 채우기 ─────
  // 여러 번에 나눠 넣어도 늘 대장의 값(before)에서 다시 계산한다. 그래야 먼저 넣은 값이 빠지지 않는다.
  function applyEdit(p, d) {
    p.before ??= {static_basket: p.static_basket, annual: p.annual, official: p.official};
    Object.assign(p, {static_basket: d.static_basket, annual: d.annual, official: d.official, edited: d.filled, given: d.given});
  }
  function fillBox(p, r) {
    const unknown = Scores.missing(p.static_basket);
    show("ic-fill", unknown.length > 0 || !!p.edited);
    const mine = p.edited ? `<p>직접 넣은 값: <b>${p.edited.join("·")}</b>. 건축물대장의 값이 아니고 창을 닫으면 사라집니다. <button type="button" class="link-btn" id="btn-undo">되돌리기</button></p>` : "";
    const field = name => {
      const [key, label] = FIELDS[name];
      return `<label>${label} ${choices[key] ? `<select data-fill="${key}"><option value="">모름</option>${choices[key].map(c => `<option>${esc(c)}</option>`).join("")}</select>` : `<input data-fill="${key}" type="number" min="1" step="1" placeholder="모름">`}</label>`;
    };
    const effect = !r ? "" : basis === "now" ? ` 이 값에 따라 점수가 ${points(r.low)}–${points(r.high)}점일 수 있습니다.` : " 나머지 조건이 같은 건물들의 평균으로 계산했습니다.";
    $("ic-fill").innerHTML = mine + (unknown.length ? `<p>대장에서 확인하지 못한 속성: <b>${unknown.join("·")}</b>.${effect}</p>
      <details><summary>아는 값을 넣어 다시 계산</summary><div class="fill-form">${unknown.map(field).join("")}<button type="button" class="btn-primary" id="btn-fill">다시 계산</button></div><p class="muted-note" id="fill-note"></p></details>` : "");
    if (p.edited) $("btn-undo").onclick = () => {Object.assign(p, p.before, {before: null, edited: null, given: null}); edits.delete(p.id); shown?.setStyle(f => buildingStyle(f)); status(); select(p);};
    if (!unknown.length) return;
    $("btn-fill").onclick = () => {
      const given = {};
      $("ic-fill").querySelectorAll("[data-fill]").forEach(e => {if (e.value) given[e.dataset.fill] = e.type === "number" ? Number(e.value) : e.value;});
      if (!Object.keys(given).length) return text("fill-note", "값을 하나 이상 넣으세요.");
      const ledger = Object.fromEntries(["static_basket", "use_class", "use_name", "sido", "floors", "total_area_m2", "built_year"].map(k => [k, p.before?.[k] ?? p[k]])), all = {...p.given, ...given};
      request("fill", "/api/attributes", {...ledger, given: all}, d => {
        d.given = all;
        edits.set(p.id, d);
        applyEdit(p, d);
        shown?.setStyle(f => buildingStyle(f));
        status();
        if (selected === p) select(p);
      }, err => text("fill-note", err));
    };
  }

  function ruleCards(r) {
    const found = r ? Scores.rulesFor(rules.pairs, mode, r.items) : [];
    // 두 조건이 함께라서 위험한지, 한 조건만으로도 위험한지 견줄 수 있게 조건 하나일 때의 비율을 붙인다
    const alone = rule => rule["alone_" + mode].map((v, k) => v == null ? "" : `${esc(short(rule.items[k]))}만 맞으면 ${pct(v)}`).filter(Boolean).join(", ");
    const card = (rule, i) => `<div class="pcy-rule-card" id="rule-R${i + 1}">
      <div class="pcy-rule-top"><div class="pcy-tags"><b>R${i + 1}</b>${rule.items.map(x => `<span class="pcy-tag">${esc(x)}</span>`).join("")}</div><span class="pcy-lift-badge">평균의 ${rule["lift_" + mode].toFixed(1)}배</span></div>
      <div class="pcy-stats-line">소방청 ${fmt(rule["n_" + mode])}건 중 ${fmt(rule["count_" + mode])}건 (<b>${pct(rule["rate_" + mode])}</b>) · ${alone(rule)}<br>${rule["above_each_" + mode] ? "두 조건이 함께일 때 더 잦습니다." : "조건 하나일 때와의 차이는 뚜렷하지 않습니다."} 발화: <b>${esc(rule.top_cause)}</b></div></div>`;
    $("ic-rules").innerHTML = found.slice(0, 3).map(card).join("") + (found.length > 3 ? `<details><summary>나머지 ${found.length - 3}개</summary>${found.slice(3).map((x, i) => card(x, i + 3)).join("")}</details>` : "") ||
      `<p class="muted-note">지금 조건에서 본페로니 검정을 통과한 ${NAMES[mode]} 규칙이 발동하지 않았습니다. 안전하다는 뜻은 아닙니다.</p>`;
  }

  function official(list) {
    const cls = {"해당": "yes", "해당 없음": "no", "확인 불가": "unknown"};
    $("ic-official").innerHTML = (list || []).map(o => `<div class="official"><span class="state ${cls[o.state]}">${o.state}</span><span><b>${esc(o.name)}</b><small>${esc(o.reason)} · ${esc(o.basis)}</small></span></div>`).join("") +
      `<p class="muted-note">층수·면적·용도만 대조했습니다. 안전등급이 아니며, 실제 지정이나 설치 여부는 관할 소방서와 건축물대장에서 확인하세요.</p>`;
  }

  function facts(p) {
    const rows = [
      ["주용도", p.usage && p.usage + (p.usage_detail ? ` (${p.usage_detail})` : "") + (p.usage_conflict ? `. 건축HUB의 용도(${p.usage_conflict})와 달라 확인이 필요합니다` : "")], ["주구조", p.structure], ["지붕", p.roof], ["지상층수", p.floors && p.floors + "층"],
      ["연면적", p.total_area_m2 && fmt(p.total_area_m2) + "㎡"], ["사용승인", p.built_year && `${p.built_year}년 (${p.age}년 경과)`], ["대장 연결", p.ledger || "연결된 건축HUB 대장 없음"],
      ["20m 안 건물", fmt(p.neighbor_count_20m) + "동"], ["가까운 소방서", p.nearest_fire_station && `${p.nearest_fire_station}, 직선 ${fmt(p.dist_fire_station_m)}m`],
      ["불을 쓰는 업소", p.fire_poi_count == null ? null : p.fire_poi_count ? `${p.fire_poi_types.join(", ")} (검색된 주소 기준)` : "검색되지 않음"]
    ];
    $("ic-list").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v ?? "미확인")}</dd>`).join("") + `<dt></dt><dd class="muted-note">사용승인 연대는 ‘1년 동안’의 위험에만 들어갑니다. 주변 건물·소방서·업소는 화재 기록에 값이 없어 효과를 확인할 수 없었고, 점수에 넣지 않습니다.</dd>`;
    route.clearLayers();
    if (p.nearest_fire_station && map.hasLayer(stationLayer)) {
      stationLayer.eachLayer(m => {
        if (m.options.title === p.nearest_fire_station && shown) {
          shown.eachLayer(l => {if (l.feature.properties === p) L.polyline([l.getBounds().getCenter(), m.getLatLng()], {color: "#dc2626", weight: 2, dashArray: "6 5", interactive: false}).addTo(route);});
        }
      });
    }
  }

  // ───────────── 비슷한 과거 화재 ─────────────
  function findCases(p) {
    clearTimeout(caseTimer);
    cancel("ai");  // 체크리스트는 사례 번호를 근거로 드니, 사례를 다시 찾으면 체크리스트도 다시 만들어야 한다
    aiReady(false);
    if (!p.static_basket.length) {text("ic-cases", "확인된 건물 속성이 없어 찾지 않았습니다."); return;}
    const scope = $("scope").value, exact = $("exact").checked;
    request("cases", "/api/fires/similar", {static_basket: p.static_basket, env_items: Scores.envItems(env), address: p.demo ? "" : p.address, target: mode, scope, exact, top_k: 3}, d => {
      const here = d.regional, s = d.stats, use = esc(d.purpose_label || "모든 용도");
      cases = [...here.cases, ...d.similar_cases];
      peers = d.peers;
      const card = (c, i) => `<div class="lsh-case-card" id="case-C${i + 1}">
        <div class="lsh-case-top"><span class="lsh-sim-badge">C${i + 1} · 유사도 ${Math.round(100 * c.jaccard)}%</span><span class="lsh-dmg-badge">${esc(c.property_display)}</span></div>
        <div class="lsh-case-title">${esc(c.date)} · ${esc(c.region)}${c.center ? ` (${esc(c.center)})` : ""}</div>
        <div class="lsh-case-meta">${esc(c.place)} · ${esc(c.structure)}<br>원인: <b>${esc(c.cause)}</b> · 확산: ${esc(c.spread)}${c.reach ? `, ${esc(c.reach)}` : ""} · <b class="${c.has_casualty ? "cas-count" : ""}">${esc(c.casualties)}</b><br>조건 ${c.conditions_total}개 중 ${c.conditions_matched}개 일치 · 소실 ${fmt(c.burnt_area)}㎡${c.minutes == null ? "" : ` · 접수에서 완진까지 ${fmt(c.minutes)}분`}</div></div>`;
      const counts = Scores.TARGETS.map(t => `${NAMES[t]} ${fmt(here.counts[t])}건`).join(", ");
      const banner = !here.region_label ? "" : here.total_fires
        ? `📍 <b>${esc(here.region_label)}</b> 내 같은 용도(${use}) 6개년 화재 <b>${fmt(here.total_fires)}건</b>. 이 가운데 피해가 컸던 화재: ${counts}.${here.top_cause ? ` 가장 많은 발화요인: <b>${esc(here.top_cause)}</b>` : ""}`
        : `📍 <b>${esc(here.region_label)}</b> 내 같은 용도(${use}) 6개년 화재 기록이 없습니다.`;
      $("ic-cases").innerHTML = (banner ? `<div class="lsh-region-banner">${banner}</div>` : "") + here.cases.map(card).join("") +
        `<div class="lsh-sub-title">전국 유사 화재</div>` + (d.similar_cases.map((c, i) => card(c, i + here.cases.length)).join("") || `<p class="muted-note">조건에 맞는 화재가 없습니다.</p>`) +
        (peers.n > d.similar_cases.length ? `<p class="muted-note peers">유사도 ${Math.round(100 * peers.least)}% 이상인 화재는 모두 ${fmt(peers.n)}건이고 위 사례는 그 일부입니다. ${fmt(peers.n)}건의 발화요인은 ${peers.causes.map(c => `${esc(c.cause)} ${peers.n < (score?.minMatch || 30) ? fmt(c.count) + "건" : pct(c.share, 0)}`).join(", ")}입니다.</p>` : "") +
        `<p class="muted-note">다른 건물의 화재입니다. 공개 자료에 번지가 없어 이 주소에 불이 난 적이 있는지는 알 수 없습니다. ${SCOPE_NOTES[scope] || ""} ${esc(s.method)}: ${fmt(s.indexed_fires)}건 가운데 ${fmt(s.compared_fires)}건을 비교했습니다 (${s.search_ms}ms).</p>`;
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
    text("btn-ai", "생성");
    $("ic-ai").innerHTML = `<p class="muted-note">${keys.solar ? "규칙과 유사 사례를 근거로 Solar AI가 예방 체크리스트를 씁니다. 주소와 건물 이름은 보내지 않고, 보낸 자료에 없는 숫자나 시설을 말한 답은 버립니다." : "UPSTAGE_API_KEY가 없습니다. 누르면 AI 대신 규칙과 사례로 만든 기본 체크리스트를 보여 줍니다."}</p>`;
  }
  function makeChecklist() {
    const p = selected, r = p && nowOf(p);
    if (!r) return;
    $("btn-ai").disabled = true;
    $("ic-ai").innerHTML = `<div class="ai-loading">체크리스트를 만드는 중입니다.</div>`;
    const found = Scores.rulesFor(rules.pairs, mode, r.items).slice(0, 3).map(x => ({items: x.items, total_fires: x["n_" + mode], count: x["count_" + mode], rate: x["rate_" + mode], lift: x["lift_" + mode], top_cause: x.top_cause}));
    const known = Object.fromEntries(["usage", "usage_detail", "structure", "roof", "floors", "total_area_m2", "built_year", "static_basket"].map(k => [k, p[k]]));
    const css = {"긴급": "urgent", "중요": "important", "권장": "normal"};
    request("ai", "/api/ai/checklist", {target: mode, building: known, result: {score: r.score, grade: r.grade}, environment: Scores.envItems(env), rules: found, cases: cases.slice(0, 4), peers}, d => {
      $("btn-ai").disabled = false;
      text("btn-ai", "다시 생성");
      const link = {B: "건물 정보", R: "규칙", C: "사례", S: "유사 화재"}, anchor = x => x === "B" ? "ic-list" : x === "S" ? "ic-cases" : (x[0] === "R" ? "rule-" : "case-") + x;
      $("ic-ai").innerHTML = `<div class="ai-summary">${esc(d.summary)}</div><div class="ai-check-list">` + d.items.map(i => `<label class="ai-check-item"><input type="checkbox"><span class="ai-check-content"><span class="ai-check-top"><span class="ai-prio-badge ${css[i.priority] || "normal"}">${esc(i.priority)}</span><strong>${esc(i.title)}</strong></span><span>${esc(i.detail)} <a href="#${esc(anchor(i.source))}">근거 ${link[i.source[0]]} ${/\d/.test(i.source) ? esc(i.source) : ""}</a></span></span></label>`).join("") +
        `</div><p class="muted-note">${d.source === "solar" ? `${esc(d.model)}이 썼고 근거 번호·숫자·용도·시설 단정을 검사했습니다. 그래도 사람이 확인해야 하며 법정 점검을 대신하지 않습니다.` : `기본 체크리스트입니다. AI 답을 쓰지 않은 이유: ${esc(d.reason)}`}</p>`;
    }, err => {$("btn-ai").disabled = false; $("ic-ai").innerHTML = `<div class="ai-error">${esc(err)}</div>`;});
  }

  // ───────────── 환경 시뮬레이터 ─────────────
  function controls() {
    $("slider-humidity").value = env.humidity;
    $("slider-wind").value = env.wind;
    text("val-humidity", env.humidity + "%");
    text("val-wind", env.wind + " m/s");
    text("env-hum-badge", Scores.humidity(env.humidity) || "습도 미상");
    document.querySelectorAll(".env-block .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.time === env.time || b.dataset.season === env.season));
    const now = `습도 ${env.humidity}% · 풍속 ${env.wind}m/s (${env.time.slice(4, 6)}·${env.season.slice(3)})`;
    text("weather-text", live && weather ? `실시간 기상: ${weather.temperature_c}℃ · ${now}` : (live && !demo ? "날씨를 받지 못해 예시 조건: " : live ? "예시 조건: " : "시뮬레이션 중: ") + now);
    $("weather-row").classList.toggle("sim-mode", !live);
    show("btn-reset-live", !live);
    text("env-note", (live && weather ? `날씨는 Open-Meteo의 ${weather.observed_at.slice(11, 16)} 값입니다. ` : "") + "조건을 바꾸면 ‘불이 났을 때’ 점수가 달라집니다. 시간대의 영향이 크고 습도·풍속의 영향은 작습니다. ‘1년 동안’은 시간·날씨를 모두 평균한 값이라 달라지지 않습니다.");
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
    live = false;
    env = {...env, ...next};
    refresh();
  }
  function loadWeather() {
    if (!live || demo) return;
    const c = map.getCenter();
    request("weather", `/api/weather?lat=${c.lat.toFixed(3)}&lon=${c.lng.toFixed(3)}`, null, w => {
      weather = w;
      const next = {time: w.time_item, season: w.season_item, humidity: w.humidity, wind: w.wind_ms};
      if (JSON.stringify(next) === JSON.stringify(env)) return controls();
      env = next;
      refresh();
    }, () => {weather = null; env = {...EXAMPLE}; refresh();});
  }
  function toggleEnv(open = $("env-panel").classList.contains("hidden")) {
    show("env-panel", open);
    $("btn-toggle-env").classList.toggle("active", open);
    $("btn-toggle-env").setAttribute("aria-expanded", open);
  }
  const press = (name, value) => document.querySelectorAll(`[data-${name}]`).forEach(b => {const on = b.dataset[name] === value; b.classList.toggle("active", on); b.setAttribute("aria-pressed", on);});
  function setMode(next) {
    mode = next;
    press("mode", mode);
    refresh();
  }
  function setBasis(next) {
    basis = next;
    press("basis", basis);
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
      if (!features.length) return text("status-text", "저장할 건물이 없습니다.");
      head = ["이름", "주소", "용도", "구조", "지붕", "지상층수", "연면적(㎡)", "사용승인", ...Scores.TARGETS.flatMap(t => [`${NAMES[t]} 점수`, `${NAMES[t]} 등급`, `${NAMES[t]} 예측비율`, `${NAMES[t]} 점수범위`]),
        "1년: 1만 동당 화재", ...Scores.TARGETS.flatMap(t => [`1년: 1만 동당 ${NAMES[t]}`, `1년: ${NAMES[t]} 전국 백분위`]), "확인 못 한 속성", "직접 넣은 속성", ...(features[0].properties.official || []).map(o => o.name), "조건"];
      rows = features.map(({properties: p}) => [p.name, p.address, p.usage, p.structure, p.roof, p.floors, p.total_area_m2, p.built_year,
        ...Scores.TARGETS.flatMap(t => {const r = nowOf(p, t); return r ? [points(r.score, 1), r.grade, r.probability.toFixed(4), `${points(r.low, 1)}~${points(r.high, 1)}`] : ["", "자료 부족", "", ""];}),
        p.annual?.fires, ...Scores.TARGETS.flatMap(t => p.annual ? [p.annual[t].count, points(p.annual[t].score, 1)] : ["", ""]),
        Scores.missing(p.static_basket).join("·"), (p.edited || []).join("·"), ...(p.official || []).map(o => o.state), $("weather-text").textContent]);
    } else {
      if (!stats) return text("status-text", "저장할 구역 통계가 없습니다.");
      const town = lv === "emd";
      head = [LEVEL_NAMES[lv], `건축물 화재(${(town ? stats.emd : stats).years.join("–")})`, "건물 수(2026년 11월)", "건물 1만 동당 연간 화재", ...(town ? [] : ["연면적 100만㎡당 연간 화재", "인구 10만 명당 연간 화재"]), "30년 이상 건물 비율",
        ...Scores.TARGETS.flatMap(t => [`${NAMES[t]} 건수`, `${NAMES[t]} 비율`, `${NAMES[t]} 95% 구간`, `${NAMES[t]} 조건으로 예상`, `건물 1만 동당 연간 ${NAMES[t]}`, ...(town ? [`${NAMES[t]} 비율(칠한 값)`, `1만 동당 연간 ${NAMES[t]}(칠한 값)`] : [])])];
      const all = town ? stats.emd.rows.map(r => [`${r.sgg} ${r.name}`, r]) : Object.entries(stats[lv].rows);
      rows = all.map(([name, r]) => [name, r.fires, r.homes, r.year.fires, ...(town ? [] : [r.per_million, r.per_100k]), r.old_share,
        ...Scores.TARGETS.flatMap(t => [r[t].hits, r[t].rate, r[t].ci95.join("~"), r[t].expected, r.year[t], ...(town ? [r.shown.now[t], r.shown.year[t]] : [])])]);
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
    $("btn-toggle-score-detail").onclick = () => openDetail();
    $("btn-reset-live").onclick = () => {live = true; weather = null; env = {...EXAMPLE}; refresh(); loadWeather();};
    document.querySelectorAll(".seg-btn, .preset-btn").forEach(b => {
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
      if (name === "building" && demo) map.setView(demo.center, 18); else map.setZoom(zoom);
    };});
    $("btn-toggle-stations").onclick = e => {
      const on = !map.hasLayer(stationLayer);
      if (on) stationLayer.addTo(map); else {stationLayer.remove(); route.clearLayers();}
      e.currentTarget.classList.toggle("active", on);
      e.currentTarget.setAttribute("aria-pressed", on);
    };
    $("btn-csv").onclick = saveCsv;
    $("btn-legend").onclick = e => e.currentTarget.setAttribute("aria-expanded", $("map-legend").classList.toggle("open"));  // 좁은 화면에서만 보이는 단추
    $("btn-open-report").onclick = () => window.open("report_lsh.html", "_blank", "noopener");
    $("btn-print").onclick = () => {openDetail(true); window.print();};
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
    press("basis", basis);
    setMode("prop");
    ready = true;
    if (demo) map.setView(demo.center, matchMedia("(max-width: 900px)").matches ? 17 : 18, {animate: false}); else map.setView([37.5665, 126.978], 16, {animate: false});
    refreshMap();
    loadWeather();
    release();
  }
  start();
})();
