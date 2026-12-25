(() => {
  "use strict";
  const S = window.FireScoring;

  const START = [37.5665, 126.978];
  const BUILDING_ZOOM = 16;
  const MAX_CACHE = 40;
  const WEATHER_REFRESH_MS = 10 * 60 * 1000;
  const UNKNOWN_COLOR = "#94a3b8";

  // 등급 경계는 여기서 정하지 않는다. 규칙·트리 JSON에 계산되어 들어 있다.
  const MODES = {
    property: {
      target: "prop",
      button: "🔥 재산피해",
      title: "🔥 대형 재산피해 위험 순위",
      damage: "대형 재산피해",
      colors: { A: "#ef4444", B: "#f97316", C: "#eab308", D: "#38bdf8", E: "#22c55e" },
      labels: { A: "위험(A)", B: "경고(B)", C: "주의(C)", D: "보통(D)", E: "낮음(E)" },
    },
    casualty: {
      target: "cas",
      button: "🚑 인명피해",
      title: "🚑 인명피해 위험 순위",
      damage: "인명피해",
      colors: { A: "#581c87", B: "#9333ea", C: "#c084fc", D: "#ddd6fe", E: "#f5f3ff" },
      labels: { A: "매우높음(A)", B: "높음(B)", C: "보통(C)", D: "낮음(D)", E: "매우낮음(E)" },
    },
  };
  const DARK_TEXT = new Set(["#c084fc", "#ddd6fe", "#f5f3ff"]);

  const koreaNow = () => new Date(Date.now() + 9 * 3600 * 1000);
  const state = {
    rules: null,
    rulesMeta: null,
    tree: null,
    mode: "property",
    env: { timeItem: S.timeItem(koreaNow().getUTCHours()), seasonItem: S.seasonItem(koreaNow().getUTCMonth() + 1), humidity: null, wind: null },
    live: true, // false면 사용자가 조건을 직접 정한 상태
    weather: null, // 마지막으로 받은 실시간 기상
    weatherAt: null,
    features: [],
    meta: {},
    selected: null,
    layers: new Map(),
    views: new Map(),
    similar: new Map(),
    checklists: new Map(),
    showStations: true,
    similarToken: 0,
    checklistPending: null,
  };

  const $ = (id) => document.getElementById(id);
  const el = {
    input: $("search-input"), search: $("btn-search"), results: $("search-results"),
    weatherText: $("weather-text"), live: $("btn-reset-live"), envToggle: $("btn-toggle-env"), envPanel: $("env-panel"), humBadge: $("env-hum-badge"),
    hum: $("slider-humidity"), wind: $("slider-wind"), humVal: $("val-humidity"), windVal: $("val-wind"),
    report: $("btn-open-report"), mode: $("btn-toggle-risk-mode"), stations: $("btn-toggle-stations"),
    status: $("status-text"), notice: $("notice"), zoomHint: $("zoom-hint"), legend: $("map-legend"),
    card: $("info-card"), close: $("btn-close-info"), sub: $("ic-sub"), grade: $("ic-grade"), name: $("ic-name"), addr: $("ic-addr"), summary: $("ic-summary"),
    scoreBox: $("ic-score-box"), score: $("ic-score"), detailToggle: $("btn-toggle-score-detail"), detail: $("ic-score-detail"), coverage: $("ic-coverage"),
    casualty: $("ic-casualty-section"), casualtyBox: $("ic-casualty-box"), poi: $("ic-poi-section"), poiBox: $("ic-poi-box"),
    rules: $("ic-pcy-rules"), similar: $("ic-lsh-box"), aiButton: $("btn-gen-ai-checklist"), ai: $("ic-ai-result"), list: $("ic-list"),
  };

  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const num = (v) => Number(v).toLocaleString();
  const pct = (v, digits = 1) => `${(v * 100).toFixed(digits)}%`;
  const short = (item) => item.split(":").pop();
  const mode = () => MODES[state.mode];

  async function getJson(url, options) {
    const resp = await fetch(url, options);
    let data = null;
    try {
      data = await resp.json();
    } catch {
      /* 아래에서 상태 코드로 알린다 */
    }
    if (!resp.ok || !data) throw new Error(data?.error || `서버 응답 오류 (HTTP ${resp.status})`);
    return data;
  }
  const postJson = (url, body) => getJson(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  function remember(cache, key, value) {
    cache.delete(key);
    cache.set(key, value);
    if (cache.size > MAX_CACHE) cache.delete(cache.keys().next().value);
  }

  // ───── 지도 ─────
  const renderer = L.canvas({ padding: 0.5 });
  const map = L.map("map", { center: START, zoom: BUILDING_ZOOM, minZoom: 7, maxZoom: 19, preferCanvas: true, renderer });
  L.tileLayer("/api/vworld/wmts/Base/{z}/{y}/{x}", { attribution: "&copy; 국토교통부 브이월드(V-World)", maxZoom: 19 }).addTo(map);
  const buildingGroup = L.layerGroup().addTo(map);
  const stationGroup = L.layerGroup().addTo(map);

  // ───── 점수 ─────
  const envItems = () => S.environmentItems(state.env);

  /** 건물 하나의 결과. 확인된 건물 속성이 하나도 없으면 낮은 점수가 아니라 null(판정 불가). */
  function evaluate(p) {
    if (!p.static_basket.length || !state.rules || !state.tree) return null;
    const items = [...p.static_basket, ...envItems()];
    if (state.mode === "property") return S.propertyScore(items, state.rules);
    const area = S.areaItem(p.total_area_m2);
    return {
      ...S.casualtyLeaf(area ? [...items, area] : items, state.tree.tree),
      matched: S.matchedRules(items, state.rules, "cas"),
    };
  }

  const color = (ev) => (ev ? mode().colors[ev.grade] : UNKNOWN_COLOR);
  const label = (ev) => (ev ? mode().labels[ev.grade] : "자료 부족");
  const missing = (p) => Object.entries(p.known).filter(([, ok]) => !ok).map(([k]) => k);

  function style(feature, hover = false) {
    const ev = evaluate(feature.properties);
    const selected = state.selected?.properties.id === feature.properties.id;
    const strong = selected || hover;
    return {
      color: selected ? "#0f172a" : hover ? "#ffffff" : "#1e293b",
      weight: selected ? 3 : hover ? 2 : 0.7,
      opacity: strong ? 1 : 0.6,
      fillColor: color(ev),
      fillOpacity: strong ? 0.92 : ev ? 0.72 : 0.3,
    };
  }

  function tooltip(p) {
    const ev = evaluate(p);
    const head = ev ? `${esc(mode().damage)} ${ev.score.toFixed(0)}점 · ${label(ev)}` : "확인된 건물 속성이 없어 판정할 수 없습니다";
    return `<strong>${esc(p.name)}</strong><br/>${head}<br/>${esc(p.usage || "용도 미확인")} · ${p.floors ? `${p.floors}층` : "층수 미확인"}`;
  }

  function summary(p, ev) {
    if (!ev) return "건축물대장에서 용도·구조·지붕·층수를 하나도 확인하지 못해 위험 순위를 매기지 않았습니다.";
    if (state.mode === "casualty") {
      return `비슷한 조건의 과거 화재에서 사상자가 나온 비율은 ${pct(ev.rate)}로, 전체 평균의 ${ev.lift.toFixed(2)}배입니다.`;
    }
    if (!ev.matched.length) return "지금 조건에서는 대형 재산피해와 유의하게 이어진 과거 패턴에 걸리지 않습니다.";
    const top = ev.matched[0];
    return `'${top.items.map(short).join(" + ")}' 조건의 과거 화재는 대형 재산피해 비율이 평균의 ${top.lift_prop.toFixed(2)}배였습니다.`;
  }

  // ───── 정보 카드 ─────
  function detailHtml(p, ev) {
    if (!ev) return "";
    const facts =
      `<div class="sd-sub">참고 정보(점수에 넣지 않음): ${p.built_year ? `사용승인 ${p.built_year}년(${p.age}년 경과)` : "사용승인일 미확인"} · ` +
      `20m 안 다른 건물 ${p.neighbor_count_20m}동 · 불을 쓰는 업소 ${p.fire_poi_count}곳</div>`;
    let how;
    if (state.mode === "casualty") {
      how =
        `결정 트리에서 같은 잎에 든 과거 화재 <strong>${num(ev.n)}건</strong> 중 <strong>${num(ev.pos)}건</strong>(${pct(ev.rate)})에서 사상자가 나왔습니다. ` +
        `과거 건축물 화재의 <strong>${ev.score.toFixed(1)}%</strong>는 이보다 비율이 낮은 잎에 있습니다. 이 백분위가 점수입니다.`;
    } else if (!ev.matched.length) {
      how = `검정을 통과한 대형 재산피해 규칙에 걸리지 않아 <strong>0점</strong>입니다. 과거 건축물 화재의 ${pct(state.rulesMeta.score.unmatched_share)}가 여기에 해당합니다.`;
    } else {
      const r = ev.matched[0];
      how =
        `걸린 규칙 ${ev.matched.length}개 중 향상도가 가장 큰 ${r.items.map((i) => `<code>${esc(i)}</code>`).join(" + ")} 기준입니다. ` +
        `과거 ${num(r.total_fires)}건 중 ${num(r.count_prop)}건(${pct(r.rate_prop)})이 대형 재산피해로, 평균의 <strong>${r.lift_prop.toFixed(2)}배</strong>입니다. ` +
        `과거 건축물 화재의 <strong>${ev.score.toFixed(1)}%</strong>는 이보다 향상도가 낮습니다. 이 백분위가 점수입니다.`;
    }
    return `<div class="sd-block"><div class="sd-head"><span>점수가 나온 이유</span><strong>${ev.score.toFixed(1)} / 100</strong></div><div class="sd-pcy-reason">${how}</div>${facts}</div>`;
  }

  function rulesHtml(ev) {
    const t = mode().target;
    // 두 조건이 함께라서 위험한지, 한 조건만으로도 위험한지 견줄 수 있게 조건 하나일 때의 비율을 붙인다
    const alone = (r) => r[`alone_${t}`].map((v, k) => (v === null ? "" : `${esc(short(r.items[k]))}만 맞으면 ${pct(v)}`)).filter(Boolean).join(", ");
    if (!ev?.matched.length) return `<p class="muted-note">지금 조건에서 ${mode().damage} 검정을 통과한 규칙에 걸리지 않습니다.</p>`;
    return ev.matched
      .slice(0, 3)
      .map(
        (r) => `
        <div class="pcy-rule-card">
          <div class="pcy-rule-top">
            <div class="pcy-tags">${r.items.map((i) => `<span class="pcy-tag">${esc(i)}</span>`).join("")}</div>
            <span class="pcy-lift-badge">평균의 ${r[`lift_${t}`].toFixed(2)}배</span>
          </div>
          <div class="pcy-stats-line">과거 화재 ${num(r.total_fires)}건 중 ${mode().damage} <strong>${num(r[`count_${t}`])}건</strong> (${pct(r[`rate_${t}`])})<br/>
          ${alone(r)}<br/>
          가장 많은 발화요인: <strong>${esc(r.top_cause)}</strong></div>
        </div>`
      )
      .join("");
  }

  function casualtyHtml(ev) {
    if (!ev) return '<p class="muted-note">확인된 건물 속성이 없습니다.</p>';
    const c = color(ev);
    return `
      <div class="cas-head">
        <div><strong>${pct(ev.rate)}</strong> <span class="cas-sub">과거 인명피해 비율 (전체 평균 ${pct(state.tree.base_rate)})</span></div>
        <span class="cas-badge" style="background:${c};color:${DARK_TEXT.has(c) ? "#3b0764" : "#fff"}">평균의 ${ev.lift.toFixed(2)}배</span>
      </div>
      <div class="cas-meta">같은 잎의 과거 화재 ${num(ev.n)}건 중 ${num(ev.pos)}건</div>
      <div class="cas-path">${ev.path.map((s) => `<span class="cas-step">${s.yes ? "" : "아님: "}${esc(s.item)}</span>`).join("")}</div>`;
  }

  function showCard(feature) {
    const previous = state.selected;
    state.selected = feature;
    if (previous) state.layers.get(previous.properties.id)?.setStyle(style(previous));
    state.layers.get(feature.properties.id)?.setStyle(style(feature));

    const p = feature.properties;
    const ev = evaluate(p);
    const c = color(ev);
    el.sub.textContent = p.subdistrict || "-";
    el.grade.textContent = label(ev);
    el.grade.style.background = c;
    el.grade.style.color = DARK_TEXT.has(c) ? "#3b0764" : "";
    el.name.textContent = p.name;
    el.addr.textContent = p.address;
    el.summary.textContent = summary(p, ev);
    el.score.textContent = ev ? ev.score.toFixed(0) : "–";
    el.score.style.color = el.scoreBox.style.borderColor = DARK_TEXT.has(c) ? "#7e22ce" : c;

    const gaps = missing(p);
    el.coverage.textContent = gaps.length ? `건물 속성 4가지 중 ${4 - gaps.length}가지 확인 · 미확인: ${gaps.join(", ")} (미확인 속성의 규칙은 적용하지 못함)` : "건물 속성 4가지(용도·구조·지붕·층수) 모두 확인";
    el.coverage.classList.toggle("partial", gaps.length > 0);

    if (previous?.properties.id !== p.id) {
      setDetail(false);
      el.card.scrollTop = 0;
    }
    el.detailToggle.classList.toggle("hidden", !ev);
    el.detail.innerHTML = detailHtml(p, ev);
    el.casualty.classList.toggle("hidden", state.mode !== "casualty");
    if (state.mode === "casualty") el.casualtyBox.innerHTML = casualtyHtml(ev);
    el.poi.classList.toggle("hidden", !p.fire_poi_count);
    el.poiBox.innerHTML = `<div class="poi-head"><span>주소나 위치가 이 건물과 일치한 업소 ${p.fire_poi_count}곳</span><span>참고 정보</span></div>
      <div class="poi-type-tags">${p.fire_poi_types.map((t) => `<span class="poi-tag">${esc(t)}</span>`).join("")}</div>`;
    el.rules.innerHTML = rulesHtml(ev);

    const rows = [
      ["주용도", p.usage ? p.usage + (p.known.용도 ? "" : " (화재 통계에 같은 분류 없음)") : "미확인"],
      ["세부 용도", p.usage_detail || "미확인"],
      ["주구조", p.structure || "미확인"],
      ["지붕", p.roof || "미확인"],
      ["사용승인", p.built_year ? `${p.built_year}년 (${p.age}년 경과)` : "미확인"],
      ["지상층수", p.floors ? `${p.floors}층` : "미확인"],
      ["연면적", p.total_area_m2 ? `${num(Math.round(p.total_area_m2))}㎡` : "미확인"],
      ["도형 면적", `${num(Math.round(p.footprint_area_m2))}㎡`],
      ["20m 안 다른 건물", `${p.neighbor_count_20m}동`],
      ["가까운 소방서·센터", p.nearest_fire_station ? `${p.nearest_fire_station} (직선 ${p.dist_fire_station_m >= 1000 ? `${(p.dist_fire_station_m / 1000).toFixed(1)}km` : `${p.dist_fire_station_m}m`})` : "확인된 곳 없음"],
    ];
    el.list.innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
    el.card.classList.remove("hidden");
    loadSimilar(p);
    syncChecklist(p, ev);
  }

  function closeCard() {
    const previous = state.selected;
    state.selected = null;
    state.similarToken += 1;
    if (previous) state.layers.get(previous.properties.id)?.setStyle(style(previous));
    el.card.classList.add("hidden");
  }

  function setDetail(open) {
    el.detail.classList.toggle("hidden", !open);
    el.detailToggle.textContent = open ? "계산 근거 닫기" : "계산 근거 보기";
    el.detailToggle.classList.toggle("active", open);
  }

  // ───── 비슷한 화재 ─────
  const conditionKey = (p) => [p.id, state.mode, ...envItems()].join("|");

  function caseHtml(c, regional) {
    return `
      <div class="lsh-case-card ${regional ? "regional" : ""}">
        <div class="lsh-case-top">
          <span class="lsh-sim-badge ${regional ? "regional" : ""}">조건 ${c.conditions_total}개 중 ${c.conditions_matched}개 일치 · 유사도 ${Math.round(c.jaccard * 100)}%</span>
          <span class="lsh-dmg-badge">${esc(c.property_display)}</span>
        </div>
        <div class="lsh-case-title">${esc(c.date)} · ${esc(c.region)} (${esc(c.center || "출동 기관 미상")})</div>
        <div class="lsh-case-meta">${esc(c.place)} · ${esc(c.structure)}<br/>원인: <strong>${esc(c.cause)}</strong> · 확산: ${esc(c.spread)} · ${c.has_casualty ? `<strong class="cas-count">${esc(c.casualties)}</strong>` : esc(c.casualties)}</div>
      </div>`;
  }

  function similarHtml(d) {
    const use = d.purpose_label ? `같은 용도(${esc(d.purpose_label)})` : "모든 용도(용도 미확인)";
    const what = state.mode === "casualty" ? "사상자가 나온 화재" : "대형 재산피해 화재";
    const r = d.regional;
    const banner = !r.region_label
      ? "주소의 시군구를 확인하지 못해 지역 이력을 보여 드리지 못합니다."
      : r.total_fires
        ? `<strong>${esc(r.region_label)}</strong> ${use} 2020–2025년 화재 <strong>${num(r.total_fires)}건</strong> (대형 재산피해 또는 인명피해 ${num(r.severe_fires)}건)${r.top_cause ? ` · 가장 많은 원인: <strong>${esc(r.top_cause)}</strong>` : ""}`
        : `<strong>${esc(r.region_label)}</strong>에는 ${use} 화재 기록이 없습니다.`;
    const local = r.cases.length ? `<div class="lsh-sub-title">같은 지역에서 조건이 가장 비슷한 ${what}</div><div class="lsh-case-list">${r.cases.map((c) => caseHtml(c, true)).join("")}</div>` : "";
    const national = d.similar_cases.length
      ? `<div class="lsh-sub-title">전국에서 조건이 가장 비슷한 ${what}</div><div class="lsh-case-list">${d.similar_cases.map((c) => caseHtml(c, false)).join("")}</div>`
      : `<p class="muted-note">${use} 가운데 ${what} 기록이 없습니다.</p>`;
    const a = d.alike;
    const alike = a.n > d.similar_cases.length
      ? `<p class="muted-note">유사도 ${Math.round(a.least * 100)}% 이상인 ${what}는 모두 ${num(a.n)}건이고 위 사례는 그 일부입니다. ${num(a.n)}건의 발화요인은 ${a.causes.map((c) => `${esc(c.cause)} ${a.n < 30 ? `${num(c.count)}건` : pct(c.share, 0)}`).join(", ")}입니다.</p>`
      : "";
    return `<p class="muted-note">아래는 다른 건물에서 난 실제 화재이며, 이 건물의 화재 이력이 아닙니다.</p><div class="lsh-region-banner">📍 ${banner}</div>${local}${national}${alike}`;
  }

  async function loadSimilar(p) {
    const token = ++state.similarToken;
    if (!p.static_basket.length) {
      el.similar.innerHTML = '<p class="muted-note">확인된 건물 속성이 없어 비슷한 화재를 찾을 수 없습니다.</p>';
      return null;
    }
    const key = conditionKey(p);
    if (!state.similar.has(key)) {
      el.similar.innerHTML = '<div class="ai-loading">과거 건축물 화재에서 비슷한 사례를 찾는 중...</div>';
      try {
        const data = await postJson("/api/fires/similar", {
          static_basket: p.static_basket, env_items: envItems(), address: p.address, top_k: 3, prefer_casualty: state.mode === "casualty",
        });
        remember(state.similar, key, data);
      } catch (err) {
        if (token === state.similarToken) el.similar.innerHTML = `<div class="ai-error">비슷한 화재 조회 실패: ${esc(err.message)}</div>`;
        return null;
      }
    }
    const data = state.similar.get(key);
    if (token === state.similarToken) el.similar.innerHTML = similarHtml(data);
    return data;
  }

  // ───── Solar 체크리스트 ─────
  function checklistHtml(d) {
    const css = { 긴급: "urgent", 중요: "important", 권장: "normal" };
    return `
      ${d.summary ? `<div class="ai-summary">${esc(d.summary)}</div>` : ""}
      <div class="ai-check-list">${d.items
        .map(
          (it) => `
        <label class="ai-check-item"><input type="checkbox" /><div class="ai-check-content">
          <div class="ai-check-top"><span class="ai-prio-badge ${css[it.priority]}">${esc(it.priority)}</span><strong>${esc(it.title)}</strong></div>
          <p>${esc(it.detail)}</p></div></label>`
        )
        .join("")}</div>
      <div class="ai-model-meta">Upstage ${esc(d.model)}이 위 자료를 보고 쓴 안내입니다. 법정 점검을 대신하지 않습니다.</div>`;
  }

  function syncChecklist(p, ev) {
    const key = conditionKey(p);
    if (state.checklistPending === key) return; // 만드는 중이면 진행 표시를 그대로 둔다
    const saved = state.checklists.get(key);
    el.aiButton.disabled = !ev;
    el.aiButton.textContent = saved ? "다시 생성" : "체크리스트 생성";
    el.ai.innerHTML = saved ? checklistHtml(saved) : `<p class="muted-note">${ev ? "버튼을 누르면 위 건물 속성·규칙·실제 화재 사례를 근거로 Solar AI가 예방 체크리스트를 씁니다." : "확인된 건물 속성이 없어 만들 수 없습니다."}</p>`;
  }

  async function makeChecklist() {
    const p = state.selected?.properties;
    const ev = p && evaluate(p);
    if (!ev) return;
    const key = conditionKey(p);
    const t = mode().target;
    const showing = () => state.selected && conditionKey(state.selected.properties) === key;
    state.checklistPending = key;
    const payload = {
      building: p,
      evaluation: { mode: state.mode, score: ev.score, grade: label(ev) },
      environment: { items: envItems(), humidity: state.env.humidity, wind: state.env.wind },
      matched_rules: ev.matched.slice(0, 3).map((r) => ({ items: r.items, total_fires: r.total_fires, count: r[`count_${t}`], lift: r[`lift_${t}`], top_cause: r.top_cause })),
    };
    el.aiButton.disabled = true;
    el.aiButton.textContent = "생성 중...";
    el.ai.innerHTML = '<div class="ai-loading">Solar AI가 체크리스트를 쓰는 중입니다...</div>';
    try {
      const similar = state.similar.get(key) || (await loadSimilar(p));
      payload.similar_cases = [...(similar?.regional.cases || []), ...(similar?.similar_cases || [])].slice(0, 4);
      payload.alike = similar?.alike;
      const data = await postJson("/api/ai/checklist", payload);
      remember(state.checklists, key, data);
      if (showing()) {
        el.ai.innerHTML = checklistHtml(data);
        el.aiButton.textContent = "다시 생성";
      }
    } catch (err) {
      if (showing()) {
        el.ai.innerHTML = `<div class="ai-error">${esc(err.message)}</div>`;
        el.aiButton.textContent = "다시 시도";
      }
    }
    if (state.checklistPending === key) state.checklistPending = null;
    if (showing()) el.aiButton.disabled = false;
  }

  // ───── 건물 불러오기 ─────
  function clearBuildings() {
    closeCard();
    state.features = [];
    state.layers.clear();
    buildingGroup.clearLayers();
    stationGroup.clearLayers();
  }

  function setNotice(lines) {
    el.notice.textContent = lines.join(" ");
    el.notice.classList.toggle("hidden", !lines.length);
  }

  function hint(message) {
    el.zoomHint.textContent = message;
    el.zoomHint.classList.toggle("hidden", !message);
  }

  function updateStatus() {
    if (!state.features.length) {
      el.status.textContent = "이 화면에는 조회된 건물이 없습니다.";
      return;
    }
    const results = state.features.map((f) => evaluate(f.properties));
    const judged = results.filter(Boolean);
    const high = judged.filter((e) => e.grade === "A" || e.grade === "B").length;
    const names = mode().labels;
    el.status.textContent = `이 화면 ${num(results.length)}동 · ${names.A}·${names.B} ${num(high)}동 · 자료 부족 ${num(results.length - judged.length)}동`;
  }

  function restyle() {
    state.features.forEach((f) => {
      const layer = state.layers.get(f.properties.id);
      layer?.setStyle(style(f));
      layer?.setTooltipContent(tooltip(f.properties));
    });
    updateStatus();
    if (state.selected) showCard(state.selected);
  }

  function showDataset(data) {
    clearBuildings();
    state.meta = data.meta;
    if (data.too_many) {
      hint(data.message);
      el.status.textContent = data.message;
      setNotice([]);
      return;
    }
    hint("");
    setNotice(data.meta.notices || []);
    state.features = data.buildings.features;
    state.features.forEach((f) => {
      const layer = L.geoJSON(f, { renderer, style: () => style(f) }).getLayers()[0];
      layer.bindTooltip(tooltip(f.properties), { sticky: true, direction: "top", className: "bldg-tooltip", offset: [0, -6] });
      layer.on({ mouseover: () => layer.setStyle(style(f, true)), mouseout: () => layer.setStyle(style(f)), click: () => showCard(f) });
      state.layers.set(f.properties.id, layer);
      buildingGroup.addLayer(layer);
    });
    data.stations.forEach((s) => {
      L.marker([s.lat, s.lon], { icon: L.divIcon({ className: "station-pin", html: `🚒 ${esc(s.name)}`, iconSize: null }) })
        .bindPopup(`<strong>${esc(s.name)}</strong><br/>${esc(s.address)}`)
        .addTo(stationGroup);
    });
    updateStatus();
  }

  let request = null;
  async function loadBuildings() {
    request?.abort();
    if (map.getZoom() < BUILDING_ZOOM) {
      clearBuildings();
      setNotice([]);
      hint("지도를 확대하면 건물별 위험 순위를 볼 수 있습니다.");
      el.status.textContent = "지도를 확대해 주세요.";
      return;
    }
    const b = map.getBounds();
    const bbox = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((v) => v.toFixed(4)).join(",");
    if (state.views.has(bbox)) {
      showDataset(state.views.get(bbox));
      return;
    }
    request = new AbortController();
    const { signal } = request;
    el.status.textContent = "건물 자료를 불러오는 중...";
    try {
      const data = await getJson(`/api/vworld/buildings?bbox=${encodeURIComponent(bbox)}`, { signal });
      if (data.too_many || data.meta.building_hub !== "error") remember(state.views, bbox, data);
      showDataset(data);
    } catch (err) {
      if (signal.aborted) return;
      // 실패했을 때 이전 화면의 건물과 카드를 남겨 두면 지금 위치의 결과처럼 보인다.
      clearBuildings();
      setNotice([]);
      hint(`건물 자료를 불러오지 못했습니다. ${err.message}`);
      el.status.textContent = "건물 조회 실패";
    }
  }

  // ───── 검색 ─────
  async function search() {
    const q = el.input.value.trim();
    if (!q) return;
    const message = (text) => (el.results.innerHTML = `<div class="sr-item muted">${esc(text)}</div>`);
    el.results.classList.remove("hidden");
    message("검색 중...");
    try {
      const { items } = await getJson(`/api/vworld/search?q=${encodeURIComponent(q)}`);
      if (!items.length) {
        message("검색 결과가 없습니다.");
        return;
      }
      el.results.innerHTML = "";
      items.forEach((it) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "sr-item";
        button.innerHTML = `<strong>${esc(it.title)}</strong><span>${esc(it.address || it.category)}</span>`;
        button.addEventListener("click", () => {
          el.results.classList.add("hidden");
          clearBuildings(); // 이동하는 동안 이전 장소의 카드가 남지 않게 한다
          map.flyTo([it.lat, it.lon], 17, { duration: 0.7 });
        });
        el.results.appendChild(button);
      });
    } catch (err) {
      message(`검색하지 못했습니다. ${err.message}`);
    }
  }

  // ───── 날씨와 조건 ─────
  function syncEnvironment() {
    const { timeItem, seasonItem, humidity, wind } = state.env;
    const known = humidity !== null && wind !== null;
    el.humVal.textContent = humidity === null ? "모름" : `${humidity}%`;
    el.windVal.textContent = wind === null ? "모름" : `${wind.toFixed(1)} m/s`;
    if (known) {
      el.hum.value = humidity;
      el.wind.value = wind;
    }
    el.humBadge.textContent = envItems().slice(2).join(" · ") || "습도·풍속 조건 없음";
    document.querySelectorAll("#time-seg .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.time === timeItem));
    document.querySelectorAll("#season-seg .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.season === seasonItem));
    const when = `${short(timeItem)} · ${short(seasonItem)}`;
    const air = known ? `습도 ${humidity}% · 풍속 ${wind.toFixed(1)}m/s` : "습도·풍속 모름";
    el.live.classList.toggle("hidden", state.live);
    if (!state.live) el.weatherText.textContent = `직접 정한 조건: ${air} (${when})`;
    else if (state.weather) el.weatherText.textContent = `실시간 기상: ${state.weather.temperature_c.toFixed(1)}°C · ${air} (${when})`;
    else el.weatherText.textContent = `실시간 기상을 받지 못해 습도·풍속 조건 없이 계산합니다 (${when})`;
  }

  function applyLive() {
    state.live = true;
    const now = koreaNow();
    const w = state.weather;
    state.env = w
      ? { timeItem: w.time_item, seasonItem: w.season_item, humidity: w.humidity, wind: w.wind_ms }
      : { timeItem: S.timeItem(now.getUTCHours()), seasonItem: S.seasonItem(now.getUTCMonth() + 1), humidity: null, wind: null };
    document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
    syncEnvironment();
    restyle();
  }

  async function loadWeather(force = false) {
    const c = map.getCenter();
    const last = state.weatherAt;
    if (!force && last && Math.abs(c.lat - last.lat) < 0.02 && Math.abs(c.lng - last.lng) < 0.02) return;
    try {
      state.weather = await getJson(`/api/weather?lat=${c.lat.toFixed(4)}&lon=${c.lng.toFixed(4)}`);
      state.weatherAt = c;
    } catch {
      state.weather = null; // 다른 곳이나 예전 날씨를 지금 날씨처럼 보여 주지 않는다
      state.weatherAt = null;
    }
    if (state.live) applyLive();
  }

  function simulate(change) {
    state.live = false;
    // 날씨를 못 받은 상태에서 조건을 만지면 슬라이더에 보이는 값부터 시작한다.
    if (state.env.humidity === null) state.env.humidity = Number(el.hum.value);
    if (state.env.wind === null) state.env.wind = Number(el.wind.value);
    Object.assign(state.env, change);
    syncEnvironment();
    restyle();
  }

  // ───── 범례 ─────
  function renderLegend() {
    const m = mode();
    let ranges;
    if (state.mode === "property" && state.rules) {
      const lifts = {};
      state.rules.filter((r) => r.pass_prop).forEach((r) => (lifts[r.grade_prop] ||= []).push(r.lift_prop));
      const low = (g) => Math.min(...lifts[g]).toFixed(1);
      ranges = { A: `평균의 ${low("A")}배 이상`, B: `평균의 ${low("B")}배 이상`, C: `평균의 ${low("C")}배 이상`, D: `평균의 ${low("D")}배 이상`, E: "걸린 규칙 없음" };
    } else {
      ranges = { A: "상위 20%", B: "20–40%", C: "40–60%", D: "60–80%", E: "하위 20%" };
    }
    const row = (c, name, text) => `<div class="lg-row"><span class="lg-swatch" style="background:${c}"></span><strong>${esc(name)}</strong>&nbsp;${esc(text)}</div>`;
    el.legend.innerHTML =
      `<h4>${m.title}</h4>` +
      Object.keys(m.labels).map((g) => row(m.colors[g], m.labels[g], ranges[g])).join("") +
      row(UNKNOWN_COLOR, "자료 부족", "확인된 건물 속성 없음") +
      '<div class="lg-note">불이 났을 때 피해가 커질 가능성의 순위입니다. 불이 날 확률이 아닙니다.</div>';
  }

  function bind() {
    el.search.addEventListener("click", search);
    el.input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) {
        e.preventDefault();
        search();
      }
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#search-box")) el.results.classList.add("hidden");
    });
    el.envToggle.addEventListener("click", () => el.envToggle.classList.toggle("active", !el.envPanel.classList.toggle("hidden")));
    el.live.addEventListener("click", () => {
      applyLive();
      loadWeather(true);
    });
    const presets = document.querySelectorAll(".preset-btn");
    const manual = (change) => {
      presets.forEach((b) => b.classList.remove("active"));
      simulate(change);
    };
    document.querySelectorAll("#time-seg .seg-btn").forEach((b) => b.addEventListener("click", () => manual({ timeItem: b.dataset.time })));
    document.querySelectorAll("#season-seg .seg-btn").forEach((b) => b.addEventListener("click", () => manual({ seasonItem: b.dataset.season })));
    el.hum.addEventListener("input", () => manual({ humidity: Number(el.hum.value) }));
    el.wind.addEventListener("input", () => manual({ wind: Number(el.wind.value) }));
    presets.forEach((b) =>
      b.addEventListener("click", () => {
        manual({ timeItem: b.dataset.time, seasonItem: b.dataset.season, humidity: Number(b.dataset.humidity), wind: Number(b.dataset.wind) });
        b.classList.add("active");
      })
    );
    el.stations.addEventListener("click", () => {
      state.showStations = !state.showStations;
      el.stations.classList.toggle("active", state.showStations);
      if (state.showStations) stationGroup.addTo(map);
      else map.removeLayer(stationGroup);
    });
    el.close.addEventListener("click", closeCard);
    el.detailToggle.addEventListener("click", () => setDetail(el.detail.classList.contains("hidden")));
    el.aiButton.addEventListener("click", makeChecklist);
    el.report.addEventListener("click", () => window.open("/report_lsh.html", "_blank"));
    el.mode.addEventListener("click", () => {
      state.mode = state.mode === "property" ? "casualty" : "property";
      el.mode.textContent = mode().button;
      el.mode.classList.toggle("active", state.mode === "casualty");
      renderLegend();
      restyle();
    });
    let timer = null;
    map.on("moveend", () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        loadBuildings();
        loadWeather();
      }, 200);
    });
    setInterval(() => loadWeather(true), WEATHER_REFRESH_MS);
  }

  async function init() {
    bind();
    syncEnvironment();
    try {
      const [rules, tree] = await Promise.all([getJson("/data/pcy_bonferroni_rules.json"), getJson("/data/casualty_tree.json")]);
      state.rules = rules.rules;
      state.rulesMeta = rules.metadata;
      state.tree = tree;
    } catch (err) {
      hint(`분석 결과 파일을 읽지 못해 위험 순위를 표시할 수 없습니다. ${err.message}`);
      return;
    }
    renderLegend();
    await Promise.all([loadWeather(true), loadBuildings()]);
  }

  init();
})();
