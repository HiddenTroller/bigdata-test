(() => {
  "use strict";

  const DEFAULT_CENTER = [37.5665, 126.9780];
  const MAX_CACHE_SIZE = 40;

  const GRADE_COLORS = {
    "위험(A)": "#ef4444",
    "경고(B)": "#f97316",
    "주의(C)": "#eab308",
    "보통(D)": "#38bdf8",
    "안전(E)": "#22c55e",
  };

  // 인명피해 모드 전용 보라 계열 팔레트 (재산피해 모드의 빨강-초록 등급색과 구분)
  const CAS_LEVELS = [
    { min: 2.0, label: "인명 매우높음", color: "#581c87", opacity: 0.88 },
    { min: 1.5, label: "인명 높음", color: "#9333ea", opacity: 0.78 },
    { min: 1.0, label: "인명 보통", color: "#c084fc", opacity: 0.66 },
    { min: 0.6, label: "인명 낮음", color: "#e9d5ff", opacity: 0.56 },
    { min: 0, label: "인명 매우낮음", color: "#f5f3ff", opacity: 0.45 },
  ];
  const CAS_MAX_LIFT = 3.0; // 이 배수 이상이면 100점
  // PCY 점수 = log2(향상도) × 계수. 계수 23은 최고 규칙(철골조 + 심야, 향상도 5.03)이
  // 기존 비율 배수 기준(7.0배 × 19)과 같은 약 53점을 받도록 맞춘 값이다.
  const PCY_LOG_COEF = 23.0;
  // 향상도(Lift) = P(피해 | 조건 쌍) / P(피해). 예전 규칙 파일에는 없어서 비율 배수로 대신한다.
  const ruleLift = (r) => Number(r.max_lift ?? r.max_ratio);
  // 피해 종류별 향상도 (재산피해 모드 = lift_prop, 인명피해 모드 = lift_cas)
  const ruleLiftFor = (r, mode) =>
    mode === "casualty" ? Number(r.lift_cas ?? r.ratio_cas ?? 0) : Number(r.lift_prop ?? r.ratio_prop ?? 0);

  const BASEMAPS = {
    vworld_base: {
      url: "/api/vworld/wmts/Base/{z}/{y}/{x}",
      attribution: "&copy; 국토교통부 브이월드(V-World)",
    },
  };

  const state = {
    pcyData: null,
    casualtyTree: null,
    riskMode: "property",
    currentBuildings: null,
    currentMeta: null,
    weatherMode: "live",
    temperature: null,
    timeItem: "시간대:주간(06-18)",
    seasonItem: "계절:봄",
    humidity: 50,
    wind: 2.5,
    liveWeather: null,
    lastWeatherLat: null,
    lastWeatherLon: null,
    showStations: true,
    selectedId: null,
    selectedFeature: null,
    aiRequestToken: 0,
    lshRequestToken: 0,
    layerById: new Map(),
    pcyCache: new Map(),
    casualtyCache: new Map(),
    viewportCache: new Map(),
    lshCache: new Map(),
    aiChecklistCache: new Map(),
  };

  const el = {
    searchInput: document.getElementById("search-input"),
    btnSearch: document.getElementById("btn-search"),
    searchResults: document.getElementById("search-results"),
    statusText: document.getElementById("status-text"),
    weatherRow: document.getElementById("weather-row"),
    weatherText: document.getElementById("weather-text"),
    btnResetLive: document.getElementById("btn-reset-live"),
    btnToggleEnv: document.getElementById("btn-toggle-env"),
    envPanel: document.getElementById("env-panel"),
    envHumBadge: document.getElementById("env-hum-badge"),
    sliderHumidity: document.getElementById("slider-humidity"),
    sliderWind: document.getElementById("slider-wind"),
    valHumidity: document.getElementById("val-humidity"),
    valWind: document.getElementById("val-wind"),
    btnOpenPcyModal: document.getElementById("btn-open-pcy-modal"),
    btnToggleRiskMode: document.getElementById("btn-toggle-risk-mode"),
    btnToggleStations: document.getElementById("btn-toggle-stations"),
    zoomHint: document.getElementById("zoom-hint"),
    infoCard: document.getElementById("info-card"),
    btnCloseInfo: document.getElementById("btn-close-info"),
    icSub: document.getElementById("ic-sub"),
    icGrade: document.getElementById("ic-grade"),
    icName: document.getElementById("ic-name"),
    icAddr: document.getElementById("ic-addr"),
    icSummary: document.getElementById("ic-summary"),
    mapLegend: document.getElementById("map-legend"),
    icScoreBox: document.getElementById("ic-score-box"),
    icScore: document.getElementById("ic-score"),
    btnToggleScoreDetail: document.getElementById("btn-toggle-score-detail"),
    icScoreDetail: document.getElementById("ic-score-detail"),
    icCasualtyBox: document.getElementById("ic-casualty-box"),
    icCasualtySection: document.getElementById("ic-casualty-section"),
    icPoiSection: document.getElementById("ic-poi-section"),
    icPoiBox: document.getElementById("ic-poi-box"),
    icPcyRules: document.getElementById("ic-pcy-rules"),
    icLshBox: document.getElementById("ic-lsh-box"),
    btnGenAiChecklist: document.getElementById("btn-gen-ai-checklist"),
    icAiResult: document.getElementById("ic-ai-result"),
    icList: document.getElementById("ic-list"),
    pcyModal: document.getElementById("pcy-modal"),
    pcyModalBody: document.getElementById("pcy-modal-body"),
    btnClosePcyModal: document.getElementById("btn-close-pcy-modal"),
  };

  const canvasRenderer = L.canvas({ padding: 0.5 });
  const map = L.map("map", {
    center: DEFAULT_CENTER,
    zoom: 16,
    minZoom: 7,
    maxZoom: 19,
    preferCanvas: true,
    renderer: canvasRenderer,
  });

  L.tileLayer(BASEMAPS.vworld_base.url, {
    attribution: BASEMAPS.vworld_base.attribution,
    maxZoom: 19,
  }).addTo(map);

  const buildingGroup = L.layerGroup().addTo(map);
  const routeGroup = L.layerGroup().addTo(map);
  const stationGroup = L.layerGroup().addTo(map);

  let buildingLayer = null;
  let moveTimer = null;
  let abortCtrl = null;

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function gradeFromScore(score) {
    if (score >= 75) return "위험(A)";
    if (score >= 60) return "경고(B)";
    if (score >= 45) return "주의(C)";
    if (score >= 30) return "보통(D)";
    return "안전(E)";
  }

  function getHumidityBasketItem() {
    if (state.humidity < 30) return "습도:건조(<30)";
    if (state.humidity < 60) return "습도:보통(30-60)";
    return "습도:습함(60+)";
  }

  function synthesizeFallbackBasket(props) {
    const items = [];
    const u = props.usage || "";
    if (u === "단독주택") items.push("장소대:주거", "장소중:단독주택");
    else if (u === "공동주택") items.push("장소대:주거", "장소중:공동주택");
    else if (u === "전통시장/상점가") items.push("장소대:판매,업무시설", "장소중:판매시설");
    else if (u === "제1·2종 근린생활시설") items.push("장소대:생활서비스", "장소중:음식점");
    else if (u === "창고/공장시설") items.push("장소대:산업시설", "장소중:공장시설");
    else if (u === "교육연구시설") items.push("장소대:교육시설", "장소중:교육시설");
    else items.push("장소대:판매,업무시설", "장소중:일반업무");

    const stMap = {
      철근콘크리트조: "구조(기둥벽):철근콘크리트조",
      벽돌조: "구조(기둥벽):벽돌조",
      일반철골조: "구조(기둥벽):철골조",
      "경량철골조(샌드위치패널)": "구조(기둥벽):샌드위치패널조",
      일반목구조: "구조(기둥벽):목조",
    };
    if (stMap[props.structure]) items.push(stMap[props.structure]);
    if (props.roof_type) items.push(`구조(지붕):${props.roof_type}`);
    const fl = Number(props.floors || 1);
    items.push(fl <= 2 ? "건물규모:저층(1~2)" : fl <= 5 ? "건물규모:중층(3~5)" : "건물규모:고층(6+)");
    items.push((props.dist_fire_station_m || 0) >= 2800 ? "출동도착:7분이상" : "출동도착:7분미만");
    return items;
  }

  function getStaticBasket(props) {
    return Array.isArray(props.static_basket) && props.static_basket.length > 0
      ? props.static_basket
      : synthesizeFallbackBasket(props);
  }

  function matchBuildingPcy(props) {
    const rules = state.pcyData?.rules;
    if (!rules || rules.length === 0) return [];

    const staticItems = getStaticBasket(props);
    const humItem = getHumidityBasketItem();
    const cacheKey = `${staticItems.join("|")}#${state.timeItem}#${state.seasonItem}#${humItem}`;
    if (state.pcyCache.has(cacheKey)) return state.pcyCache.get(cacheKey);

    const basketSet = new Set([...staticItems, state.timeItem, state.seasonItem, humItem]);
    const matched = [];
    for (let i = 0; i < rules.length; i++) {
      const rule = rules[i];
      let ok = true;
      for (let j = 0; j < rule.items.length; j++) {
        if (!basketSet.has(rule.items[j])) {
          ok = false;
          break;
        }
      }
      if (ok) matched.push(rule);
    }
    matched.sort((a, b) => ruleLift(b) - ruleLift(a) || b.total_fires - a.total_fires);
    state.pcyCache.set(cacheKey, matched);
    return matched;
  }

  function getDisplayRulesForMode(matchedRules) {
    if (!matchedRules || matchedRules.length === 0) return [];
    if (state.riskMode === "casualty") {
      return matchedRules
        .filter((r) => r.primary_target === "인명피해" || ruleLiftFor(r, "casualty") >= 1.15)
        .sort(
          (a, b) =>
            ruleLiftFor(b, "casualty") - ruleLiftFor(a, "casualty") ||
            (b.count_cas || 0) - (a.count_cas || 0)
        );
    }
    return matchedRules
      .filter((r) => r.primary_target === "대형 재산피해" || ruleLiftFor(r, "property") >= 1.15)
      .sort(
        (a, b) =>
          ruleLiftFor(b, "property") - ruleLiftFor(a, "property") ||
          (b.count_prop || 0) - (a.count_prop || 0)
      );
  }

  function computeWeatherDelta(props) {
    const h = state.humidity;
    const w = state.wind;
    let delta = 0;
    if (h < 45) delta += (45 - h) * 0.14;
    else if (h > 65) delta -= (h - 65) * 0.12;
    if (w > 4) delta += (w - 4) * 0.75;
    if (delta > 0) {
      let mult = 1.0;
      if ((props.neighbor_count_30m || 0) >= 4) mult += 0.15;
      if (props.structure === "일반목구조" || props.structure === "경량철골조(샌드위치패널)") {
        mult += 0.15;
      }
      delta *= mult;
    }
    return Math.round(delta);
  }

  function evaluateBuilding(props) {
    const rawScore = Number(props.risk_score || 0);
    const spatialBase =
      Number(props.score_discard_max) === 40
        ? clamp(Math.round(rawScore), 0, 40)
        : clamp(Math.round(rawScore * 0.4), 0, 40);

    const matchedRules = matchBuildingPcy(props);
    const maxLift = matchedRules.length > 0 ? ruleLift(matchedRules[0]) : 1.0;
    let pcyBonus = 0;
    if (maxLift > 1.0) {
      const secondaryBoost = matchedRules.length >= 3 ? 6 : matchedRules.length === 2 ? 3 : 0;
      pcyBonus = clamp(Math.round(Math.log2(maxLift) * PCY_LOG_COEF + secondaryBoost), 0, 60);
    }

    const weatherDelta = computeWeatherDelta(props);
    const dynamicScore = clamp(spatialBase + pcyBonus + weatherDelta, 0, 100);
    const dynamicGrade = gradeFromScore(dynamicScore);
    return {
      dynamicScore,
      dynamicGrade,
      spatialBase,
      pcyBonus,
      weatherDelta,
      maxLift,
      matchedRules,
    };
  }

  function floorAreaItem(props) {
    const a = Number(props.total_area_m2);
    if (!Number.isFinite(a) || a <= 0) return "";
    if (a < 100) return "연면적:100㎡미만";
    if (a < 330) return "연면적:100-330㎡";
    if (a < 1000) return "연면적:330-1000㎡";
    return "연면적:1000㎡이상";
  }

  function walkCasualtyTree(basketSet) {
    let node = state.casualtyTree.tree;
    const path = [];
    while (node.item) {
      const has = basketSet.has(node.item);
      path.push(has ? node.item : `≠ ${node.item}`);
      node = has ? node.yes : node.no;
    }
    return { rate: node.rate, lift: node.lift, n: node.n, pos: node.pos, path };
  }

  function predictCasualty(props) {
    const model = state.casualtyTree;
    if (!model || !model.tree) return null;
    const staticItems = getStaticBasket(props);
    const humItem = getHumidityBasketItem();
    const areaItem = floorAreaItem(props);
    const key = `${staticItems.join("|")}#${state.timeItem}#${state.seasonItem}#${humItem}#${areaItem}`;
    if (state.casualtyCache.has(key)) return state.casualtyCache.get(key);
    const items = [...staticItems, state.timeItem, state.seasonItem, humItem];
    if (areaItem) items.push(areaItem);
    const res = walkCasualtyTree(new Set(items));
    state.casualtyCache.set(key, res);
    return res;
  }

  // 인명피해 점수(0-100) = 결정 트리 잎의 평균 대비 배수 / 3.0배 × 100 (재산피해 점수와 별개)
  function casualtyScore(cas) {
    if (!cas) return null;
    return clamp(Math.round((Number(cas.lift || 0) / CAS_MAX_LIFT) * 100), 0, 100);
  }

  function casualtyLevel(cas) {
    const lift = Number(cas?.lift || 0);
    return CAS_LEVELS.find((lv) => lift >= lv.min) || CAS_LEVELS[CAS_LEVELS.length - 1];
  }

  function buildBuildingTooltip(p) {
    const ev = evaluateBuilding(p);
    const cas = predictCasualty(p);
    const pcyStr = ev.maxLift > 1.0 ? ` · PCY ${ev.maxLift.toFixed(1)}배` : "";
    const casStr = cas && state.riskMode === "casualty" ? `<br/>🚑 인명피해 ${(cas.rate * 100).toFixed(1)}% (평균 ${cas.lift.toFixed(2)}배)` : "";
    const poiTip = p.fire_poi_count > 0 ? `<br/>🔥 화기업소 ${p.fire_poi_count}곳 (${(p.fire_poi_types || []).slice(0, 2).join(", ")})` : "";
    const casScore = casualtyScore(cas);
    const headLine =
      state.riskMode === "casualty" && cas
        ? `🚑 인명피해 ${casScore}점 (${casualtyLevel(cas).label}) · 평균 ${cas.lift.toFixed(2)}배<br/>재산·종합 ${ev.dynamicScore}점 (${ev.dynamicGrade})${pcyStr}`
        : `재산·종합 ${ev.dynamicScore}점 (${ev.dynamicGrade})${pcyStr}${casStr}`;
    return `<strong>${escapeHtml(p.name || "건물")}</strong><br/>${headLine}<br/>${escapeHtml(p.usage || "-")} · ${p.floors || "-"}층 · ${p.built_year || "-"}년${poiTip}`;
  }

  function smartFillOpacity(grade) {
    if (grade === "위험(A)") return 0.85;
    if (grade === "경고(B)") return 0.76;
    if (grade === "주의(C)") return 0.64;
    return 0.50;
  }

  function styleBuilding(feature, isHover = false) {
    const p = feature.properties;
    const { dynamicGrade } = evaluateBuilding(p);
    const cas = state.riskMode === "casualty" ? predictCasualty(p) : null;
    const casLv = cas ? casualtyLevel(cas) : null;
    const fillColor = casLv ? casLv.color : GRADE_COLORS[dynamicGrade] || "#64748b";
    const isSelected = state.selectedId === p.id;
    const zoom = map.getZoom();

    if (isSelected || isHover) {
      return {
        color: isSelected ? "#0f172a" : "#ffffff",
        weight: isSelected ? 3 : 2,
        opacity: 1,
        fillColor,
        fillOpacity: 0.92,
      };
    }

    return {
      color: "#1e293b",
      weight: zoom >= 17 ? 0.8 : 0.4,
      opacity: zoom >= 16 ? 0.65 : 0.3,
      fillColor,
      fillOpacity: casLv ? casLv.opacity : smartFillOpacity(dynamicGrade),
    };
  }

  function formatDist(m) {
    if (m === undefined || m === null) return "-";
    return m >= 1000 ? `${(m / 1000).toFixed(2)}km` : `${Math.round(m)}m`;
  }

  function formatPDisplay(rule) {
    if (rule.p_display) return rule.p_display;
    if (typeof rule.p_value === "number") {
      if (rule.p_value === 0) return "< 1e-16";
      if (rule.p_value < 0.0001) return rule.p_value.toExponential(2);
      return rule.p_value.toFixed(4);
    }
    return "-";
  }

  function setStatusText(msg) {
    if (el.statusText) {
      el.statusText.textContent = msg;
    }
  }

  function updateSummaryStatus(fromCache = false) {
    if (!el.statusText) return;
    const features = state.currentBuildings?.features || [];
    const total = features.length;
    if (total === 0) {
      setStatusText("현재 화면에 조회된 건물이 없습니다.");
      return;
    }
    let sum = 0;
    let high = 0;
    const casMode = state.riskMode === "casualty" && state.casualtyTree;
    features.forEach((f) => {
      if (casMode) {
        const cas = predictCasualty(f.properties);
        sum += casualtyScore(cas) ?? 0;
        if (cas && Number(cas.lift) >= 1.5) high += 1;
        return;
      }
      const r = evaluateBuilding(f.properties);
      sum += r.dynamicScore;
      if (r.dynamicGrade === "위험(A)" || r.dynamicGrade === "경고(B)") high += 1;
    });
    const avg = (sum / total).toFixed(1);
    const secLabel = fromCache ? "캐시" : `${state.currentMeta?.elapsed_sec ?? "-"}초`;
    const poiCnt = state.currentMeta?.fire_poi_total || 0;
    const poiPart = poiCnt > 0 ? ` · 화기업소 ${poiCnt.toLocaleString()}곳` : "";
    const modeLabel = casMode ? "🚑 인명피해 " : "";
    const highLabel = casMode ? "인명 높음 이상" : "위험·경고";
    setStatusText(`현재 화면 ${total.toLocaleString()}동 (${secLabel}) · ${modeLabel}평균 ${avg}점 · ${highLabel} ${high.toLocaleString()}동${poiPart}`);
  }

  function getLshCacheKey(p) {
    return `${p.id}#${p.usage || ""}#${p.name || ""}#${p.address || ""}#${state.timeItem}#${state.seasonItem}#${getHumidityBasketItem()}#${state.riskMode}`;
  }

  function getAiCacheKey(p) {
    return `${p.id}#${state.timeItem}#${state.seasonItem}#${state.humidity}#${state.wind}#${state.riskMode}`;
  }

  function renderCaseCard(c, isRegionalCard = false) {
    const simPct = Math.round((c.jaccard || 0) * 100);
    const badgeLabel = isRegionalCard
      ? `동일 지역 · 유사도 ${simPct}%`
      : `유사도 ${simPct}%`;
    const casPart = c.has_casualty ? ` · <strong style="color:#b91c1c;">${escapeHtml(c.casualties)}</strong>` : "";
    return `
      <div class="lsh-case-card ${isRegionalCard ? "regional" : ""}">
        <div class="lsh-case-top">
          <span class="lsh-sim-badge ${isRegionalCard ? "regional" : ""}">${badgeLabel}</span>
          <span class="lsh-dmg-badge">${escapeHtml(c.property_display || "-")}</span>
        </div>
        <div class="lsh-case-title">${escapeHtml(c.date)} · ${escapeHtml(c.region)} (${escapeHtml(c.center || "-")})</div>
        <div class="lsh-case-meta">
          ${escapeHtml(c.place)} · ${escapeHtml(c.structure)}<br/>
          원인: <strong>${escapeHtml(c.cause)}</strong> · 확산: ${escapeHtml(c.spread || "미상")}${casPart}
        </div>
      </div>
    `;
  }

  function renderLshCasesResult(data) {
    if (!el.icLshBox) return;
    const reg = data.regional || {};
    const lshCases = data.lsh_similar_cases || [];

    const regTotal = Number(reg.total_fires_6yr || 0);
    const purposePart = reg.purpose_label ? ` · 동일 목적(<strong>${escapeHtml(reg.purpose_label)}</strong>)` : "";
    const regBanner =
      regTotal > 0
        ? `<div class="lsh-region-banner">
            📍 <strong>${escapeHtml(reg.region_label)}</strong>${purposePart} 6개년 화재 <strong>${regTotal.toLocaleString()}건</strong>
            (대형·인명피해 ${(reg.heavy_or_casualty_fires || 0).toLocaleString()}건) · 주요 원인: <strong>${escapeHtml(reg.top_cause)}</strong>
          </div>`
        : `<div class="lsh-region-banner">📍 <strong>${escapeHtml(reg.region_label || "해당 권역")}</strong> 내 동일 목적(${escapeHtml(reg.purpose_label || "동일 용도")}) 6개년 화재 이력이 없습니다.</div>`;

    const regCasesHtml =
      Array.isArray(reg.cases) && reg.cases.length > 0
        ? `<div class="lsh-sub-title">${state.riskMode === "casualty" ? "🚑 인명피해 발생 사례 우선 · " : ""}해당 지역 내 가장 유사한 실제 화재 이력</div>
           <div class="lsh-case-list">${reg.cases.map((c) => renderCaseCard(c, true)).join("")}</div>`
        : "";

    const natCasesHtml =
      lshCases.length > 0
        ? `<div class="lsh-sub-title">${state.riskMode === "casualty" ? "🚑 인명피해 발생 사례 우선 · " : ""}전국 유사 화재</div>
           <div class="lsh-case-list">${lshCases.map((c) => renderCaseCard(c, false)).join("")}</div>`
        : '<p class="muted-note">유사한 전국 과거 화재 사례를 찾지 못했습니다.</p>';

    el.icLshBox.innerHTML = `${regBanner}${regCasesHtml}${natCasesHtml}`;
  }

  async function fetchSimilarFireCases(p) {
    if (!el.icLshBox) return;
    const cacheKey = getLshCacheKey(p);
    if (state.lshCache.has(cacheKey)) {
      renderLshCasesResult(state.lshCache.get(cacheKey));
      return;
    }

    const token = ++state.lshRequestToken;
    el.icLshBox.innerHTML =
      '<div class="ai-loading">소방청 6개년 건축물 화재 데이터에서 해당 지역 이력과 유사 사례를 검색 중...</div>';

    try {
      const resp = await fetch("/api/fires/similar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          static_basket: getStaticBasket(p),
          env_items: [state.timeItem, state.seasonItem, getHumidityBasketItem()],
          address: p.address || "",
          subdistrict: p.subdistrict || "",
          nearest_fire_station: p.nearest_fire_station || "",
          usage: p.usage || "",
          building_name: p.name || "",
          fire_poi_types: p.fire_poi_types || [],
          top_k: 3,
          prefer_casualty: state.riskMode === "casualty",
        }),
      });
      const data = await resp.json();
      if (token !== state.lshRequestToken) return;
      if (!resp.ok || data.error) {
        throw new Error(data.error || `HTTP ${resp.status}`);
      }
      state.lshCache.set(cacheKey, data);
      renderLshCasesResult(data);
    } catch (err) {
      if (token !== state.lshRequestToken) return;
      el.icLshBox.innerHTML = `<div class="ai-error">유사 화재 사례 조회 실패: ${escapeHtml(err.message)}</div>`;
    }
  }

  function renderAiChecklist(data) {
    if (!el.icAiResult) return;
    const summary = escapeHtml(data.summary || "");
    const items = Array.isArray(data.items) ? data.items : [];
    const itemsHtml = items
      .map((it) => {
        const prio = escapeHtml(it.priority || "중요");
        const prioClass = prio === "긴급" ? "urgent" : prio === "권장" ? "normal" : "important";
        return `
          <label class="ai-check-item">
            <input type="checkbox" />
            <div class="ai-check-content">
              <div class="ai-check-top">
                <span class="ai-prio-badge ${prioClass}">${prio}</span>
                <strong>${escapeHtml(it.title || "")}</strong>
              </div>
              <p>${escapeHtml(it.detail || "")}</p>
            </div>
          </label>
        `;
      })
      .join("");
    const modelTag = data.model ? `<div class="ai-model-meta">생성 모델: Upstage ${escapeHtml(data.model)} (유사 사례 근거 반영)</div>` : "";
    el.icAiResult.innerHTML = `
      ${summary ? `<div class="ai-summary">${summary}</div>` : ""}
      <div class="ai-check-list">${itemsHtml}</div>
      ${modelTag}
    `;
  }

  function syncAiChecklistPanel(p) {
    if (!el.icAiResult || !el.btnGenAiChecklist) return;
    const key = getAiCacheKey(p);
    el.btnGenAiChecklist.disabled = false;
    if (state.aiChecklistCache.has(key)) {
      el.btnGenAiChecklist.textContent = "다시 생성";
      renderAiChecklist(state.aiChecklistCache.get(key));
    } else {
      el.btnGenAiChecklist.textContent = "체크리스트 생성";
      el.icAiResult.innerHTML =
        '<p class="muted-note">버튼을 누르면 PCY·본페로니 분석과 위 실제 유사 화재 사례를 함께 근거로 Solar AI가 맞춤 체크리스트를 생성합니다.</p>';
    }
  }

  async function requestAiChecklist() {
    if (!state.selectedFeature || !el.icAiResult || !el.btnGenAiChecklist) return;
    const p = state.selectedFeature.properties;
    const ev = evaluateBuilding(p);
    const cacheKey = getAiCacheKey(p);
    const lshKey = getLshCacheKey(p);
    const token = ++state.aiRequestToken;

    el.btnGenAiChecklist.disabled = true;
    el.btnGenAiChecklist.textContent = "생성 중...";
    el.icAiResult.innerHTML =
      '<div class="ai-loading">Solar AI가 건물 속성, 본페로니 검증 규칙, 실제 지역·LSH 유사 화재 사례를 종합해 맞춤 체크리스트를 작성 중입니다...</div>';

    let lshData = state.lshCache.get(lshKey);
    if (!lshData) {
      await fetchSimilarFireCases(p);
      lshData = state.lshCache.get(lshKey);
    }
    const combinedCases = [
      ...((lshData?.regional?.cases || []).slice(0, 2)),
      ...((lshData?.lsh_similar_cases || []).slice(0, 2)),
    ];

    const payload = {
      building: {
        id: p.id,
        name: p.name,
        subdistrict: p.subdistrict,
        address: p.address,
        usage: p.usage,
        structure: p.structure,
        roof_type: p.roof_type,
        built_year: p.built_year,
        age: p.age,
        floors: p.floors,
        total_area_m2: Math.round(p.total_area_m2 || 0),
        neighbor_count_30m: p.neighbor_count_30m || 0,
        nearest_fire_station: p.nearest_fire_station,
        dist_fire_station_m: p.dist_fire_station_m ? Math.round(p.dist_fire_station_m) : null,
        dist_hydrant_m: p.dist_hydrant_m ? Math.round(p.dist_hydrant_m) : null,
        fire_poi_count: p.fire_poi_count || 0,
        fire_poi_types: p.fire_poi_types || [],
        fire_poi_names: p.fire_poi_names || [],
        risk_factors: p.risk_factors || [],
      },
      evaluation: {
        dynamicScore: ev.dynamicScore,
        dynamicGrade: ev.dynamicGrade,
        spatialBase: ev.spatialBase,
        pcyBonus: ev.pcyBonus,
        weatherDelta: ev.weatherDelta,
        maxLift: ev.maxLift,
      },
      environment: {
        time: state.timeItem,
        season: state.seasonItem,
        humidity: state.humidity,
        wind: state.wind,
      },
      matched_rules: getDisplayRulesForMode(ev.matchedRules).slice(0, 3).map((r) => ({
        items: r.items,
        primary_target: state.riskMode === "casualty" ? "인명피해" : "대형 재산피해",
        max_lift: ruleLiftFor(r, state.riskMode),
        top_cause: r.top_cause,
        top_spread: r.top_spread,
      })),
      similar_cases: combinedCases,
    };

    try {
      const resp = await fetch("/api/ai/checklist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (token !== state.aiRequestToken) return;
      if (!resp.ok || data.error) {
        throw new Error(data.error || `HTTP ${resp.status}`);
      }
      state.aiChecklistCache.set(cacheKey, data);
      renderAiChecklist(data);
      el.btnGenAiChecklist.textContent = "다시 생성";
    } catch (err) {
      if (token !== state.aiRequestToken) return;
      el.icAiResult.innerHTML = `<div class="ai-error">체크리스트 생성 실패: ${escapeHtml(err.message)}</div>`;
      el.btnGenAiChecklist.textContent = "다시 시도";
    } finally {
      if (token === state.aiRequestToken) {
        el.btnGenAiChecklist.disabled = false;
      }
    }
  }

  function showInfoCard(feature) {
    const p = feature.properties;
    const prevId = state.selectedId;
    state.selectedId = p.id;
    state.selectedFeature = feature;

    if (prevId !== null && state.layerById.has(prevId)) {
      const prev = state.layerById.get(prevId);
      prev.setStyle(styleBuilding(prev.feature, false));
    }
    if (state.layerById.has(p.id)) {
      const curr = state.layerById.get(p.id);
      curr.setStyle(styleBuilding(curr.feature, true));
    }

    const {
      dynamicScore,
      dynamicGrade,
      spatialBase,
      pcyBonus,
      weatherDelta,
      matchedRules,
    } = evaluateBuilding(p);
    const casForCard = predictCasualty(p);
    const casMode = state.riskMode === "casualty" && !!casForCard;
    const casLvCard = casForCard ? casualtyLevel(casForCard) : null;
    const gradeColor = casMode ? casLvCard.color : GRADE_COLORS[dynamicGrade] || "#64748b";
    const cardGradeText = casMode ? casLvCard.label : dynamicGrade;
    const cardScore = casMode ? casualtyScore(casForCard) : dynamicScore;
    const scoreStrokeColor = casMode && casLvCard.min < 1.0 ? "#7e22ce" : gradeColor;

    el.icSub.textContent = p.subdistrict || "-";
    el.icGrade.textContent = cardGradeText;
    el.icGrade.style.background = gradeColor;
    el.icGrade.style.color = casMode && casLvCard.min < 1.0 ? "#3b0764" : "";
    el.icName.textContent = p.name || "건물";
    el.icAddr.textContent = p.address || "-";
    if (el.icSummary) el.icSummary.textContent = buildPlainSummary(p, evaluateBuilding(p), casForCard, casMode);
    el.icScore.textContent = `${cardScore}`;
    el.icScore.style.color = scoreStrokeColor;
    el.icScoreBox.style.borderColor = scoreStrokeColor;

    const scoreAge = Number(p.score_age || 0);
    const scoreStructure = Number(p.score_structure || 0);
    const scoreSpread = Number(p.score_spread || 0);
    const scorePoi = Number(p.score_poi || p.fire_poi_score || 0);

    if (el.icScoreDetail && el.btnToggleScoreDetail) {
      if (prevId !== p.id) {
        el.icScoreDetail.classList.add("hidden");
        el.btnToggleScoreDetail.textContent = "상세 점수 보기";
        el.btnToggleScoreDetail.classList.remove("active");
      }

      let pcyReasonHtml = "";
      if (matchedRules.length === 0) {
        pcyReasonHtml = "이 건물과 현재 시간·날씨 조건에 해당하는 과거 대형화재 패턴이 없어 <strong>0점</strong>이 반영되었습니다.";
      } else {
        const topRule = matchedRules[0];
        const topPair = topRule.items.map((it) => `<code>${escapeHtml(it)}</code>`).join(" + ");
        const baseLogPts = Math.round(Math.log2(ruleLift(topRule)) * PCY_LOG_COEF);
        const overlapPts = matchedRules.length >= 3 ? 6 : matchedRules.length === 2 ? 3 : 0;
        const overlapText =
          overlapPts > 0
            ? `에 위험 패턴 ${matchedRules.length}개가 겹쳐 추가 <strong>+${overlapPts}점</strong>`
            : " (추가 겹침 점수 없음)";
        const capNote = baseLogPts + overlapPts > 60 ? " → 최대 60점으로 제한" : "";
        pcyReasonHtml =
          `가장 위험한 조건 조합인 ${topPair}은 대형화재로 번진 비율이 평균의 <strong>${ruleLift(topRule).toFixed(2)}배</strong>라서 ` +
          `기본 <strong>${baseLogPts}점</strong>${overlapText}${capNote}, 총 <strong>${pcyBonus}점</strong>이 반영되었습니다.`;
      }

      const weatherLine =
        weatherDelta !== 0
          ? `<div class="sd-weather">지금 날씨 반영 (습도 ${state.humidity}% · 바람 초속 ${Number(state.wind).toFixed(1)}m): <strong>${weatherDelta > 0 ? "+" : ""}${weatherDelta}점</strong></div>`
          : "";

      el.icScoreDetail.innerHTML = `
        <div class="sd-block">
          <div class="sd-head">
            <span>건물 자체 환경 점수</span>
            <strong>${spatialBase} / 40점</strong>
          </div>
          <div class="sd-breakdown">
            오래된 정도: <strong>${scoreAge}점</strong><span class="sd-max">/10</span> ·
            불에 타기 쉬운 구조: <strong>${scoreStructure}점</strong><span class="sd-max">/10</span> ·
            주변 20m 건물 밀집: <strong>${scoreSpread}점</strong><span class="sd-max">/8</span> ·
            불 쓰는 가게: <strong>${scorePoi}점</strong><span class="sd-max">/12</span>
          </div>
          <div class="sd-sub">
            ${p.built_year ? `지어진 지 ${p.age}년` : "준공연도 미기재"} · ${escapeHtml(p.structure || "-")}${p.has_real_struct === false ? " (추정)" : ""} · 20m 안 주변 건물 ${p.neighbor_count_30m ?? 0}동 · 불 쓰는 가게 ${p.fire_poi_count ?? 0}곳
          </div>
        </div>
        <div class="sd-block">
          <div class="sd-head">
            <span>과거 대형화재 패턴 점수</span>
            <strong>${pcyBonus} / 60점</strong>
          </div>
          <div class="sd-pcy-reason">${pcyReasonHtml}</div>
        </div>
        ${weatherLine}
      `;
      if (casMode) {
        const basePctD = state.casualtyTree?.base_rate ? (state.casualtyTree.base_rate * 100).toFixed(1) : "5.5";
        el.icScoreDetail.innerHTML = `
          <div class="sd-block">
            <div class="sd-head">
              <span>인명피해 위험 점수</span>
              <strong>${cardScore} / 100점</strong>
            </div>
            <div class="sd-pcy-reason">
              이 건물·시간·날씨(${escapeHtml(state.timeItem)} · ${escapeHtml(state.seasonItem)} · ${escapeHtml(getHumidityBasketItem())})와 비슷한 과거 화재 <strong>${Number(casForCard.n).toLocaleString()}건</strong> 중
              <strong>${Number(casForCard.pos).toLocaleString()}건</strong>(${(casForCard.rate * 100).toFixed(1)}%)에서 사람이 다쳤습니다.
              전체 평균(${basePctD}%)의 <strong>${casForCard.lift.toFixed(2)}배</strong>라서 <strong>${cardScore}점</strong>으로 계산했습니다. (평균의 ${CAS_MAX_LIFT.toFixed(1)}배 이상 = 100점)
            </div>
            <div class="sd-sub">재산피해 점수(${dynamicScore}점, ${dynamicGrade})와는 따로 계산되는 인명피해 전용 점수입니다.</div>
          </div>
        `;
      }
    }

    if (el.icCasualtySection) {
      el.icCasualtySection.classList.toggle("hidden", state.riskMode !== "casualty");
    }
    if (el.icCasualtyBox && state.riskMode === "casualty") {
      const cas = predictCasualty(p);
      if (!cas) {
        el.icCasualtyBox.innerHTML = '<p class="muted-note">인명피해 결정 트리 모델이 로드되지 않았습니다.</p>';
      } else {
        const casLvBox = casualtyLevel(cas);
        const casCol = casLvBox.color;
        const casGr = casLvBox.label;
        const casTextCol = casLvBox.min < 1.0 ? "#3b0764" : "#ffffff";
        const basePct = state.casualtyTree?.base_rate ? (state.casualtyTree.base_rate * 100).toFixed(1) : "5.5";
        const pathHtml = cas.path.map((step) => `<span class="cas-step">${escapeHtml(step)}</span>`).join("");
        el.icCasualtyBox.innerHTML = `
          <div class="cas-head">
            <div>
              <strong>${(cas.rate * 100).toFixed(1)}%</strong>
              <span class="cas-sub">과거 인명피해 비율 (전체 평균 ${basePct}%)</span>
            </div>
            <span class="cas-badge" style="background:${casCol};color:${casTextCol}">${casualtyScore(cas)}점 · 평균 ${cas.lift.toFixed(2)}배 · ${casGr}</span>
          </div>
          <div class="cas-meta">동일 조건 과거 화재 ${Number(cas.n).toLocaleString()}건 중 인명피해 ${Number(cas.pos).toLocaleString()}건</div>
          <div class="cas-path">${pathHtml}</div>
        `;
      }
    }

    const poiScore = scorePoi;

    const poiCnt = Number(p.fire_poi_count || 0);
    if (poiCnt > 0) {
      const typesHtml = (p.fire_poi_types || [])
        .map((t) => `<span class="poi-tag">${t}</span>`)
        .join("");
      el.icPoiBox.innerHTML = `
        <div class="poi-head">
          <span>발견된 화기 취급 업소 ${poiCnt}곳</span>
          <span>발화 가중 +${poiScore}점</span>
        </div>
        <div class="poi-type-tags">${typesHtml}</div>
      `;
      el.icPoiSection.classList.remove("hidden");
    } else {
      el.icPoiSection.classList.add("hidden");
    }

    const isCasRuleMode = state.riskMode === "casualty";
    const displayRules = getDisplayRulesForMode(matchedRules);
    el.icPcyRules.innerHTML = "";
    if (displayRules.length === 0) {
      el.icPcyRules.innerHTML = isCasRuleMode
        ? '<p class="muted-note">현재 조건에서 본페로니 유의성 검증을 통과한 고위험 인명피해 PCY(k=2) 패턴 미발동</p>'
        : '<p class="muted-note">현재 조건에서 본페로니 유의성 검증을 통과한 고위험 재산피해 PCY(k=2) 패턴 미발동</p>';
    } else {
      displayRules.slice(0, 3).forEach((rule) => {
        const card = document.createElement("div");
        card.className = "pcy-rule-card";
        const tagsHtml = rule.items.map((item) => `<span class="pcy-tag">${item}</span>`).join("");
        // 배수는 향상도: 이 조건일 때 피해 비율 ÷ 전체 건축물 화재의 피해 비율
        const liftP = ruleLiftFor(rule, "property").toFixed(2);
        const liftC = ruleLiftFor(rule, "casualty").toFixed(2);
        const badgeLabel = isCasRuleMode
          ? `인명피해 평균의 ${Number(liftC).toFixed(1)}배`
          : `대형 재산피해 평균의 ${Number(liftP).toFixed(1)}배`;
        const statsLine = isCasRuleMode
          ? `소방청 ${rule.total_fires.toLocaleString()}건 중 인명피해 ${rule.count_cas}건(평균의 <strong>${liftC}배</strong>) · 대형재산 ${rule.count_prop}건(평균의 <strong>${liftP}배</strong>)`
          : `소방청 ${rule.total_fires.toLocaleString()}건 중 대형재산 ${rule.count_prop}건(평균의 <strong>${liftP}배</strong>) · 인명피해 ${rule.count_cas}건(평균의 <strong>${liftC}배</strong>)`;
        card.innerHTML = `
          <div class="pcy-rule-top">
            <div class="pcy-tags">${tagsHtml}</div>
            <span class="pcy-lift-badge">${badgeLabel}</span>
          </div>
          <div class="pcy-stats-line">
            ${statsLine}<br/>
            발화: <strong>${rule.top_cause}</strong> · 확산: <strong>${rule.top_spread}</strong>
          </div>
        `;
        el.icPcyRules.appendChild(card);
      });
    }

    fetchSimilarFireCases(p);
    syncAiChecklistPanel(p);

    // 건축물대장·브이월드에 값이 없어 용도·층수·지역으로 정한 값은 '추정'으로 표시한다
    const est = (flag) => (flag === false ? " (추정)" : "");
    const roofEst = p.roof_type && p.has_real_roof === false ? " (추정)" : "";
    const rows = [
      ["주용도", (p.usage || "-") + est(p.has_real_usage)],
      ["주구조", (p.structure || "-") + est(p.has_real_struct)],
      ["지붕구조", (p.roof_type || "-") + roofEst],
      ["준공연도", p.built_year ? `${p.built_year}년 (${p.age}년)` : "미기재"],
      ["지상층수", p.floors ? `${p.floors}층${est(p.has_real_floors)}` : "-"],
      ["스프링클러", p.sprinkler_status || "-"],
      ["바닥 / 연면적", `${Math.round(p.footprint_area_m2 || 0).toLocaleString()}㎡ / ${Math.round(p.total_area_m2 || 0).toLocaleString()}㎡`],
      ["화기 취급 업소", p.fire_poi_count > 0 ? `${p.fire_poi_count}곳 (${(p.fire_poi_types || []).join(", ")})` : "확인된 업소 없음"],
      ["최근접 소방서", p.nearest_fire_station ? `${p.nearest_fire_station} (${formatDist(p.dist_fire_station_m)})` : "-"],
      ["데이터 출처", p.data_source || "브이월드 GIS"],
    ];

    el.icList.innerHTML = "";
    rows.forEach(([k, v]) => {
      const dt = document.createElement("dt");
      dt.textContent = k;
      const dd = document.createElement("dd");
      dd.textContent = v;
      el.icList.append(dt, dd);
    });

    routeGroup.clearLayers();

    el.infoCard.classList.remove("hidden");
  }

  function closeInfoCard() {
    if (state.selectedId !== null && state.layerById.has(state.selectedId)) {
      const prev = state.layerById.get(state.selectedId);
      prev.setStyle(styleBuilding(prev.feature, false));
    }
    state.selectedId = null;
    state.selectedFeature = null;
    state.aiRequestToken += 1;
    state.lshRequestToken += 1;
    routeGroup.clearLayers();
    el.infoCard.classList.add("hidden");
  }

  function renderBuildings(geojson) {
    state.currentBuildings = geojson;
    buildingGroup.clearLayers();
    state.layerById.clear();
    buildingLayer = null;

    if (!geojson || !Array.isArray(geojson.features)) return;

    buildingLayer = L.geoJSON(geojson, {
      renderer: canvasRenderer,
      style: (f) => styleBuilding(f, false),
      onEachFeature: (feature, layer) => {
        const p = feature.properties;
        state.layerById.set(p.id, layer);

        const tip = buildBuildingTooltip(p);
        layer.bindTooltip(tip, { sticky: true, direction: "top", className: "bldg-tooltip", offset: [0, -6] });

        layer.on({
          mouseover: () => layer.setStyle(styleBuilding(feature, true)),
          mouseout: () => layer.setStyle(styleBuilding(feature, false)),
          click: () => showInfoCard(feature),
        });
      },
    }).addTo(buildingGroup);
  }

  // ───── 범례: 지금 색상 모드에서 각 색이 무슨 뜻인지 ─────
  const GRADE_RANGES = {
    "위험(A)": "75점 이상",
    "경고(B)": "60-74점",
    "주의(C)": "45-59점",
    "보통(D)": "30-44점",
    "안전(E)": "30점 미만",
  };

  function renderLegend() {
    if (!el.mapLegend) return;
    const cas = state.riskMode === "casualty";
    const rows = cas
      ? CAS_LEVELS.map((lv, i) => {
          const upper = i === 0 ? "" : `-${CAS_LEVELS[i - 1].min.toFixed(1)}`;
          const range =
            i === 0
              ? `평균의 ${lv.min.toFixed(1)}배 이상`
              : lv.min === 0
                ? `평균의 ${CAS_LEVELS[i - 1].min.toFixed(1)}배 미만`
                : `평균의 ${lv.min.toFixed(1)}${upper}배`;
          return [lv.color, lv.label, range];
        })
      : Object.keys(GRADE_COLORS).map((g) => [GRADE_COLORS[g], g, GRADE_RANGES[g]]);
    const title = cas ? "🚑 인명피해 위험 (불이 났을 때)" : "🔥 재산피해 종합 위험 (0-100점)";
    const note = cas
      ? "같은 조건의 과거 화재에서 사상자가 나온 비율 ÷ 전체 평균 5.5%"
      : "불이 났을 때 대형 피해로 번질 가능성. 화재 발생 확률이 아닙니다";
    el.mapLegend.innerHTML =
      `<h4>${title}</h4>` +
      rows
        .map(
          ([color, label, range]) =>
            `<div class="lg-row"><span class="lg-swatch" style="background:${color}"></span><strong>${escapeHtml(label)}</strong>&nbsp;${escapeHtml(range)}</div>`
        )
        .join("") +
      `<div class="lg-note">${note}</div>`;
  }

  // ───── 카드 맨 위 한 줄 요약 (분석 용어 없이) ─────
  function buildPlainSummary(p, ev, cas, casMode) {
    if (casMode && cas) {
      const lift = Number(cas.lift || 0);
      const lv = lift >= 1.5 ? "높은" : lift >= 1.0 ? "평균 정도인" : "낮은";
      return `이런 조건의 건물에서 불이 나면 사람이 다칠 가능성이 평균의 ${lift.toFixed(1)}배로, ${lv} 편입니다.`;
    }
    const grade = ev.dynamicGrade.replace(/\(.\)/, "");
    if (!ev.matchedRules.length) {
      return `종합 위험 '${grade}'. 지금 조건에서 대형 피해로 이어진 과거 패턴은 걸리지 않았습니다.`;
    }
    const top = ev.matchedRules[0];
    const plain = top.items.map((it) => it.split(":").pop().replace(/\(.*\)/, "")).join(" + ");
    return `종합 위험 '${grade}'. 과거 화재에서 '${plain}' 조건은 대형 피해가 평균의 ${ruleLift(top).toFixed(1)}배였습니다.`;
  }

  function restyleAll() {
    if (!buildingLayer) return;
    buildingLayer.eachLayer((layer) => {
      const feature = layer.feature;
      const p = feature.properties;
      layer.setStyle(styleBuilding(feature, false));
      layer.setTooltipContent(buildBuildingTooltip(p));
    });
    updateSummaryStatus(true);
    if (state.selectedId !== null && state.layerById.has(state.selectedId)) {
      showInfoCard(state.layerById.get(state.selectedId).feature);
    }
  }

  function renderStations(stations) {
    stationGroup.clearLayers();
    (stations || []).forEach((st) => {
      const marker = L.marker([st.lat, st.lon], {
        icon: L.divIcon({
          className: "station-pin",
          html: `🚒 ${st.name}`,
          iconSize: null,
        }),
      });
      marker.bindPopup(`<strong>${st.name}</strong><br/>${st.address || ""}`);
      marker.addTo(stationGroup);
    });
    if (state.showStations && !map.hasLayer(stationGroup)) stationGroup.addTo(map);
    if (!state.showStations && map.hasLayer(stationGroup)) map.removeLayer(stationGroup);
  }

  function setCache(key, data) {
    if (state.viewportCache.has(key)) state.viewportCache.delete(key);
    state.viewportCache.set(key, data);
    if (state.viewportCache.size > MAX_CACHE_SIZE) {
      const oldest = state.viewportCache.keys().next().value;
      state.viewportCache.delete(oldest);
    }
  }

  function applyViewportData(data, fromCache = false) {
    closeInfoCard();
    state.currentMeta = data.meta || {};
    if (data.too_many) {
      state.currentBuildings = null;
      buildingGroup.clearLayers();
      stationGroup.clearLayers();
      state.layerById.clear();
      buildingLayer = null;
      el.zoomHint.textContent = data.message || "지도를 확대하면 화재 위험도를 볼 수 있습니다.";
      el.zoomHint.classList.remove("hidden");
      setStatusText(data.message || "지도를 확대하면 화재 위험도를 볼 수 있습니다.");
      return;
    }
    el.zoomHint.classList.add("hidden");
    renderBuildings(data.buildings);
    renderStations(data.stations);
    updateSummaryStatus(fromCache);
  }

  async function fetchViewportBuildings() {
    const zoom = map.getZoom();
    if (zoom < 16) {
      if (abortCtrl) abortCtrl.abort();
      closeInfoCard();
      state.currentBuildings = null;
      buildingGroup.clearLayers();
      stationGroup.clearLayers();
      state.layerById.clear();
      buildingLayer = null;
      el.zoomHint.classList.remove("hidden");
      setStatusText("지도를 확대하면 화재 위험도를 볼 수 있습니다.");
      return;
    }

    el.zoomHint.classList.add("hidden");
    const b = map.getBounds();
    const bbox = [
      b.getWest().toFixed(4),
      b.getSouth().toFixed(4),
      b.getEast().toFixed(4),
      b.getNorth().toFixed(4),
    ].join(",");

    if (state.viewportCache.has(bbox)) {
      applyViewportData(state.viewportCache.get(bbox), true);
      return;
    }

    if (abortCtrl) abortCtrl.abort();
    abortCtrl = new AbortController();
    setStatusText("브이월드 건물 분석 중...");

    try {
      const resp = await fetch(`/api/vworld/buildings?bbox=${encodeURIComponent(bbox)}`, {
        signal: abortCtrl.signal,
      });
      const data = await resp.json();
      if (!resp.ok || data.error) {
        setStatusText(data.error || "건물 조회 실패");
        return;
      }
      setCache(bbox, data);
      applyViewportData(data, false);
    } catch (err) {
      if (err.name === "AbortError") return;
      setStatusText(`조회 오류: ${err.message}`);
    }
  }

  async function runSearch() {
    const q = el.searchInput.value.trim();
    if (!q) return;
    el.searchResults.innerHTML = '<div class="sr-item muted">검색 중...</div>';
    el.searchResults.classList.remove("hidden");

    try {
      const resp = await fetch(`/api/vworld/search?q=${encodeURIComponent(q)}`);
      const data = await resp.json();
      const rawItems = data.items || [];
      const seenLabels = new Set();
      const items = rawItems.filter((it) => {
        const t = String(it.title || "").replace(/\s+/g, " ").trim();
        const a = String(it.address || it.category || "").replace(/\s+/g, " ").trim();
        const key = `${t}||${a}`;
        if (seenLabels.has(key)) return false;
        seenLabels.add(key);
        return true;
      });
      if (items.length === 0) {
        el.searchResults.innerHTML = `<div class="sr-item muted">${data.error || "검색 결과가 없습니다."}</div>`;
        return;
      }
      el.searchResults.innerHTML = "";
      items.forEach((it) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sr-item";
        btn.innerHTML = `<strong>${it.title}</strong><span>${it.address || it.category || ""}</span>`;
        btn.addEventListener("click", () => {
          el.searchResults.classList.add("hidden");
          map.flyTo([it.lat, it.lon], 17, { duration: 0.7 });
        });
        el.searchResults.appendChild(btn);
      });
    } catch (err) {
      el.searchResults.innerHTML = `<div class="sr-item muted">검색 오류: ${err.message}</div>`;
    }
  }

  function renderPcyReportModal() {
    if (!state.pcyData) {
      el.pcyModalBody.innerHTML = "<p class='muted-note'>PCY + 본페로니 규칙 데이터를 불러오지 못했습니다.</p>";
      return;
    }
    const meta = state.pcyData.metadata;
    const bench = meta.benchmark || {};
    const pc = bench.pcy || {};
    const bonf = meta.bonferroni || {};
    const topRules = (state.pcyData.rules || []).slice(0, 8);

    const rowsHtml = topRules
      .map(
        (r, i) => `
        <tr>
          <td>${i + 1}</td>
          <td>${r.items.join(" + ")}</td>
          <td><strong>${ruleLift(r).toFixed(2)}</strong> (${r.primary_target})</td>
          <td><code>p ${formatPDisplay(r)}</code></td>
          <td>${r.top_cause}</td>
        </tr>
      `
      )
      .join("");

    el.pcyModalBody.innerHTML = `
      <div class="bench-grid">
        <div class="bench-kpi"><span>6개년 건축물 화재 인덱싱</span><strong>148,338건</strong></div>
        <div class="bench-kpi"><span>본페로니 검증 규칙 (p &lt; 0.000117)</span><strong>${meta.rule_count}개</strong></div>
        <div class="bench-kpi"><span>MinHash 서명 · LSH 구성</span><strong>40 해시 (b=10, r=4)</strong></div>
        <div class="bench-kpi"><span>평균 LSH 후보 탐색 절감률</span><strong>약 95-99% 절감</strong></div>
      </div>

      <div class="discard-box">
        <strong>MMDS 3단계 결합 파이프라인 ( PCY → 본페로니 → MinHash &amp; LSH):</strong><br/>
        1) <code>PCY (k=2)</code> 해시 버킷(${(pc.n_buckets || 32771).toLocaleString()}개)과 비트맵으로 빈발 후보 쌍 압축<br/>
        2) <code>본페로니 보정</code>(단측 Fisher 정확검정, <code>p &lt; 0.05 / ${bonf.m_candidates || 426}</code>)으로 가짜·소표본 규칙 14개 제거 → 검증된 <strong>${meta.rule_count}개</strong> 규칙만 채택<br/>
        3) 채택된 본페로니 규칙을 특징 토큰으로 확장한 뒤 <strong>40-해시 MinHash 서명 + 10-밴드 LSH</strong>로 148,338건 과거 화재 중 가장 유사한 실제 사례와 해당 시군구·관할센터 이력을 실시간 조회하고 <strong>Upstage Solar AI</strong> 브리핑의 근거로 결합합니다.
      </div>

      <h3>주요 본페로니 검증 통과 k=2 복합 화재 위험 쌍 (상위 8개)</h3>
      <table class="bench-table">
        <thead>
          <tr><th>#</th><th>k=2 조건 쌍</th><th>향상도(Lift)</th><th>유의확률(p-value)</th><th>주요 발화요인</th></tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    `;
  }

  function getTimeShortLabel(item) {
    if (item.includes("심야")) return "심야";
    if (item.includes("야간")) return "야간";
    return "주간";
  }

  function getSeasonShortLabel(item) {
    return item.replace("계절:", "") || "봄";
  }

  function updateWeatherBanner() {
    const tLabel = getTimeShortLabel(state.timeItem);
    const sLabel = getSeasonShortLabel(state.seasonItem);
    const tempPart =
      state.temperature !== null && state.temperature !== undefined
        ? `${Number(state.temperature).toFixed(1)}°C · `
        : "";
    if (state.weatherMode === "live") {
      el.weatherText.textContent = `실시간 기상: ${tempPart}습도 ${state.humidity}% · 풍속 ${Number(state.wind).toFixed(1)}m/s (${tLabel}·${sLabel})`;
      el.btnResetLive.classList.add("hidden");
    } else {
      el.weatherText.textContent = `시뮬레이션 중: 습도 ${state.humidity}% · 풍속 ${Number(state.wind).toFixed(1)}m/s (${tLabel}·${sLabel})`;
      el.btnResetLive.classList.remove("hidden");
    }
  }

  function applyLiveWeatherData(w) {
    state.liveWeather = w;
    if (typeof w.temperature === "number") state.temperature = w.temperature;
    if (typeof w.humidity === "number") state.humidity = clamp(Math.round(w.humidity), 0, 100);
    if (typeof w.wind_speed === "number") state.wind = clamp(Number(w.wind_speed), 0, 25);
    if (w.time_item) state.timeItem = w.time_item;
    if (w.season_item) state.seasonItem = w.season_item;

    el.sliderHumidity.value = state.humidity;
    el.sliderWind.value = state.wind;
    document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
    updateEnvUiSync();
  }

  async function fetchLiveWeatherForCenter(force = false) {
    const c = map.getCenter();
    if (
      !force &&
      state.lastWeatherLat !== null &&
      Math.abs(c.lat - state.lastWeatherLat) < 0.02 &&
      Math.abs(c.lng - state.lastWeatherLon) < 0.02
    ) {
      return;
    }
    try {
      const resp = await fetch(`/api/weather?lat=${c.lat.toFixed(4)}&lon=${c.lng.toFixed(4)}`);
      if (!resp.ok) throw new Error("weather fetch failed");
      const w = await resp.json();
      state.lastWeatherLat = c.lat;
      state.lastWeatherLon = c.lng;
      if (force || state.weatherMode === "live") {
        applyLiveWeatherData(w);
        if (state.currentBuildings) restyleAll();
      }
    } catch {
      if (state.temperature === null) updateWeatherBanner();
    }
  }

  function updateEnvUiSync() {
    el.valHumidity.textContent = `${state.humidity}%`;
    el.valWind.textContent = `${Number(state.wind).toFixed(1)} m/s`;
    el.envHumBadge.textContent = getHumidityBasketItem();
    document.querySelectorAll("#time-seg .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.time === state.timeItem);
    });
    document.querySelectorAll("#season-seg .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.season === state.seasonItem);
    });
    updateWeatherBanner();
  }

  function bindEvents() {
    el.btnSearch.addEventListener("click", runSearch);
    el.searchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        runSearch();
      }
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#search-box")) el.searchResults.classList.add("hidden");
    });

    el.btnToggleEnv.addEventListener("click", () => {
      const hidden = el.envPanel.classList.toggle("hidden");
      el.btnToggleEnv.classList.toggle("active", !hidden);
    });

    el.btnResetLive.addEventListener("click", () => {
      state.weatherMode = "live";
      if (state.liveWeather) {
        applyLiveWeatherData(state.liveWeather);
        restyleAll();
      }
      fetchLiveWeatherForCenter(true);
    });

    document.querySelectorAll("#time-seg .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
        state.weatherMode = "sim";
        state.timeItem = btn.dataset.time;
        updateEnvUiSync();
        restyleAll();
      });
    });

    document.querySelectorAll("#season-seg .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
        state.weatherMode = "sim";
        state.seasonItem = btn.dataset.season;
        updateEnvUiSync();
        restyleAll();
      });
    });

    el.sliderHumidity.addEventListener("input", () => {
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      state.weatherMode = "sim";
      state.humidity = Number(el.sliderHumidity.value);
      updateEnvUiSync();
      restyleAll();
    });

    el.sliderWind.addEventListener("input", () => {
      document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
      state.weatherMode = "sim";
      state.wind = Number(el.sliderWind.value);
      updateEnvUiSync();
      restyleAll();
    });

    document.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".preset-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.weatherMode = "sim";
        state.timeItem = btn.dataset.time;
        state.seasonItem = btn.dataset.season;
        state.humidity = Number(btn.dataset.humidity);
        state.wind = Number(btn.dataset.wind);
        el.sliderHumidity.value = state.humidity;
        el.sliderWind.value = state.wind;
        updateEnvUiSync();
        restyleAll();
      });
    });

    el.btnToggleStations.addEventListener("click", () => {
      state.showStations = !state.showStations;
      el.btnToggleStations.classList.toggle("active", state.showStations);
      if (state.showStations) stationGroup.addTo(map);
      else map.removeLayer(stationGroup);
    });

    el.btnCloseInfo.addEventListener("click", closeInfoCard);
    if (el.btnToggleScoreDetail && el.icScoreDetail) {
      el.btnToggleScoreDetail.addEventListener("click", () => {
        const hidden = el.icScoreDetail.classList.toggle("hidden");
        el.btnToggleScoreDetail.textContent = hidden ? "상세 점수 보기" : "상세 점수 닫기";
        el.btnToggleScoreDetail.classList.toggle("active", !hidden);
      });
    }
    if (el.btnGenAiChecklist) {
      el.btnGenAiChecklist.addEventListener("click", requestAiChecklist);
    }

    el.btnOpenPcyModal.addEventListener("click", () => {
      if (el.pcyModal) el.pcyModal.classList.add("hidden");
      window.open("report_lsh.html", "_blank");
    });
    if (el.btnToggleRiskMode) {
      el.btnToggleRiskMode.addEventListener("click", () => {
        state.riskMode = state.riskMode === "property" ? "casualty" : "property";
        const isCas = state.riskMode === "casualty";
        el.btnToggleRiskMode.textContent = isCas ? "🚑 인명피해" : "🔥 재산피해";
        el.btnToggleRiskMode.classList.toggle("active", isCas);
        renderLegend();
        restyleAll();
      });
    }
    el.btnClosePcyModal.addEventListener("click", () => el.pcyModal.classList.add("hidden"));
    el.pcyModal.addEventListener("click", (e) => {
      if (e.target === el.pcyModal) el.pcyModal.classList.add("hidden");
    });

    map.on("moveend", () => {
      clearTimeout(moveTimer);
      moveTimer = setTimeout(() => {
        fetchViewportBuildings();
        fetchLiveWeatherForCenter(false);
      }, 200);
    });
    map.on("zoomend", restyleAll);
  }

  async function init() {
    bindEvents();
    renderLegend();
    updateEnvUiSync();
    await Promise.all([
      (async () => {
        try {
          const pResp = await fetch("data/jochiwon_pcy_bonferroni_rules.json");
          state.pcyData = pResp.ok ? await pResp.json() : null;
        } catch {
          state.pcyData = null;
        }
      })(),
      (async () => {
        try {
          const cResp = await fetch("data/casualty_tree.json");
          state.casualtyTree = cResp.ok ? await cResp.json() : null;
        } catch {
          state.casualtyTree = null;
        }
      })(),
      fetchLiveWeatherForCenter(true),
    ]);
    await fetchViewportBuildings();
  }

  init();
})();
