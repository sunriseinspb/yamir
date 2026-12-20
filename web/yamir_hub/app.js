/* YAMIR Hub Production Frontend Controller (Iteration 3 Design · «Морской воздух» / «Полярная ночь»).
 * Security & epistemic invariants:
 * - Safe DOM construction exclusively via createElement / createElementNS + textContent (zero raw HTML injection).
 * - Strict CSP (`style-src 'self'`): zero inline style strings; palettes, series colors, and SVG geometry via attributes/classes.
 * - Zero interpolation across null gaps (`missing != 0`); strict per-device source separation (`source_id`).
 * - Preserves 3D Living Sphere v4, Circle Voice, iOS WKWebView native bridge, Mac NeuroLab proxy, Web BLE Polar,
 *   2-step local VLM lab wizard, R2 body reconciliation + D-022 archive + OCC expected_version, and companion shared intakes.
 */
(() => {
  "use strict";
  const I18N = window.YamirI18n;

  /* ==================== CONSTANTS & LABELS ==================== */

  const TAG_LABELS_RU = {
    work_task: "Работа",
    focus: "Фокус",
    meeting: "Встреча",
    call: "Созвон",
    interruption: "Гости",
    break: "Перерыв",
    coffee: "Кофе",
    meal: "Еда",
    walk: "Прогулка",
    fatigue: "Усталость",
    tension: "Напряжение",
    commute_walk: "Шёл пешком / дорога",
    workout: "Нагрузка / спорт",
    stress_call: "Созвон / стресс",
    caffeine: "Кофеин",
    late_sleep: "Поздно лёг",
    unexplained: "Причина неясна",
    movement: "Прогулка",
    food_caffeine: "Еда и кофе",
    emotion: "Эмоции",
    sleep: "Сон",
    energy: "Энергия",
    experiment: "Эксперимент",
    unknown: "Другое",
  };

  const LOCATION_CHOICES_RU = [
    { key: "home", label: "Дома" },
    { key: "work", label: "Работа" },
    { key: "outside", label: "В дороге" },
  ];

  const ROOM_LABELS_RU = {
    living_room: "Гостиная",
    bedroom: "Спальня",
    hall: "Коридор",
    desk: "Кабинет",
  };

  const EVENT_CAT_RU = {
    meeting: "Встреча",
    focus: "Фокус",
    health: "Здоровье",
    habit: "Привычка",
    personal: "Личное",
  };

  const CADENCE_LABELS_RU = {
    calendar_window: "По окну в календаре",
    interval_timer: "Таймер (через N мин)",
    custom_time: "По времени",
    daily_morning: "Утром",
    daily_evening: "Вечером",
    on_session_start: "В начале сеанса",
    after_session: "После сеанса",
    none: "Выключено",
  };

  const TRIGGER_MODE_LABELS_RU = {
    muse_session: "В сеансе Muse",
    calendar_window: "По окну в календаре",
    interval_timer: "Таймер (через N мин)",
    fixed_time: "По времени",
    daily_checkin: "Ежедневная отметка",
  };

  const PING_CHANNEL_LABELS_RU = {
    push: "iOS Push",
    telegram: "Telegram",
    voice: "Голос",
  };

  const TRIAGE_LABELS_RU = {
    new: "Новые",
    saved: "Отложены",
    accepted: "В гипотезах",
    reviewed: "Прочитаны",
    dismissed: "Отбракованы",
    all: "Все",
  };

  const SPHERE_LABELS_RU = {
    all: "Все телесные",
    health: "Здоровье и добавки",
    nutrition: "Питание и ГЭРБ",
    sleep: "Сон и режим",
    personal_care: "Личный уход",
    wardrobe_and_shoes: "Гардероб и обувь",
    home_and_maintenance: "Дом и быт",
    rest_and_social: "Отдых и близкие",
    shopping_and_finance: "Покупки и финансы",
  };

  // YAMIR Hub focuses strictly on body/medical spheres (household spheres live in companion app).
  const YAMIR_BODY_SPHERES = new Set(["health", "nutrition", "sleep"]);
  const YAMIR_SPHERE_FILTER_KEYS = ["all", "health", "nutrition", "sleep"];
  const D022_ARCHIVED_INTERVENTION_IDS = new Set([
    "yamir-supp-aspen-bark",
    "yamir-supp-laktofiltrum",
    "yamir-supp-perseflor",
    "yamir-supp-alekseeva-fiber",
  ]);
  const D022_VERDICT_FALLBACK_RU = {
    "yamir-supp-aspen-bark": "Архив D-022: неясная стандартизация и салицилат-подобные гликозиды — риск раздражения ЖКТ при ГЭРБ.",
    "yamir-supp-laktofiltrum": "Архив D-022: сорбент без острых показаний не нужен, снижает всасывание базовых добавок.",
    "yamir-supp-perseflor": "Архив D-022: содержит мяту — расслабляет сфинктер пищевода и усиливает ГЭРБ.",
    "yamir-supp-alekseeva-fiber": "Архив D-022: содержит инулин (усиливает вздутие/газы), заменено чистым псиллиумом.",
  };

  const INVENTORY_STATUS_RU = {
    in_stock: "В наличии",
    low: "Мало",
    empty: "Закончилось",
    missing: "Нет дома",
    unknown: "Не уточнено",
  };

  const APPROVAL_STATUS_RU = {
    pending_review: "Ждёт проверки",
    confirmed: "Подтверждено",
    edited: "Изменено",
    rejected: "Отклонено",
  };

  const SCHEDULE_RU = {
    morning: "Утром",
    evening: "Вечером",
    with_food: "С едой",
    prn: "По ситуации",
    other: "По плану",
  };

  const PARTSTAT_ICONS = {
    ACCEPTED: "✓",
    TENTATIVE: "?",
    DECLINED: "✕",
  };

  const RU_WEEKDAYS = [
    "Воскресенье", "Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота",
  ];
  const RU_MONTHS_GEN = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
  ];
  const RU_MONTHS_SHORT = [
    "янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек",
  ];

  const HOME_CITIES = {
    london: { city_en: "London", city_ru: "Лондон", lat: 51.5074, lon: -0.1278 },
    new_york: { city_en: "New York", city_ru: "Нью-Йорк", lat: 40.7128, lon: -74.006 },
    san_francisco: { city_en: "San Francisco", city_ru: "Сан-Франциско", lat: 37.7749, lon: -122.4194 },
    berlin: { city_en: "Berlin", city_ru: "Берлин", lat: 52.52, lon: 13.405 },
    tokyo: { city_en: "Tokyo", city_ru: "Токио", lat: 35.6762, lon: 139.6503 },
    moscow: { city_en: "Moscow", city_ru: "Москва", lat: 55.7558, lon: 37.6173 },
    sochi: { city_en: "Sochi", city_ru: "Сочи", lat: 43.5855, lon: 39.7231 },
  };
  function getCityLabel(prefs) {
    const raw = prefs && prefs.city_ru ? String(prefs.city_ru).trim() : "";
    if (!raw) return I18N.isEn() ? "Local City" : "Ваш город";
    const hit = Object.values(HOME_CITIES).find((c) => c.city_ru === raw || c.city_en === raw);
    return hit ? (I18N.isEn() ? hit.city_en : hit.city_ru) : I18N.t(raw);
  }

  const FOCUS_CATALOG = {
    weight: { title: "Тело и весы", short: "Вес", icon: "scale", unit: "кг", decimals: 1, series: "weight" },
    sleep: { title: "Сон", short: "Сон", icon: "sleep", unit: "ч", decimals: 1, series: "sleep" },
    steps: { title: "Шаги", short: "Шаги", icon: "steps", unit: "шагов", decimals: 0, series: "steps" },
    resting_hr: { title: "Пульс в покое", short: "Пульс покоя", icon: "heart", unit: "уд/мин", decimals: 0, series: "resting_hr" },
    hrv: { title: "HRV (ночь)", short: "HRV", icon: "pulse", unit: "мс", decimals: 0, series: "hrv" },
    home_env: { title: "Среда дома", short: "Дома", icon: "house", unit: "°C", decimals: 1, series: "temp" },
  };

  const SUPPLEMENT_GUIDE = [
    {
      key: "vitamin_d",
      title: "Витамин D",
      subtitle: "25(OH)D и сезонность",
      labKey: "vitamin_d",
      note: "Для оценки обеспеченности используют анализ 25(OH)D. По длине зимнего дня или самочувствию уровень витамина определить нельзя.",
      sourceTitle: "Справочник NIH ODS · Vitamin D",
      sourceDate: "Актуализация базы: 2026",
      url: "https://ods.od.nih.gov/factsheets/vitaminD-healthProfessional/",
      question: "Есть ли у меня основания проверить или скорректировать уровень 25(OH)D?",
    },
    {
      key: "magnesium",
      title: "Магний",
      subtitle: "Совместимость с препаратами",
      labKey: "magnesium",
      note: "Магний может снижать всасывание некоторых антибиотиков и бисфосфонатов; важно учитывать форму и разнос по времени.",
      sourceTitle: "Справочник NIH ODS · Magnesium",
      sourceDate: "Актуализация базы: 2026",
      url: "https://ods.od.nih.gov/factsheets/magnesium-HealthProfessional/",
      question: "Как безопасно сочетать форму и время приёма магния с моими текущими курсами?",
    },
    {
      key: "omega3",
      title: "Омега-3",
      subtitle: "Рацион и состав ЭПК/ДГК",
      labKey: "omega3_index",
      note: "ЭПК и ДГК поступают в том числе с жирной рыбой. Учёт рациона важен до подбора дополнительной дозы.",
      sourceTitle: "Справочник NIH ODS · Omega-3 Fatty Acids",
      sourceDate: "Актуализация базы: 2026",
      url: "https://ods.od.nih.gov/factsheets/omega3fattyacids-consumer/",
      question: "Как оценить достаточность ЭПК и ДГК с учётом моего обычного рациона?",
    },
    {
      key: "zinc",
      title: "Цинк",
      subtitle: "Суммарная доза и медь",
      labKey: "zinc",
      note: "Длительный приём высоких доз цинка может мешать усвоению меди. Стоит проверять суммарное поступление из всех комплексов.",
      sourceTitle: "Справочник NIH ODS · Zinc",
      sourceDate: "Актуализация базы: 2026",
      url: "https://ods.od.nih.gov/factsheets/Zinc-HealthProfessional/",
      question: "Как учесть суммарную дозу цинка из всех моих добавок и не снизить медь?",
    },
  ];

  const PALETTES = [
    { key: "mist", label: "Морской воздух", theme: "light", color: "#edf5f1" },
    { key: "polar", label: "Полярная ночь", theme: "dark", color: "#0c1423" },
    { key: "ice", label: "Иней", theme: "light", color: "#f3f7fc" },
    { key: "lily", label: "Сирень", theme: "light", color: "#f6f5fc" },
    { key: "amethyst", label: "Аметист", theme: "dark", color: "#181527" },
    { key: "graphite", label: "Графит", theme: "dark", color: "#151821" },
  ];

  const SIGN_NAMES = ["Орбита", "Горизонт", "Течение", "Полюс"];

  const SEA_ACCENTS = [
    { key: "cobalt", label: "Кобальт" },
    { key: "iris", label: "Ирис" },
    { key: "clay", label: "Терракота" },
  ];

  const SOURCE_LABELS_RU = {
    apple_health_iphone: "iPhone · Apple Health",
    google_health_live: "Fitbit · Google Health",
    withings_body_smart: "Withings Body Smart",
    ha_env: "Дом · климат",
    muse_athena: "Muse S Athena",
    polar_ble: "Polar BLE",
    omron_connect: "OMRON",
    tg_z8: "Telegram Z8",
  };

  function humanSourceName(srcId, fallback) {
    if (!srcId) return fallback || "Прибор";
    return SOURCE_LABELS_RU[srcId] || fallback || srcId;
  }

  /* ==================== APPLICATION STATE ==================== */

  const state = {
    activeTab: "today",
    targetDate: null,
    todayLocalDate: null,
    offline: false,
    outbox: [],
    look: { light: "mist", dark: "polar", current: "mist", sign: 0, accent: "cobalt" },
    prefs: null,
    todayData: null,
    activeProbe: null,
    sphere: null,
    layersOn: false,
    sse: null,
    draft: { energy: null, tag: "", note: "", location_context: "" },
    // Timeline state
    timelineMode: "period", // "period" | "day" | "compare" | "detail"
    timelineSpan: 14,
    timelineDate: null,
    timelineFrom: null,
    timelineTo: null,
    timelineArchive: false,
    timelineCursor: null,
    timelineCursorDate: null,
    timelineLanes: new Set(["body", "climate", "meetings", "marks", "mind"]),
    timelineDetailMetric: "energy",
    timelineDetailSource: null,
    timelineDetailIdx: -1,
    timelineData: null,
    timelineDayData: null,
    // Lab state
    labSubTab: "trials", // "trials" | "radar" | "sensor" | "tests"
    labData: null,
    pastTrialsExpanded: false,
    calendarWindow: null,
    activeTrialTimers: [],
    planViewDay: "today", // "today" | "tomorrow"
    radarFilter: "new",
    cogStudioMode: "plan", // "state_check" | "warmup_training"
    cogStudioData: null,
    cogHistoryExpanded: false,
    // Me state
    meLayer: "overview", // "overview" | "health" | "system" | "settings"
    meMedsView: "courses", // "courses" | "guide"
    meLoaded: false,
    meData: null,
    guideData: null,
    guideOpenedSlug: null,
    guideSavingQuestion: false,
    reconData: null,
    reconRequest: null,
    reconDecision: null,
    reconSphere: "all",
    questionnaireOpen: false,
    questionnaireDraft: null,
    labsDetailsExpanded: false,
    markerCatalog: [],
    labDraftRows: [],
    // Sheet drawer stack
    sheetStack: [],
    currentSheet: null,
    previousFocus: null,
    // Activity pulse
    lastActivityPulse: null,
    // Cognitive test runner
    cogRun: null,
    cogWaitTimer: null,
    cogClockTimer: null,
  };

  /* ==================== SAFE DOM & SVG PRIMITIVES ==================== */

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    const isUserTxt = Boolean(attrs && attrs["data-user-text"] === "1");
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v === null || v === undefined) return;
        if (k === "className") {
          node.className = String(v);
        } else if (k === "textContent") {
          const tn = document.createTextNode("");
          if (isUserTxt) tn.nodeValue = String(v); else I18N.bindText(tn, String(v));
          node.appendChild(tn);
        } else if (k === "value") {
          node.value = String(v);
        } else if (k === "checked") {
          node.checked = Boolean(v);
        } else if (k === "disabled") {
          node.disabled = Boolean(v);
        } else if (k === "open") {
          node.open = Boolean(v);
        } else if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (k === "aria-label" || k === "title" || k === "placeholder") {
          I18N.bindAttr(node, k, String(v));
        } else {
          node.setAttribute(k, String(v));
        }
      });
    }
    children.flat().forEach((c) => {
      if (c === null || c === undefined || c === false) return;
      if (typeof c === "string" || typeof c === "number") {
        const tn = document.createTextNode("");
        if (isUserTxt) tn.nodeValue = String(c); else I18N.bindText(tn, String(c));
        node.appendChild(tn);
      } else {
        node.appendChild(c);
      }
    });
    return node;
  }

  function svgEl(tag, attrs, ...children) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v === null || v === undefined) return;
        if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (k === "className") {
          node.setAttribute("class", String(v));
        } else if (k === "tabIndex") {
          node.setAttribute("tabindex", String(v));
        } else if (k === "aria-label" || k === "title") {
          I18N.bindAttr(node, k, String(v));
        } else {
          node.setAttribute(k, String(v));
        }
      });
    }
    children.flat().forEach((c) => {
      if (c === null || c === undefined || c === false) return;
      if (typeof c === "string" || typeof c === "number") {
        const tn = document.createTextNode("");
        I18N.bindText(tn, String(c));
        node.appendChild(tn);
      } else {
        node.appendChild(c);
      }
    });
    return node;
  }

  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }
  const uSpan = (s) => el("span", { "data-user-text": "1", textContent: String(s ?? "") });
  const isCustomTag = (k) => String(k || "").startsWith("custom:");
  const joinParts = (arr, sep = " · ") => arr.filter((x) => x !== null && x !== undefined && x !== "").flatMap((x, i) => (i ? [sep, x] : [x]));
  function setBoundText(node, rawStr) {
    if (!node) return;
    if (node.childNodes.length === 1 && node.firstChild.nodeType === 3) I18N.bindText(node.firstChild, String(rawStr ?? ""));
    else { clear(node); const tn = document.createTextNode(""); I18N.bindText(tn, String(rawStr ?? "")); node.appendChild(tn); }
  }

  function isD022ArchivedItem(item) {
    if (!item || typeof item !== "object") return false;
    const id = item.item_id || item.id || "";
    return (
      D022_ARCHIVED_INTERVENTION_IDS.has(id) ||
      Boolean(item.d022_archived) ||
      item.approval_status === "rejected"
    );
  }

  function extractReading(raw) {
    if (raw === null || raw === undefined) return null;
    if (typeof raw === "number" || typeof raw === "string") return { num: raw, text: String(raw), unit: "" };
    if (typeof raw === "object") {
      const num = raw.value_num !== null && raw.value_num !== undefined ? raw.value_num : null;
      const text = raw.value_text !== null && raw.value_text !== undefined ? String(raw.value_text) : "";
      const unit = raw.unit ? String(raw.unit) : "";
      return { num, text, unit };
    }
    return null;
  }

  function buildCalendarMetaBlock(ev) {
    const hasOrg = Boolean(ev && ev.organizer);
    const attendees = ev && Array.isArray(ev.attendees) ? ev.attendees : [];
    const hasDesc = Boolean(ev && ev.description);
    const hasLoc = Boolean(ev && ev.location);
    if (!hasOrg && attendees.length === 0 && !hasDesc && !hasLoc) return null;
    const wrap = el("div", { className: "cal-meta-block" });
    if (hasOrg) wrap.appendChild(el("small", null, "Организатор:", " ", uSpan(ev.organizer)));
    if (hasLoc) wrap.appendChild(el("small", null, "Место:", " ", uSpan(ev.location)));
    if (attendees.length > 0) {
      const names = attendees
        .slice(0, 6)
        .map((a) => `${PARTSTAT_ICONS[a.partstat] ? `${PARTSTAT_ICONS[a.partstat]} ` : ""}${a.name || a.email || ""}`)
        .filter(Boolean)
        .join(", ");
      const extra = attendees.length > 6 ? ` +${attendees.length - 6}` : "";
      wrap.appendChild(el("small", null, `Участники (${attendees.length}):`, " ", uSpan(`${names}${extra}`)));
    }
    if (hasDesc) wrap.appendChild(el("small", { "data-user-text": "1", textContent: String(ev.description).slice(0, 260) }));
    return wrap;
  }

  /* ==================== ICON & BRAND SVG LIBRARY ==================== */

  const ICON_SPECS = {
    today: [["circle", { cx: 12, cy: 12, r: 4 }], ["path", { d: "M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2" }]],
    timeline: [["path", { d: "M2 17l5-6 4 3 6-8 5 2M2 21h20" }], ["circle", { cx: 17, cy: 6, r: 1.7, fill: "var(--paper)" }]],
    lab: [["path", { d: "M9 3h6m-5 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M7 15c3-2 7 2 10 0" }]],
    me: [["circle", { cx: 12, cy: 8, r: 4 }], ["path", { d: "M4.5 21a7.5 6.5 0 0 1 15 0" }]],
    receiver: [["circle", { cx: 12, cy: 12, r: 1.9, fill: "currentColor" }], ["path", { d: "M7.8 7.8a6 6 0 0 0 0 8.4m8.4 0a6 6 0 0 0 0-8.4M5 5a10 10 0 0 0 0 14m14 0a10 10 0 0 0 0-14" }]],
    offline: [["path", { d: "M3 3l18 18M3 9q1.5-1.5 3-2m4-1q6-1 11 3M6 13q2-2 5-2m6 1 1 1m-9 4q3-3 6 0m-3 3h.1" }]],
    palette: [["circle", { cx: 7.5, cy: 10, r: 1 }], ["circle", { cx: 12, cy: 7, r: 1 }], ["circle", { cx: 16.5, cy: 10, r: 1 }], ["path", { d: "M12 3a9 9 0 1 0 0 18c2 0 2.7-1.6 1.8-3.1-1.3-2.2.3-3.4 2.2-3.4h2q3 0 3-3A9 9 0 0 0 12 3Z" }]],
    moon: [["path", { d: "M20.7 14.2A9 9 0 0 1 9.8 3.3a9 9 0 1 0 10.9 10.9Z" }]],
    options: [["path", { d: "M3 7h3m4 0h11M3 17h11m4 0h3" }], ["circle", { cx: 8, cy: 7, r: 2.3 }], ["circle", { cx: 16, cy: 17, r: 2.3 }]],
    calendar: [["rect", { x: 3, y: 5, width: 18, height: 16, rx: 3 }], ["path", { d: "M7 3v4m10-4v4M3 10h18M8 14h.1m3.9 0h.1m3.9 0h.1M8 17.5h.1m3.9 0h.1" }]],
    layers: [["path", { d: "m2 8 10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5" }]],
    mic: [["rect", { x: 9, y: 2, width: 6, height: 13, rx: 3 }], ["path", { d: "M5 11v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6" }]],
    sleep: [["path", { d: "M3 6v14m18-6v6M3 17h18v-4a2 2 0 0 0-2-2h-9v6M4 13h6" }], ["circle", { cx: 7, cy: 10, r: 2 }]],
    heart: [["path", { d: "M12 21S2 15 2 8.7C2 3.1 8 1.5 12 6c4-4.5 10-2.9 10 2.7C22 15 12 21 12 21Z" }], ["path", { d: "M5 12h3l2-3 3 6 2-3h4" }]],
    steps: [["path", { d: "M4.5 13C3 11 2.3 7 4 4c1.7-3 5.3-2.3 5.7 2.4.2 2.3-.9 4.1-.8 6.1ZM5 16h4c.5 4-4 4.7-4 0Zm14.5.5C21 14 21.7 10 20 7c-1.7-3-5.3-2.3-5.7 2.4-.2 2.3.9 4.1.8 6.1ZM19 19h-4c-.5 4 4 4.7 4 0Z" }]],
    house: [["path", { d: "M2 11 12 3l10 8M5 9v10q0 2 2 2h10q2 0 2-2V9" }], ["path", { d: "M11 12.5v3a1.6 1.6 0 1 0 2 0v-3a1 1 0 0 0-2 0" }]],
    scale: [["rect", { x: 3, y: 3, width: 18, height: 18, rx: 4.5 }], ["path", { d: "M7 8q5-4 10 0l-2.2 3.5q-2.8-1.7-5.6 0ZM12 10l1-2" }]],
    pen: [["path", { d: "M13 5H6a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-6" }], ["path", { d: "m9 15 .7-3.5L18 3.2c2.2-2.2 5 1 3 3L12.5 15 9 15.7Zm7.2-10.2 3 3" }]],
    drop: [["path", { d: "M12 2c-2.5 4.4-7 8.5-7 12a7 7 0 0 0 14 0c0-3.5-4.5-7.6-7-12ZM8 14c0 2 1.4 3.7 3.2 4" }]],
    muscle: [["path", { d: "m5 7 12 12M7 5l12 12M3 8l5-5m8 18 5-5M4 12l-2-2 8-8 2 2M12 20l2 2 8-8-2-2" }]],
    fat: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 3v9h9M12 12l6.4-6.4" }]],
    info: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 11v5m0-9v.4" }]],
    phone: [["rect", { x: 6, y: 2, width: 12, height: 20, rx: 3 }], ["path", { d: "M10 19h4M11 5h2" }]],
    watch: [["rect", { x: 5, y: 6, width: 14, height: 12, rx: 4 }], ["path", { d: "m8 6 1-4h6l1 4M8 18l1 4h6l1-4m-4-9v3l2 1" }]],
    brain: [["path", { d: "M12 5a3 3 0 0 0-6 1q-4 2-2 6-3 5 2 6a3 3 0 0 0 6 0V5a3 3 0 0 1 6 1q4 2 2 6 3 5-2 6a3 3 0 0 1-6 0M6 6l1 2m11-2-1 2M4 12l3 1m13-1-3 1" }]],
    pulse: [["path", { d: "M2 12h5l3-9 4 18 3-9h5" }]],
    signals: [["path", { d: "M3 18h2V8H3zm8 3h2V3h-2zm8-5h2V9h-2z" }]],
    down: [["path", { d: "m6 9 6 6 6-6" }]],
    right: [["path", { d: "m9 6 6 6-6 6" }]],
    left: [["path", { d: "m15 6-6 6 6 6" }]],
    arrow: [["path", { d: "M4 12h16m-6-6 6 6-6 6" }]],
    diagonal: [["path", { d: "M5 19 19 5H7m12 0v12" }]],
    plus: [["path", { d: "M12 4v16M4 12h16" }]],
    close: [["path", { d: "m6 6 12 12M6 18 18 6" }]],
    check: [["path", { d: "m4 12 5 5L20 6" }]],
    lock: [["rect", { x: 5, y: 10, width: 14, height: 11, rx: 3 }], ["path", { d: "M8 10V7a4 4 0 1 1 8 0v3m-4 4v3" }]],
    grid: [["rect", { x: 3, y: 3, width: 7, height: 7, rx: 2 }], ["rect", { x: 14, y: 3, width: 7, height: 7, rx: 2 }], ["rect", { x: 3, y: 14, width: 7, height: 7, rx: 2 }], ["rect", { x: 14, y: 14, width: 7, height: 7, rx: 2 }]],
    clock: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 6v6l4 2" }]],
    bell: [["path", { d: "M4 17h16l-2-3V9a6 6 0 1 0-12 0v5zM10 20q2 3 4 0M12 2v1" }]],
    pill: [["path", { d: "M4.6 11.6a5.6 5.6 0 0 0 7.8 7.8l7-7a5.6 5.6 0 0 0-7.8-7.8zM8 8l8 8" }]],
    rise: [["path", { d: "M2 17h20M6 21h12m-12-7a6 6 0 0 1 12 0M12 2v3M3 6l2 2m14 0 2-2" }]],
    book: [["path", { d: "M3 4q5-1 9 2 4-3 9-2v15q-5-1-9 2-4-3-9-2zM12 6v15" }]],
    target: [["circle", { cx: 12, cy: 12, r: 9 }], ["circle", { cx: 12, cy: 12, r: 5 }], ["circle", { cx: 12, cy: 12, r: 1 }]],
    more: [["circle", { cx: 5, cy: 12, r: 1.5, fill: "currentColor" }], ["circle", { cx: 12, cy: 12, r: 1.5, fill: "currentColor" }], ["circle", { cx: 19, cy: 12, r: 1.5, fill: "currentColor" }]],
    bolt: [["path", { d: "M14 2 4 14h7l-1 8 10-12h-7z" }]],
    sky: [["path", { d: "M5 18a4 4 0 0 1 0-8 6 6 0 0 1 11.5 1A3.5 3.5 0 1 1 18 18zM4 6l-1-1m5-2v-1m5 2 1-1" }]],
    pin: [["path", { d: "M19 10q0 5-7 12-7-7-7-12a7 7 0 0 1 14 0" }], ["circle", { cx: 12, cy: 10, r: 2 }]],
    coffee: [["path", { d: "M3 8h14v5a6 6 0 0 1-6 6H9a6 6 0 0 1-6-6zM17 9h2a3 3 0 0 1 0 6h-2M4 22h14M7 5V2m5 3V2" }]],
    team: [["circle", { cx: 8.5, cy: 8, r: 3.2 }], ["path", { d: "M2 20a6.5 5 0 0 1 13 0M16 5a3 3 0 0 1 0 6m1 4q5 0 5 5" }]],
    pause: [["path", { d: "M8 5v14m8-14v14" }]],
    tag: [["path", { d: "M3 3h9l10 10-9 9L3 12z" }], ["circle", { cx: 8, cy: 8, r: 1.2, fill: "currentColor" }]],
    arrowUp: [["path", { d: "M12 20V4m-7 7 7-7 7 7" }]],
    wind: [["path", { d: "M3 8h11a3 3 0 1 0-3-3M3 12h15a3 3 0 1 1-3 3M3 16h8a2.5 2.5 0 1 1-2.5 2.5" }]],
  };

  function isMobileViewport() {
    return Boolean(window.matchMedia && window.matchMedia("(max-width: 740px)").matches);
  }

  function tagIconName(tagKey) {
    const map = {
      coffee: "coffee",
      caffeine: "coffee",
      food_caffeine: "coffee",
      meeting: "team",
      interruption: "team",
      break: "pause",
      call: "receiver",
      stress_call: "receiver",
      walk: "steps",
      commute_walk: "steps",
      movement: "steps",
      workout: "bolt",
      focus: "target",
      work_task: "pen",
      fatigue: "moon",
      sleep: "moon",
      late_sleep: "moon",
      meal: "drop",
      tension: "pulse",
      energy: "bolt",
    };
    return map[tagKey] || "tag";
  }

  function makeIcon(name, size = 19) {
    const spec = ICON_SPECS[name] || ICON_SPECS.info;
    return svgEl(
      "svg",
      {
        "aria-hidden": "true",
        width: size,
        height: size,
        viewBox: "0 0 24 24",
        fill: "none",
        stroke: "currentColor",
        "stroke-width": "1.65",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      },
      spec.map(([t, a]) => svgEl(t, a))
    );
  }

  function makeBrandGlyph(signIdx, size = 32) {
    const svg = svgEl("svg", {
      "aria-hidden": "true",
      width: size,
      height: size,
      viewBox: "0 0 40 40",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": signIdx === 0 ? "1.45" : "1.8",
      "stroke-linecap": "round",
    });
    if (signIdx === 0) {
      for (let i = 0; i < 7; i++) {
        svg.appendChild(
          svgEl("ellipse", {
            cx: 20,
            cy: 20,
            rx: (17 - i * 0.77).toFixed(2),
            ry: (16 - i * 1.72).toFixed(2),
            transform: `rotate(${i * 14 - 60} 20 20)`,
          })
        );
      }
    } else if (signIdx === 1) {
      svg.appendChild(svgEl("circle", { cx: 20, cy: 20, r: 17 }));
      svg.appendChild(svgEl("path", { d: "M4 23h32M6 28h28M11 33h18M11 23a9 9 0 0 1 18 0" }));
      svg.appendChild(svgEl("circle", { cx: 20, cy: 9, r: 1.6, fill: "currentColor", stroke: "none" }));
    } else if (signIdx === 2) {
      for (let i = 0; i < 8; i++) {
        const dx = Math.pow(i - 3.5, 2) * 0.57;
        svg.appendChild(
          svgEl("path", {
            d: `M${(3 + dx).toFixed(1)} ${(7 + 3.45 * i).toFixed(1)} C18 ${(26 + i * 2.35).toFixed(1)} 22 ${(-3 + 2.7 * i).toFixed(1)} ${(37 - dx).toFixed(1)} ${(9 + 3.45 * i).toFixed(1)}`,
          })
        );
      }
    } else {
      svg.appendChild(svgEl("path", { d: "M20 2C21.7 14 26 18.5 38 20 26 21.5 21.7 26 20 38 18.3 26 14 21.5 2 20 14 18.5 18.3 14 20 2Z", fill: "currentColor", stroke: "none" }));
      svg.appendChild(svgEl("path", { d: "M14 4A17 17 0 0 0 4 14m22 22a17 17 0 0 0 10-10M26 4a17 17 0 0 1 10 10M4 26a17 17 0 0 0 10 10" }));
      svg.appendChild(svgEl("circle", { cx: 20, cy: 20, r: 2, fill: "var(--paper)", stroke: "none" }));
    }
    return svg;
  }

  function hydrateStaticIcons() {
    document.querySelectorAll("[data-icon]").forEach((host) => {
      const iconName = host.getAttribute("data-icon");
      const size = host.classList.contains("tab-icon") ? 19 : 18;
      clear(host);
      host.appendChild(makeIcon(iconName, size));
    });
    renderBrandMark();
    buildOrbitDialSvg();
  }

  function renderBrandMark() {
    const host = document.getElementById("brandMarkHost");
    if (!host) return;
    clear(host);
    host.appendChild(makeBrandGlyph(state.look.sign || 0, 32));
  }

  function buildOrbitDialSvg() {
    const svg = document.getElementById("orbitDialSvg");
    if (!svg) return;
    clear(svg);
    const gOuter = svgEl("g", { stroke: "currentColor" });
    gOuter.appendChild(svgEl("circle", { r: 178, opacity: "0.45" }));
    const gTicks = svgEl("g", { opacity: "0.78" });
    for (let i = 0; i < 96; i++) {
      gTicks.appendChild(
        svgEl("path", {
          d: `M0 -169v${i % 8 ? 3 : 8}`,
          transform: `rotate(${(i * 3.75).toFixed(2)})`,
        })
      );
    }
    gOuter.appendChild(gTicks);
    gOuter.appendChild(svgEl("ellipse", { rx: 224, ry: 108, transform: "rotate(-23)", "stroke-width": "0.85", opacity: "0.6" }));
    gOuter.appendChild(svgEl("ellipse", { rx: 198, ry: 142, transform: "rotate(29)", "stroke-dasharray": "2 5", opacity: "0.68" }));
    svg.appendChild(gOuter);
    svg.appendChild(svgEl("circle", { cx: 126, cy: -126, r: 4.2, fill: "var(--blue)" }));
    svg.appendChild(svgEl("circle", { cx: -170, cy: 42, r: 3.2, fill: "var(--violet)" }));
    svg.appendChild(svgEl("circle", { cx: 88, cy: 152, r: 3.5, fill: "var(--green)" }));
  }

  /* ==================== THEME & LOOK MANAGEMENT ==================== */

  function loadLocalLook() {
    try {
      const saved = JSON.parse(localStorage.getItem("yamir_look_v3") || "null");
      if (saved && typeof saved === "object") {
        state.look = { ...state.look, ...saved };
      } else {
        const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
        state.look.current = prefersDark ? "polar" : "mist";
      }
    } catch (_) {
      /* ignore */
    }
  }

  function applyLook(inkKey, persistRemote) {
    const pal = PALETTES.find((p) => p.key === inkKey) || PALETTES[0];
    state.look.current = pal.key;
    state.look[pal.theme] = pal.key;
    const root = document.documentElement;
    root.dataset.theme = pal.theme;
    root.dataset.ink = pal.key;
    root.dataset.accent = state.look.accent || "cobalt";
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) metaTheme.setAttribute("content", pal.color);
    const themeIconHost = document.getElementById("themeToggleIcon");
    if (themeIconHost) {
      clear(themeIconHost);
      themeIconHost.appendChild(makeIcon(pal.theme === "dark" ? "today" : "moon", 19));
    }
    const themeBtn = document.getElementById("themeToggle");
    if (themeBtn) {
      const thLbl = pal.theme === "dark" ? "Светлая тема" : "Ночная тема";
      I18N.bindAttr(themeBtn, "aria-label", thLbl);
      I18N.bindAttr(themeBtn, "title", thLbl);
    }
    renderBrandMark();
    if (state.sphere && typeof state.sphere.setTheme === "function") {
      state.sphere.setTheme(pal.theme);
      sensorSphere?.setTheme(pal.theme);
    }
    if (yamirAtlas && typeof yamirAtlas.setDark === "function") {
      yamirAtlas.setDark(pal.theme === "dark");
    }
    try {
      localStorage.setItem("yamir_look_v3", JSON.stringify(state.look));
    } catch (_) {
      /* ignore */
    }
    if (persistRemote) {
      apiPost("/api/v1/actions/prefs", {
        ui_look: {
          theme: pal.theme,
          ink: pal.key,
          sign: Number(state.look.sign || 0),
          accent: state.look.accent || "cobalt",
        },
      }).catch(() => {});
    }
  }

  function syncLookFromPrefs(prefs) {
    if (!prefs) return;
    I18N.syncFromPrefs(prefs);
    if (!prefs.ui_look) return;
    const ul = prefs.ui_look;
    if (typeof ul.sign === "number" && ul.sign >= 0 && ul.sign <= 3) state.look.sign = ul.sign;
    if (ul.accent && ["cobalt", "iris", "clay"].includes(ul.accent)) state.look.accent = ul.accent;
    if (ul.ink && PALETTES.some((p) => p.key === ul.ink)) {
      applyLook(ul.ink, false);
    }
  }

  /* ==================== FORMATTING & DATE HELPERS ==================== */

  function fmtNum(n, dec = 1) {
    return I18N.fmtNum(n, dec);
  }

  function fmtSigned(n, dec = 1) {
    if (n === null || n === undefined || !Number.isFinite(Number(n))) return "—";
    const v = Number(n);
    const sign = v < 0 ? "−" : v > 0 ? "+" : "";
    return `${sign}${fmtNum(Math.abs(v), dec)}`;
  }

  function fmtSleepHours(hoursVal) {
    if (hoursVal === null || hoursVal === undefined || !Number.isFinite(Number(hoursVal))) return "—";
    const mins = Math.round(Number(hoursVal) * 60);
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    return I18N.isEn() ? `${h} h ${m} min` : `${h} ч ${m} мин`;
  }

  function fmtHhmm(totalMins) {
    const clamped = Math.max(0, Math.min(1439, Math.round(totalMins)));
    const h = String(Math.floor(clamped / 60)).padStart(2, "0");
    const m = String(clamped % 60).padStart(2, "0");
    return `${h}:${m}`;
  }

  function shiftIsoDate(iso, deltaDays) {
    const parts = String(iso || "").split("-").map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return iso;
    const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + deltaDays));
    return dt.toISOString().slice(0, 10);
  }

  function formatHumanDateRu(iso) {
    if (!iso) return "—";
    const parts = String(iso).split("-").map(Number);
    if (parts.length !== 3) return iso;
    const dt = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    return I18N.t(`${RU_WEEKDAYS[dt.getUTCDay()]}, ${dt.getUTCDate()} ${RU_MONTHS_GEN[dt.getUTCMonth()]}`);
  }

  function formatShortDateRu(iso) {
    if (!iso) return "—";
    const parts = String(iso).slice(0, 10).split("-").map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return String(iso).slice(0, 10);
    return I18N.t(`${parts[2]} ${RU_MONTHS_SHORT[parts[1] - 1]}`);
  }

  function formatMmSs(sec) {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  function makeClientEventId(prefix) {
    const rnd = Math.random().toString(36).slice(2, 10);
    return `${prefix}-${Date.now().toString(36)}-${rnd}`;
  }

  /* ==================== TOAST & API LAYER ==================== */

  let toastTimer = null;
  function notify(msg) {
    const box = document.getElementById("noticeToast");
    if (!box) return;
    if (Array.isArray(msg)) { clear(box); msg.forEach((x) => { if (typeof x === "string") { const tn = document.createTextNode(""); I18N.bindText(tn, x); box.appendChild(tn); } else if (x) box.appendChild(x); }); } else setBoundText(box, String(msg || ""));
    box.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => box.classList.remove("is-visible"), 3200);
  }

  async function apiGet(url) {
    let reqUrl = url;
    if (typeof url === "string" && url.startsWith("/api/v1/") && !/[?&]lang=/.test(url)) {
      reqUrl = `${url}${url.includes("?") ? "&" : "?"}lang=${encodeURIComponent(I18N.getLocale())}`;
    }
    const resp = await fetch(reqUrl, { headers: { Accept: "application/json" }, cache: "no-store" });
    if (!resp.ok) {
      const txt = await resp.text().catch(() => "");
      throw new Error(`HTTP ${resp.status}${txt ? `: ${txt.slice(0, 120)}` : ""}`);
    }
    state.offline = false;
    updateReceiversTopButton();
    return resp.json();
  }

  async function apiPost(url, payload) {
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload || {}),
      cache: "no-store",
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.detail || data.error || `HTTP ${resp.status}`);
      err.status = resp.status;
      throw err;
    }
    state.offline = false;
    updateReceiversTopButton();
    return data;
  }

  // Pending observations live only in this tab, never in shared storage.
  async function flushOutbox() {
    if (!state.outbox.length) return 0;
    const remaining = [];
    let sent = 0;
    let dropped = 0;
    for (const item of state.outbox) {
      try {
        await apiPost(item.url, item.payload);
        sent += 1;
      } catch (err) {
        // Drop permanently invalid 400/422 items so they never stall the web outbox forever
        if (err && (err.status === 400 || err.status === 422)) {
          dropped += 1;
        } else {
          remaining.push(item);
        }
      }
    }
    state.outbox = remaining;
    updateReceiversTopButton();
    state.lastOutboxSummary = `Принято ${sent} · отклонено ${dropped} · осталось в очереди ${remaining.length}`;
    notify(state.lastOutboxSummary);
    return sent;
  }

  function updateMobileStatusStrips() {
    const offBar = document.getElementById("mobileOfflineBanner");
    if (offBar) {
      const showOff = Boolean(state.offline || (state.outbox && state.outbox.length > 0));
      offBar.classList.toggle("is-hidden", !showOff);
      clear(offBar);
      if (showOff) {
        const msg = state.offline
          ? `Офлайн · В очереди ${state.outbox.length}`
          : `Очередь отправки · ${state.outbox.length}`;
        offBar.appendChild(makeIcon(state.offline ? "offline" : "receiver", 18));
        offBar.appendChild(el("span", { className: "grow", textContent: msg }));
        offBar.appendChild(makeIcon("right", 16));
      }
    }

    const liveBar = document.getElementById("mobileLiveSessionBanner");
    if (liveBar) {
      const showLive = Boolean(slState && slState.running && !(state.activeTab === "lab" && state.labSubTab === "sensor"));
      liveBar.classList.toggle("is-hidden", !showLive);
      clear(liveBar);
      if (showLive) {
        const sec = slState.startedAtMs ? Math.floor((Date.now() - slState.startedAtMs) / 1000) : 0;
        liveBar.appendChild(makeIcon("receiver", 18));
        liveBar.appendChild(el("span", { className: "grow", textContent: "Идёт сеанс SensorLab" }));
        liveBar.appendChild(el("b", { className: "mob-live-clock tabular", textContent: formatMmSs(sec) }));
      }
    }
  }

  function updateReceiversTopButton() {
    const btn = document.getElementById("btnOpenReceivers");
    const iconHost = document.getElementById("receiversBtnIcon");
    if (btn && iconHost) {
      btn.classList.toggle("is-offline", state.offline);
      clear(iconHost);
      iconHost.appendChild(makeIcon(state.offline ? "offline" : "receiver", 19));
    }
    updateMobileStatusStrips();
  }

  /* ==================== SVG CHART & RING BUILDERS ==================== */

  function buildSparklineSvg(values, opts = {}) {
    const w = opts.width || 240;
    const h = opts.height || 58;
    const seriesKey = opts.seriesKey || "weight";
    const corridor = opts.corridor || null; // { p10, p50, p90 }
    const focusIdx = typeof opts.focusIdx === "number" ? opts.focusIdx : -1;
    const showGrid = Boolean(opts.showGrid);
    const valid = (values || []).filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v))).map(Number);

    const svg = svgEl("svg", {
      class: "spark-svg",
      "data-series": seriesKey,
      "aria-hidden": "true",
      viewBox: `0 0 ${w} ${h}`,
      fill: "none",
      preserveAspectRatio: "none",
    });

    if (!valid.length) return svg;

    const bounds = [...valid];
    if (corridor && Number.isFinite(corridor.p10) && Number.isFinite(corridor.p90)) {
      bounds.push(Number(corridor.p10), Number(corridor.p90));
    }
    const lo = Math.min(...bounds);
    const hi = Math.max(...bounds);
    const n = values.length;
    const xAt = (i) => Number((6 + (w - 12) * (n > 1 ? i / (n - 1) : 0.5)).toFixed(2));
    const yAt = (v) => Number((hi === lo ? h / 2 : 8 + ((h - 16) * (hi - v)) / (hi - lo)).toFixed(2));

    // A-033 Personal Corridor band (P10-P90 translucent fill + P50 dashed median)
    if (corridor && Number.isFinite(corridor.p10) && Number.isFinite(corridor.p90) && hi !== lo) {
      const yTop = yAt(Number(corridor.p90));
      const yBot = yAt(Number(corridor.p10));
      svg.appendChild(
        svgEl("rect", {
          x: 0,
          y: Math.min(yTop, yBot).toFixed(2),
          width: w,
          height: Math.max(2, Math.abs(yBot - yTop)).toFixed(2),
          fill: "var(--band)",
          opacity: "0.15",
        })
      );
      if (Number.isFinite(corridor.p50)) {
        const yMid = yAt(Number(corridor.p50));
        svg.appendChild(
          svgEl("path", {
            d: `M0 ${yMid}H${w}`,
            stroke: "var(--band)",
            opacity: "0.75",
            "stroke-dasharray": "4 4",
            "vector-effect": "non-scaling-stroke",
          })
        );
      }
    }

    if (showGrid) {
      [8, h / 2, h - 8].forEach((gy) => {
        svg.appendChild(
          svgEl("path", {
            d: `M0 ${gy}H${w}`,
            stroke: "var(--line)",
            "stroke-dasharray": "4 5",
            "vector-effect": "non-scaling-stroke",
          })
        );
      });
    }

    // Gap-preserving segments (NEVER connect across nulls!)
    const segments = [];
    let seg = [];
    values.forEach((raw, i) => {
      if (raw !== null && raw !== undefined && Number.isFinite(Number(raw))) {
        seg.push([xAt(i), yAt(Number(raw))]);
      } else if (seg.length) {
        segments.push(seg);
        seg = [];
      }
    });
    if (seg.length) segments.push(seg);

    segments.forEach((pts) => {
      if (pts.length > 1) {
        const d = `M${pts.map((p) => p.join(",")).join(" L")}`;
        svg.appendChild(
          svgEl("path", {
            d: `${d} V${h} H${pts[0][0]} Z`,
            fill: "currentColor",
            opacity: "0.06",
          })
        );
        svg.appendChild(
          svgEl("path", {
            d,
            stroke: "currentColor",
            class: "spark-stroke",
          })
        );
      }
      pts.forEach(([cx, cy]) => {
        svg.appendChild(svgEl("circle", { cx, cy, r: showGrid ? 3 : 2.5, fill: "currentColor" }));
      });
    });

    const j = focusIdx >= 0 && focusIdx < n ? focusIdx : n - 1;
    if (showGrid && j >= 0) {
      svg.appendChild(
        svgEl("path", {
          d: `M${xAt(j)} 0V${h}`,
          stroke: "currentColor",
          opacity: "0.45",
          "vector-effect": "non-scaling-stroke",
        })
      );
    }
    if (j >= 0 && values[j] !== null && values[j] !== undefined && Number.isFinite(Number(values[j]))) {
      svg.appendChild(
        svgEl("circle", {
          cx: xAt(j),
          cy: yAt(Number(values[j])),
          r: 4.8,
          stroke: "var(--card)",
          "stroke-width": "1.8",
          fill: "currentColor",
        })
      );
    }
    return svg;
  }

  function buildTrialRingSvg(done, total) {
    const safeTotal = Math.max(1, Math.min(60, Math.trunc(total) || 14));
    const logged = Math.trunc(done);
    const safeDone = Number.isFinite(logged) ? Math.max(0, logged) : 0;
    // У длинных проб сужаем штрихи, чтобы между ними оставался зазор.
    const tickWidth = 3.2 * Math.min(1, 30 / safeTotal);
    const svg = svgEl("svg", {
      class: "trial-ring",
      role: "img",
      "aria-label": `Отметки · ${safeDone} из ${safeTotal}`,
      width: 52,
      height: 52,
      viewBox: "-30 -30 60 60",
    });
    for (let i = 0; i < safeTotal; i++) {
      svg.appendChild(
        svgEl("path", {
          d: "M0 -26v5.5",
          stroke: i < safeDone ? "currentColor" : "var(--stroke)",
          "stroke-linecap": "round",
          "stroke-width": tickWidth,
          transform: `rotate(${((i * 360) / safeTotal).toFixed(1)})`,
        })
      );
    }
    const txt = svgEl("text", {
      x: 0,
      y: 5,
      "text-anchor": "middle",
      fill: "currentColor",
      "font-weight": "580",
      "font-size": "15",
    });
    txt.textContent = String(safeDone);
    svg.appendChild(txt);
    return svg;
  }

  /* ==================== SLIDE-OVER / MOBILE BOTTOM INSPECTOR SHEET ==================== */

  function setSheetBackgroundInert(isInert) {
    [
      document.getElementById("mainRegion"),
      document.querySelector(".mobile-nav"),
      document.querySelector(".topbar"),
    ].forEach((node) => {
      if (node) node.inert = Boolean(isInert);
    });
  }

  // Forms use a separate action row so the last field never scrolls behind a button.
  const sheetForms = new Set(["plan-add","plan-rem","trial_draft","reminder","preferences","pushprefs",
    "add_intervention","context","tagsetup","look","focus","eventTags"]);
  const sheetIcons = {
    "plan-add":"pen","plan-rem":"bell",trial_draft:"lab",reminder:"bell",preferences:"target",
    pushprefs:"bell",add_intervention:"pill",context:"pen",tagsetup:"pen",look:"palette",
    focus:"grid",eventTags:"pen",med:"pill",receivers:"receiver",source:"receiver",sync:"clock"
  };

  function sheetInvalid(field, message) {
    if (!field?.isConnected) return;
    const label = field.closest("label") || field.parentElement;
    let hint = label.querySelector(".field-error");
    if (!hint) {
      hint = el("small", {className:"field-error",role:"alert"});
      hint.id = "sheetHint-" + [...field.closest(".sheet-panel").querySelectorAll("input,select,textarea")].indexOf(field);
      const old = field.getAttribute("aria-describedby");
      field.setAttribute("aria-describedby", [old,hint.id].filter(Boolean).join(" "));
      field.setAttribute("aria-invalid","true");
      label.appendChild(hint);
      const reset = () => {
        hint.remove();
        if (old) field.setAttribute("aria-describedby",old); else field.removeAttribute("aria-describedby");
        field.removeAttribute("aria-invalid");
        field.removeEventListener("input",reset);
        field.removeEventListener("change",reset);
      };
      field.addEventListener("input",reset);
      field.addEventListener("change",reset);
    }
    setBoundText(hint,message);
    field.focus({preventScroll:true});
    label.scrollIntoView({block:"nearest",behavior:"instant"});
  }

  function sheetSubmit(action) {
    return async (event) => {
      const button = event.currentTarget;
      const panel = button?.closest(".sheet-panel");
      if (!panel || panel.getAttribute("aria-busy") === "true") return;
      const controls = [...panel.querySelectorAll(".sheet-actions button, .reminder-presets button, .event-options button")].filter(b=>!b.disabled);
      const problem = panel.querySelector(".sheet-problem");
      if (problem) problem.textContent = "";
      panel.setAttribute("aria-busy","true");
      button.setAttribute("aria-busy","true");
      controls.forEach(b=>b.disabled=true);
      try {
        await action(event);
      } catch {
        if (problem && panel.isConnected) setBoundText(problem,"Не удалось подтвердить сохранение. Проверьте соединение и повторите.");
        else notify("Не удалось подтвердить сохранение. Проверьте соединение и повторите.");
      } finally {
        controls.forEach(b=>b.disabled=false);
        panel.removeAttribute("aria-busy");
        button.removeAttribute("aria-busy");
      }
    };
  }

  function updateSheetBounds() {
    const layer = document.getElementById("sheetLayer");
    const viewport = window.visualViewport;
    if (!state.currentSheet || !layer || !viewport) return;
    const zooming = Math.abs(viewport.scale-1) > 0.02;
    const top = zooming ? 0 : Math.max(0, Math.round(viewport.offsetTop));
    const height = Math.max(1,Math.floor(viewport.height));
    // Keep all sizing rules in the stylesheet. Older WebViews use fixed height bands.
    layer.dataset.sheetY = String(top);
    if (!zooming && height < window.innerHeight - 1) {
      layer.dataset.sheetHeight = String(height);
      layer.dataset.fit = String(Math.min(720, Math.max(192, Math.floor(height / 48) * 48)));
    } else {
      delete layer.dataset.sheetHeight;
      delete layer.dataset.fit;
    }
    const active = document.activeElement;
    if (!zooming && active?.matches("input,textarea,select") && layer.contains(active)) {
      active.scrollIntoView({block:"nearest",behavior:"instant"});
    }
  }

  function prepareSheet(panel, body, kind) {
    panel.dataset.kind = kind;
    if (!sheetForms.has(kind)) return;
    // The tags panel also has two navigation rows after its save action.
    const action = kind === "eventTags" ? body.querySelector(":scope > .form-actions") : body.lastElementChild;
    if (!action?.matches("div.form-actions") || !action.querySelector(".primary-btn")) return;
    action.classList.add("sheet-actions");
    const error = el("div", {className:"sheet-problem", role:"alert"});
    panel.append(error,action);
    panel.addEventListener("input",()=>{ error.textContent=""; });
  }


  function openSheet(title, contentBuilder, key) {
    if (!state.currentSheet) {
      state.previousFocus = document.activeElement;
    } else if (key && state.currentSheet.key !== key) {
      saveSheetPosition();
      state.sheetStack.push(state.currentSheet);
    }
    state.currentSheet = { title, contentBuilder, key: key || (typeof title === "string" ? title : "sheet"), scrollTop: 0 };
    drawCurrentSheet();
  }

  function drawCurrentSheet() {
    const layer = document.getElementById("sheetLayer");
    if (!layer || !state.currentSheet) return;
    clear(layer);
    layer.classList.add("is-open");
    layer.setAttribute("aria-hidden", "false");
    setSheetBackgroundInert(true);

    const veil = el("div", { className: "sheet-veil", onClick: () => closeSheet(false) });
    const barChildren = [];
    if (state.sheetStack.length > 0) {
      barChildren.push(
        el("button", { type: "button", className: "square-btn", "aria-label": "Назад", onClick: () => closeSheet(true) }, makeIcon("left", 21))
      );
    }
    const kind = String(state.currentSheet.key).split(":")[0];
    const stTitle = state.currentSheet.title;
    if (sheetIcons[kind] && !state.sheetStack.length) {
      barChildren.push(el("span",{className:"sheet-symbol","aria-hidden":"true"},makeIcon(sheetIcons[kind],20)));
    }
    barChildren.push(stTitle && typeof stTitle === "object" && stTitle.nodeType ? el("h2", { id: "sheetHeading" }, stTitle) : el("h2", { id: "sheetHeading", textContent: stTitle }));
    barChildren.push(
      el("button", { type: "button", className: "square-btn", "aria-label": "Закрыть", onClick: () => closeSheet(false) }, makeIcon("close", 21))
    );

    const bodyNode = el("div", { className: "sheet-body" });
    const built = state.currentSheet.contentBuilder();
    if (Array.isArray(built)) built.forEach((n) => n && bodyNode.appendChild(n));
    else if (built) bodyNode.appendChild(built);

    const sheetBar = el("div", { className: "sheet-bar" }, barChildren);
    let sheetTouchY = null;
    sheetBar.addEventListener("touchstart", (e) => {
      sheetTouchY = e.touches && e.touches[0] ? e.touches[0].clientY : null;
    }, { passive: true });
    sheetBar.addEventListener("touchend", (e) => {
      if (sheetTouchY != null && e.changedTouches && e.changedTouches[0] && e.changedTouches[0].clientY - sheetTouchY > 72) {
        closeSheet(false);
      }
      sheetTouchY = null;
    }, { passive: true });

    const panel = el(
      "section",
      { className: "sheet-panel", tabindex:"-1", role: "dialog", "aria-modal": "true", "aria-labelledby": "sheetHeading" },
      sheetBar,
      bodyNode
    );

    prepareSheet(panel,bodyNode,kind);
    document.documentElement.classList.add("sheet-open");
    layer.appendChild(veil);
    layer.appendChild(panel);
    if (state.currentSheet.scrollTop) {
      bodyNode.scrollTop = state.currentSheet.scrollTop;
    }
    updateSheetBounds();
    window.visualViewport?.addEventListener("resize",updateSheetBounds);
    window.visualViewport?.addEventListener("scroll",updateSheetBounds);
    const restore = state.currentSheet.focusIndex;
    const focus = restore == null ? null : sheetFocusables(panel)[restore];
    (focus || panel).focus({preventScroll:true});
  }

  function sheetFocusables(panel) {
    return [...panel.querySelectorAll("button,a[href],input,select,textarea,summary,[tabindex]:not([tabindex='-1'])")]
      .filter(n => !n.disabled && n.tabIndex >= 0 && n.getClientRects().length &&
        (!n.checkVisibility || n.checkVisibility()) && !n.closest("[inert]"));
  }

  function saveSheetPosition() {
    const panel = document.querySelector("#sheetLayer .sheet-panel");
    if (!panel || !state.currentSheet) return;
    state.currentSheet.scrollTop = panel.querySelector(".sheet-body")?.scrollTop || 0;
    state.currentSheet.focusIndex = sheetFocusables(panel).indexOf(document.activeElement);
  }

  function refreshCurrentSheet() {
    if (!state.currentSheet) return;
    saveSheetPosition();
    drawCurrentSheet();
  }

  function closeSheet(popBack) {
    const prevKey = state.currentSheet && state.currentSheet.key;
    if (prevKey === "sphere_layers") {
      state.sphere?.setCutaway(Boolean(state.layersOn));
    }
    if (popBack && state.sheetStack.length > 0) {
      state.currentSheet = state.sheetStack.pop();
      drawCurrentSheet();
      return;
    }
    state.sheetStack = [];
    state.currentSheet = null;
    window.visualViewport?.removeEventListener("resize",updateSheetBounds);
    window.visualViewport?.removeEventListener("scroll",updateSheetBounds);
    document.documentElement.classList.remove("sheet-open");
    const layer = document.getElementById("sheetLayer");
    if (layer) {
      clear(layer);
      layer.classList.remove("is-open");
      layer.setAttribute("aria-hidden", "true");
    }
    if (!state.cogRun) {
      setSheetBackgroundInert(false);
    }
    if (state.previousFocus && state.previousFocus.isConnected) {
      state.previousFocus.focus({ preventScroll: true });
    }
  }

  function makeRowBtn(iconName, title, sub, tail, onClick) {
    const subEl = !sub ? null : (typeof sub === "object" && sub.nodeType ? el("small", null, sub) : Array.isArray(sub) ? (sub.length ? el("small", null, ...sub) : null) : el("small", { textContent: sub }));
    return el(
      "button",
      { type: "button", className: "row-btn", onClick },
      makeIcon(iconName, 20),
      el("span", { className: "grow" }, title, subEl),
      tail ? el("span", { className: "row-end", textContent: String(tail) }) : null,
      makeIcon("right", 16)
    );
  }

  function makePairRow(label, value, seriesKey) {
    const pin = seriesKey ? el("i", { className: "series-pin", "data-series": seriesKey }) : null;
    const left = Array.isArray(label) ? el("span", null, pin, ...label) : el("span", null, pin, label);
    const right = value && typeof value === "object" && value.nodeType ? el("b", null, value) : el("b", { textContent: value == null ? "—" : String(value) });
    return el("div", { className: "pair-row" }, left, right);
  }

  function makeFold(title, sub, bodyNodes, openDefault) {
    return el(
      "details",
      { className: "fold-box", open: Boolean(openDefault) },
      el(
        "summary",
        null,
        el("span", { className: "grow" }, title, sub ? el("small", { textContent: sub }) : null),
        makeIcon("down", 17)
      ),
      el("div", { className: "fold-body" }, bodyNodes)
    );
  }

  /* ==================== NATIVE iOS BRIDGE & CIRCLE VOICE ==================== */

  function hasNativeIOS() {
    return Boolean(
      window.webkit &&
        window.webkit.messageHandlers &&
        window.webkit.messageHandlers.yamirNative
    );
  }

  function postNativeIOS(msg) {
    if (!hasNativeIOS()) return false;
    try {
      window.webkit.messageHandlers.yamirNative.postMessage(msg);
      return true;
    } catch (_) {
      return false;
    }
  }

  const normTtsMode = (v) => (["local_neural", "client_native", "browser_speech", "off"].includes(v) ? v : "local_neural");
  const voiceState = {
    recording: false,
    busy: false,
    ttsMode: normTtsMode((() => { try { return localStorage.getItem("yamir_tts_v1"); } catch (_) { return null; } })()),
    audioCtx: null,
    stream: null,
    source: null,
    processor: null,
    pcmChunks: [],
    sampleRate: 16000,
    lastTranscript: "",
    lastReply: "",
  };

  function encodeFloat32To16kWavBase64(chunks, srcRate) {
    let totalLen = 0;
    for (let i = 0; i < chunks.length; i++) totalLen += chunks[i].length;
    const merged = new Float32Array(totalLen);
    let offset = 0;
    for (let i = 0; i < chunks.length; i++) {
      merged.set(chunks[i], offset);
      offset += chunks[i].length;
    }
    const targetRate = 16000;
    const ratio = srcRate / targetRate;
    const outLen = Math.max(1, Math.floor(merged.length / ratio));
    const pcm16 = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const idx = Math.min(merged.length - 1, Math.floor(i * ratio));
      const s = Math.max(-1, Math.min(1, merged[idx]));
      pcm16[i] = s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff);
    }
    const byteLen = pcm16.length * 2;
    const buf = new ArrayBuffer(44 + byteLen);
    const dv = new DataView(buf);
    const writeAscii = (pos, str) => {
      for (let i = 0; i < str.length; i++) dv.setUint8(pos + i, str.charCodeAt(i));
    };
    writeAscii(0, "RIFF");
    dv.setUint32(4, 36 + byteLen, true);
    writeAscii(8, "WAVE");
    writeAscii(12, "fmt ");
    dv.setUint32(16, 16, true);
    dv.setUint16(20, 1, true);
    dv.setUint16(22, 1, true);
    dv.setUint32(24, targetRate, true);
    dv.setUint32(28, targetRate * 2, true);
    dv.setUint16(32, 2, true);
    dv.setUint16(34, 16, true);
    writeAscii(36, "data");
    dv.setUint32(40, byteLen, true);
    let p = 44;
    for (let i = 0; i < pcm16.length; i++, p += 2) dv.setInt16(p, pcm16[i], true);
    const bytes = new Uint8Array(buf);
    let bin = "";
    const step = 0x8000;
    for (let i = 0; i < bytes.length; i += step) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + step));
    }
    return btoa(bin);
  }

  async function playVoiceReplyAudio(res) {
    if (res.audio_wav_b64) {
      try {
        const bin = atob(res.audio_wav_b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const AC = window.AudioContext || window.webkitAudioContext;
        if (AC) {
          const ctx = new AC();
          const decoded = await ctx.decodeAudioData(bytes.buffer.slice(0));
          const src = ctx.createBufferSource();
          src.buffer = decoded;
          src.connect(ctx.destination);
          state.sphere?.setState("speaking");
          state.sphere?.setVoiceLevel(0.65);
          await new Promise((resolve) => {
            src.onended = () => { ctx.close().catch(() => {}); resolve(); };
            src.start(0);
          });
          state.sphere?.setVoiceLevel(0);
          state.sphere?.setState(res.sphere_mood || "dmn_rest");
          return;
        }
      } catch (_) {
        /* fallback */
      }
    }
    if ("speechSynthesis" in window && res.reply_text) {
      try {
        window.speechSynthesis.cancel();
        const utt = new SpeechSynthesisUtterance(res.reply_text);
        utt.lang = I18N.isEn() ? "en-US" : "ru-RU";
        state.sphere?.setState("speaking");
        utt.onend = () => {
          state.sphere?.setVoiceLevel(0);
          state.sphere?.setState(res.sphere_mood || "dmn_rest");
        };
        window.speechSynthesis.speak(utt);
      } catch (_) {
        /* ignore */
      }
    }
  }

  async function submitVoiceTurnPayload(payload) {
    const statusEl = document.getElementById("sphereStatusLine");
    const replyEl = document.getElementById("sphereVoiceReply");
    voiceState.busy = true;
    if (statusEl) statusEl.textContent = "ЯМИР слушает и собирает ответ…";
    state.sphere?.setState("thinking");
    state.sphere?.setVoiceLevel(0.28);
    try {
      const res = await apiPost("/api/v1/voice/turn", { ...payload, tts_mode: voiceState.ttsMode });
      voiceState.lastTranscript = res.transcript || "";
      voiceState.lastReply = res.reply_text || "";
      if (replyEl) {
        clear(replyEl);
        if (res.transcript) replyEl.appendChild(el("small", { textContent: `Ты: «${res.transcript}»` }));
        replyEl.appendChild(el("div", { textContent: res.reply_text || "" }));
        replyEl.classList.remove("is-hidden");
      }
      if (statusEl) statusEl.textContent = "Ответ готов";
      if (res.action_taken === "observation_logged" || res.action_taken === "trial_checkin_logged") {
        loadToday(state.targetDate);
      }
      await playVoiceReplyAudio(res);
    } catch (err) {
      if (statusEl) statusEl.textContent = `Голосовой канал недоступен: ${err.message}`;
      state.sphere?.setVoiceLevel(0);
      state.sphere?.setState("dmn_rest");
    } finally {
      voiceState.busy = false;
      if (state.currentSheet && state.currentSheet.key === "voice") refreshCurrentSheet();
    }
  }

  function setMobVoiceListeningUi(on) {
    const mobBtn = document.getElementById("btnMobVoice");
    if (!mobBtn) return;
    mobBtn.classList.toggle("is-listening", Boolean(on));
    mobBtn.setAttribute("aria-pressed", on ? "true" : "false");
    const lbl = mobBtn.querySelector("span:last-child");
    if (lbl) lbl.textContent = on ? "Отправить" : "Голос";
  }

  function stopMicCaptureAndSend() {
    const btn = document.getElementById("sphereVoiceBtn");
    const micBtn = document.getElementById("btnSphereVoiceMic");
    btn?.setAttribute("aria-pressed", "false");
    micBtn?.classList.remove("is-listening");
    setMobVoiceListeningUi(false);
    voiceState.recording = false;
    try {
      voiceState.processor?.disconnect();
      voiceState.source?.disconnect();
    } catch (_) {}
    if (voiceState.stream) {
      voiceState.stream.getTracks().forEach((t) => t.stop());
      voiceState.stream = null;
    }
    const rate = voiceState.sampleRate || 16000;
    const chunks = voiceState.pcmChunks.slice();
    voiceState.pcmChunks = [];
    if (voiceState.audioCtx) {
      voiceState.audioCtx.close().catch(() => {});
      voiceState.audioCtx = null;
    }
    state.sphere?.setVoiceLevel(0);
    if (!chunks.length) {
      openVoiceSheet();
      return;
    }
    submitVoiceTurnPayload({ audio_wav_b64: encodeFloat32To16kWavBase64(chunks, rate) });
  }

  async function toggleCircleVoice() {
    if (hasNativeIOS()) {
      state.sphere?.pulse();
      postNativeIOS({ cmd: "toggleVoice", ttsMode: voiceState.ttsMode });
      return;
    }
    if (voiceState.busy) return;
    state.sphere?.pulse();
    if (voiceState.recording) {
      stopMicCaptureAndSend();
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      openVoiceSheet();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
      const AC = window.AudioContext || window.webkitAudioContext;
      const ctx = new AC();
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      voiceState.audioCtx = ctx;
      voiceState.stream = stream;
      voiceState.source = source;
      voiceState.processor = proc;
      voiceState.sampleRate = ctx.sampleRate || 48000;
      voiceState.pcmChunks = [];
      voiceState.recording = true;
      proc.onaudioprocess = (ev) => {
        if (!voiceState.recording) return;
        const ch = ev.inputBuffer.getChannelData(0);
        voiceState.pcmChunks.push(new Float32Array(ch));
        let sum = 0;
        for (let i = 0; i < ch.length; i += 4) sum += ch[i] * ch[i];
        const rms = Math.sqrt(sum / Math.max(1, ch.length / 4));
        state.sphere?.setVoiceLevel(Math.min(1, rms * 7.5));
      };
      source.connect(proc);
      proc.connect(ctx.destination);
      document.getElementById("sphereVoiceBtn")?.setAttribute("aria-pressed", "true");
      document.getElementById("btnSphereVoiceMic")?.classList.add("is-listening");
      setMobVoiceListeningUi(true);
      state.sphere?.setState("listening");
      const statusEl = document.getElementById("sphereStatusLine");
      if (statusEl) statusEl.textContent = "Слушаю… нажмите на шар ещё раз, чтобы отправить";
    } catch (_) {
      openVoiceSheet();
    }
  }

  function openVoiceSheet() {
    openSheet("Голос и диалог с ЯМИРом", () => {
      const ttsSel = el(
        "select",
        {
          className: "select-input",
          "aria-label": "Движок голоса",
          onChange: (e) => {
            voiceState.ttsMode = normTtsMode(e.target.value);
            try { localStorage.setItem("yamir_tts_v1", voiceState.ttsMode); } catch (_) {}
          },
        },
        el("option", { value: "local_neural", textContent: "Нейроголос ЯМИРа (локально)" }),
        el("option", { value: "client_native", textContent: "Быстрый голос устройства" })
      );
      ttsSel.value = voiceState.ttsMode;

      const inp = el("textarea", {
        className: "text-area",
        rows: 3,
        maxlength: 400,
        placeholder: "Спросите про ритм, сон, воздух дома, сеанс Muse или скажите «запиши наблюдение…»",
      });
      const sendBtn = el("button", {
        type: "button",
        className: "primary-btn",
        textContent: voiceState.busy ? "Отправляю…" : "Спросить ЯМИР",
        disabled: voiceState.busy,
        onClick: async () => {
          const txt = inp.value.trim();
          if (!txt) return;
          inp.value = "";
          await submitVoiceTurnPayload({ utterance: txt });
        },
      });
      const micBtn = el("button", {
        type: "button",
        className: "choice-btn",
        textContent: voiceState.recording ? "Остановить запись" : "Говорить в микрофон",
        onClick: () => toggleCircleVoice(),
      });

      const nodes = [
        el("p", { textContent: "Голосовой и текстовый диалог работает локально в вашем контуре без передачи личных данных." }),
        el("label", { className: "field-label" }, "Голос ответа", ttsSel),
        el("label", { className: "field-label" }, "Вопрос или наблюдение", inp),
        el("div", { className: "form-actions" }, sendBtn, micBtn),
      ];
      if (voiceState.lastReply) {
        nodes.push(
          el(
            "div",
            { className: "context-box" },
            voiceState.lastTranscript ? el("small", { textContent: `Ты: «${voiceState.lastTranscript}»` }) : null,
            el("b", { textContent: "Последний ответ ЯМИРа" }),
            el("p", { textContent: voiceState.lastReply })
          )
        );
      }
      return nodes;
    }, "voice");
  }


  /* ==================== HELPERS FOR PREFS, TAGS & QUICK OBSERVE ==================== */

  function getPrefs() {
    return state.prefs || (state.todayData && state.todayData.user_prefs) || (state.meData && state.meData.user_prefs) || {};
  }

  function getTagCatalog() {
    const prefs = getPrefs();
    const list = Array.isArray(prefs.quick_tags) && prefs.quick_tags.length ? prefs.quick_tags : [];
    const map = { ...TAG_LABELS_RU };
    list.forEach((t) => {
      if (t && t.key && t.label_ru) map[t.key] = t.label_ru;
    });
    return map;
  }

  function getFavoriteTagKeys() {
    const prefs = getPrefs();
    const catalog = getTagCatalog();
    const favs = Array.isArray(prefs.favorite_tag_keys) ? prefs.favorite_tag_keys.filter((k) => Boolean(catalog[k])) : [];
    if (favs.length >= 3) return favs.slice(0, 6);
    return ["focus", "coffee", "walk", "fatigue", "meeting", "break"].filter((k) => Boolean(catalog[k]));
  }

  function getTodayFocusKey() {
    const prefs = getPrefs();
    const raw = prefs.today_focus_key || prefs.today_focus_widget || "weight";
    if (raw === "body_scale") return "weight";
    if (raw === "rhr") return "resting_hr";
    if (raw === "temp") return "home_env";
    if (FOCUS_CATALOG[raw]) return raw;
    return "weight";
  }

  function getTodayShortMetrics() {
    const prefs = getPrefs();
    const focus = getTodayFocusKey();
    const raw = Array.isArray(prefs.today_short_metrics) ? prefs.today_short_metrics : ["resting_hr", "steps", "home_env"];
    const clean = raw.filter((k) => FOCUS_CATALOG[k] && k !== focus).slice(0, 3);
    if (clean.length) return clean;
    return Object.keys(FOCUS_CATALOG).filter((k) => k !== focus).slice(0, 3);
  }

  function getMetricCardByKey(key) {
    const cards = (state.todayData && state.todayData.metrics_cards) || [];
    return cards.find((c) => c.key === key) || null;
  }

  function getHomePrimaryTemp() {
    const env = (state.todayData && state.todayData.environment) || {};
    const rooms = env.rooms || {};
    let temp = null;
    let hum = null;
    let lux = null;
    let pm25 = null;
    let co2 = null;
    let roomName = "Дома";
    Object.entries(rooms).forEach(([rKey, sensors]) => {
      const arr = Array.isArray(sensors) ? sensors : Object.entries(sensors || {}).map(([sk, val]) => ({ sensor_kind: sk, ...(typeof val === "object" ? val : { value_num: val }) }));
      arr.forEach((s) => {
        const r = extractReading(s);
        if (!r || r.num === null) return;
        const k = String(s.sensor_kind || "").toLowerCase();
        if (k === "temperature" && temp === null) { temp = r.num; roomName = ROOM_LABELS_RU[rKey] || rKey; }
        if (k === "humidity" && hum === null) hum = r.num;
        if ((k === "illuminance" || k === "lux") && lux === null) lux = r.num;
        if (k === "pm25" && pm25 === null) pm25 = r.num;
        if (k === "co2" && co2 === null) co2 = r.num;
      });
    });
    return { temp, hum, lux, pm25, co2, roomName };
  }

  async function saveObservation(opts) {
    const action = opts.action || "answer";
    const tagKey = opts.tag || (opts.energy ? "energy" : "work_task");
    const payload =
      action === "snooze"
        ? { action: "snooze", snooze_seconds: opts.snooze_seconds || 14400 }
        : action === "skip"
          ? { action: "skip", fingerprint: opts.fingerprint || undefined }
          : {
              action: "answer",
              date: opts.date || state.targetDate || state.todayLocalDate,
              tag: tagKey,
              energy_score: opts.energy || undefined,
              note: opts.note ? String(opts.note).trim() : undefined,
              episode_id: opts.episode_id || undefined,
              fingerprint: opts.fingerprint || undefined,
              location_context: opts.location_context || undefined,
              client_event_id: opts.client_event_id || makeClientEventId("web-obs"),
              observed_at: new Date().toISOString(),
            };
    try {
      const res = await apiPost("/api/v1/actions/observe", payload);
      if (res.red_flag) {
        const rf = document.getElementById("redFlagBanner");
        if (rf) {
          rf.textContent = res.red_flag_guidance || "Нужна очная медицинская оценка.";
          rf.classList.remove("is-hidden");
        }
        notify("Обратите внимание на предупреждение");
        return res;
      }
      if (action === "snooze") {
        notify("Сигнал отложен на 4 часа");
      } else if (action === "skip") {
        notify("Вопрос пропущен");
      } else {
        const catalog = getTagCatalog(), tagLbl = catalog[tagKey] || tagKey;
        notify(opts.episode_id ? "Ответ на сигнал записан" : (isCustomTag(tagKey) ? [uSpan(tagLbl), " · ", "записано"] : `${tagLbl} · записано`));
      }
      await loadToday(state.targetDate);
      if (state.activeTab === "timeline") await loadTimeline();
      return res;
    } catch (err) {
      if (action !== "answer" || (err && (err.status === 400 || err.status === 422))) {
        notify(`Не удалось сохранить отметку: ${err.message}`);
        return null;
      }
      state.offline = true;
      updateReceiversTopButton();
      state.outbox.push({ url: "/api/v1/actions/observe", payload, created_at: new Date().toISOString() });
      notify(I18N.isEn() ? "Offline. Retry before closing this tab." : "Нет связи. Повторите отправку до закрытия вкладки.");
      return opts.reportQueued ? { queued: true } : null;
    }
  }

  /* ==================== SCREEN 1: TODAY ==================== */

  function renderActivityPulseBanner(pulse) {
    state.lastActivityPulse = pulse || null;
    const banner = document.getElementById("activityPulseBanner");
    const chip = document.getElementById("pulseBannerChip");
    const txt = document.getElementById("pulseBannerText");
    const byTab = (pulse && pulse.unacknowledged_by_tab) || {};
    const labCnt = Number(byTab.lab || 0);
    ["labTabBadge", "mobileLabTabBadge"].forEach((id) => {
      const b = document.getElementById(id);
      if (b) {
        b.textContent = String(labCnt);
        b.classList.toggle("is-hidden", labCnt <= 0);
      }
    });
    if (!banner || !txt) return;
    if (!pulse || !pulse.has_updates || !pulse.headline_ru) {
      banner.classList.add("is-hidden");
      return;
    }
    if (chip) chip.textContent = `Новое · ${pulse.unacknowledged_total || 1}`;
    txt.textContent = pulse.headline_ru;
    banner.classList.remove("is-hidden");
  }

  let activeSignalMoreAction = null;

  function renderTodaySignalReplyWidget(probe, data) {
    const host = document.getElementById("todaySignalReplyHost");
    const leadSec = document.getElementById("todayLeadSection");
    if (!host) return;
    clear(host);
    host.classList.remove("is-resolved");
    if (leadSec) {
      leadSec.classList.remove("is-question", "is-resolved", "is-redflag", "is-quiet");
    }
    activeSignalMoreAction = openBasisSheet;

    const q = probe && probe.question ? probe.question : null;
    if (probe && probe.decision === "question" && q) {
      if (leadSec) leadSec.classList.add("is-question");
      const qKind = q.kind || "";
      const chips =
        qKind === "sustained_hr_episode"
          ? [
              { key: "commute_walk", label: "Шёл пешком / дорога", short: "Пешком", loc: "outside" },
              { key: "workout", label: "Нагрузка / спорт", short: "Спорт", loc: "outside" },
              { key: "stress_call", label: "Созвон / стресс", short: "Созвон", loc: "" },
              { key: "caffeine", label: "Кофеин", short: "Кофеин", loc: "" },
              { key: "unknown", label: "Другое", short: "Другое", loc: "" },
            ]
          : [
              { key: "late_sleep", label: "Поздно лёг", short: "Поздно лёг", loc: "home" },
              { key: "workout", label: "Нагрузка вчера", short: "Нагрузка", loc: "" },
              { key: "stress_call", label: "Стресс / дела", short: "Стресс", loc: "" },
              { key: "energy", label: "Всё в порядке", short: "Всё ок", loc: "" },
              { key: "unknown", label: "Другое", short: "Другое", loc: "" },
            ];

      let selectedKey = null;
      let selectedLoc = null;

      const noteInput = el("input", {
        type: "text",
        className: "text-input signal-reply-input",
        maxlength: 280,
        placeholder: isMobileViewport()
          ? "Свой ответ"
          : qKind === "sustained_hr_episode"
            ? "Комментарий (напр.: шёл пешком на работу)…"
            : "Короткий комментарий по сигналу дня…",
        "aria-label": "Комментарий к сигналу дня",
      });

      let pendingAnswer = null;
      const sendAnswer = async () => {
        const note = noteInput.value.trim() || undefined;
        if (submitBtn.disabled || (!selectedKey && !note)) return;
        const tag = selectedKey || "unknown";
        // A manual retry and an outbox replay must identify the same answer.
        if (!pendingAnswer || pendingAnswer.tag !== tag || pendingAnswer.note !== note) {
          pendingAnswer = { tag, note, client_event_id: makeClientEventId("web-obs") };
        }
        submitBtn.disabled = true;
        mobSubmitBtn.disabled = true;
        try {
          const result = await saveObservation({
            action: "answer",
            ...pendingAnswer,
            episode_id: q.episode_id || undefined,
            fingerprint: q.fingerprint || undefined,
            location_context: selectedLoc || undefined,
          });
          if (result) pendingAnswer = null;
        } finally {
          submitBtn.disabled = false;
          mobSubmitBtn.disabled = false;
        }
      };
      noteInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          sendAnswer();
        }
      });

      const chipsRow = el("div", { className: "signal-reply-chips", role: "group", "aria-label": "Быстрый ответ" });
      const chipBtns = [];
      const syncChipState = () => {
        chipBtns.forEach(({ btn, spec }) => {
          btn.setAttribute("aria-pressed", selectedKey === spec.key ? "true" : "false");
        });
      };

      const openSignalMore = () => {
        openSheet("Сигнал дня", () => {
          const nodes = [];
          const qText = q.text || q.question_ru || "Замечено устойчивое отклонение относительно личной базы.";
          nodes.push(el("h3", { textContent: q.title_ru || "Основание сигнала" }));
          nodes.push(el("p", { textContent: qText }));
          if (q.evidence_level) nodes.push(makePairRow("Уровень доказательности", q.evidence_level));
          const si = q.suggested_intervention;
          if (si && si.hint_ru) {
            nodes.push(el("div", { className: "context-box" }, el("p", { textContent: si.hint_ru })));
            if (si.tag_key) {
              nodes.push(
                makeRowBtn(
                  "lab",
                  `Отметить «${si.mode_ru || "NEEM"}»`,
                  "Поставить метку сеанса на Линию дня (1 тап)",
                  "Контур В",
                  async () => {
                    await saveObservation({
                      action: "answer",
                      tag: si.tag_key,
                      note: `Healbe NEEM · ${si.mode_ru || "Нейробаланс"}`,
                      episode_id: q.episode_id || undefined,
                      fingerprint: q.fingerprint || undefined,
                    });
                    closeSheet(false);
                  }
                )
              );
            }
          }
          nodes.push(el("h3", { textContent: "Другие ответы" }));
          nodes.push(
            el(
              "div",
              { className: "options-wrap" },
              chips.map((spec) =>
                el("button", {
                  type: "button",
                  className: "choice-btn",
                  textContent: spec.label,
                  "aria-pressed": selectedKey === spec.key ? "true" : "false",
                  onClick: () => {
                    selectedKey = spec.key;
                    selectedLoc = spec.loc;
                    syncChipState();
                    closeSheet(false);
                  },
                })
              )
            )
          );
          nodes.push(
            el(
              "div",
              { className: "form-actions" },
              el("button", {
                type: "button",
                className: "choice-btn",
                textContent: "Позже · через 4 часа",
                onClick: async () => {
                  await saveObservation({ action: "snooze", snooze_seconds: 14400 });
                  closeSheet(false);
                },
              }),
              el("button", {
                type: "button",
                className: "link-btn is-dim",
                textContent: "Пропустить",
                onClick: async () => {
                  await saveObservation({ action: "skip", fingerprint: q.fingerprint || undefined });
                  closeSheet(false);
                },
              })
            )
          );
          nodes.push(el("small", { textContent: "Наблюдение для себя. Не диагноз и не назначение." }));
          return nodes;
        }, "signal_more");
      };
      activeSignalMoreAction = openSignalMore;

      chips.forEach((spec, idx) => {
        const b = el("button", {
          type: "button",
          className: `signal-chip${idx >= 3 ? " desktop-only" : ""}`,
          "aria-pressed": selectedKey === spec.key ? "true" : "false",
          onClick: () => {
            selectedKey = spec.key;
            selectedLoc = spec.loc;
            syncChipState();
          },
        },
          el("span", { className: "desktop-only", textContent: spec.label }),
          el("span", { className: "mobile-only", textContent: spec.short })
        );
        chipBtns.push({ btn: b, spec });
        chipsRow.appendChild(b);
      });
      chipsRow.appendChild(
        el("button", {
          type: "button",
          className: "signal-chip mobile-only",
          textContent: "Ещё",
          onClick: openSignalMore,
        })
      );

      const submitBtn = el("button", {
        type: "button",
        className: "primary-btn",
        textContent: "Сохранить ответ",
        onClick: sendAnswer,
      });
      const mobSubmitBtn = el(
        "button",
        {
          type: "button",
          className: "mobile-only signal-send-btn",
          "aria-label": "Отправить ответ",
          onClick: sendAnswer,
        },
        makeIcon("arrowUp", 19)
      );
      const snoozeBtn = el("button", {
        type: "button",
        className: "choice-btn",
        textContent: "Позже (4 ч)",
        onClick: async () => {
          snoozeBtn.disabled = true;
          await saveObservation({ action: "snooze", snooze_seconds: 14400 });
          snoozeBtn.disabled = false;
        },
      });
      const skipBtn = el("button", {
        type: "button",
        className: "link-btn is-dim",
        textContent: "Пропустить",
        onClick: async () => {
          skipBtn.disabled = true;
          await saveObservation({ action: "skip", fingerprint: q.fingerprint || undefined });
          skipBtn.disabled = false;
        },
      });

      host.appendChild(el("small", { className: "desktop-only", textContent: "Оставь контекст — ЯМИР закроет вопрос и учтёт его на «Линии»:" }));
      host.appendChild(chipsRow);
      host.appendChild(el("div", { className: "signal-reply-row" }, noteInput, mobSubmitBtn));
      host.appendChild(el("div", { className: "signal-reply-actions desktop-only" }, submitBtn, snoozeBtn, skipBtn));
      host.classList.remove("is-hidden");
      return;
    }

    const recent = (probe && Array.isArray(probe.recent_observations)) ? probe.recent_observations : [];
    const targetD = (data && data.target_date) || state.targetDate || state.todayLocalDate;
    const todayAnswered = recent.find((o) => o && o.episode_id && String(o.date || "").slice(0, 10) === targetD);
    if (todayAnswered) {
      if (leadSec) leadSec.classList.add("is-resolved");
      const catalog = getTagCatalog();
      const lbl = catalog[todayAnswered.tag] || todayAnswered.tag;
      host.classList.add("is-resolved");
      host.appendChild(
        el(
          "div",
          { className: "signal-resolved-bar" },
          makeIcon("check", 18),
          el("div", { className: "grow" },
            el("small", { textContent: "Сигнал дня · ответ записан" }),
            el("strong", null, ...joinParts([isCustomTag(todayAnswered.tag) ? uSpan(lbl) : lbl, todayAnswered.note ? uSpan(todayAnswered.note) : null]))
          ),
          el("button", { type: "button", className: "square-btn", "aria-label": "Мои отметки", onClick: openJournalSheet }, makeIcon("clock", 18))
        )
      );
      host.classList.remove("is-hidden");
      return;
    }

    if (leadSec) {
      leadSec.classList.add(probe && probe.decision === "red_flag" ? "is-redflag" : "is-quiet");
    }
    host.classList.add("is-hidden");
  }

  function renderTodayHeroSignal(data) {
    const heading = document.getElementById("todaySignalHeading");
    const sub = document.getElementById("todaySignalSubtitle");
    const basisLbl = document.getElementById("todayBasisLabel");
    const mobKicker = document.getElementById("mobileSignalKickerText");
    if (!heading || !sub) return;

    const probe = data.probe || {};
    const sleepCard = getMetricCardByKey("sleep");
    const stepsCard = getMetricCardByKey("steps");
    const rhrCard = getMetricCardByKey("resting_hr");

    renderTodaySignalReplyWidget(probe, data);

    if (probe.decision === "red_flag") {
      if (mobKicker) mobKicker.textContent = "Важный сигнал";
      heading.textContent = "Важное предупреждение";
      sub.textContent =
        (probe.question && (probe.question.text || probe.question.question_ru)) ||
        (probe.red_flags && probe.red_flags[0]) ||
        "Проверьте основание и оцените самочувствие.";
      if (basisLbl) basisLbl.textContent = "Подробности предупреждения";
      return;
    }
    if (probe.decision === "question" && probe.question && (probe.question.text || probe.question.question_ru)) {
      const qKind = probe.question.kind || "";
      if (mobKicker) {
        mobKicker.textContent =
          qKind === "sustained_hr_episode"
            ? "Сигнал дня · рост пульса"
            : qKind === "sleep_shift_checkin"
              ? "Сигнал дня · сдвиг сна"
              : "Сигнал дня";
      }
      heading.textContent =
        probe.question.title_ru ||
        (qKind === "sustained_hr_episode"
          ? "Замечен эпизод пульса"
          : qKind === "sleep_shift_checkin"
            ? "Замечен сдвиг сна"
            : "Короткий вопрос дня");
      const baseSub = probe.question.text || probe.question.question_ru;
      const si = probe.question.suggested_intervention;
      sub.textContent = si && si.hint_ru ? `${baseSub} ${si.hint_ru}` : baseSub;
      if (basisLbl) basisLbl.textContent = "Основание и прибор";
      return;
    }
    if (mobKicker) mobKicker.textContent = "Ритм дня";
    if (sleepCard && sleepCard.status === "observed" && sleepCard.corridor && Number.isFinite(sleepCard.corridor.p50)) {
      const deltaMin = Math.round((Number(sleepCard.value) - Number(sleepCard.corridor.p50)) * 60);
      const noct = probe.nocturnal_fragmentation;
      const noctNote = noct && noct.fragmented && noct.summary_ru ? ` ${noct.summary_ru}` : "";
      if (deltaMin <= -25) {
        heading.textContent = "Сон короче обычного";
        sub.textContent = `За ночь ${fmtSleepHours(sleepCard.value)}. Это на ${Math.abs(deltaMin)} мин меньше вашей медианы.${noctNote}`;
      } else if (deltaMin >= 30) {
        heading.textContent = noct && noct.fragmented ? "Длинный, но прерывистый сон" : "Сон длиннее обычного";
        sub.textContent = `За ночь ${fmtSleepHours(sleepCard.value)}. На ${deltaMin} мин больше вашей медианы.${noctNote}`;
      } else {
        heading.textContent = noct && noct.fragmented ? "Ровный день · были ночные пробуждения" : "Ровный ритм дня";
        sub.textContent = `Сон ${fmtSleepHours(sleepCard.value)} — в пределах личного коридора.${noctNote}`;
      }
      if (basisLbl) basisLbl.textContent = "Основание и прибор";
      return;
    }
    if (sleepCard && sleepCard.status === "observed") {
      heading.textContent = `Сон ${fmtSleepHours(sleepCard.value)}`;
      sub.textContent = (data.focus_summary && data.focus_summary.headline_ru) || "Датчики дня на связи.";
      return;
    }
    if ((stepsCard && stepsCard.status === "observed") || (rhrCard && rhrCard.status === "observed")) {
      heading.textContent = "Сегодня тихо";
      sub.textContent = (data.focus_summary && data.focus_summary.headline_ru) || "За последние сутки заметных отклонений нет.";
      return;
    }
    heading.textContent = "Сегодня тихо";
    sub.textContent = (data.focus_summary && data.focus_summary.headline_ru) || "Можно оставить быструю отметку или открыть «Линию».";
  }

  function corridorMatchesSource(card) {
    return Boolean(
      card &&
      card.corridor &&
      Number.isFinite(card.corridor.p10) &&
      Number.isFinite(card.corridor.p90) &&
      card.position !== "source_mismatch" &&
      (!card.corridor.source_id || !card.source_id || card.corridor.source_id === card.source_id)
    );
  }

  function renderTodayReadings() {
    const host = document.getElementById("todayReadingsRow");
    if (!host || !state.todayData) return;
    clear(host);
    const picks = getTodayShortMetrics();
    const scale = state.todayData.body_scale || {};
    const home = getHomePrimaryTemp();

    picks.forEach((k) => {
      const meta = FOCUS_CATALOG[k];
      if (!meta) return;
      let valStr = "—";
      let tailStr = "Нет замера";
      if (k === "weight") {
        valStr = scale.available && scale.weight_kg != null ? I18N.fmtWeight(scale.weight_kg, 1) : "—";
        tailStr = scale.available ? (scale.measured_local_hhmm ? `На ${scale.measured_local_hhmm}` : formatShortDateRu(scale.date)) : "Withings";
      } else if (k === "home_env") {
        valStr = home.temp !== null ? I18N.fmtTemp(home.temp, 1) : "—";
        const bits = [];
        if (home.hum !== null) bits.push(`${Math.round(home.hum)} %`);
        if (home.lux !== null) bits.push(`${Math.round(home.lux)} лк`);
        else if (home.pm25 !== null) bits.push(`PM ${Math.round(home.pm25)}`);
        tailStr = bits.length ? bits.join(" · ") : "Home Assistant";
      } else {
        const card = getMetricCardByKey(k);
        if (card && card.status === "observed") {
          const sa = k === "sleep" ? (card.sleep_analysis || (state.todayData && state.todayData.sleep_analysis)) : null;
          if (k === "sleep" && sa && sa.available && sa.fitbit && sa.fitbit.available && sa.quality_status === "split_night") {
            valStr = fmtSleepHours(sa.fitbit.main_consolidated_min / 60);
            tailStr = sa.short_summary_ru || `Фрагм. · Fitbit ${fmtSleepHours(card.value)}`;
          } else {
            valStr = k === "sleep" ? fmtSleepHours(card.value) : `${fmtNum(card.value, meta.decimals)} ${meta.unit}`;
            if (k === "sleep" && sa && sa.available && sa.short_summary_ru) {
              tailStr = sa.short_summary_ru;
            } else if (corridorMatchesSource(card)) {
              tailStr =
                k === "sleep"
                  ? `Обычно ${fmtNum(card.corridor.p10, 1)}–${fmtNum(card.corridor.p90, 1)} ч`
                  : `Обычно ${fmtNum(card.corridor.p10, meta.decimals)}–${fmtNum(card.corridor.p90, meta.decimals)}`;
            } else {
              tailStr = humanSourceName(card.source_id, card.source_label_ru || "Сегодня");
            }
          }
        } else if (card && card.corridor && Number.isFinite(card.corridor.p10)) {
          tailStr = `Обычно ${fmtNum(card.corridor.p10, meta.decimals)}–${fmtNum(card.corridor.p90, meta.decimals)}`;
        }
      }

      const btn = el(
        "button",
        {
          type: "button",
          className: "reading-btn",
          "data-series": meta.series,
          onClick: () => {
            if (k === "home_env") openClimateSheet();
            else if (k === "weight") openBodySheet();
            else if (k === "sleep") openSleepAnalysisSheet();
            else openTimelineMetric(k);
          },
        },
        makeIcon(meta.icon, 20),
        el(
          "span",
          null,
          el("small", { textContent: meta.short }),
          el("b", { textContent: valStr }),
          el("small", { className: "desktop-only", textContent: tailStr })
        )
      );
      host.appendChild(btn);
    });

    host.appendChild(
      el("button", { type: "button", className: "square-btn", "aria-label": "Настроить показатели", title: "Настроить главный экран", onClick: openFocusSettingsSheet }, makeIcon("options", 18))
    );
  }

  function buildBodyScaleCard(isFullSheet) {
    const scale = (state.todayData && state.todayData.body_scale) || {};
    const goals = (getPrefs().goals) || {};
    const targetKg = scale.target_weight_kg != null ? scale.target_weight_kg : goals.target_weight_kg;
    const isTodaySession = Boolean(scale.available && scale.date === state.targetDate);
    const cardCls = isFullSheet ? "panel" : "panel panel-btn";

    const metaText = scale.available
      ? `${scale.source_label_ru || "Withings Body Smart"} · ${isTodaySession ? (scale.measured_local_hhmm || "сегодня") : formatShortDateRu(scale.date)}`
      : "Withings Body Smart · ждём взвешивания";

    const children = [];
    if (!isFullSheet) {
      children.push(el("div", { className: "between" }, el("h2", { textContent: "Тело и весы" })));
    }
    children.push(el("small", { textContent: metaText }));

    if (!scale.available || scale.weight_kg == null) {
      children.push(
        el(
          "div",
          { className: "fold-body" },
          el("b", { textContent: "Ждём первого взвешивания" }),
          el("p", { textContent: "Встаньте на весы Withings Body Smart — замер и состав тела появятся здесь автоматически." })
        )
      );
    } else {
      const wtSeries = ((scale.weight_series_14d || []).map((pt) => (pt && pt.value != null ? I18N.convWeight(pt.value) : null)));
      const deltaTxt =
        scale.weight_delta_14d_kg != null
          ? `${I18N.fmtWeight(scale.weight_delta_14d_kg, 1, true)} за 14 дней`
          : "Нет пары замеров за 14 дней";

      const scaleData = el(
        "div",
        { className: "scale-data" },
        el("div", { className: "mass-val" }, el("strong", { textContent: fmtNum(I18N.convWeight(scale.weight_kg), 1) }), ` ${I18N.weightUnit()}`),
        el(
          "div",
          { className: "delta-line" },
          deltaTxt,
          targetKg != null ? el("span", { textContent: ` · цель ${I18N.fmtWeight(targetKg, 0)}` }) : null
        ),
        el(
          "div",
          { className: "spark-box" },
          buildSparklineSvg(wtSeries.length ? wtSeries : [I18N.convWeight(scale.weight_kg)], { width: isFullSheet ? 180 : 250, height: 58, seriesKey: "weight" })
        )
      );
      children.push(scaleData);

      const wm = scale.weekly_medians || {};
      const fmtBiaDelta = (key, suffix) => {
        const entry = wm[key];
        if (scale[key] == null) return "Нет замера";
        if (entry && entry.eligible && entry.delta != null) {
          return suffix === "кг" ? I18N.fmtWeight(entry.delta, 1, true) : `${fmtSigned(entry.delta, 1)} ${suffix}`;
        }
        return "Мало замеров";
      };

      const trio = el(
        "div",
        { className: "trio-row" },
        [
          { key: "body_fat_pct", label: "Жир", icon: "fat", series: "fat", unit: "%", ds: "п. п." },
          { key: "muscle_mass_kg", label: "Мышцы", icon: "muscle", series: "muscle", unit: "кг", ds: "кг" },
          { key: "water_mass_kg", label: "Вода", icon: "drop", series: "water", unit: "кг", ds: "кг" },
        ].map((item) =>
          el(
            "div",
            { className: "trio-cell", "data-series": item.series },
            el("span", { className: "trio-k" }, makeIcon(item.icon, 15), item.label),
            el("b", { textContent: scale[item.key] != null ? (item.unit === "кг" ? I18N.fmtWeight(scale[item.key], 1) : `${fmtNum(scale[item.key], 1)} ${item.unit}`) : "—" }),
            el("small", { textContent: fmtBiaDelta(item.key, item.ds) })
          )
        )
      );
      children.push(trio);
    }

    if (isFullSheet) {
      return el("section", { className: cardCls }, children);
    }
    return el("button", { type: "button", className: cardCls, onClick: openBodySheet }, children);
  }

  function renderTodayFocusCard() {
    const host = document.getElementById("todayFocusCardHost");
    if (!host || !state.todayData) return;
    clear(host);
    const focusKey = getTodayFocusKey();
    if (focusKey === "weight") {
      host.appendChild(buildBodyScaleCard(false));
      return;
    }

    const meta = FOCUS_CATALOG[focusKey] || FOCUS_CATALOG.sleep;
    const s14 = (state.todayData.recent_14d_series) || {};
    const home = getHomePrimaryTemp();
    let valDisplay = "—";
    let srcLabel = "Нет данных за день";
    let seriesVals = [];
    let corridorObj = null;
    let corridorText = "Для коридора нужны замеры за 24 дня из 30.";

    if (focusKey === "home_env") {
      valDisplay = home.temp !== null ? I18N.fmtTemp(home.temp, 1) : "—";
      if (home.hum !== null) valDisplay += ` · ${Math.round(home.hum)} %`;
      srcLabel = `${home.roomName} · Home Assistant`;
      seriesVals = ((s14.home_temp && s14.home_temp.values) || []).map((v) => (v == null ? null : I18N.convTemp(v)));
      corridorText = home.pm25 !== null ? `Воздух PM2.5: ${Math.round(home.pm25)} мкг/м³` : "Комнатные датчики HA";
    } else {
      const card = getMetricCardByKey(focusKey);
      const ser = s14[focusKey] || {};
      seriesVals = ser.values || [];
      const saFocus = focusKey === "sleep" ? ((card && card.sleep_analysis) || (state.todayData && state.todayData.sleep_analysis)) : null;
      if (card && card.status === "observed") {
        if (focusKey === "sleep" && saFocus && saFocus.available && saFocus.fitbit && saFocus.fitbit.available && saFocus.quality_status === "split_night") {
          valDisplay = `${fmtSleepHours(saFocus.fitbit.main_consolidated_min / 60)} осн.`;
          srcLabel = saFocus.short_summary_ru || (card.source_label_ru || "Fitbit");
        } else {
          valDisplay = focusKey === "sleep" ? fmtSleepHours(card.value) : `${fmtNum(card.value, meta.decimals)} ${meta.unit}`;
          srcLabel = (focusKey === "sleep" && saFocus && saFocus.available && saFocus.short_summary_ru)
            ? saFocus.short_summary_ru
            : (card.source_label_ru || ser.source_label_ru || "Сегодня");
        }
      } else {
        srcLabel = (ser.source_label_ru || "Источник") + " · нет замера за день";
      }
      if (corridorMatchesSource(card)) {
        corridorObj = card.corridor;
        const prefix = card.corridor_mode === "historical_anchor" ? "Архив" : "Обычно";
        const lo = focusKey === "sleep" ? fmtSleepHours(card.corridor.p10) : `${fmtNum(card.corridor.p10, meta.decimals)} ${meta.unit}`;
        const hi = focusKey === "sleep" ? fmtSleepHours(card.corridor.p90) : `${fmtNum(card.corridor.p90, meta.decimals)} ${meta.unit}`;
        corridorText = `${prefix} ${lo} – ${hi} · 14 дней`;
      } else if (card && card.status === "observed" && card.position === "source_mismatch") {
        corridorText = humanSourceName(card.source_id, card.source_label_ru || "Сегодня");
      }
    }

    const cardBtn = el(
      "button",
      {
        type: "button",
        className: "panel panel-btn",
        onClick: () => {
          if (focusKey === "home_env") openClimateSheet();
          else if (focusKey === "sleep") openSleepAnalysisSheet();
          else openTimelineMetric(focusKey);
        },
      },
      el("h2", { textContent: meta.title }),
      el("small", { textContent: srcLabel }),
      el("div", { className: "focus-metric-val", textContent: valDisplay }),
      el(
        "div",
        { className: "focus-metric-graph" },
        buildSparklineSvg(seriesVals, { width: 420, height: 66, seriesKey: meta.series, corridor: corridorObj })
      ),
      el("small", null, corridorObj ? el("span", { className: "band-key" }) : null, corridorText)
    );
    host.appendChild(cardBtn);
  }

  function getLatestLoggedEnergyForTargetDate() {
    const recent = (state.todayData && state.todayData.probe && state.todayData.probe.recent_observations) || [];
    const target = state.targetDate || state.todayLocalDate;
    for (const r of recent) {
      if (r && r.energy_score != null && (!target || !r.date || r.date === target)) {
        return Number(r.energy_score);
      }
    }
    return null;
  }

  const pendingQuickObservations = new Set();

  async function saveQuickObservation(opts) {
    const draft = { ...state.draft };
    const key = JSON.stringify([
      state.targetDate || state.todayLocalDate, opts.tag, opts.energy, opts.note?.trim() || "", opts.location_context,
    ]);
    if (pendingQuickObservations.has(key)) return false;
    pendingQuickObservations.add(key);
    try {
      const result = await saveObservation({ ...opts, reportQueued: true });
      // Only consume the submitted draft if it was saved or queued and is still current.
      return Boolean(result) && Object.keys(draft).every((k) => state.draft[k] === draft[k]);
    } finally {
      pendingQuickObservations.delete(key);
    }
  }

  function renderQuickObserveControls() {
    const mobile = isMobileViewport();
    const energyRow = document.getElementById("energyPills");
    const activeEnergy = mobile ? (state.draft.energy ?? getLatestLoggedEnergyForTargetDate()) : state.draft.energy;
    if (energyRow) {
      energyRow.querySelectorAll(".energy-btn").forEach((btn) => {
        const v = Number(btn.dataset.energy);
        btn.setAttribute("aria-pressed", activeEnergy === v ? "true" : "false");
      });
    }

    const locRow = document.getElementById("quickLocationRow");
    if (locRow) {
      clear(locRow);
      locRow.appendChild(el("span", { className: "mobile-only loc-pin", "aria-hidden": "true" }, makeIcon("pin", 17)));
      LOCATION_CHOICES_RU.forEach((loc) => {
        locRow.appendChild(
          el("button", {
            type: "button",
            className: "loc-chip",
            textContent: loc.label,
            "aria-pressed": state.draft.location_context === loc.key ? "true" : "false",
            onClick: () => {
              state.draft.location_context = state.draft.location_context === loc.key ? "" : loc.key;
              renderQuickObserveControls();
            },
          })
        );
      });
    }

    const fastRow = document.getElementById("fastTagsRow");
    const catalog = getTagCatalog();
    if (fastRow) {
      clear(fastRow);
      const favs = [...new Set([...getFavoriteTagKeys(), "meal", "call", "tension", "meeting", "break"])].filter(key => catalog[key]).slice(0, mobile ? 6 : 8);
      favs.forEach((key) => {
        const label = catalog[key] || key;
        fastRow.appendChild(
          el(
            "button",
            {
              type: "button",
              className: "stamp-btn",
              "aria-label": `Записать событие «${label}»`,
              onClick: async () => {
                if (state.draft.energy || state.draft.note.trim() || state.draft.location_context) {
                  const canClear = await saveQuickObservation({
                    tag: key,
                    energy: state.draft.energy,
                    note: state.draft.note,
                    location_context: state.draft.location_context || undefined,
                  });
                  if (!canClear) return;
                  state.draft = { energy: null, tag: "", note: "", location_context: state.draft.location_context };
                  if (!mobile) state.draft.location_context = "";
                  renderQuickObserveControls();
                } else {
                  await saveQuickObservation({ tag: key });
                }
              },
            },
            el("span", { className: "mobile-only stamp-ic", "aria-hidden": "true" }, makeIcon(tagIconName(key), 15)),
            isCustomTag(key) ? uSpan(label) : el("span", { textContent: label })
          )
        );
      });
      fastRow.appendChild(
        el(
          "button",
          {
            type: "button",
            className: "stamp-btn more-tags-btn",
            "aria-label": "Все события и теги",
            title: "Все события",
            onClick: openEventTagsSheet,
          },
          makeIcon("plus", 17)
        )
      );
    }

    const quickNote = document.getElementById("quickNote");
    if (quickNote && quickNote.value !== state.draft.note) quickNote.value = state.draft.note;
    const ctxLbl = document.getElementById("contextBtnLabel");
    if (ctxLbl) {
      if (state.draft.tag && isCustomTag(state.draft.tag)) { clear(ctxLbl); ctxLbl.appendChild(uSpan(catalog[state.draft.tag] || state.draft.tag)); }
      else setBoundText(ctxLbl, state.draft.tag ? (catalog[state.draft.tag] || state.draft.tag) : state.draft.note.trim() ? "Заметка" : "Контекст");
    }
    const saveBtn = document.getElementById("btnSaveObserve");
    if (saveBtn) {
      saveBtn.disabled = !(state.draft.energy || state.draft.tag || state.draft.note.trim());
      setBoundText(saveBtn, state.offline ? "В очередь" : "Сохранить");
    }

    const lastHost = document.getElementById("lastNoteHost");
    if (lastHost) {
      clear(lastHost);
      const recent = (state.todayData && state.todayData.probe && state.todayData.probe.recent_observations) || [];
      if (recent.length > 0) {
        const top = recent[0];
        const parts = ["Записано", isCustomTag(top.tag) ? uSpan(catalog[top.tag] || top.tag) : (catalog[top.tag] || top.tag)];
        if (top.energy_score) parts.push(`${top.energy_score}/5`);
        if (top.date) parts.push(formatShortDateRu(top.date));
        lastHost.appendChild(
          el(
            "button",
            { type: "button", className: "link-btn last-note-btn", onClick: openJournalSheet },
            makeIcon("check", 16),
            ...joinParts(parts)
          )
        );
      }
    }
  }

  function renderTodayIntakes(intakes) {
    const list = document.getElementById("todayIntakesList");
    const badge = document.getElementById("todayIntakesBadge");
    if (!list) return;
    clear(list);
    const items = Array.isArray(intakes) ? intakes : [];
    const takenCount = items.filter((it) => it.status === "taken").length;
    if (badge) badge.textContent = `${takenCount} из ${items.length}`;

    if (!items.length) {
      list.appendChild(el("small", { textContent: "Активных курсов нет — настройте их в разделе «Я»." }));
      return;
    }

    items.slice(0, 6).forEach((it) => {
      const isTaken = it.status === "taken";
      const invSt = String(it.inventory_status || "unknown");
      const isOutOfStock = invSt === "missing" || invSt === "empty";
      const slotLabel = it.card_slot_ru || SCHEDULE_RU[it.schedule] || it.schedule || "";
      const slotNorm = String(it.schedule || "").trim().toLowerCase();
      const stockTag = invSt === "missing" ? "Ждёт доставки" : invSt === "empty" ? "Закончилось" : "";
      const displayName = it.short_name || it.name;
      const scheduleVals = new Set([...Object.values(SCHEDULE_RU), "В обед", "At lunch"]);
      const shortHint = String(it.short_hint ?? "").trim();
      const details = [];
      if (shortHint) {
        if (shortHint.toLowerCase() !== slotNorm && shortHint !== slotLabel && shortHint !== stockTag) {
          details.push(shortHint);
        }
      } else {
        for (const value of [it.dose_text, it.timing_rule]) {
          const rawText = String(value ?? "").trim();
          if (!rawText) continue;
          const low = rawText.toLowerCase();
          if (low === slotNorm || rawText === slotLabel || rawText === stockTag) continue;
          const mapped = SCHEDULE_RU[low] || SCHEDULE_RU[rawText];
          if (mapped) {
            if (mapped !== slotLabel && !details.includes(mapped)) details.push(mapped);
          } else {
            details.push(rawText);
            break;
          }
        }
      }
      const doseNodes = joinParts([
        stockTag,
        slotLabel,
        ...details.map((text) => (scheduleVals.has(text) ? text : uSpan(text))),
      ]);

      const takeBtn = el(
        "button",
        {
          type: "button",
          className: `med-take-btn${isTaken ? " is-checked" : ""}${isOutOfStock && !isTaken ? " is-paused" : ""}`,
          "aria-pressed": isTaken ? "true" : "false",
          "aria-label": `${isTaken ? "Снять отметку" : "Отметить приём"} · ${it.name}`,
          onClick: async () => {
            try {
              await apiPost("/api/v1/actions/intake-log", {
                item_id: it.item_id,
                date: state.targetDate || state.todayLocalDate,
                slot: it.slot || it.schedule || "morning",
                status: isTaken ? "skipped" : "taken",
              });
              notify([uSpan(it.name), " · ", isTaken ? "отметка снята" : "отмечено"]);
              await loadToday(state.targetDate);
            } catch (err) {
              notify(`Ошибка приёма: ${err.message}`);
            }
          },
        },
        el("span", { className: `med-box${isTaken ? " is-checked" : ""}`, "aria-hidden": "true" }, isTaken ? makeIcon("check", 15) : null),
        el(
          "span",
          { className: "drug-meta" },
          el("span", { className: "drug-title", "data-user-text": "1", textContent: displayName }),
          el("small", { className: "grow" }, ...(doseNodes.length ? doseNodes : ["По плану"])),
          it.kind === "supplement" && !String(it.dose_text || "").trim()
            ? el("small", { className: "dose-missing", textContent: "Количество не указано" }) : null
        )
      );

      const rulesBtn = el(
        "button",
        {
          type: "button",
          className: "med-rules-btn",
          "aria-label": `Правила приёма · ${it.name}`,
          onClick: () => openMedicineSheet(it),
        },
        el("span", { textContent: "Правила" }),
        makeIcon("right", 14)
      );

      list.appendChild(el("div", { className: "med-pair" }, takeBtn, rulesBtn));
    });
    if (items.length > 6) {
      list.appendChild(
        el("button", {
          type: "button",
          className: "link-btn is-accent meds-more-btn",
          textContent: `Показать все приёмы (${items.length}) →`,
          onClick: openCoursesSheet,
        })
      );
    }
  }

  function formatIsoClockRu(isoStr) {
    if (!isoStr) return "";
    try {
      const dt = new Date(isoStr);
      if (Number.isNaN(dt.getTime())) return "";
      return `${String(dt.getHours()).padStart(2, "0")}:${String(dt.getMinutes()).padStart(2, "0")}`;
    } catch (_) {
      return "";
    }
  }

  async function refreshTrialTimers() {
    try {
      const res = await apiGet("/api/v1/trials/timers");
      if (res && res.ok) {
        state.calendarWindow = res.calendar_window || null;
        state.activeTrialTimers = Array.isArray(res.timers) ? res.timers : [];
      }
      return res;
    } catch (_) {
      return null;
    }
  }

  function getActiveTimerForTrial(tr) {
    if (!tr || !tr.trial_id) return null;
    if (tr.active_timer && tr.active_timer.status === "armed") return tr.active_timer;
    return (
      (state.activeTrialTimers || []).find(
        (tm) => tm.trial_id === tr.trial_id && tm.status === "armed"
      ) || null
    );
  }

  async function armHypothesisTimer(tr, delayMin, kind = "day_experiment", linkedSessionId = null) {
    if (!tr || !tr.trial_id) return null;
    const clampedDelay = Math.max(1, Math.min(240, Math.round(Number(delayMin) || 60)));
    const res = await apiPost("/api/v1/actions/trial-timer", {
      action: "arm",
      trial_id: tr.trial_id,
      delay_min: clampedDelay,
      kind,
      linked_session_id: linkedSessionId || undefined,
      action_label_ru: tr.prompt_action_short_ru || undefined,
    });
    const timer = (res && (res.timer || (res.timer_id ? res : null))) || null;
    const fireClock = timer ? (timer.fire_local_hhmm || formatIsoClockRu(timer.fire_at_utc)) : "";
    if (hasNativeIOS()) {
      const localTmrId = (timer && timer.timer_id) || `local-${Date.now()}`;
      postNativeIOS({
        cmd: "scheduleLocalTimer",
        timerId: localTmrId,
        trialId: tr.trial_id,
        deepLink: `yamir://lab?tab=trials&trial_id=${encodeURIComponent(tr.trial_id)}&timer_id=${encodeURIComponent(localTmrId)}&focus=timer`,
        delaySec: clampedDelay * 60,
        title: "ЯМИР · Время шага",
        body: `Прошло ${clampedDelay} мин. Открой ЯМИР и отметь результат эксперимента.`,
        category: "YAMIR_TRIAL_TIMER",
      });
    }
    notify(
      fireClock
        ? `Таймер запущен · напомню в ${fireClock} (через ${clampedDelay} мин)`
        : `Таймер запущен на ${clampedDelay} мин`
    );
    await refreshTrialTimers();
    if (state.todayData) await loadToday(state.targetDate);
    if (state.labData) await loadLab();
    return timer;
  }

  async function cancelHypothesisTimer(timerId, silent = false) {
    if (!timerId) return;
    await apiPost("/api/v1/actions/trial-timer", { action: "cancel", timer_id: timerId });
    if (hasNativeIOS()) {
      postNativeIOS({ cmd: "cancelLocalTimer", timerId });
    }
    if (!silent) notify("Таймер отменён");
    await refreshTrialTimers();
    if (state.todayData) await loadToday(state.targetDate);
    if (state.labData) await loadLab();
  }

  // Only balanced emphasis at word boundaries. Preserve exponentiation and literal asterisks.
  const labBold = /(?<![\p{L}\p{N}_*\\])\*\*([^\s*](?:[^*\n]*[^\s*])?)\*\*(?![\p{L}\p{N}_*])/gu;
  const labPlain = (raw) => String(raw ?? "").replace(labBold, "$1");
  function labCopy(raw) {
    const block = el("div", { className: "lab-copy", "data-user-text": "1" });
    let list;
    for (const line of String(raw ?? "").split(/\r?\n/)) {
      const m = line.match(/^\s*(?:[-*•]|(\d{1,3})[.)])\s+(.+)$/);
      if (!m) list = null;
      else {
        const tag = m[1] ? "ol" : "ul";
        if (list?.tagName !== tag.toUpperCase()) list = block.appendChild(el(tag));
      }
      const text = m ? m[2] : line;
      if (!text.trim()) continue;
      const parts = text.split(labBold).map((s, i) => i % 2 ? el("strong", { "data-user-text": "1", textContent: s }) : s);
      (list || block).appendChild(el(list ? "li" : "p", { "data-user-text": "1", value: m?.[1] }, parts));
    }
    return block;
  }

  const radarPrefix = /^Проверить вывод работы «/;
  function isRadarIdea(tr) {
    if (!tr || tr.today_case || (tr.status && tr.status !== "active") || tr.days_logged > 0 || tr.review?.total_cases > 0) return false;
    if (typeof tr.is_radar_idea === "boolean") return tr.is_radar_idea;
    return (tr.review?.total_cases ?? tr.days_logged) === 0 && radarPrefix.test(tr.question) && !/^trial-/.test(tr.trial_id);
  }
  const findTrial = (id) => id && (state.labData?.trials?.find((t) => t.trial_id === id)
    || state.todayData?.active_trials?.find((t) => t.trial_id === id));
  function trialName(tr) {
    const topic = isRadarIdea(tr) ? tr.question?.replace(radarPrefix, "").replace(/»$/, "") : "";
    return labPlain(tr.lab_guide?.title || topic || tr.planned_action || tr.question || tr.title_ru || I18N.t("Личный эксперимент"));
  }
  function guideCopy(guide) {
    return guide && (guide.why || guide.decision) ? el("div", { className: "context-box" },
      guide.decision ? el("b", null, uSpan(labPlain(guide.decision))) : null,
      guide.why ? labCopy(guide.why) : null) : null;
  }

  function openTrialScore(tr, arm, options = {}) {
    const targetDate = state.targetDate || state.todayLocalDate;
    const { date = targetDate, note } = options;
    const existing = date === targetDate ? tr.today_case : null;
    if (existing && (existing.execution_status !== "performed" || existing.outcome_score != null ||
        existing.planned_arm !== arm || !["action", "comparison"].includes(arm))) {
      return notify("Чтобы изменить отметку за этот день, сначала отмените её.");
    }
    const comparison = arm === "comparison";
    let { timerId } = options;
    // Only the ordinary daily check-in inherits a timer, never catch-up or a Muse session.
    if (!timerId && options.date === undefined && (!state.todayLocalDate || date === state.todayLocalDate)) {
      const timer = getActiveTimerForTrial(tr);
      if (timer && (!timer.kind || timer.kind === "day_experiment")) timerId = timer.timer_id;
    }
    let saving = false;
    const save = async (score) => {
      if (saving) return;
      saving = true;
      try {
        const result = await apiPost("/api/v1/actions/trial-checkin", {
          trial_id: tr.trial_id, date, planned_arm: arm, execution_status: "performed", outcome_score: score, note,
        });
        if (result?.ok === false || result?.red_flag) throw new Error("Отметка не сохранена");
        closeSheet(false);
        notify("Отметка по гипотезе сохранена");
        if (timerId) {
          try {
            await apiPost("/api/v1/actions/trial-timer", { action: "complete", timer_id: timerId });
            if (hasNativeIOS()) postNativeIOS({ cmd: "cancelLocalTimer", timerId });
          } catch { notify("Оценка сохранена. Таймер не отключился."); }
          await refreshTrialTimers();
        }
        await loadToday(state.targetDate);
        if (state.labData) await loadLab();
      } catch (err) {
        saving = false;
        notify(`Ошибка отметки: ${err.message}`);
      }
    };
    openSheet("Оценить результат", () => [
      el("small", null, labConditionTitle(comparison), " · ", formatShortDateRu(date)),
      el("h3", null, uSpan(trialName(tr))),
      labCopy(labConditionText(tr, comparison)),
      comparison ? null : guideCopy(tr.lab_guide),
      tr.primary_outcome_definition || tr.primary_outcome ? labCopy(tr.primary_outcome_definition || tr.primary_outcome) : null,
      el("p", { textContent: "Выберите оценку от 1 до 5. Она сохранится сразу." }),
      el("div", { className: "lab-score" }, [1, 2, 3, 4, 5].map((n) =>
        el("button", { type: "button", className: "choice-btn", textContent: n, onClick: () => save(n) }))),
      existing ? null : el("button", { type: "button", className: "link-btn", textContent: "Выполнено без оценки", onClick: () => save(null) }),
    ], "trial_score");
  }

  function formatCountdownFromMs(fireMs) {
    if (!Number.isFinite(fireMs) || fireMs <= 0) return "";
    const remSec = Math.max(0, Math.round((fireMs - Date.now()) / 1000));
    if (remSec <= 0) return "00:00";
    const hrs = Math.floor(remSec / 3600);
    const mins = Math.floor((remSec % 3600) / 60);
    const secs = remSec % 60;
    if (hrs > 0) return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }

  function trialCaseArmLabelRu(tc) {
    if (!tc || typeof tc !== "object") return "День А";
    if (tc.execution_status === "skipped") return "Пропуск";
    const label = tc.planned_arm === "comparison" ? "Для сравнения" : "Действие";
    return tc.outcome_score == null ? label : `${label} · ${tc.outcome_score}/5`;
  }

  function buildTrialTimerRow(tr, hasSensorAction = false) {
    if (!tr || !tr.trial_id) return null;
    const row = el("div", { className: "trial-adaptive-strip" });
    const cw = state.calendarWindow;
    if (cw && cw.window_label_ru && tr.calendar_aware !== false) {
      row.appendChild(
        el("span", {
          className: `chip-pill trial-cal-pill${cw.in_meeting_now ? " is-busy" : ""}`,
          textContent: cw.window_label_ru,
        })
      );
    }

    const armed = getActiveTimerForTrial(tr);
    const delayMin = Number(tr.action_delay_min || 60);
    const actions = el("div", { className: "trial-adaptive-actions" });

    if (armed) {
      const fireMs = armed.fire_at_utc ? Date.parse(armed.fire_at_utc) : NaN;
      const fireClock = formatIsoClockRu(armed.fire_at_utc) || `через ${armed.delay_min || delayMin} мин`;
      const remLabel = Number.isFinite(fireMs) ? formatCountdownFromMs(fireMs) : "";
      const badgeEl = el("span", {
        className: "chip-pill is-brand trial-due-clock tabular",
        textContent: remLabel ? `Таймер · ${remLabel}` : `Таймер до ${fireClock}`,
      });
      if (Number.isFinite(fireMs)) {
        badgeEl.dataset.fireMs = String(fireMs);
        badgeEl.dataset.fireClock = fireClock;
      }
      actions.appendChild(badgeEl);
      const tc = tr.today_case;
      if (!tc || (tc.execution_status === "performed" && tc.outcome_score == null)) actions.appendChild(
        el("button", {
          type: "button",
          className: "choice-btn",
          textContent: tc ? "Оценить результат" : "Сделал ✓",
          onClick: async () => {
            try {
              openTrialScore(tr, tc ? tc.planned_arm : "action", { timerId: armed.timer_id });
            } catch (err) {
              notify(`Ошибка: ${err.message}`);
            }
          },
        })
      );
      actions.appendChild(
        el("button", {
          type: "button",
          className: "link-btn is-dim",
          textContent: "Отмена",
          onClick: async () => {
            try {
              await cancelHypothesisTimer(armed.timer_id);
            } catch (err) {
              notify(`Ошибка: ${err.message}`);
            }
          },
        })
      );
    } else if (!tr.today_case) {
      const shouldOfferLaunch =
        ["calendar_window", "interval_timer", "muse_session"].includes(tr.trigger_mode) ||
        ["calendar_window", "interval_timer"].includes(tr.reminder_cadence) ||
        Boolean(tr.action_delay_min);
      if (shouldOfferLaunch) {
        actions.appendChild(
          el("button", {
            type: "button",
            className: "choice-btn",
            textContent: I18N.isEn() ? `Remind in ${delayMin} min` : `Напомнить через ${delayMin} мин`,
            onClick: async () => {
              try {
                await armHypothesisTimer(tr, delayMin, "day_experiment");
              } catch (err) {
                notify(`Не удалось запустить таймер: ${err.message}`);
              }
            },
          })
        );
      }
      if (tr.muse_relevant && !hasSensorAction) {
        actions.appendChild(
          el("button", {
            type: "button",
            className: "link-btn is-accent",
            textContent: "Проверить в Muse →",
            onClick: () => {
              if (!slState.sessionBinding) slState.activeTrialId = tr.trial_id;
              state.labSubTab = "sensor";
              switchTab("lab");
            },
          })
        );
      }
    }

    if (!actions.childNodes.length && !row.childNodes.length) return null;
    if (actions.childNodes.length) row.appendChild(actions);
    return row;
  }

  function renderTodayTrial(trials) {
    trials = (trials || []).filter((tr) => !isRadarIdea(tr));
    const host = document.getElementById("todayTrialHost");
    const bellBtn = document.getElementById("btnTodayTrialBell");
    const bellText = document.getElementById("todayTrialBellText");
    if (!host) return;
    clear(host);
    const active = Array.isArray(trials) && trials.length ? trials[0] : null;
    if (!active) {
      if (bellBtn) bellBtn.classList.add("is-hidden");
      host.appendChild(
        el(
          "div",
          { className: "between" },
          el("small", { textContent: "На сегодня нет экспериментов" }),
          el("button", { type: "button", className: "link-btn is-accent", textContent: "Выбрать в лаборатории →", onClick: () => { state.labSubTab = "trials"; switchTab("lab"); } })
        )
      );
      return;
    }

    if (bellBtn && bellText) {
      bellBtn.classList.remove("is-hidden");
      const cad = active.reminder_cadence || "daily_evening";
      if (cad === "custom_time" && active.reminder_time_local) {
        bellText.textContent = active.reminder_time_local;
      } else if (cad === "calendar_window") {
        bellText.textContent = `Окно · ${active.action_delay_min || 60}м`;
      } else if (cad === "interval_timer") {
        bellText.textContent = `Таймер · ${active.action_delay_min || 60}м`;
      } else {
        bellText.textContent = CADENCE_LABELS_RU[cad] || "";
      }
      bellBtn.onclick = () => openReminderSheet(active);
    }

    const doneToday = Boolean(active.today_case);
    const doneArmLabel = doneToday ? trialCaseArmLabelRu(active.today_case) : "";
    const submitArm = async (mode) => {
      try {
        if (mode === "undo") {
          await apiPost("/api/v1/actions/trial-checkin", {
            trial_id: active.trial_id,
            date: state.targetDate || state.todayLocalDate,
            action: "undo",
          });
          notify("Отметка эксперимента отменена");
        } else if (mode === "skipped") {
          await apiPost("/api/v1/actions/trial-checkin", {
            trial_id: active.trial_id,
            date: state.targetDate || state.todayLocalDate,
            planned_arm: "action",
            execution_status: "skipped",
          });
          notify("Пропуск отмечен");
        } else {
          return openTrialScore(active, mode);
        }
        await loadToday(state.targetDate);
        if (state.labData) await loadLab();
      } catch (err) {
        notify(`Ошибка отметки эксперимента: ${err.message}`);
      }
    };

    const dayNum = Math.min(active.duration_days || 14, (active.days_logged || 0) + (doneToday ? 0 : 1));
    const titleBtn = el(
      "button",
      {
        type: "button",
        className: "drug-btn",
        onClick: () => openTrialDetailSheet(active),
      },
      el(
        "span",
        { className: "drug-meta" },
        el("span", { className: "drug-title", "data-user-text": "1", textContent: trialName(active) }),
        el("span", { className: "drug-sub", textContent: `День ${dayNum} из ${active.duration_days || 14}${doneToday ? ` · ${doneArmLabel}` : ""}` })
      )
    );

    host.appendChild(
      el("div", { className: "trial-bar" }, titleBtn, buildTrialRingSvg(active.days_logged || 0, active.duration_days || 14))
    );

    if (active.lab_guide?.decision) host.appendChild(labCopy(active.lab_guide.decision));
    if (active.primary_outcome_definition) host.appendChild(el("small", {className:"trial-aim"}, I18N.isEn() ? "Measure · " : "Что оценить · ",uSpan(labPlain(active.primary_outcome_definition))));
    if (doneToday) {
      host.appendChild(
        el(
          "div",
          { className: "trial-done-row" },
          el("span", { className: "chip-pill is-brand" }, makeIcon("check", 14), doneArmLabel),
          el("button", {
            type: "button",
            className: "link-btn is-dim",
            textContent: "Отменить",
            onClick: () => submitArm("undo"),
          })
        )
      );
    } else {
      host.appendChild(
        el(
          "div",
          { className: "lab-conditions", role: "group", "aria-label": "Отметка дня эксперимента" },
          labConditionButton(active, false, () => submitArm("action")),
          labConditionButton(active, true, () => submitArm("comparison")),
          el("button", { type: "button", className: "choice-btn", textContent: "Пропуск", onClick: () => submitArm("skipped") })
        )
      );
    }

    const adaptiveRow = buildTrialTimerRow(active);
    if (adaptiveRow) host.appendChild(adaptiveRow);

    if (trials.length > 1) {
      const moreWrap = el("div", { className: "trial-secondary-list" });
      trials.slice(1).forEach((extra) => {
        const armedExtra = getActiveTimerForTrial(extra);
        const tagText = armedExtra
          ? `Таймер до ${formatIsoClockRu(armedExtra.fire_at_utc)}`
          : extra.today_case
            ? `✓ ${trialCaseArmLabelRu(extra.today_case)}`
            : extra.muse_relevant
              ? "Muse"
              : TRIGGER_MODE_LABELS_RU[extra.trigger_mode] || "Активен";
        moreWrap.appendChild(
          el(
            "button",
            {
              type: "button",
              className: "link-btn is-dim trial-secondary-btn",
              onClick: () => openTrialDetailSheet(extra),
            },
            uSpan(trialName(extra)),
            el("span", { className: "chip-pill", textContent: tagText })
          )
        );
      });
      host.appendChild(moreWrap);
    }
  }

  function renderTodayChannels(data) {
    const row = document.getElementById("channelsRow");
    const meta = document.getElementById("freshnessSummaryMeta");
    const bottom = document.getElementById("todayBottomLinks");
    if (!row) return;
    clear(row);

    const channels = Array.isArray(data.channels_9) ? data.channels_9 : [];
    const activeCount = channels.filter((c) => c.active_today).length;
    if (meta) {
      meta.textContent = `${activeCount} из ${channels.length || 9} · ${formatShortDateRu(data.target_date)}`;
    }

    channels.forEach((ch) => {
      const {caption,detail,label,tone,outgoing} = sourceSummary(ch,data);
      const short = outgoing ? "Telegram" : ch.short_ru || label;
      row.appendChild(el("button", {
        type:"button",className:"channel-btn "+(tone==="good"?"is-good":tone==="warn"?"is-stopped":"is-waiting"),
        "data-tone":tone, "aria-label":[label,caption].join(" · "),
        onClick:()=>openSourceSheet(detail),
      },makeIcon(ch.icon || "receiver",18),el("span",{textContent:short}),
        el("small",null,el("i",{"aria-hidden":"true"}),caption)));
    });

    if (bottom) {
      clear(bottom);
      const outdoor = (data.environment && data.environment.outdoor) || {};
      const home = getHomePrimaryTemp();
      const airLabel =
        home.pm25 !== null
          ? `Воздух дома · ${Math.round(home.pm25)} мкг/м³`
          : outdoor.available && outdoor.temperature_c != null
            ? `За окном · ${I18N.fmtTemp(outdoor.temperature_c, 0)}`
            : "Среда дома";

      bottom.appendChild(
        el("button", { type: "button", className: "link-btn is-dim", onClick: openClimateSheet }, makeIcon("house", 18), airLabel)
      );
      bottom.appendChild(
        el("button", { type: "button", className: "link-btn is-dim", onClick: () => { state.labSubTab = "sensor"; switchTab("lab"); } }, makeIcon("brain", 18), "Сеанс Muse")
      );
    }
  }

  function buildSphereLayersData(sp) {
    const counts = (sp && sp.counts) || { sensors: 0, notes: 0, context: 0, signals: 0 };
    const total =
      typeof sp.total === "number"
        ? sp.total
        : Number(counts.sensors || 0) +
          Number(counts.notes || 0) +
          Number(counts.context || 0) +
          Number(counts.signals || 0);

    const fallbackChannels = [
      { key: "sensors", label_ru: "Датчики и замеры", color: "cyan", weight: Number(counts.sensors || 0), detail_ru: "Показания приборов за день" },
      { key: "notes", label_ru: "Личные отметки", color: "violet", weight: Number(counts.notes || 0), detail_ru: "Записи в журнале и энергия" },
      { key: "context", label_ru: "Среда и события", color: "emerald", weight: Number(counts.context || 0), detail_ru: "Климат дома, погода и календарь" },
      { key: "signals", label_ru: "Сигналы внимания", color: "amber", weight: Number(counts.signals || 0), detail_ru: "Эпизоды и активные эксперименты" },
    ].map((ch) => ({
      ...ch,
      share_pct: total > 0 ? Math.round((ch.weight / total) * 100) : 0,
    }));

    const channels = Array.isArray(sp && sp.channels) && sp.channels.length ? sp.channels : fallbackChannels;
    const domKey = sp && sp.dominant_channel ? sp.dominant_channel : null;
    const domCh = channels.find((c) => c.key === domKey);
    const headText =
      total <= 0
        ? "Пустой лист дня · 0 ед."
        : domCh
          ? `Спектр дня · ${total} ед. · лидирует: ${domCh.label_ru} (${domCh.share_pct}%)`
          : `Спектр дня · ${total} ед.`;
    return { total, channels, domKey, headText };
  }

  function buildSphereLayerRows(channels, domKey) {
    const list = el("div", { className: "sphere-layers-list" });
    channels.forEach((ch) => {
      const pct = Math.max(0, Math.min(100, Number(ch.share_pct || 0)));
      const weight = Number(ch.weight || 0);
      const isDom = Boolean(domKey && ch.key === domKey && weight > 0);
      const color = ch.color || "cyan";
      const barSvg = svgEl(
        "svg",
        { class: "sphere-layer-svg", viewBox: "0 0 100 4", preserveAspectRatio: "none", "aria-hidden": "true" },
        svgEl("rect", { class: "sphere-layer-track", x: 0, y: 0, width: 100, height: 4, rx: 2 }),
        svgEl("rect", { class: `sphere-layer-fill is-${color}`, x: 0, y: 0, width: pct, height: 4, rx: 2 })
      );

      list.appendChild(
        el(
          "div",
          { className: `sphere-layer-row${isDom ? " is-dominant" : ""}${weight <= 0 ? " is-empty" : ""}` },
          el(
            "div",
            { className: "sphere-layer-top" },
            el(
              "span",
              { className: "sphere-layer-name" },
              el("span", { className: `sphere-layer-dot is-${color}`, "aria-hidden": "true" }),
              ch.label_ru || ch.key
            ),
            el("span", { className: "sphere-layer-val", textContent: weight > 0 ? `${pct}% · ${weight}` : "0" })
          ),
          el("div", { className: "sphere-layer-bar", "aria-hidden": "true" }, barSvg),
          ch.detail_ru ? el("div", { className: "sphere-layer-detail", textContent: ch.detail_ru }) : null
        )
      );
    });
    return list;
  }

  function renderSphereLayersPanel(sp) {
    const panel = document.getElementById("sphereLayersPanel");
    if (!panel) return;
    if (!state.layersOn || isMobileViewport()) {
      panel.classList.add("is-hidden");
      clear(panel);
      return;
    }
    panel.classList.remove("is-hidden");
    clear(panel);
    const { channels, domKey, headText } = buildSphereLayersData(sp || {});
    panel.appendChild(el("div", { className: "sphere-layers-head", textContent: headText }));
    panel.appendChild(buildSphereLayerRows(channels, domKey));
  }

  function openSphereLayersSheet() {
    const sp = (state.todayData && state.todayData.sphere) || {};
    state.sphere?.setCutaway(true);
    openSheet("Слои дня", () => {
      const { total, channels, domKey, headText } = buildSphereLayersData(sp);
      const nodes = [el("small", { textContent: `${formatHumanDateRu(state.targetDate)} · ${headText}` })];
      if (total <= 0) {
        nodes.push(el("div", { className: "context-box", textContent: "За выбранный день ещё нет событий. Шар остаётся жемчужным." }));
      } else {
        nodes.push(buildSphereLayerRows(channels, domKey));
      }
      nodes.push(makeRowBtn("receiver", "Приёмщики и источники", "Свежесть 9 каналов данных", "", openReceiversSheet));
      nodes.push(makeRowBtn("timeline", "Открыть день", "Все слои по часам на «Линии»", "", () => { closeSheet(false); state.timelineMode = "day"; switchTab("timeline"); }));
      return nodes;
    }, "sphere_layers");
  }

  function getFocusShortDisplay(focusKey) {
    const meta = FOCUS_CATALOG[focusKey] || FOCUS_CATALOG.sleep;
    const scale = (state.todayData && state.todayData.body_scale) || {};
    const home = getHomePrimaryTemp();
    let val = "—";
    let src = "Нет данных";
    if (focusKey === "weight") {
      val = scale.available && scale.weight_kg != null ? I18N.fmtWeight(scale.weight_kg, 1) : "—";
      src = scale.available ? (scale.source_label_ru || "Withings Body Smart") : "Withings Body Smart";
    } else if (focusKey === "home_env") {
      val = home.temp !== null ? I18N.fmtTemp(home.temp, 1, true) : "—";
      src = `${home.roomName} · Home Assistant`;
    } else {
      const card = getMetricCardByKey(focusKey);
      if (card && card.status === "observed") {
        val =
          focusKey === "sleep"
            ? fmtSleepHours(card.value)
            : focusKey === "steps"
              ? fmtNum(card.value, 0)
              : `${fmtNum(card.value, meta.decimals)}${meta.unit === "мс" ? " мс" : ""}`;
        src = card.source_label_ru || "Сегодня";
      } else {
        src = (card && card.source_label_ru) || "Нет замера";
      }
    }
    return { meta, val, src };
  }

  function renderMobileTodayChrome(data) {
    const dateTxt = document.getElementById("mobileTodayDateText");
    if (dateTxt) {
      dateTxt.textContent = formatShortDateRu(data.target_date);
    }

    const focusBtn = document.getElementById("mobFocusStatBtn");
    if (focusBtn) {
      clear(focusBtn);
      const focusKey = getTodayFocusKey();
      const info = getFocusShortDisplay(focusKey);
      focusBtn.appendChild(makeIcon(info.meta.icon, 21));
      focusBtn.appendChild(el("strong", { className: "tabular", textContent: info.val }));
      focusBtn.appendChild(el("small", { textContent: info.meta.short }));
      focusBtn.onclick = openFocusMobileSheet;
    }

    const envBtn = document.getElementById("mobEnvStatBtn");
    if (envBtn) {
      clear(envBtn);
      const outdoor = (data.environment && data.environment.outdoor) || {};
      const home = getHomePrimaryTemp();
      let envVal = "—";
      if (outdoor.available && outdoor.temperature_c != null) {
        envVal = I18N.fmtTemp(outdoor.temperature_c, 0, true);
      } else if (home.temp !== null) {
        envVal = I18N.fmtTemp(home.temp, 1, true);
      }
      envBtn.appendChild(makeIcon("sky", 22));
      envBtn.appendChild(el("strong", { className: "tabular", textContent: envVal }));
      envBtn.appendChild(el("small", { textContent: "Среда" }));
      envBtn.onclick = openEnvironmentSheet;
    }

    const footerLinks = document.getElementById("mobileTodayFooterLinks");
    if (footerLinks) {
      clear(footerLinks);
      const prefs = getPrefs();
      const city = getCityLabel(prefs);
      const home = getHomePrimaryTemp();
      const outdoor = (data.environment && data.environment.outdoor) || {};
      const envBits = [];
      if (home.temp !== null) envBits.push(`Дома ${I18N.fmtTemp(home.temp, 1)}`);
      if (home.hum !== null) envBits.push(`${Math.round(home.hum)} %`);
      if (home.lux !== null) envBits.push(`${Math.round(home.lux)} лк`);
      else if (home.pm25 !== null) envBits.push(`PM2.5 ${Math.round(home.pm25)}`);
      else if (outdoor.available && outdoor.temperature_c != null) envBits.push(`Улица ${I18N.fmtTemp(outdoor.temperature_c, 0)}`);

      const channels = Array.isArray(data.channels_9) ? data.channels_9 : [];
      const activeCnt = channels.filter((c) => c.active_today).length;

      footerLinks.appendChild(
        makeRowBtn("house", `Среда · ${city}`, envBits.length ? envBits.join(" · ") : "Солнце, погода и комнаты дома", "", openEnvironmentSheet)
      );
      footerLinks.appendChild(
        makeRowBtn("receiver", "Приёмщики", `${activeCnt} из ${channels.length || 9} каналов сегодня`, "", openReceiversSheet)
      );
    }

    updateMobileStatusStrips();
  }

  // Keep the original scene and its live conversation in one DOM node.
  let sharedScene, todayAnchor;
  function placeYamirScene() {
    if (!sharedScene) {
      sharedScene = document.querySelector("#view-today .scene");
      if (!sharedScene) return;
      todayAnchor = document.createComment("YAMIR scene");
      sharedScene.before(todayAnchor);
    }
    const slot = state.activeTab === "me" && state.meLayer === "overview" && document.getElementById("meSphereSlot");
    if (slot) {
      if (sharedScene.parentNode !== slot) slot.appendChild(sharedScene);
    } else if (sharedScene.previousSibling !== todayAnchor) todayAnchor.after(sharedScene);
  }

  function renderSleepStrip(data) {
    const host = document.getElementById("nightHistory");
    if (!host) return;
    clear(host);
    const series = data.sleep_35d || data.recent_14d_series?.sleep;
    const dates = series?.dates || data.recent_14d_series?.dates || [];
    const nums = Array.isArray(series?.values) ? series.values : [];
    const en = I18N.isEn();
    host.classList.toggle("is-hidden", !dates.length || dates.length !== nums.length);
    if (!dates.length || dates.length !== nums.length) return;
    const samples = nums.filter(Number.isFinite);
    const max = Math.max(10, ...samples);
    const selected = nums.at(-1);
    const open = () => {
      state.timelineFrom = dates[0];
      state.timelineTo = dates.at(-1);
      state.timelineDate = data.target_date;
      state.timelineSpan = dates.length;
      state.timelineSleepSource = series.source_id || null;
      state.timelineCompareDate = data.target_date;
      state.timelinePinnedMetric = null;
      state.timelineMode = "period";
      switchTab("timeline");
    };
    const label = (v, i) => formatShortDateRu(dates[i]) + " · " + (Number.isFinite(v) ? fmtSleepHours(v) : en ? "No reading" : "Нет замера");
    const bars = el("div", { className: "night-bars", role: "group", "aria-label": en ? "Sleep duration" : "Длительность сна" });
    const output = el("small", { className: "night-reading", "aria-live": "polite", textContent: label(selected, nums.length - 1) });
    const median = samples.length ? medianOf(samples.map(x => x * 60)) / 60 : null;
    nums.forEach((v, i) => {
      const known = Number.isFinite(v);
      const h = known ? Math.max(0, v / max * 100) : 0;
      const col = el("button", { type: "button", className: "night-col",
        "data-gap": String(!known), "aria-label": label(v,i), "aria-pressed": String(dates[i] === data.target_date),
        onClick: () => { if (data.target_date !== dates[i]) loadToday(dates[i]); else open(); },
        onFocus: () => setBoundText(output, label(v,i)), onMouseEnter: () => setBoundText(output, label(v,i)),
      }, known ? svgEl("svg", { viewBox: "0 0 10 100", preserveAspectRatio: "none", "aria-hidden": "true" },
          svgEl("rect", { x: 0, width: 10, y: 100-h, height: h, rx: 3, fill: "currentColor" })) : null);
      bars.appendChild(col);
    });
    const reset = () => setBoundText(output,label(selected,nums.length-1));
    bars.addEventListener("mouseleave",reset);
    bars.addEventListener("focusout",reset);
    const title = en ? "Sleep · " + dates.length + " days" : "Сон за " + dates.length + " дней";
    const source = series.source_id ? humanSourceName(series.source_id, series.source_label_ru) : "";
    [el("div", {className:"between"}, el("strong", {textContent:title}),
      el("button",{type:"button",className:"link-btn is-accent",onClick:open}, en ? "Compare →" : "Сравнить →")),
      bars, el("div",{className:"between"}, output,
        el("small", {textContent:[source, samples.length+" / "+dates.length, median == null ? "" : (en ? "Median " : "Медиана ") + fmtSleepHours(median)].filter(Boolean).join(" · ")}))].forEach(node => host.appendChild(node));
    const ms = data.sleep_analysis?.muse_eeg?.eeg_stage_probs_summary;
    if (ms && ms.available) {
      host.appendChild(el("small", {
        className: "night-reading",
        textContent: `Muse (C2): Лёгкий N1/N2 ${ms.n1_n2_light_min ?? "—"} мин · REM ${ms.rem_min ?? "—"} мин · Неопределённо ${ms.uncertain_light_rem_min ?? "—"} мин`,
      }));
    }
  }

  function renderDaylight(data) {
    const host = document.getElementById("daylightWindow");
    if (!host) return;
    clear(host);
    const solar = data.circadian?.solar || {};
    const mins = v => {
      const m = /^(\d{1,2}):(\d\d)$/.exec(v || "");
      return m && +m[1] < 24 && +m[2] < 60 ? +m[1]*60 + +m[2] : null;
    };
    const a=mins(solar.sunrise_local), b=mins(solar.sunset_local);
    const valid = a != null && b != null && a < b;
    document.getElementById("btnSunline")?.classList.toggle("is-hidden", valid);
    host.classList.toggle("is-hidden", !valid);
    if (!valid) return;
    const now = data.now_local_minutes;
    const en = I18N.isEn();
    const arc = "M 6 36 Q 96 -26 186 36";
    const graphic = svgEl("svg", { viewBox:"0 0 192 44", "aria-hidden":"true" },
      svgEl("path", { d:arc+" Z", fill:"currentColor", opacity:0.14 }),
      svgEl("path", { d:"M 6 36 H 186", stroke:"var(--stroke)", "stroke-width":1 }),
      svgEl("path", { d:arc, fill:"none", stroke:"currentColor", "stroke-width":1.8 }),
      ...[6,186].map(cx=>svgEl("circle",{cx,cy:36,r:3.3,fill:"currentColor"})));
    if (data.target_date === data.today_local_date && Number.isFinite(now) && now >= a && now <= b) {
      const t = (now-a)/(b-a);
      graphic.appendChild(svgEl("circle",{cx:6+180*t,cy:36-124*t*(1-t),r:5,
        fill:"var(--ink)",stroke:"var(--paper)","stroke-width":2}));
    }
    const edge=(label,time)=>el("span",{className:"solar-edge"},el("small",{textContent:label}),el("b",{textContent:time}));
    const duration = en ? Math.floor((b-a)/60)+" h "+(b-a)%60+" min" :
      (solar.daylight_label_ru || Math.floor((b-a)/60)+" ч "+(b-a)%60+" мин");
    const change = solar.change_minutes;
    const comparison = Number.isFinite(change) && change !== 0
      ? (change > 0 ? "+" : "−") + Math.abs(change) + (en ? " min vs previous day" : " мин ко вчерашнему дню")
      : "";
    [edge(en?"Sunrise":"Восход",solar.sunrise_local),graphic,edge(en?"Sunset":"Закат",solar.sunset_local),
      el("strong",null,duration+(en?" of daylight":" света"),comparison ? el("small",{textContent:comparison}) : null)
    ].forEach(node=>host.appendChild(node));
  }

  // Timeline. A single ISO date links all four rows, the day view and both groups.
  function lineButton(label, action, className = "action") {
    return el("button", {type:"button", className, onClick:action}, label);
  }

  function changeLineView(mode, date) {
    const tl = state.timelineData;
    const target = date || state.timelineCompareDate || state.timelineDate || tl?.to_date;
    state.timelinePinnedMetric = null;
    if (mode !== "day") state.timelineExpanded = false;
    state.timelineMode = mode;
    state.timelineCompareDate = target;
    if (mode === "day") {
      state.timelineDate = target;
      loadTimeline();
    } else if (tl?.dates?.includes(target) && !state.timelinePending) {
      renderTimeline();
    } else loadTimeline();
    window.scrollTo({top:0,behavior:"instant"});
  }

  function lineDate(iso) {
    if (!iso) return "—";
    const day = Number(iso.slice(8));
    return I18N.isEn() ? formatShortDateRu(iso) : day + " " + RU_MONTHS_GEN[Number(iso.slice(5,7))-1];
  }

  function lineSeries(tl, rows) {
    const en = I18N.isEn();
    const env = tl.tracks?.environment?.daily || [];
    const air = {key:"air", title:"CO₂", unit:"ppm", dec:0, values:tl.dates.map((_,i)=>env[i]?.bedroom_co2_0320 ?? null)};
    return ["sleep","air","resting_hr","hrv"].map((key,i) => {
      const row = key === "air" ? air : rows.find(r => r.key === key);
      const corr = getCorridorForSource(row,row.primarySrc);
      return {...row, corr, color:["sleep","air","pulse","hrv"][i],
        name:[en?"Sleep":"Сон","CO₂",en?"Resting HR":"Пульс покоя","HRV"][i],
        legend:[row.primarySrc?row.srcLabel:(en?"Hours":"Часы"),"03:20 · ppm",en?"bpm":"уд/мин",en?"ms":"мс"][i],
        values:tl.dates.map((_,j)=>Number.isFinite(row.values[j]) ? row.values[j] : null)};
    });
  }

  function lineValue(row, i) {
    const v = row.values[i];
    return Number.isFinite(v) ? formatPeriodMetricValue(row,v) : (I18N.isEn()?"No reading":"Нет замера");
  }

  function lineAside(tl, rows, series, isDay, choose) {
    const en = I18N.isEn(), dates = tl.dates;
    const title = el("h2");
    let at;
    const step = (n,label) => el("button", {type:"button","aria-label":label,onClick:()=>choose(at+n)}, n<0?"‹":"›");
    const prev = step(-1,en?"Previous day":"Предыдущий день");
    const next = step(1,en?"Next day":"Следующий день");
    const readout = el("div", {"aria-live":"polite","aria-atomic":"true"});
    const foot = el("div",{className:"end"},
      lineButton(isDay ? (en?"Back to charts →":"Назад к графикам →") : (en?"Day by hour →":"День по часам →"),
        ()=>changeLineView(isDay?"period":"day",dates[at]),"primary"),
      lineButton(en?"Compare short nights →":"Сравнить короткие ночи →",()=>changeLineView("compare",dates[at])));
    const node = el("aside",{className:"sheet aside"},el("div",{className:"navdate"},prev,title,next),readout,foot);
    function paint(i) {
      at = i;
      prev.disabled = i<=0;
      next.disabled = i>=dates.length-1;
      setBoundText(title,lineDate(dates[i]));
      clear(readout);
      const sleep = series[0], hours = sleep.values[i], baseline = sleep.corr?.p50;
      let delta = "";
      if (hours == null) delta = en?"Night excluded from comparison":"Ночь исключена из сравнения";
      else if (Number.isFinite(baseline)) {
        const diff = Math.round(hours*60)-Math.round(baseline*60);
        delta = !diff ? (en?"At the median":"Как обычно") :
          Math.abs(diff) + (en ? (diff<0?" min below median":" min above median") : (diff<0?" мин ниже медианы":" мин выше медианы"));
      }
      readout.appendChild(el("div",{className:"metric"},el("small",null,en?"Sleep duration":"Длительность сна"),
        el("strong",null,lineValue(sleep,i)),delta ? el("small",null,delta) : null));
      const pvt = rows.find(r=>r.key==="pvt"), test = tl.tracks?.brain_attention?.pvt_daily?.[i];
      const testName = test?.time_local ? (en?"Test at ":"Тест в ")+test.time_local :
        (test?.count>1 ? (en?"PVT · median":"PVT · медиана") : (en?"Reaction time":"Тест реакции"));
      for (const row of [...series.slice(1),pvt]) {
        const name = row.key==="air" ? (en?"CO₂ at 03:20":"CO₂ в 03:20") : row.name || testName;
        readout.appendChild(el("div",{className:"kv"},el("span",null,el("i",{className:"dot "+(row.color||"soft")}),name),
          el("b",null,lineValue(row,i))));
      }
    }
    return {node,paint};
  }

  function renderLinePeriod(page,tl,rows) {
    const dates = tl.dates || [], n = dates.length, en = I18N.isEn();
    if (!n) { page.appendChild(el("p",null,en?"No dates":"Нет дат")); return; }
    const series = lineSeries(tl,rows);
    const lines = el("div",{className:"lines"});
    const field = el("input",{type:"range",className:"yl-axis-input",min:0,max:n-1,step:1,
      "aria-label":en?"Selected day for all charts":"Общая дата всех графиков"});
    const axis = el("div",{className:"axis"});
    const ticks = dates.map(iso=>el("span",{"aria-hidden":"true"}, Number(iso.slice(-2))));
    ticks.forEach(t=>axis.appendChild(t));
    const plots = series.map(row=>{
      const plot = el("div",{className:"plot "+row.color});
      const detail = () => row.key==="air" ? changeLineView("day") : openTimelineMetric(row.key,row.primarySrc,false,state.timelineCompareDate);
      lines.appendChild(el("button",{type:"button",className:"label "+row.color,onClick:detail},
        el("b",null,row.name),el("small",null,row.legend)));
      lines.appendChild(plot);
      return plot;
    });
    lines.appendChild(el("small",null,en?"Date":"Дата"));
    lines.appendChild(axis);
    lines.appendChild(field);
    const selected = dates.indexOf(state.timelineCompareDate || state.timelineDate);
    let at = selected < 0 ? n-1 : selected;
    const aside = lineAside(tl,rows,series,false,choose);
    const hasBand = series.some(r=>r.corr);
    const legend = el("div",{className:"legend"},
      hasBand ? el("span",null,el("i"),en?"Personal range":"Личный диапазон") : null,
      series.some(r=>Number.isFinite(r.corr?.p50)) ? el("span",null,el("i",{className:"dash"}),en?"Median":"Медиана") : null,
      el("span",null,en?"— No reading":"— Нет замера"));
    const ends = [...new Set(series.filter(r=>r.corr).map(r=>tl.corridors?.[r.key]?.window_end))];
    const current = series.filter(r=>r.corr).every(r=>r.corr.mode==="current_30d");
    const note = (hasBand ? (current ? (en?"30-day range":"Диапазон за 30 дней") +
      (ends.length===1 && ends[0] ? (en?" through ":" по ")+formatShortDateRu(ends[0]) : "") :
      (en?"Includes historical ranges":"Есть архивные диапазоны"))+". " : "") +
      (en?"Bedroom CO₂ at 03:20.":"CO₂ в спальне в 03:20.");
    const card = el("section",{className:"sheet"},el("h2",null,en?"Sleep, air and pulse":"Сон, воздух и пульс"),
      lines,legend,el("small",{className:"yl-note"},note));
    page.appendChild(el("div",{className:"layout"},card,aside.node));
    const selectors = [];
    function plot() {
      const width = plots[0].clientWidth || 460, height = plots[0].clientHeight || 76, dx = width/n;
      const x = j=>(j+.5)*dx;
      selectors.length=0;
      series.forEach((row,r)=>{
        const bars = r<2, vals=row.values, range=row.corr;
        const bounds=vals.filter(Number.isFinite);
        if (range) bounds.push(range.p10,range.p90);
        const low = bars ? 0 : Math.min(...bounds, r===2?52:29);
        const high = Math.max([8.5,1560,65,58][r],...bounds,low+1);
        const y = v=>height-5-(v-low)/(high-low)*(height-13);
        const svg = svgEl("svg",{viewBox:`0 0 ${width} ${height}`,preserveAspectRatio:"none","aria-hidden":"true"});
        const cursor = svgEl("rect",{y:0,width:dx,height,fill:"var(--brand)",opacity:.1,rx:3});
        const hair = svgEl("line",{y1:0,y2:height,stroke:"var(--brand)",opacity:.48});
        svg.appendChild(cursor); svg.appendChild(hair);
        if (range) svg.appendChild(svgEl("rect",{x:0,y:y(range.p90),width,height:Math.max(1,y(range.p10)-y(range.p90)),fill:"currentColor",opacity:.12}));
        const points = vals.map((v,j)=>{
          if (v==null) {
            svg.appendChild(svgEl("line",{x1:x(j)-Math.min(4,dx*.32),x2:x(j)+Math.min(4,dx*.32),y1:height/2,y2:height/2,stroke:"var(--dim)"}));
            return null;
          }
          if (!bars && j>0 && vals[j-1]!=null) svg.appendChild(svgEl("line",{
            x1:x(j-1),x2:x(j),y1:y(vals[j-1]),y2:y(v),stroke:"currentColor","stroke-width":1.8}));
          const bw = Math.min(32,dx*.63);
          const mark = bars ? svgEl("rect",{x:x(j)-bw/2,width:bw,y:y(v),height:height-5-y(v),rx:Math.min(3,bw/3),fill:"currentColor"}) :
            svgEl("circle",{cx:x(j),cy:y(v),fill:"currentColor"});
          svg.appendChild(mark);
          return mark;
        });
        if (Number.isFinite(range?.p50)) svg.appendChild(svgEl("line",{x1:0,x2:width,y1:y(range.p50),y2:y(range.p50),
          stroke:"var(--dim)","stroke-dasharray":"3 4",opacity:.8}));
        clear(plots[r]); plots[r].appendChild(svg);
        selectors.push(i=>{
          cursor.setAttribute("x",dx*i);
          hair.setAttribute("x1",x(i)); hair.setAttribute("x2",x(i));
          points.forEach((mark,j)=>{
            if (!mark) return;
            const short = series[0].values[j]!=null && series[0].values[j]<7;
            if (bars) mark.setAttribute("opacity",i===j?1:short ? .88 : .53);
            else mark.setAttribute("r",i===j?4.7:Math.min(3,dx*.28));
          });
        });
      });
      const every = Math.ceil(24/dx);
      selectors.push(i=>ticks.forEach((tick,j)=>{
        tick.classList.toggle("current",i===j);
        tick.classList.toggle("muted-tick",i!==j && (j%every!==0 || Math.abs(j-i)<every));
      }));
      choose(at);
    }
    function choose(i) {
      at=Math.min(n-1,Math.max(0,i));
      state.timelineCompareDate=dates[at];
      field.value=String(at);
      field.setAttribute("aria-valuetext",lineDate(dates[at]));
      selectors.forEach(fn=>fn(at));
      aside.paint(at);
    }
    const move = event=>{
      const box = field.getBoundingClientRect();
      if (box.width) choose(Math.floor(n*(event.clientX-box.left)/box.width));
    };
    field.addEventListener("input",()=>choose(Number(field.value)));
    let pointer=null;
    field.addEventListener("pointerdown",event=>{
      if (event.button!==0) return;
      event.preventDefault();
      pointer=event.pointerId; field.focus({preventScroll:true}); field.setPointerCapture(pointer);
      move(event);
    });
    field.addEventListener("pointermove",e=>{if(pointer===e.pointerId) move(e);});
    field.addEventListener("pointerup",e=>{if(pointer===e.pointerId) {move(e);pointer=null;}});
    field.addEventListener("pointercancel",()=>{pointer=null;});
    field.addEventListener("lostpointercapture",()=>{pointer=null;});
    plot();
    if (typeof ResizeObserver!=="undefined") {
      state.timelinePlotObserver = new ResizeObserver(()=>{ if (lines.isConnected) plot(); });
      state.timelinePlotObserver.observe(plots[0]);
    }
    moreLineMetrics(page,rows);
  }

  function renderLineDay(page,tl,rows) {
    const en=I18N.isEn(), dates=tl.dates||[], at=dates.indexOf(tl.focus_date || state.timelineDate);
    if (at<0) {page.appendChild(el("p",null,en?"Day unavailable":"День недоступен"));return;}
    const series=lineSeries(tl,rows);
    const aside=lineAside(tl,rows,series,true,i=>changeLineView("day",dates[i]));
    aside.paint(at);
    const main=el("section",{className:"sheet"},el("h2",null,lineDate(dates[at])+(en?" by hour":" по часам")));
    const model=buildDayTracksModel(), layers=tl.multilayer_day?.layers || {};
    const events=[];
    for (const p of layers.environment?.indoor_points || []) {
      if (p.sensor_kind!=="co2" || String(p.room).toLowerCase()!=="bedroom" || !Number.isFinite(p.value_num) || !Number.isFinite(p.minute_of_day)) continue;
      events.push({min:p.minute_of_day,track:"air",title:(en?"Bedroom CO₂":"CO₂ в спальне")+" · "+fmtNum(p.value_num,0)+" ppm",stamp:en?"Reading":"Замер"});
    }
    for (const event of model.events) {
      const session = event.trackKind === "session";
      const track = event.group==="meetings"?"soft":event.group==="marks"?"pulse":session?"forest":"hrv";
      const title = session ? "Muse · "+ event.source : evTitleNode(event);
      const stamp = {soft:en?"Calendar":"В календаре",pulse:en?"Note":"Отметка",forest:en?"Device":"Запись прибора",hrv:en?"Test":"Тест"}[track];
      const duration = session ? Number.parseInt(event.source,10) : null;
      events.push({min:event.min,track,title,stamp,end:event.raw?.end_minute_of_day ?? (duration ? event.min+duration:null)});
    }
    events.sort((a,b)=>a.min-b.min);
    const chart=el("div",{className:"daychart","aria-hidden":"true"},
      el("small",null,en?"Time":"Время"),el("div",{className:"ticks"},["00","06","12","18","24"].map(s=>el("span",null,s))));
    for (const [k,name] of [["air","CO₂"],["hrv",en?"Tests":"Тесты"],["soft",en?"Calendar":"Календарь"],["forest","Muse"],["pulse",en?"Notes":"Отметки"]]) {
      const lane=events.filter(e=>e.track===k);
      if (!lane.length) continue;
      const svg=svgEl("svg",{width:"100%",height:17,class:"lane "+k});
      for (const ev of lane) {
        const x=ev.min/14.4+"%";
        svg.appendChild(ev.end>ev.min ? svgEl("rect",{x,y:3,height:11,width:((Math.min(ev.end,1440)-ev.min)/14.4)+"%",rx:2,fill:"currentColor"}):
          svgEl("circle",{cx:x,cy:8.5,r:3.5,fill:"currentColor"}));
      }
      chart.appendChild(el("small",null,name));chart.appendChild(svg);
    }
    if (events.length) main.appendChild(chart);
    else main.appendChild(el("p",{className:"yl-note"},en?"No timed events from these sources.":"Для этих источников нет записей со временем."));
    const extra=el("details",{className:"yl-more yl-layers"},el("summary",null,en?"All tracks and day analysis":"Все слои и разбор дня"));
    const layerContent=el("div",{className:"yl-layer-content"});
    extra.appendChild(layerContent);
    const showMoment = min=>{
      state.timelineCursor=min;
      state.timelineCursorDate=dates[at];
      state.timelineExpanded=true;
      extra.open=true;
      clear(layerContent);renderTimelineDayMode(layerContent);
      extra.scrollIntoView({block:"start"});
    };
    for (const e of events) main.appendChild(el("button",{type:"button",className:"dayrow",onClick:()=>showMoment(e.min)},
      el("time",null,fmtHhmm(e.min)),el("span",{className:"event-title"},e.title,el("span",{className:"stamp"},e.stamp))));
    page.appendChild(el("div",{className:"layout"},main,aside.node));
    const actions=el("div",{className:"yl-day-tools"},extra,lineButton(en?"+ Event":"+ Событие",openEventTagsSheet,"action"));
    page.appendChild(actions);
    extra.open=!!state.timelineExpanded;
    const expand=()=>{if(extra.open && !layerContent.firstChild)renderTimelineDayMode(layerContent);};
    expand();
    extra.addEventListener("toggle",()=>{ if (extra.isConnected) {state.timelineExpanded=extra.open;expand();} });
  }

  function renderLineComparison(page,tl,rows) {
    const en=I18N.isEn(), dates=tl.dates||[], series=lineSeries(tl,rows), sleep=series[0].values;
    // Keep sample counts per measure. A missing room reading must never discard a valid pulse reading.
    const groups=[[],[]];
    sleep.forEach((v,i)=>{if(Number.isFinite(v)) groups[v<7?0:1].push(i);});
    const left=el("section",{className:"sheet"},el("h2",null,en?"After short nights":"После коротких ночей"));
    const count=groups[0].length+groups[1].length;
    left.appendChild(el("div",{className:"pairtext"},en?`Group medians · sleep measured on ${count} of ${dates.length} days`:
      `Медианы двух групп · сон измерен за ${count} из ${dates.length} дн.`));
    for (const [r,row] of series.slice(1).entries()) {
      const label = r===0 ? (en?"Bedroom CO₂ at 03:20":"CO₂ в спальне в 03:20") : row.name;
      const card=el("div",{className:"citem"},el("strong",null,label+" · "+(r===0?"ppm":row.legend)));
      const values=groups.map(ids=>ids.map(i=>row.values[i]).filter(Number.isFinite));
      const mids=values.map(v=>medianOf(v));
      const cap=Math.max([1500,75,65][r],...mids.filter(Number.isFinite));
      mids.forEach((m,j)=>{
        const bar=svgEl("svg",{class:"yl-bar "+row.color,width:"100%",height:12,"aria-hidden":"true"});
        if (m!=null) bar.appendChild(svgEl("rect",{y:1,x:0,width:(100*m/cap)+"%",height:10,rx:3,opacity:j ? .52 : 1,fill:"currentColor"}));
        card.appendChild(el("div",{className:"cl"},el("span",null,(j?"≥ 7 ":"< 7 ")+(en?"h":"ч")+" · "+values[j].length),
          bar,el("b",null,m==null?"—":fmtNum(m,Number.isInteger(m)?0:1))));
      });
      if (mids.includes(null)) card.appendChild(el("small",{className:"yl-note"},en?"Both groups need readings.":"Для сравнения нужны замеры в обеих группах."));
      left.appendChild(card);
    }
    const aside=el("aside",{className:"sheet aside"},el("h2",null,en?"Sleep under 7 hours":"Сон меньше 7 часов"));
    const actions=el("div",{className:"actions"});
    for (const i of groups[0]) actions.appendChild(lineButton(formatShortDateRu(dates[i])+" ↗",()=>changeLineView("day",dates[i]),"yl-jump"));
    if (!groups[0].length) actions.appendChild(el("small",null,en?"No matching recordings.":"Таких записей за период нет."));
    aside.appendChild(actions);
    const minutes=groups[0].map(i=>Math.round(sleep[i]*60));
    const exact=minutes.length===2 && minutes[0]===minutes[1] ? (en?" Both nights lasted ":" Обе ночи длились ")+fmtSleepHours(minutes[0]/60)+"." : "";
    aside.appendChild(el("small",null,(en?"7 hours is the group boundary.":"7 часов — граница групп.")+exact));
    const missing=dates.length-count, pvt=rows.find(r=>r.key==="pvt"), energy=rows.find(r=>r.key==="energy");
    const measured=groups[0].filter(i=>Number.isFinite(pvt.values[i]));
    const notes=[];
    if (missing) notes.push(en?`Days without sleep data: ${missing}.`:`Дней без замера сна — ${missing}.`);
    if (!energy.count) notes.push(en?"No energy ratings.":"Нет оценок энергии.");
    if (measured.length===1 && groups[0].length>1) notes.push((en?"After short nights, a reaction test was recorded only on ":"После коротких ночей тест реакции пройден только ")+lineDate(dates[measured[0]])+".");
    notes.push(en?"Each bar counts only paired readings. This comparison cannot establish cause.":"У каждой полосы указано число пар замеров. Совпадение не объясняет причину.");
    aside.appendChild(el("div",{className:"citem"},el("h3",null,en?"What is unknown":"Что неизвестно"),
      el("small",{className:"yl-note"},notes.join(" "))));
    aside.appendChild(el("div",{className:"end"},lineButton(en?"Back to charts":"Вернуться к графикам",()=>changeLineView("period"),"primary")));
    page.appendChild(el("div",{className:"layout"},left,aside));
  }


  function renderToday(data) {
    state.todayData = data;
    state.targetDate = data.target_date;
    state.todayLocalDate = data.today_local_date || data.target_date;
    if (data.user_prefs) {
      state.prefs = data.user_prefs;
      syncLookFromPrefs(data.user_prefs);
    }

    const humanDate = document.getElementById("todayHumanDate");
    if (humanDate) humanDate.textContent = formatHumanDateRu(data.target_date);
    const jumpToday = document.getElementById("btnJumpToday");
    if (jumpToday) jumpToday.classList.toggle("is-hidden", data.target_date === state.todayLocalDate);

    // Sun & outdoor caption
    const sunCap = document.getElementById("todaySunCaption");
    if (sunCap) {
      const solar = (data.circadian && data.circadian.solar) || {};
      const outdoor = (data.environment && data.environment.outdoor) || {};
      const nowMins = Number(data.now_local_minutes ?? 600);
      const parseHm = (s) => {
        if (!s || !s.includes(":")) return null;
        const [h, m] = s.split(":").map(Number);
        return h * 60 + m;
      };
      const riseM = parseHm(solar.sunrise_local);
      let label = solar.sunrise_local ? `Восход в ${solar.sunrise_local}` : "Солнце";
      if (riseM !== null && nowMins >= riseM && solar.sunset_local) {
        label = `Закат в ${solar.sunset_local}`;
      }
      if (outdoor.available && outdoor.temperature_c != null) {
        label += ` · ${I18N.fmtTemp(outdoor.temperature_c, 0)}`;
      }
      setBoundText(sunCap, label);
    }

    // Global red-flag banner
    const rf = document.getElementById("redFlagBanner");
    if (rf) {
      const probe = data.probe || {};
      if (probe.decision === "red_flag" && probe.red_flags && probe.red_flags.length) {
        rf.textContent = `Внимание: ${probe.red_flags.join(" · ")}`;
        rf.classList.remove("is-hidden");
      } else {
        rf.classList.add("is-hidden");
      }
    }

    // Activity pulse & R2 Me badge
    renderActivityPulseBanner(data.activity_pulse);
    refreshReconciliation({ summaryOnly: true });

    // 3D Living Sphere update (DS-01.1: status & layers breakdown strictly below sphere)
    const sp = data.sphere || {};
    const statusLine = document.getElementById("sphereStatusLine");
    if (statusLine) {
      statusLine.textContent = sp.status_ru || sp.freshness_line_ru || "Спокойный ритм";
    }
    if (state.sphere) {
      if (sp.counts) {
        state.sphere.setCounts(sp.counts, {
          density: typeof sp.density === "number" ? sp.density : undefined,
          fragmentation: typeof sp.fragmentation === "number" ? sp.fragmentation : undefined,
        });
      }
      if (sp.state_kind && !voiceState.recording && !voiceState.busy) state.sphere.setState(sp.state_kind);
    }
    renderSphereLayersPanel(sp);

    renderDaylight(data);
    renderSleepStrip(data);
    renderTodayHeroSignal(data);
    renderTodayReadings();
    renderTodayFocusCard();
    renderQuickObserveControls();
    renderYesterdayEveningCatchup(data.yesterday_evening);
    renderTodayIntakes(data.intakes_today || []);
    renderTodayTrial(data.active_trials || []);
    renderDayPlanCard(data.day_plan);
    renderTodayChannels(data);
    renderMobileTodayChrome(data);
  }

  function renderYesterdayEveningCatchup(catchup) {
    const card = document.getElementById("yesterdayCatchupCard");
    const list = document.getElementById("yesterdayCatchupList");
    const dateEl = document.getElementById("yesterdayCatchupDate");
    if (!card || !list) return;
    const items = catchup?.available && Array.isArray(catchup.items)
      ? catchup.items.filter((it) => !isRadarIdea(todayTrial(it.trial_id))) : [];
    if (!items.length) {
      card.classList.add("is-hidden");
      clear(list);
      return;
    }
    card.classList.remove("is-hidden");
    if (dateEl) dateEl.textContent = formatShortDateRu(catchup.yesterday_date);
    clear(list);

    items.forEach((it) => {
      const yDate = it.target_date || catchup.yesterday_date;
      const doneBtn = el("button", {
        type: "button",
        className: "choice-btn",
        textContent: it.kind === "intake" ? "Выпил ✓" : "Сделал ✓",
        onClick: async () => {
          try {
            if (it.kind === "intake") {
              await apiPost("/api/v1/actions/intake-log", {
                item_id: it.item_id,
                date: yDate,
                slot: it.slot || "evening",
                status: "taken",
              });
            } else {
              return openTrialScore(findTrial(it.trial_id) || it, "action", { date: yDate });
            }
            notify(`Отмечено за вчера (${formatShortDateRu(yDate)}) ✓`);
            await loadToday(state.targetDate);
          } catch (err) {
            notify(`Ошибка отметки: ${err.message}`);
          }
        },
      });
      const skipBtn = el("button", {
        type: "button",
        className: "link-btn is-dim",
        textContent: "Пропустил",
        onClick: async () => {
          try {
            if (it.kind === "intake") {
              await apiPost("/api/v1/actions/intake-log", {
                item_id: it.item_id,
                date: yDate,
                slot: it.slot || "evening",
                status: "skipped",
              });
            } else {
              await apiPost("/api/v1/actions/trial-checkin", {
                trial_id: it.trial_id,
                date: yDate,
                planned_arm: "action",
                execution_status: "skipped",
              });
            }
            notify("Отмечено как пропуск за вчера");
            await loadToday(state.targetDate);
          } catch (err) {
            notify(`Ошибка: ${err.message}`);
          }
        },
      });

      list.appendChild(
        el(
          "div",
          { className: "catchup-row" },
          el(
            "div",
            { className: "catchup-meta" },
            el("b", (it.item_id || it.trial_id) ? { "data-user-text": "1", textContent: it.trial_id ? trialName(findTrial(it.trial_id) || it) : (state.todayData?.intakes_today?.find(row => row.item_id === it.item_id)?.short_name || it.title_ru) } : { textContent: it.title_ru }),
            el("small", (it.subtitle_ru && it.subtitle_ru !== "Вечерний приём" && it.subtitle_ru !== "Вечерний эксперимент · отметить за вчера") ? { "data-user-text": "1", textContent: it.subtitle_ru } : { textContent: it.subtitle_ru || "Вечерний ритуал" })
          ),
          el("div", { className: "catchup-actions" }, doneBtn, skipBtn)
        )
      );
    });
  }

  function todayTrial(id) {
    return state.todayData?.active_trials?.find((t) => t.trial_id === id) || findTrial(id);
  }
  function planTitle(st) {
    if (st?.kind === "intake" && st.source === "auto" && st.linked_item_id) {
      const row = state.todayData?.intakes_today?.find(it => it.item_id === st.linked_item_id);
      if (row?.short_name) return row.short_name;
    }
    const tr = st?.source === "auto" && todayTrial(st.linked_trial_id);
    return tr ? trialName(tr) : labPlain(st?.title_ru);
  }
  function planStepTitleNodes(st) {
    const raw = planTitle(st);
    if (!st) return [raw];
    if (st.source === "manual" || st.kind === "custom" || st.kind === "trial" || st.kind === "experiment") return [uSpan(raw)];
    if (st.kind === "intake") {
      const m = raw.match(/^(Вечером дома:|Утром дома:|Evening at home:|Morning at home:)\s+([\s\S]+)$/);
      if (m) return [m[1], " ", uSpan(m[2])];
      return [uSpan(raw)];
    }
    return [raw];
  }
  const isUserPlanHint = (st) => Boolean(st && (st.source === "manual" || st.kind === "custom"));

  const hasPlanReminder = (step) => Boolean(step.remind_at_utc && !step.remind_suggested);

  function planReminderWhen(utc, planDate) {
    const at = new Date(utc);
    const zone = { timeZone: "Europe/Moscow" };
    const sameDay = planDate && at.toLocaleDateString("en-CA", zone) === planDate;
    return at.toLocaleString(I18N.isEn() ? "en-GB" : "ru-RU", {
      ...zone, ...(sameDay ? {} : { day: "numeric", month: "short" }), hour: "2-digit", minute: "2-digit",
    });
  }

  function planReminderLabel(step) {
    const local = step.remind_local_hhmm;
    if (!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(local || "")) return planReminderWhen(step.remind_at_utc,step.plan_date);
    const fire = new Date(step.remind_at_utc);
    if (!step.plan_date || !Number.isFinite(fire.valueOf())) return local;
    const day = fire.toLocaleDateString("en-CA",{timeZone:"Europe/Moscow"});
    return day === step.plan_date ? local : formatShortDateRu(day) + " · " + local;
  }

  function openPlanStepReminderSheet(step) {
    openSheet("Напомнить о шаге", () => {
      const owner = state.currentSheet;
      const customTime = step.remind_local_hhmm || step.default_remind_hhmm || "19:30";
      const timeInput = el("input", {
        type: "time",
        className: "time-input",
        value: customTime,
      });

      let saving = false;
      const armPlanRemind = async (mode, extra) => {
        if (saving) return;
        if (mode === "fixed_time" && !timeInput.value) return sheetInvalid(timeInput,"Укажите время");
        saving = true;
        try {
          const res = await apiPost("/api/v1/actions/plan-step", {
            action: "remind",
            step_id: step.step_id,
            plan_date: step.plan_date,
            title_ru: step.title_ru,
            hint_ru: step.hint_ru,
            kind: step.kind,
            linked_trial_id: step.linked_trial_id || undefined,
            linked_item_id: step.linked_item_id || undefined,
            remind_mode: mode,
            ...extra,
          });
          const fireMs = Date.parse(res?.remind_at_utc);
          if (res?.ok !== true || res.red_flag || res.step_id !== step.step_id || res.remind_mode !== mode ||
              (mode === "none" ? res.remind_at_utc !== null : res.status !== "pending" || !Number.isFinite(fireMs))) {
            notify(res?.red_flag_guidance || (I18N.isEn() ? "Change not confirmed" : "ЯМИР не подтвердил изменение напоминания"));
            return;
          }
          if (res.remind_fired) {
            notify(I18N.isEn() ? "This time has passed. Choose another time." : "Это время уже прошло. Выберите другое.");
            return;
          }
          if (hasNativeIOS() && mode !== "none") {
            const delaySec = Math.max(10, Math.round((fireMs - Date.now()) / 1000));
            postNativeIOS({
              cmd: "scheduleLocalTimer",
              timerId: `plan-${step.step_id}`,
              planStepId: step.step_id,
              trialId: step.linked_trial_id || undefined,
              deepLink: `yamir://today?focus=plan&step_id=${encodeURIComponent(step.step_id)}`,
              delaySec,
              title: "ЯМИР · План дня",
              body: `${planTitle(step)} — открой ЯМИР и отметь выполнение.`,
              category: "YAMIR_PLAN_REMINDER",
            });
          } else if (hasNativeIOS() && mode === "none") {
            postNativeIOS({ cmd: "cancelLocalTimer", timerId: `plan-${step.step_id}` });
          }
          if (mode === "none") {
            notify("Напоминание снято");
          } else {
            const when = planReminderWhen(fireMs);
            notify(I18N.isEn() ? `Reminder saved · ${when} MSK` : `Напоминание сохранено · ${when} МСК`);
          }
          await loadToday(state.targetDate);
          if (state.currentSheet === owner) closeSheet(false);
        } finally {
          saving = false;
        }
      };

      const quickRow = el(
        "div",
        { className: "options-wrap reminder-presets" },
        [30, 60, 90].map((m) =>
          el("button", {
            type: "button",
            className: "choice-btn",
            textContent: meText(m + " мин",m + " min"),
            onClick: sheetSubmit(() => armPlanRemind("delay_min", { delay_min: m })),
          })
        ),
        el("button", {
          type: "button",
          className: "choice-btn",
          textContent: "В свободное окно календаря",
          onClick: sheetSubmit(() => armPlanRemind("calendar_window", { delay_min: step.default_delay_min || 30 })),
        })
      );

      return [
        el("div",{className:"sheet-context"},
          step.plan_date ? el("small", {textContent:formatShortDateRu(step.plan_date)}) : null,
          el("h3", null, ...planStepTitleNodes(step)),
          step.hint_ru ? el("p", {"data-user-text":isUserPlanHint(step) ? "1" : null, textContent:step.hint_ru}) : null),
        el("h3", {className:"sheet-subhead", textContent:"Напомнить через"}),
        quickRow,
        el("label", { className: "field-label" }, "Или в точное время (МСК)", timeInput),
        el(
          "div",
          { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Сохранить время",
            onClick: sheetSubmit(() => armPlanRemind("fixed_time", { remind_local_hhmm: timeInput.value })),
          }),
          hasPlanReminder(step)
            ? el("button", {
                type: "button",
                className: "link-btn is-dim",
                textContent: "Отключить",
                onClick: sheetSubmit(() => armPlanRemind("none", {})),
              })
            : null
        ),
      ];
    }, `plan-rem:${step.step_id}`);
  }

  function openAddPlanStepSheet(planDate) {
    openSheet("Новый шаг в план", () => {
      const owner = state.currentSheet;
      let titleVal = "";
      let kindVal = "observation";
      let remMode = "none";
      let remTime = "19:30";
      let remDelay = "60";

      const titleInp = el("input", {
        type: "text",
        className: "text-input",
        maxlength: "140",
        placeholder: "Например, прогулка после обеда",
        onInput: (e) => { titleVal = e.target.value; },
      });
      const kindSel = el(
        "select",
        { className: "select-input", onChange: (e) => { kindVal = e.target.value; } },
        [
          ["experiment", "Эксперимент / гипотеза"],
          ["observation", "Наблюдение / замер"],
          ["intake", "Приём / ритуал"],
          ["custom", "Свой шаг"],
        ].map(([v, l]) => el("option", { value: v, textContent: l }))
      );
      kindSel.value = kindVal;

      const timeInp = el("input", { type: "time", className: "time-input", value: remTime, onChange: (e) => { remTime = e.target.value; } });
      const timeWrap = el("label", { className: "field-label is-hidden" }, "Время напоминания", timeInp);
      const delaySel = el(
        "select",
        { className: "select-input", onChange: (e) => { remDelay = e.target.value; } },
        [30, 45, 60, 90, 120].map((m) => el("option", { value: String(m), textContent: `Через ${m} мин` }))
      );
      delaySel.value = remDelay;
      const delayWrap = el("label", { className: "field-label is-hidden" }, "Интервал", delaySel);

      const modeSel = el(
        "select",
        {
          className: "select-input",
          onChange: (e) => {
            remMode = e.target.value;
            timeWrap.classList.toggle("is-hidden", remMode !== "fixed_time");
            delayWrap.classList.toggle("is-hidden", remMode !== "delay_min");
          },
        },
        [
          ["none", "Без напоминания"],
          ["fixed_time", "В точное время"],
          ["delay_min", "Через интервал"],
          ["calendar_window", "В свободное окно календаря"],
        ].map(([v, l]) => el("option", { value: v, textContent: l }))
      );

      return [
        el("small", { textContent: `Дата плана: ${formatShortDateRu(planDate)}` }),
        el("label", { className: "field-label" }, "Что сделать или проверить", titleInp),
        el("label", { className: "field-label" }, "Тип шага", kindSel),
        el("label", { className: "field-label" }, "Напоминание", modeSel),
        timeWrap,
        delayWrap,
        el(
          "div",
          { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Добавить в план",
            onClick: sheetSubmit(async () => {
              if (!titleVal.trim()) {
                sheetInvalid(titleInp,"Введите текст шага");
                return;
              }
              if (remMode === "fixed_time" && !timeInp.value) return sheetInvalid(timeInp,"Укажите время");
              const res = await apiPost("/api/v1/actions/plan-step", {
                action: "add",
                plan_date: planDate,
                title_ru: titleVal.trim(),
                kind: kindVal,
                remind_mode: remMode,
                remind_local_hhmm: remMode === "fixed_time" ? remTime : undefined,
                delay_min: remMode === "delay_min" ? Number(remDelay || 60) : undefined,
              });
              if (res?.ok === false || res?.red_flag) throw new Error("plan");
              if (hasNativeIOS() && res.remind_at_utc) {
                const delaySec = Math.max(10, Math.round((new Date(res.remind_at_utc).getTime() - Date.now()) / 1000));
                postNativeIOS({
                  cmd: "scheduleLocalTimer",
                  timerId: `plan-${res.step_id}`,
                  planStepId: res.step_id,
                  deepLink: `yamir://today?focus=plan&step_id=${encodeURIComponent(res.step_id)}`,
                  delaySec,
                  title: "ЯМИР · План дня",
                  body: `${titleVal.trim()} — открой ЯМИР и отметь выполнение.`,
                  category: "YAMIR_PLAN_REMINDER",
                });
              }
              notify("Шаг добавлен в план");
              await loadToday(state.targetDate);
              if (state.currentSheet === owner) closeSheet(false);
            }),
          }),
          el("button", { type: "button", className: "link-btn is-dim", textContent: "Отмена", onClick: () => closeSheet(false) })
        ),
      ];
    }, "plan-add");
  }

  function renderDayPlanCard(dayPlan) {
    const card = document.getElementById("dayPlanCard");
    const list = document.getElementById("dayPlanList");
    const meta = document.getElementById("dayPlanMeta");
    const btnToday = document.getElementById("btnPlanToday");
    const btnTomorrow = document.getElementById("btnPlanTomorrow");
    const btnAdd = document.getElementById("btnPlanAddStep");
    if (!card || !list) return;

    const plan = dayPlan || {};
    const curKey = state.planViewDay === "tomorrow" ? "tomorrow" : "today";
    const bucket = plan[curKey] || { date: state.targetDate || state.todayLocalDate, steps: [], completed_count: 0, pending_count: 0 };
    const steps = (Array.isArray(bucket.steps) ? bucket.steps : []).filter((st) => st.source !== "auto" || !isRadarIdea(todayTrial(st.linked_trial_id)));

    if (btnToday) {
      btnToday.setAttribute("aria-pressed", curKey === "today" ? "true" : "false");
      btnToday.onclick = () => {
        state.planViewDay = "today";
        renderDayPlanCard(state.todayData && state.todayData.day_plan);
      };
    }
    if (btnTomorrow) {
      btnTomorrow.setAttribute("aria-pressed", curKey === "tomorrow" ? "true" : "false");
      btnTomorrow.onclick = () => {
        state.planViewDay = "tomorrow";
        renderDayPlanCard(state.todayData && state.todayData.day_plan);
      };
    }
    if (btnAdd) {
      btnAdd.onclick = () => openAddPlanStepSheet(bucket.date || state.targetDate || state.todayLocalDate);
    }
    if (meta) {
      meta.textContent = `${steps.filter((st) => st.status === "done").length} из ${steps.length} выполнено · ${formatShortDateRu(bucket.date)}`;
    }

    let winLine = card.querySelector(".plan-window-line");
    const cw = curKey === "today" ? plan.calendar_window : null;
    if (cw && cw.window_label_ru) {
      if (!winLine) {
        winLine = el("small", { className: "plan-window-line" });
        list.before(winLine);
      }
      const prefix = I18N.isEn() ? "Schedule window · " : "Окно расписания · ";
      winLine.textContent = prefix + cw.window_label_ru;
      winLine.classList.remove("is-hidden");
    } else if (winLine) {
      winLine.classList.add("is-hidden");
      winLine.textContent = "";
    }

    clear(list);
    if (!steps.length) {
      list.appendChild(el("small", { textContent: "На этот день шагов нет — нажмите «+ Шаг», чтобы запланировать наблюдение или эксперимент." }));
      return;
    }

    // Keep distinct plan actions, group only auto-generated duplicates for today's courses.
    const linked = steps.filter(st => curKey === "today" && st.kind === "intake" && st.source === "auto"
      && st.linked_item_id && state.todayData?.intakes_today?.some(it => it.item_id === st.linked_item_id));
    let schedule = null;
    if (linked.length) {
      const times = linked.filter(st => st.status !== "done" && hasPlanReminder(st) && !st.remind_fired)
        .map(st => planReminderLabel(st));
      const title = I18N.isEn() ? "Intake schedule" : "Расписание приёмов";
      schedule = el("details", { className: "plan-intake-details" },
        el("summary", { textContent: [title, ...new Set(times)].join(" · ") }));
    }
    steps.forEach((st) => {
      const isDone = st.status === "done";
      const tickBtn = el(
        "button",
        {
          type: "button",
          className: `tick-btn plan-tick-btn${isDone ? " is-checked" : ""}`,
          "aria-pressed": isDone ? "true" : "false",
          "aria-label": isDone ? `Отменить выполнение · ${planTitle(st)}` : `Отметить выполненным · ${planTitle(st)}`,
          onClick: async () => {
            try {
              await apiPost("/api/v1/actions/plan-step", {
                action: isDone ? "undo" : "done",
                step_id: st.step_id,
                plan_date: st.plan_date,
                title_ru: st.title_ru,
                hint_ru: st.hint_ru,
                kind: st.kind,
                linked_trial_id: st.linked_trial_id || undefined,
                linked_item_id: st.linked_item_id || undefined,
              });
              notify(isDone ? "Отметка снята" : "Шаг выполнен ✓ (+вклад в шар дня)");
              await loadToday(state.targetDate);
            } catch (err) {
              notify(`Ошибка: ${err.message}`);
            }
          },
        },
        makeIcon(isDone ? "check" : "plus", 16)
      );

      const armed = hasPlanReminder(st) && !st.remind_fired;
      const remLabel = armed
        ? planReminderLabel(st)
        : "Напомнить";
      const remBtn = !isDone
        ? el("button", {
            type: "button",
            className: armed ? "choice-btn plan-rem-btn is-armed" : "link-btn is-accent plan-rem-btn",
            "aria-label":[meText("Напоминание","Reminder"),planTitle(st),remLabel].join(" · "),
            onClick: () => openPlanStepReminderSheet(st),
          }, makeIcon("bell",16),remLabel)
        : null;

      const moveBtn = !isDone && curKey === "today"
        ? el("button", {
            type: "button",
            className: "link-btn is-dim plan-move-btn",
            textContent: "→ Завтра",
            onClick: async () => {
              try {
                await apiPost("/api/v1/actions/plan-step", {
                  action: "move_tomorrow",
                  step_id: st.step_id,
                  plan_date: st.plan_date,
                  title_ru: st.title_ru,
                  hint_ru: st.hint_ru,
                  kind: st.kind,
                  linked_trial_id: st.linked_trial_id || undefined,
                  linked_item_id: st.linked_item_id || undefined,
                });
                notify("Перенесено на завтра →");
                await loadToday(state.targetDate);
              } catch (err) {
                notify(`Ошибка: ${err.message}`);
              }
            },
          })
        : null;

      const metaCol = el(
        "div",
        { className: "plan-step-meta" },
        el("span", { className: `plan-step-title${isDone ? " is-done" : ""}` }, ...planStepTitleNodes(st)),
        st.hint_ru ? el("small", isUserPlanHint(st) ? { className: "plan-step-hint", "data-user-text": "1", textContent: st.hint_ru } : { className: "plan-step-hint", textContent: st.hint_ru }) : null
      );

      (linked.includes(st) ? schedule : list).appendChild(
        el(
          "div",
          { className: `plan-step-row${isDone ? " is-done" : ""}` },
          tickBtn,
          metaCol,
          el("div", { className: "plan-step-actions" }, remBtn, moveBtn)
        )
      );
    });
    if (schedule) list.appendChild(schedule);
  }

  async function loadToday(dateIso) {
    try {
      const qs = dateIso ? `?date=${encodeURIComponent(dateIso)}` : "";
      const data = await apiGet(`/api/v1/today${qs}`);
      renderToday(data);
      refreshTrialTimers()
        .then(() => {
          if (state.todayData) renderTodayTrial(state.todayData.active_trials || []);
        })
        .catch(() => {});
    } catch (err) {
      state.offline = true;
      updateReceiversTopButton();
      const heading = document.getElementById("todaySignalHeading");
      const sub = document.getElementById("todaySignalSubtitle");
      if (!state.todayData && heading && sub) {
        heading.textContent = "Пока без связи";
        sub.textContent = "Можно оставить быструю отметку — она сохранится в локальную очередь.";
      }
      renderQuickObserveControls();
    }
  }

  /* ==================== SCREEN 2: TIMELINE («Сцепка дня» + «Период» + Detail) ==================== */

  function openTimelineMetric(metricKey, sourceId, keepSelection = false, compareDate = null) {
    closeSheet(false);
    state.timelineDetailMetric = metricKey;
    state.timelineDetailSource = sourceId || null;
    state.timelinePinnedMetric = keepSelection ? metricKey : null;
    state.timelineCompareDate = compareDate;
    state.timelineDetailIdx = -1;
    state.timelineMode = "detail";
    if (metricKey === "sleep" && sourceId) state.timelineSleepSource = sourceId;
    switchTab("timeline");
  }

  function openTimelineDay() {
    if (["period", "compare"].includes(state.timelineMode) && state.timelineData?.dates?.includes(state.timelineCompareDate)) {
      state.timelineDate = state.timelineCompareDate;
    }
    if (state.timelineMode === "detail") {
      state.timelineDate = state.timelineData?.dates?.[state.timelineDetailIdx] || state.timelineDate;
    }
    state.timelineMode = "day";
    loadTimeline();
  }

  function timelineSourceKeys(row) {
    const keys = Object.keys(row.sourceMap || {});
    const selected = state.timelineDetailSource;
    // Keep an explicitly requested device selectable even when this period has no series for it.
    if (state.timelinePinnedMetric === row.key && selected && !keys.includes(selected)) keys.unshift(selected);
    return keys;
  }

  function isTimelineDate(iso) {
    return /^\d{4}-\d{2}-\d{2}$/.test(iso) && shiftIsoDate(iso, 0) === iso;
  }

  function timelineRangeDays(from, to) {
    if (!isTimelineDate(from) || !isTimelineDate(to) || from > to) return 0;
    // ISO date-only strings are UTC. Count both endpoints, even across a DST change.
    return 1 + (Date.parse(to) - Date.parse(from)) / 86400000;
  }

  function selectTimelineSpan(days) {
    return loadTimeline({ days, to: state.timelineTo || state.timelineDate || state.todayLocalDate });
  }

  function timelineSpanButtons() {
    const en = I18N.isEn();
    const compact = isMobileViewport();
    const spans = [7, 14, 30, 90];
    const visible = state.timelineMode === "detail" ? [...new Set([...spans, 35])].sort((a,b)=>a-b) : [7, 14, 35];
    const data = state.timelineData;
    const span = timelineRangeDays(data?.from_date, data?.to_date);
    return el(
      "div",
      { className: "segment", role: "group", "aria-label": en ? "Period length" : "Длина периода" },
      visible.map(n => el("button", {
        type: "button",
        textContent: en ? (compact ? `${n}d` : `${n} days`) : `${n} дней`,
        "aria-label": en ? `${n} days` : undefined,
        "aria-pressed": !state.timelineArchive && span === n ? "true" : "false",
        onClick: () => selectTimelineSpan(n),
      }))
    );
  }

  async function loadTimeline(range = null) {
    const period = state.timelineMode !== "day";
    if (range && !period) {
      state.timelineMode = "period";
      return loadTimeline(range);
    }
    // A background refresh must not replace a pending edit with the old window.
    if (!range && period) range = state.timelinePending?.range;
    const focusIso = range?.to || state.timelineDate || state.targetDate || state.todayLocalDate || new Date().toISOString().slice(0, 10);
    const keepWindow = state.timelineFrom && state.timelineTo &&
      (period || (focusIso >= state.timelineFrom && focusIso <= state.timelineTo));
    const { from, to, days } = range || (keepWindow
      ? { from: state.timelineFrom, to: state.timelineTo }
      : { days: state.timelineSpan || 14, to: focusIso });
    const validDates = days ? isTimelineDate(to) : timelineRangeDays(from, to) > 0;
    if (period && (!validDates || (state.todayLocalDate && to > state.todayLocalDate))) {
      state.timelinePending = null;
      renderTimelineHeader();
      const en = I18N.isEn();
      if (from && to && from > to) {
        notify(en ? "The start date must be on or before the end date." : "Дата начала не может быть позже даты окончания.");
      } else if (!to || (!days && !from)) {
        notify(en ? "Enter the missing date." : "Заполните пустое поле даты.");
      } else {
        notify(en ? "Choose valid dates up to today." : "Выберите даты не позже сегодняшнего дня.");
      }
      return;
    }
    const request = { range };
    state.timelinePending = request;
    const params = new URLSearchParams({ date: focusIso });
    // Opening one day should not fetch years of archive data.
    if (days) params.set("days", String(period ? days : Math.min(days, 90)));
    else params.set("from", from);
    params.set("to", to);
    try {
      const data = await apiGet(`/api/v1/timeline?${params.toString()}`);
      if (request !== state.timelinePending) return;
      const span = timelineRangeDays(data.from_date, data.to_date);
      if (period && !span) throw new Error(I18N.isEn() ? "Invalid date range" : "Некорректный диапазон дат");
      if (state.timelineMode === "day") state.timelineCompareDate = null;
      else {
        // Match the comparison slider by ISO date, even on days without readings.
        const dates = data.dates || [];
        let at = dates.indexOf(state.timelineCompareDate || focusIso);
        if (at < 0) {
          at = dates.length - 1;
          state.timelineCompareDate = dates[at] || null;
        }
        if (state.timelineMode === "detail") state.timelineDetailIdx = at;
      }
      // Commit only the window returned for the latest request. Day navigation keeps the saved period.
      if (period || !keepWindow) {
        state.timelineFrom = data.from_date;
        state.timelineTo = data.to_date;
        state.timelineSpan = span;
        const archive = data.archive_span;
        state.timelineArchive = Boolean(range ? range.archive : state.timelineArchive)
          && data.from_date === archive?.min_date && data.to_date === (archive?.max_date || state.todayLocalDate);
      }
      state.timelineDate = range ? data.to_date : focusIso;
      state.timelineData = data;
      state.timelineDayData = data.multilayer_day || null;
      renderTimeline();
    } catch (err) {
      if (request !== state.timelinePending) return;
      if (range) renderTimelineHeader();
      notify(I18N.isEn() ? `Could not load Timeline: ${err.message}` : `Ошибка загрузки «Линии»: ${err.message}`);
    } finally {
      if (request === state.timelinePending) state.timelinePending = null;
    }
  }

  function buildDayTracksModel() {
    const ml = state.timelineDayData || {};
    const layers = ml.layers || {};
    const phys = layers.physiology || {};
    const env = layers.environment || {};
    const indoorPts = Array.isArray(env.indoor_points) ? env.indoor_points : [];
    const outdoorPts = Array.isArray(env.outdoor_points) ? env.outdoor_points : [];
    const calEvents = Array.isArray(layers.calendar)
      ? layers.calendar
      : (Array.isArray(layers.calendar && layers.calendar.events) ? layers.calendar.events : []);
    const tagObs = Array.isArray(layers.tags)
      ? layers.tags
      : (Array.isArray(layers.tags && layers.tags.observations) ? layers.tags.observations : []);
    const takenIntakes = Array.isArray(layers.tags && layers.tags.intakes) ? layers.tags.intakes : [];
    const brain = layers.brain || {};
    const hrPts = Array.isArray(phys.hr_points) ? phys.hr_points : [];
    const rawStepPts = Array.isArray(phys.step_points) ? phys.step_points : [];
    const nocturnalFrag = phys.nocturnal_fragmentation && typeof phys.nocturnal_fragmentation === "object"
      ? phys.nocturnal_fragmentation
      : null;
    const museSessions = [
      ...(Array.isArray(brain.muse_sessions) ? brain.muse_sessions : []),
      ...(Array.isArray(brain.sensor_sessions) ? brain.sensor_sessions : []),
    ];
    const cogAssessments = Array.isArray(brain.cognitive_assessments) ? brain.cognitive_assessments : [];

    const byKind = (kind, unitStr, decPlaces) =>
      indoorPts
        .filter((p) => String(p.sensor_kind || "").toLowerCase() === kind && p.value_num != null)
        .map((p) => {
          const val = kind === "temperature" ? I18N.convTemp(p.value_num) : Number(p.value_num);
          const away = p.presence_at_point === "away";
          const art = Boolean(p.humidifier_artifact_likely);
          let disp = null;
          if (art || away) {
            const base = `${fmtNum(val, decPlaces)}${unitStr ? ` ${unitStr}` : ""}`;
            const notes = [];
            if (art) notes.push("увлажнитель");
            if (away) notes.push("не дома");
            disp = `${base} (${notes.join(", ")})`;
          }
          return {
            min: Number(p.minute_of_day || 0),
            val,
            time: p.time_local,
            room: p.room,
            presence: p.presence_at_point || "unknown",
            humidifierArtifact: art,
            displayVal: disp,
          };
        });

    const tempPts = byKind("temperature", I18N.tempUnit(), 1);
    const humPts = byKind("humidity", "%", 0);
    const airCo2 = byKind("co2", "ppm", 0);
    const airPm = byKind("pm25", "мкг/м³", 0);
    const airPts = airCo2.length ? airCo2 : airPm;
    const airUnit = airCo2.length ? "ppm" : "мкг/м³";
    const airKey = airCo2.length ? "co2" : "pm25";
    const airSource = airCo2.length ? "CO₂ · дома" : "PM2.5 · дома";

    const outPts = outdoorPts
      .filter((p) => p.temperature_c != null)
      .map((p) => ({ min: Number(p.minute_of_day || 0), val: I18N.convTemp(p.temperature_c), time: p.time_local }));

    const pulsePts = hrPts
      .filter((p) => p.bpm != null)
      .map((p) => ({ min: Number(p.minute_of_day || 0), val: Number(p.bpm), time: p.time_local }));

    const stepPts = rawStepPts
      .filter((p) => Number(p.steps || 0) > 0)
      .map((p) => ({
        min: Number(p.minute_of_day || 0),
        val: Number(p.steps),
        time: p.time_local,
        displayVal: `${fmtNum(p.steps, 0)} шаг`,
      }));

    const energyPts = tagObs
      .filter((o) => o.energy_score != null)
      .map((o) => ({ min: Number(o.minute_of_day || 0), val: Number(o.energy_score), time: o.time_local }));

    const mindPts = [
      ...museSessions.map((s) => {
        const mins = Number(s.duration_min || Math.round((s.duration_sec || 60) / 60));
        return {
          min: Number(s.minute_of_day || 720),
          val: mins,
          time: s.time_local || "12:00",
          displayVal: `${fmtNum(mins, 0)} мин`,
          pointKind: "muse",
        };
      }),
      ...cogAssessments.map((ca) => {
        const kind = ca.kind || ca.test_kind || "pvt_60s";
        const sc = ca.primary_score != null ? Number(ca.primary_score) : 0;
        return {
          min: Number(ca.minute_of_day ?? 720),
          val: sc,
          time: ca.time_local || "12:00",
          displayVal: `${cogShortName(kind)} · ${formatCogScoreRu(kind, ca.primary_score, ca.primary_unit)}`,
          pointKind: "assessment",
        };
      }),
    ].sort((a, b) => a.min - b.min);

    const seriesRows = [
      { group: "body", key: "pulse", name: "Пульс", unit: "уд/мин", dec: 0, source: "В течение дня", pts: pulsePts },
      { group: "body", key: "steps", name: "Движение", unit: "шаг", dec: 0, source: "Шаги / 15 мин", pts: stepPts, renderStyle: "bars" },
      { group: "body", key: "energy", name: "Энергия", unit: "/5", dec: 0, source: "Мои отметки", pts: energyPts },
      { group: "climate", key: "humidity", name: "Влажность", unit: "%", dec: 0, source: "Дом · климат", pts: humPts },
      { group: "climate", key: airKey, name: "Воздух", unit: airUnit, dec: 0, source: airSource, pts: airPts },
      { group: "outdoor", key: "outside", name: "Улица", unit: I18N.tempUnit(), dec: 1, source: "Open-Meteo · город", pts: outPts },
      { group: "mind", key: "mind", name: "Мозг · Muse", unit: "", dec: 0, source: "Muse и проверки состояния", pts: mindPts },
    ];

    const catalog = getTagCatalog();
    const slotRuMap = { morning: "утро", with_food: "с едой", evening: "вечер", dinner: "ужин", bedtime: "перед сном" };
    const events = [];
    calEvents.forEach((ev) => {
      const startM = Number(ev.minute_of_day ?? 480);
      const endM = ev.end_minute_of_day != null ? Number(ev.end_minute_of_day) : startM + 40;
      const isHabit = String(ev.category || "").toLowerCase() === "habit";
      const spanStr = ev.end_local ? `${ev.time_local}–${ev.end_local}` : ev.time_local || "Календарь";
      events.push({
        min: startM,
        endMin: Math.max(startM + 15, endM),
        group: "meetings",
        isHabit,
        title: ev.title || (isHabit ? "Привычка" : "Встреча"),
        userText: ev.title ? String(ev.title) : null,
        source: isHabit ? `Привычка · ${spanStr}` : spanStr,
        raw: ev,
      });
    });
    tagObs.forEach((o) => {
      const tagLbl = catalog[o.tag] || o.tag_label_ru || o.label_ru || o.tag;
      const isCust = isCustomTag(o.tag);
      events.push({
        min: Number(o.minute_of_day ?? 720),
        group: "marks",
        title: o.energy_score ? `Энергия ${o.energy_score}/5 · ${tagLbl}` : tagLbl,
        titlePrefix: isCust && o.energy_score ? `Энергия ${o.energy_score}/5` : null,
        titleSep: isCust && o.energy_score ? " · " : null,
        userText: isCust ? String(tagLbl) : null,
        source: "Моя отметка",
        note: o.note || "",
      });
    });
    takenIntakes.forEach((ik) => {
      const slt = slotRuMap[String(ik.slot || "").toLowerCase()] || ik.slot || "приём";
      events.push({
        min: Number(ik.minute_of_day ?? 1140),
        group: "marks",
        title: `✓ ${ik.name || ik.item_id}`,
        titlePrefix: "✓ ",
        userText: String(ik.name || ik.item_id),
        source: `Добавка · ${slt}`,
      });
    });
    museSessions.forEach((s) => {
      events.push({
        min: Number(s.minute_of_day ?? 720),
        group: "mind",
        trackKind: "session",
        title: `Muse · ${s.label || s.template_id || "сеанс"}`,
        source: `${s.duration_min || Math.round((s.duration_sec || 0) / 60)} мин`,
      });
    });
    cogAssessments.forEach((ca) => {
      const kind = ca.kind || ca.test_kind || "pvt_60s";
      events.push({
        min: Number(ca.minute_of_day ?? 720),
        group: "mind",
        title: `${cogShortName(kind)} · ${formatCogScoreRu(kind, ca.primary_score, ca.primary_unit)}`,
        source: "Проверка состояния · C2",
        assessment_id: ca.assessment_id || null,
      });
    });
    events.sort((a, b) => a.min - b.min);
    return { seriesRows, events, tempPts, nocturnalFrag };
  }

  function nearestPoint(pts, cursorMin) {
    let best = null;
    let bestDist = 9999;
    (pts || []).forEach((p) => {
      const d = Math.abs(p.min - cursorMin);
      if (d <= 45 && d < bestDist) {
        best = p;
        bestDist = d;
      }
    });
    return best;
  }

  function renderTimelineHeader() {
    const hdr = document.getElementById("timelineHeader");
    const tb = document.getElementById("timelineToolbar");
    if (!hdr || !tb) return;
    clear(hdr);
    clear(tb);

    const mobile = isMobileViewport();
    const effMode = state.timelineMode;

    if (effMode === "detail") {
      if (mobile) {
        hdr.appendChild(el("h1", null, "Динамика"));
        tb.appendChild(timelineSpanButtons());
        return;
      }
      const backBtn = el(
        "button",
        { type: "button", className: "link-btn", onClick: () => { state.timelineMode = "period"; state.timelinePinnedMetric = null; renderTimeline(); } },
        makeIcon("left", 18),
        "Период"
      );
      hdr.appendChild(backBtn);
      hdr.appendChild(el("h1", { textContent: "Динамика" }));
      if (state.timelineData) {
        hdr.appendChild(el("small", { className: "page-title-end", textContent: `${formatShortDateRu(state.timelineData.from_date)} – ${formatShortDateRu(state.timelineData.to_date)}` }));
      }
      return;
    }

    if (mobile) {
      hdr.appendChild(
        el(
          "div",
          { className: "mobile-title-row" },
          el("h1", { textContent: "Линия" }),
          el(
            "button",
            { type: "button", className: "mobile-settings-btn", "aria-label": "Вид и настройки", onClick: openMobileSettingsSheet },
            makeIcon("options", 20)
          )
        )
      );
    } else {
      hdr.appendChild(el("h1", { textContent: "Линия" }));
    }

    const en = I18N.isEn();
    const modes = el("div", { className: "segment yl-modes", role: "group", "aria-label": en ? "Timeline view" : "Режим линии" });
    for (const [mode, title] of [["period", en ? "Period" : "Период"], ["day", en ? "Day" : "День"], ["compare", en ? "Compare" : "Сравнение"]]) {
      modes.appendChild(el("button", { type: "button", "data-view": mode, "aria-pressed": String(effMode === mode),
        onClick: () => changeLineView(mode) }, title));
    }
    hdr.appendChild(modes);
    const tl = state.timelineData;
    if (!tl?.dates?.length) return;
    const {from_date: from, to_date: to, archive_span: archive} = tl;
    const pick = el("details", {className:"yl-dates"});
    const dates = [from, to].map(iso => formatShortDateRu(iso) + (from.slice(0,4) !== to.slice(0,4) || iso === to ? " " + iso.slice(0,4) : ""));
    pick.appendChild(el("summary", null, dates.join(" – "), makeIcon("down", 14)));
    const extras = el("div", {className:"yl-range-tools"});
    if (effMode === "day") {
      extras.appendChild(el("input", { id:"timelineDayDateInput", type:"date", className:"date-input",
        "aria-label":en?"Select day":"Выбрать дату", value:state.timelineDate, max:state.todayLocalDate || undefined,
        onChange:e => { if (isTimelineDate(e.target.value) && e.target.value <= state.todayLocalDate) changeLineView("day",e.target.value); }}));
      extras.appendChild(lineButton(en?"Today":"Сегодня", () => changeLineView("day",state.todayLocalDate),"choice-btn"));
    } else {
      const field = (label,value) => el("input",{type:"date",className:"date-input","aria-label":label,value,max:state.todayLocalDate || undefined,
        onChange:()=>loadTimeline({from:start.value,to:end.value})});
      const start = field(en?"From":"С",from), end = field(en?"To":"По",to);
      extras.appendChild(el("label",null,en?"From":"С",start));
      extras.appendChild(el("label",null,en?"To":"По",end));
      for (const n of [30,90]) extras.appendChild(el("button",{type:"button",className:"choice-btn",
        "aria-pressed":String(!state.timelineArchive && timelineRangeDays(from,to)===n),onClick:()=>selectTimelineSpan(n)},n+(en?" days":" дней")));
      if (archive?.min_date) extras.appendChild(el("button",{type:"button",className:"choice-btn","aria-pressed": String(!!state.timelineArchive),
        onClick:()=>loadTimeline({from:archive.min_date,to:archive.max_date||state.todayLocalDate,archive:true})},en?"Archive":"Архив"));
    }
    pick.appendChild(extras);
    tb.appendChild(el("div",{className:"yl-filters"},pick,timelineSpanButtons()));
  }


  function getCurrentLocalMinutesRounded() {
    const raw =
      state.todayData && Number.isFinite(Number(state.todayData.now_local_minutes))
        ? Number(state.todayData.now_local_minutes)
        : new Date().getHours() * 60 + new Date().getMinutes();
    return Math.max(0, Math.min(1435, Math.round(raw / 5) * 5));
  }

  function ensureDayCursorForDate(model) {
    const dateKey = state.timelineDate || state.todayLocalDate || "today";
    if (state.timelineCursor != null && state.timelineCursorDate === dateKey) {
      return state.timelineCursor;
    }
    let nextMin = getCurrentLocalMinutesRounded();
    if (state.timelineDate && state.todayLocalDate && state.timelineDate !== state.todayLocalDate) {
      const allMins = [
        ...(model.events || []).map((e) => Number(e.min)),
        ...(model.seriesRows || []).flatMap((r) => (r.pts || []).map((p) => Number(p.min))),
      ].filter((m) => Number.isFinite(m) && m >= 0 && m <= 1439);
      nextMin = allMins.length ? Math.round(Math.max(...allMins) / 5) * 5 : 720;
    }
    state.timelineCursor = Math.max(0, Math.min(1435, nextMin));
    state.timelineCursorDate = dateKey;
    return state.timelineCursor;
  }

  const evTitleNode = (ev) => (ev && ev.userText != null ? el("span", null, ev.titlePrefix || null, ev.titleSep || null, uSpan(ev.userText)) : (ev && ev.title) || "");

  function renderDayCursorMoment(host, model) {
    if (!host) return;
    clear(host);
    const cur = ensureDayCursorForDate(model);
    host.appendChild(
      el(
        "div",
        { className: "moment-top" },
        el("h2", { textContent: `Срез на ${fmtHhmm(cur)}` }),
        el("small", { textContent: `Выбранный час · ${formatShortDateRu(state.timelineDate)} · ±45 мин` })
      )
    );

    const matchingEvents = model.events.filter((ev) => {
      if (!state.timelineLanes.has(ev.group)) return false;
      if (ev.group === "meetings" && ev.endMin) return cur >= ev.min - 15 && cur <= ev.endMin + 15;
      return Math.abs(ev.min - cur) <= 45;
    });

    matchingEvents.forEach((ev) => {
      const entry = el("article", { className: "moment-entry" }, el("b", null, evTitleNode(ev)), el("small", { textContent: `${fmtHhmm(ev.min)} · ${ev.source}` }));
      if (ev.note) entry.appendChild(el("p", { "data-user-text": "1", textContent: ev.note }));
      if (ev.raw) {
        const calMeta = buildCalendarMetaBlock(ev.raw);
        if (calMeta) entry.appendChild(calMeta);
      }
      host.appendChild(entry);
    });

    let readingsShown = 0;
    model.seriesRows
      .filter((r) => state.timelineLanes.has(r.group))
      .forEach((r) => {
        const pt = nearestPoint(r.pts, cur);
        if (!pt) return;
        readingsShown += 1;
        const valTxt = pt.displayVal || `${fmtNum(pt.val, r.dec)}${r.unit === "/5" ? "/5" : r.unit ? ` ${r.unit}` : ""}`;
        host.appendChild(makePairRow(`${r.name} · ${pt.time || fmtHhmm(pt.min)}`, valTxt, r.key));
      });
    if (state.timelineLanes.has("climate") && Array.isArray(model.tempPts) && model.tempPts.length) {
      const tPt = nearestPoint(model.tempPts, cur);
      if (tPt) {
        readingsShown += 1;
        const tVal = tPt.displayVal || `${fmtNum(tPt.val, 1)} ${I18N.tempUnit()}`;
        host.appendChild(makePairRow(`Температура дома · ${tPt.time || fmtHhmm(tPt.min)}`, tVal, "temp"));
      }
    }

    if (!matchingEvents.length && !readingsShown) {
      host.appendChild(el("p", { textContent: "Рядом с этим временем нет записей. Сдвиньте курсор или добавьте отметку." }));
    }
  }

  function openTimelineLayersSheet() {
    const laneSpec = [
      { id: "body", label: "Физиология (пульс, шаги, энергия)" },
      { id: "mind", label: "Мозг · Muse и тесты" },
      { id: "climate", label: "Среда дома (влажность и воздух)" },
      { id: "meetings", label: "Календарь и встречи" },
      { id: "marks", label: "Теги, отметки и добавки" },
      { id: "outdoor", label: "Улица (погода · по желанию)" },
    ];
    openSheet("Слои на линии", () => [
      el("small", { textContent: "Выберите слои для отображения в «Сцепке дня»." }),
      ...laneSpec.map((lm) =>
        el("button", {
          type: "button",
          className: "choice-btn mob-layer-toggle",
          "aria-pressed": state.timelineLanes.has(lm.id) ? "true" : "false",
          textContent: lm.label,
          onClick: () => {
            if (state.timelineLanes.has(lm.id)) state.timelineLanes.delete(lm.id);
            else state.timelineLanes.add(lm.id);
            renderTimeline();
            refreshCurrentSheet();
          },
        })
      ),
      state.timelineLanes.size < laneSpec.length
        ? el("button", {
            type: "button",
            className: "link-btn is-accent",
            textContent: "Показать все 6 слоёв",
            onClick: () => {
              laneSpec.forEach((lm) => state.timelineLanes.add(lm.id));
              renderTimeline();
              refreshCurrentSheet();
            },
          })
        : null,
    ], "timeline_layers");
  }

  function renderTimelineDayModeMobile(container) {
    const model = buildDayTracksModel();
    const hasAnyData =
      model.events.length > 0 ||
      model.seriesRows.some((r) => Array.isArray(r.pts) && r.pts.length > 0);

    if (!hasAnyData) {
      container.appendChild(
        el(
          "section",
          { className: "panel mob-empty-card" },
          el("h2", { textContent: "Нет наблюдений за этот день" }),
          el("p", { textContent: `За ${formatShortDateRu(state.timelineDate)} записей и замеров не найдено. Выберите другую дату или проверьте источники.` }),
          el(
            "div",
            { className: "form-actions" },
            state.timelineDate !== state.todayLocalDate
              ? el("button", { type: "button", className: "primary-btn", textContent: "Вернуться к сегодня", onClick: () => { state.timelineDate = state.todayLocalDate; loadTimeline(); } })
              : el("button", { type: "button", className: "primary-btn", textContent: "Посмотреть вчера", onClick: () => { state.timelineDate = shiftIsoDate(state.todayLocalDate, -1); loadTimeline(); } }),
            el("button", { type: "button", className: "choice-btn", textContent: "+ Событие", onClick: openEventTagsSheet })
          ),
          makeRowBtn("receiver", "Приёмщики", "Проверить свежесть 9 каналов", "", openReceiversSheet)
        )
      );
      return;
    }

    let cur = ensureDayCursorForDate(model);
    const byKey = new Map(model.seriesRows.map((r) => [r.key, r]));

    // Collect distinct hours with actual events/measurements for anchor chips (up to 6)
    const hourSet = new Set();
    model.events.forEach((ev) => {
      if (Number.isFinite(ev.min)) hourSet.add(Math.max(0, Math.min(23, Math.floor(ev.min / 60))));
    });
    model.seriesRows.forEach((r) => {
      (r.pts || []).forEach((p) => {
        if (Number.isFinite(p.min)) hourSet.add(Math.max(0, Math.min(23, Math.floor(p.min / 60))));
      });
    });
    let anchorHours = [...hourSet].sort((a, b) => a - b);
    if (anchorHours.length > 6) {
      const picked = [];
      for (let i = 0; i < 6; i++) {
        picked.push(anchorHours[Math.round((i * (anchorHours.length - 1)) / 5)]);
      }
      anchorHours = [...new Set(picked)];
    }

    const displayClock = el("h2", { className: "tabular", textContent: fmtHhmm(cur) });
    const rowsHost = el("div", { className: "mob-day-tracks" });
    const anchorsHost = el("div", { className: "mob-time-anchors" });

    const fmtSeriesAt = (row, m) => {
      if (!row) return null;
      const pt = nearestPoint(row.pts, m);
      if (!pt) return null;
      return pt.displayVal || `${fmtNum(pt.val, row.dec)}${row.unit === "/5" ? "/5" : row.unit ? ` ${row.unit}` : ""}`;
    };

    const drawSlice = () => {
      displayClock.textContent = fmtHhmm(cur);
      rangeInp.value = String(cur);
      rangeInp.setAttribute("aria-valuetext", fmtHhmm(cur));

      clear(anchorsHost);
      const curHr = Math.floor(cur / 60);
      anchorHours.forEach((hr) => {
        anchorsHost.appendChild(
          el("button", {
            type: "button",
            className: "mob-anchor-btn tabular",
            textContent: `${String(hr).padStart(2, "0")}:00`,
            "aria-pressed": curHr === hr ? "true" : "false",
            onClick: () => {
              cur = hr * 60;
              state.timelineCursor = cur;
              drawSlice();
            },
          })
        );
      });

      clear(rowsHost);
      const pulseStr = fmtSeriesAt(byKey.get("pulse"), cur);
      const stepsStr = fmtSeriesAt(byKey.get("steps"), cur);
      const energyStr = fmtSeriesAt(byKey.get("energy"), cur);
      const humStr = fmtSeriesAt(byKey.get("humidity"), cur);
      const tempPt = nearestPoint(model.tempPts || [], cur);
      const tempStr = tempPt ? (tempPt.displayVal || `${fmtNum(tempPt.val, 1)} ${I18N.tempUnit()}`) : null;
      const airRow = byKey.get("co2") || byKey.get("pm25");
      const airStr = fmtSeriesAt(airRow, cur);
      const outStr = fmtSeriesAt(byKey.get("outside"), cur);
      const mindEvs = model.events
        .filter((ev) => ev.group === "mind" && Math.abs(ev.min - cur) <= 45)
        .map((ev) => ev.title);
      const calHits = model.events
        .filter((ev) => ev.group === "meetings" && cur >= ev.min - 15 && cur <= (ev.endMin || ev.min + 30) + 15);
      const realCalEvs = calHits.filter((ev) => !ev.isHabit).map((ev) => el("span", null, ev.source ? el("span", { textContent: ev.source }) : null, ev.source ? " · " : null, evTitleNode(ev)));
      const habitCalEvs = calHits.filter((ev) => ev.isHabit).map((ev) => el("span", null, "Привычка", " · ", evTitleNode(ev)));
      const calEvs = realCalEvs.length ? realCalEvs : habitCalEvs;
      const tagEvs = model.events
        .filter((ev) => ev.group === "marks" && Math.abs(ev.min - cur) <= 45)
        .map((ev) => evTitleNode(ev));

      const layersList = [
        { id: "body", idx: 0, label: "Физиология", vals: [pulseStr, stepsStr, energyStr ? `Энергия ${energyStr}` : null].filter(Boolean) },
        { id: "mind", idx: 1, label: "Мозг · Muse", vals: mindEvs },
        { id: "climate", idx: 2, label: "Среда дома", vals: [humStr ? `Влажн. ${humStr}` : null, airStr ? `${airRow && airRow.key === "co2" ? "CO₂ " : "PM2.5 "}${airStr}` : null, tempStr].filter(Boolean) },
        { id: "meetings", idx: 4, label: "Календарь", vals: calEvs },
        { id: "marks", idx: 5, label: "Отметки", vals: tagEvs },
        { id: "outdoor", idx: 3, label: "Улица", vals: [outStr].filter(Boolean) },
      ];

      let shownCount = 0;
      layersList.forEach((ly) => {
        if (!state.timelineLanes.has(ly.id)) return;
        shownCount += 1;
        rowsHost.appendChild(
          el(
            "div",
            { className: `mob-track-row is-l${ly.idx}` },
            el("span", { className: "mob-track-label" }, el("span", { className: "mob-layer-dot", "aria-hidden": "true" }), el("small", { textContent: ly.label })),
            el("strong", null, ...(ly.vals.length ? joinParts(ly.vals) : ["—"]))
          )
        );
      });

      if (shownCount === 0) {
        rowsHost.appendChild(
          el("button", {
            type: "button",
            className: "choice-btn",
            textContent: "Показать все слои",
            onClick: () => {
              ["body", "mind", "climate", "outdoor", "meetings", "marks"].forEach((id) => state.timelineLanes.add(id));
              drawSlice();
            },
          })
        );
      }
    };

    const rangeInp = el("input", {
      type: "range",
      className: "mob-time-slider",
      min: 0,
      max: 1435,
      step: 15,
      value: cur,
      "aria-label": "Время дня",
      onInput: (e) => {
        cur = Number(e.target.value);
        state.timelineCursor = cur;
        drawSlice();
      },
    });

    const stepTime = (delta) => {
      cur = Math.max(0, Math.min(1435, cur + delta));
      state.timelineCursor = cur;
      drawSlice();
    };

    const parseNightStartMin = (winStr) => {
      const m = String(winStr || "").match(/(\d{2}):(\d{2})/);
      return m ? Number(m[1]) * 60 + Number(m[2]) : 240;
    };
    const noctBannerMob =
      model.nocturnalFrag && model.nocturnalFrag.fragmented
        ? el(
            "button",
            {
              type: "button",
              className: "nocturnal-jump-pill",
              onClick: () => {
                cur = Math.max(0, Math.min(1435, Math.round(parseNightStartMin(model.nocturnalFrag.wake_window_ru) / 15) * 15));
                state.timelineCursor = cur;
                drawSlice();
              },
            },
            el("span", { className: "nocturnal-dot", "aria-hidden": "true" }),
            el("span", {
              textContent: `Ночные пробуждения${model.nocturnalFrag.wake_window_ru ? ` · ${model.nocturnalFrag.wake_window_ru}` : ""} (пик ${fmtNum(model.nocturnalFrag.peak_bpm, 0)} уд/мин)`,
            })
          )
        : null;

    const dayCard = el(
      "section",
      { className: "panel mob-day-card" },
      el(
        "div",
        { className: "between" },
        el("div", { className: "mob-clock-row" }, makeIcon("clock", 19), displayClock),
        el("button", { type: "button", className: "link-btn is-accent", onClick: openTimelineLayersSheet }, makeIcon("layers", 17), "Слои")
      ),
      noctBannerMob,
      el(
        "div",
        { className: "mob-time-controls" },
        el("button", { type: "button", className: "square-btn", "aria-label": "Час назад", onClick: () => stepTime(-60) }, makeIcon("left", 18)),
        rangeInp,
        el("button", { type: "button", className: "square-btn", "aria-label": "Час вперёд", onClick: () => stepTime(60) }, makeIcon("right", 18))
      ),
      anchorHours.length ? anchorsHost : null,
      rowsHost,
      el(
        "div",
        { className: "between mob-day-foot" },
        el("small", { textContent: "Прочерк означает, что за это время нет записи." }),
        el("button", { type: "button", className: "link-btn is-accent", onClick: openEventTagsSheet }, makeIcon("plus", 15), "Событие")
      )
    );
    drawSlice();
    container.appendChild(dayCard);

    // Day synthesis / analysis card → opens full openDaySynthesisSheet(syn)
    const syn = (state.timelineData && state.timelineData.day_synthesis) || {};
    const dayAn = (syn && syn.day_analysis) || null;
    const coocs = Array.isArray(syn.co_occurrences) ? syn.co_occurrences : [];
    const prefsNotifs = (getPrefs().notifications) || {};
    const synTime = prefsNotifs.day_synthesis_time || "08:45";
    const hasRichAnalysis = Boolean((dayAn && Array.isArray(dayAn.sections) && dayAn.sections.length) || coocs.length || syn.deep_analysis);
    const synHeading = (dayAn && dayAn.headline_ru) || syn.headline_ru || "Разбор дня";
    const synSummary =
      dayAn && Array.isArray(dayAn.sections) && dayAn.sections.length
        ? `${dayAn.sections[0].title_ru}: ${dayAn.sections[0].summary_ru}`
        : coocs.length
          ? coocs[0].summary_ru || coocs[0].detail_ru || ""
          : state.timelineDate === state.todayLocalDate
            ? `Утренний разбор дня собирается к ${synTime}. Можно открыть доступные слои уже сейчас.`
            : "По этому дню подтверждённых связок по слоям пока нет.";

    container.appendChild(
      el(
        "section",
        { className: "panel mob-analysis-card" },
        el("div", { className: "morning-kicker" }, makeIcon("rise", 15), `Разбор дня · ${(dayAn && dayAn.evidence_level) || "C2"} · не диагноз`),
        el("h2", { textContent: hasRichAnalysis ? synHeading : "Совпадения дня" }),
        el("p", { textContent: synSummary }),
        el("button", { type: "button", className: "primary-btn", textContent: "Разбор дня", onClick: () => openDaySynthesisSheet(syn) })
      )
    );

    const visibleEvs = model.events.filter((e) => state.timelineLanes.has(e.group)).slice().reverse();
    if (visibleEvs.length) {
      container.appendChild(
        el(
          "section",
          { className: "panel" },
          el("h2", { textContent: "События дня" }),
          ...visibleEvs.slice(0, 12).map((ev) =>
            makeRowBtn("clock", evTitleNode(ev), ev.source, fmtHhmm(ev.min), () => {
              cur = Math.max(0, Math.min(1435, Math.round(ev.min / 15) * 15));
              state.timelineCursor = cur;
              drawSlice();
              dayCard.scrollIntoView({ block: "start", behavior: "smooth" });
            })
          )
        )
      );
    }
  }

  function renderTimelineDayMode(container) {
    if (isMobileViewport()) {
      renderTimelineDayModeMobile(container);
      return;
    }
    const model = buildDayTracksModel();
    ensureDayCursorForDate(model);
    const laneMeta = [
      { id: "body", label: "Тело · шаги", keys: ["pulse", "steps", "energy"] },
      { id: "climate", label: "Дом · климат", keys: ["humidity", "co2"] },
      { id: "meetings", label: "Встречи", keys: ["meetings"] },
      { id: "marks", label: "Отметки", keys: ["marks"] },
      { id: "mind", label: "Мозг · Muse", keys: ["mind"] },
      { id: "outdoor", label: "Улица", keys: ["outside"] },
    ];

    const filterRow = el(
      "div",
      { className: "filter-row" },
      laneMeta.map((lm) =>
        el(
          "button",
          {
            type: "button",
            className: "lane-filter",
            "aria-pressed": state.timelineLanes.has(lm.id) ? "true" : "false",
            onClick: () => {
              if (state.timelineLanes.has(lm.id) && state.timelineLanes.size <= 1) {
                notify("Оставьте хотя бы один слой");
                return;
              }
              if (state.timelineLanes.has(lm.id)) state.timelineLanes.delete(lm.id);
              else state.timelineLanes.add(lm.id);
              renderTimeline();
            },
          },
          el("span", { className: "lane-dot", "aria-hidden": "true" }, lm.keys.map((k) => el("span", { "data-series": k }))),
          lm.label
        )
      )
    );

    const tracksGrid = el("div", { className: "tracks-grid" });
    tracksGrid.appendChild(el("div", null));
    tracksGrid.appendChild(
      el("div", { className: "hours-axis" }, ["00", "06", "12", "18", "24"].map((h) => el("span", { textContent: h })))
    );

    // Meetings intervals track (excludes category='habit' like flexible lunch)
    if (state.timelineLanes.has("meetings")) {
      const mEvents = model.events.filter((e) => e.group === "meetings" && !e.isHabit);
      tracksGrid.appendChild(el("div", { className: "lname", "data-series": "meetings", textContent: "Встречи" }));
      if (!mEvents.length) {
        tracksGrid.appendChild(el("div", { className: "track-cell", "data-series": "meetings" }, el("span", { className: "no-sample-label", textContent: "Нет встреч" })));
      } else {
        const mSvg = svgEl("svg", { viewBox: "0 0 1440 44", preserveAspectRatio: "none", "aria-hidden": "true" });
        mEvents.forEach((ev) => {
          const w = Math.max(22, (ev.endMin || ev.min + 30) - ev.min);
          mSvg.appendChild(
            svgEl("rect", {
              x: ev.min,
              y: 10,
              width: w,
              height: 24,
              rx: 5,
              fill: "currentColor",
              opacity: "0.34",
              stroke: "currentColor",
              "stroke-width": "1.5",
            })
          );
        });
        tracksGrid.appendChild(el("div", { className: "track-cell", "data-series": "meetings" }, mSvg));
      }
    }

    // Marks dots track
    const markEvents = model.events.filter((e) => e.group === "marks" && state.timelineLanes.has("marks"));
    if (state.timelineLanes.has("marks")) {
      tracksGrid.appendChild(el("div", { className: "lname", "data-series": "marks", textContent: "Отметки" }));
      if (!markEvents.length) {
        tracksGrid.appendChild(el("div", { className: "track-cell", "data-series": "marks" }, el("span", { className: "no-sample-label", textContent: "Нет отметок" })));
      } else {
        const dSvg = svgEl("svg", { viewBox: "0 0 1440 44", preserveAspectRatio: "none", "aria-hidden": "true" });
        markEvents.forEach((ev) => {
          dSvg.appendChild(svgEl("ellipse", { cx: ev.min, cy: 22, rx: 11, ry: 5, fill: "currentColor", stroke: "var(--card)", "stroke-width": "1.6", "vector-effect": "non-scaling-stroke" }));
        });
        tracksGrid.appendChild(el("div", { className: "track-cell", "data-series": "marks" }, dSvg));
      }
    }

    // Continuous / point sensor tracks
    const formatLanePoint = (r, pt) => {
      if (!pt) return r.unit ? `— ${r.unit}` : "—";
      return pt.displayVal || `${fmtNum(pt.val, r.dec)}${r.unit === "/5" ? "/5" : r.unit ? ` ${r.unit}` : ""}`;
    };
    const laneValueNodes = [];
    const activeSeries = model.seriesRows.filter((r) => state.timelineLanes.has(r.group));
    activeSeries.forEach((r) => {
      const pt = nearestPoint(r.pts, state.timelineCursor);
      const valSmall = el("small", {
        textContent: formatLanePoint(r, pt),
      });
      laneValueNodes.push({ row: r, node: valSmall });
      tracksGrid.appendChild(el("div", { className: "lname", "data-series": r.key }, r.name, valSmall));

      if (!r.pts.length) {
        tracksGrid.appendChild(
          el("div", { className: "track-cell", "data-series": r.key }, el("span", { className: "no-sample-label", textContent: r.key === "mind" ? "Нет сеансов и проверок" : "Нет замеров" }))
        );
      } else if (r.key === "mind") {
        const tSvg = svgEl("svg", { viewBox: "0 0 1440 44", preserveAspectRatio: "none", "aria-hidden": "true" });
        r.pts.forEach((curP) => {
          tSvg.appendChild(
            svgEl("ellipse", {
              cx: curP.min,
              cy: curP.pointKind === "assessment" ? 16 : 28,
              rx: 12,
              ry: 5.5,
              fill: "currentColor",
              stroke: "var(--card)",
              "stroke-width": "1.6",
              "vector-effect": "non-scaling-stroke",
            })
          );
        });
        tracksGrid.appendChild(el("div", { className: "track-cell", "data-series": r.key }, tSvg));
      } else if (r.renderStyle === "bars") {
        const vals = r.pts.map((p) => p.val);
        const hi = Math.max(100, ...vals);
        const tSvg = svgEl("svg", { viewBox: "0 0 1440 44", preserveAspectRatio: "none", "aria-hidden": "true" });
        r.pts.forEach((curP) => {
          const h = Math.max(4, Math.round((curP.val / hi) * 32));
          tSvg.appendChild(
            svgEl("rect", {
              x: curP.min,
              y: 40 - h,
              width: 13,
              height: h,
              rx: 2,
              fill: "currentColor",
              opacity: "0.68",
            })
          );
        });
        tracksGrid.appendChild(el("div", { className: "track-cell", "data-series": r.key }, tSvg));
      } else {
        const vals = r.pts.map((p) => p.val);
        const lo = Math.min(...vals);
        const hi = Math.max(...vals);
        const yAt = (v) => (hi === lo ? 22 : Number((38 - ((v - lo) / (hi - lo)) * 30).toFixed(1)));
        const tSvg = svgEl("svg", { viewBox: "0 0 1440 44", preserveAspectRatio: "none", "aria-hidden": "true" });
        // Highlight nocturnal HR fragmentation window directly on the Pulse track
        if (r.key === "pulse" && model.nocturnalFrag && model.nocturnalFrag.fragmented && model.nocturnalFrag.wake_window_ru) {
          const mm = String(model.nocturnalFrag.wake_window_ru).match(/(\d{2}):(\d{2}).*?(\d{2}):(\d{2})/);
          if (mm) {
            const x1 = Number(mm[1]) * 60 + Number(mm[2]);
            const x2 = Math.max(x1 + 20, Number(mm[3]) * 60 + Number(mm[4]));
            tSvg.appendChild(
              svgEl("rect", {
                x: x1,
                y: 2,
                width: x2 - x1,
                height: 40,
                rx: 4,
                class: "nocturnal-band",
              })
            );
          }
        }
        for (let i = 0; i < r.pts.length; i++) {
          const curP = r.pts[i];
          const prevP = i > 0 ? r.pts[i - 1] : null;
          if (prevP && curP.min - prevP.min <= 125) {
            tSvg.appendChild(
              svgEl("line", {
                x1: prevP.min,
                y1: yAt(prevP.val),
                x2: curP.min,
                y2: yAt(curP.val),
                stroke: "currentColor",
                "stroke-width": "2",
                "vector-effect": "non-scaling-stroke",
              })
            );
          }
          tSvg.appendChild(svgEl("ellipse", { cx: curP.min, cy: yAt(curP.val), rx: r.key === "energy" ? 10 : 7, ry: r.key === "energy" ? 4.5 : 3.2, fill: "currentColor" }));
        }
        tracksGrid.appendChild(el("div", { className: "track-cell", "data-series": r.key }, tSvg));
      }
    });

    // Full-height SVG cursor scrubber (ZERO inline styles — pure SVG attributes!)
    const cursorLine = svgEl("line", {
      x1: state.timelineCursor,
      y1: 0,
      x2: state.timelineCursor,
      y2: 100,
      stroke: "var(--accent)",
      "stroke-width": "2",
      "vector-effect": "non-scaling-stroke",
    });
    const cursorSvg = svgEl("svg", { className: "scrub-svg", viewBox: "0 0 1440 100", preserveAspectRatio: "none", "aria-hidden": "true" }, cursorLine);
    const clockNode = el("b", { className: "timeline-clock", textContent: fmtHhmm(state.timelineCursor) });
    const momentHost = el("div", { id: "moment" });

    const moveCursor = (newMin) => {
      state.timelineCursor = Math.max(0, Math.min(1439, Math.round(newMin)));
      cursorLine.setAttribute("x1", String(state.timelineCursor));
      cursorLine.setAttribute("x2", String(state.timelineCursor));
      rangeInp.value = String(state.timelineCursor);
      rangeInp.setAttribute("aria-valuetext", fmtHhmm(state.timelineCursor));
      clockNode.textContent = fmtHhmm(state.timelineCursor);
      laneValueNodes.forEach(({ row, node }) => {
        const p = nearestPoint(row.pts, state.timelineCursor);
        node.textContent = formatLanePoint(row, p);
      });
      renderDayCursorMoment(momentHost, model);
    };

    const rangeInp = el("input", {
      type: "range",
      className: "scrub-range",
      min: 0,
      max: 1439,
      step: 5,
      value: state.timelineCursor,
      "aria-label": "Время на общей линии",
      "aria-valuetext": fmtHhmm(state.timelineCursor),
      onInput: (e) => moveCursor(Number(e.target.value)),
    });
    tracksGrid.appendChild(el("div", { className: "scrub-overlay" }, cursorSvg, rangeInp));

    const isViewingToday = Boolean(state.timelineDate && state.todayLocalDate && state.timelineDate === state.todayLocalDate);
    const cmds = el(
      "div",
      { className: "timeline-commands" },
      el("small", { textContent: "Срез дня:" }),
      el("button", { type: "button", className: "square-btn", "aria-label": "Назад на 30 минут", onClick: () => moveCursor(state.timelineCursor - 30) }, makeIcon("left", 17)),
      clockNode,
      el("button", { type: "button", className: "square-btn", "aria-label": "Вперёд на 30 минут", onClick: () => moveCursor(state.timelineCursor + 30) }, makeIcon("right", 17)),
      isViewingToday
        ? el("button", { type: "button", className: "link-btn is-dim", textContent: "Сейчас", onClick: () => moveCursor(getCurrentLocalMinutesRounded()) })
        : null,
      el("button", { type: "button", className: "link-btn is-accent page-title-end", onClick: openEventTagsSheet }, makeIcon("plus", 16), "Событие")
    );
    const scrubHint = el("small", {
      className: "timeline-hint",
      textContent: "Синяя линия — курсор времени. Кликните по графику или двигайте стрелками, чтобы посмотреть срез на нужный час.",
    });

    const noctBannerDesk =
      model.nocturnalFrag && model.nocturnalFrag.fragmented
        ? el(
            "button",
            {
              type: "button",
              className: "nocturnal-jump-pill",
              onClick: () => {
                const mm = String(model.nocturnalFrag.wake_window_ru || "").match(/(\d{2}):(\d{2})/);
                moveCursor(mm ? Number(mm[1]) * 60 + Number(mm[2]) : 240);
              },
            },
            el("span", { className: "nocturnal-dot", "aria-hidden": "true" }),
            el("span", {
              textContent: `Ночные пробуждения${model.nocturnalFrag.wake_window_ru ? ` · ${model.nocturnalFrag.wake_window_ru}` : ""} (${model.nocturnalFrag.elevated_minutes || 0} мин, пик ${fmtNum(model.nocturnalFrag.peak_bpm, 0)} уд/мин) → перейти`,
            })
          )
        : null;
    const streamPanel = el("section", { className: "panel" }, filterRow, noctBannerDesk, tracksGrid, cmds, scrubHint);
    if (activeSeries.some((s) => s.key === "mind" && !s.pts.length)) {
      streamPanel.appendChild(
        el("button", {
          type: "button",
          className: "link-btn is-accent",
          onClick: () => { state.labSubTab = "sensor"; switchTab("lab"); },
        }, "Начать сеанс Muse ", makeIcon("arrow", 16))
      );
    }

    // Left column: streams + chronological events list
    const leftCol = el("div", null, streamPanel);
    const visibleEvs = model.events.filter((e) => state.timelineLanes.has(e.group)).slice().reverse();
    if (visibleEvs.length) {
      leftCol.appendChild(
        el(
          "section",
          { className: "fold-body" },
          el("h2", { textContent: "Отметки по времени" }),
          visibleEvs.map((ev) =>
            makeRowBtn("clock", evTitleNode(ev), ev.source, fmtHhmm(ev.min), () => {
              moveCursor(ev.min);
              streamPanel.scrollIntoView({ block: "start", behavior: "smooth" });
            })
          )
        )
      );
    }

    // Right column: Holistic Day Analysis Card + Cursor Readout
    const syn = (state.timelineData && state.timelineData.day_synthesis) || {};
    const dayAn = (syn && syn.day_analysis) || null;
    const deepAn = (syn && syn.deep_analysis) || null;
    const coocs = Array.isArray(syn.co_occurrences) ? syn.co_occurrences : [];
    const drafts = Array.isArray(syn.hypothesis_drafts) ? syn.hypothesis_drafts : [];
    const prefsNotifs = (getPrefs().notifications) || {};
    const synTime = prefsNotifs.day_synthesis_time || "08:45";

    const morningCard = el("section", { className: "panel morning-card" });
    morningCard.appendChild(
      el(
        "div",
        { className: "morning-kicker" },
        makeIcon("rise", 16),
        `Анализ дня · ${(dayAn && dayAn.evidence_level) || "C2"} (не диагноз) · ${synTime}`
      )
    );
    const synHeading = (dayAn && dayAn.headline_ru) || syn.headline_ru || "Анализ дня";
    morningCard.appendChild(el("h2", { textContent: synHeading }));

    if (dayAn && dayAn.presence_summary_ru) {
      morningCard.appendChild(el("div", { className: "analysis-presence-pill", textContent: dayAn.presence_summary_ru }));
    }

    if (dayAn && Array.isArray(dayAn.sections) && dayAn.sections.length) {
      const topList = el("ul", { className: "analysis-bullets" });
      dayAn.sections.slice(0, 3).forEach((sec) => {
        topList.appendChild(el("li", { textContent: `${sec.title_ru}: ${sec.summary_ru}` }));
      });
      morningCard.appendChild(topList);
    } else {
      morningCard.appendChild(
        el("p", {
          textContent: coocs.length
            ? coocs[0].summary_ru || coocs[0].detail_ru || syn.headline_ru
            : `По дню ${formatShortDateRu(state.timelineDate)} подтверждённых связок по слоям пока нет.`,
        })
      );
    }

    if (deepAn && deepAn.headline_ru) {
      morningCard.appendChild(
        el(
          "div",
          { className: "deep-llm-card" },
          el("small", { textContent: deepAn.companion_included ? "Углублённый разбор · LLM + Компаньон" : "Углублённый разбор · LLM" }),
          el("p", { textContent: deepAn.headline_ru })
        )
      );
    }

    const mBtns = el("div", { className: "between" });
    if (drafts.length > 0) {
      const firstDraft = drafts[0];
      mBtns.appendChild(
        el("button", {
          type: "button",
          className: "primary-btn",
          textContent: "В гипотезу",
          onClick: () =>
            openTrialDraftSheet({
              sourceLabel: `Анализ дня · ${formatShortDateRu(state.timelineDate)}`,
              question: firstDraft.question || syn.headline_ru || "Повторяется ли эта связь в другие дни?",
              planned_action: firstDraft.planned_action || "Проверить выбранное условие в течение 10 дней",
              comparison_condition: firstDraft.comparison_condition || "Обычный режим без изменения",
              primary_outcome: firstDraft.primary_outcome || "Субъективная энергия и ясность (1–5)",
              synthesisDate: state.timelineDate,
              synthesisDraftId: firstDraft.draft_id || null,
            }),
        })
      );
    } else if (state.timelineDate === state.todayLocalDate) {
      mBtns.appendChild(
        el("button", {
          type: "button",
          className: "link-btn is-accent",
          textContent: "Вчерашний день →",
          onClick: () => { state.timelineDate = shiftIsoDate(state.todayLocalDate, -1); loadTimeline(); },
        })
      );
    }
    mBtns.appendChild(
      el("button", { type: "button", className: "link-btn", onClick: () => openDaySynthesisSheet(syn) }, "Полный разбор", makeIcon("right", 15))
    );
    morningCard.appendChild(mBtns);

    renderDayCursorMoment(momentHost, model);
    const rightCol = el(
      "aside",
      null,
      morningCard,
      momentHost,
      makeRowBtn("lab", "Мои гипотезы", "Лаборатория", "", () => { state.labSubTab = "trials"; switchTab("lab"); })
    );

    container.appendChild(el("div", { className: "split-2" }, leftCol, rightCol));
  }

  function formatPeriodMetricValue(row, v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    if (row.key === "sleep") return fmtSleepHours(v);
    if (row.key === "energy") return `${fmtNum(v, 1)}/5`;
    if (row.key === "weight") return I18N.fmtWeight(v, 1);
    if (row.key === "skin_temp_delta") {
      const n = I18N.convTempDelta(v);
      return `${n > 0 ? "+" : ""}${fmtNum(n, 2)} ${I18N.tempUnit()}`;
    }
    return `${fmtNum(v, row.dec)}${row.unit ? ` ${row.unit}` : ""}`;
  }

  function periodSourceName(tl, srcId, sourceMap) {
    if (!srcId) return "Не указан";
    if (Object.hasOwn(SOURCE_LABELS_RU, srcId)) return humanSourceName(srcId);
    if (srcId === "wearable_watch") return I18N.isEn() ? "Watch" : "Часы";
    if (srcId === "phone_pedometer") return I18N.isEn() ? "Phone pedometer" : "Шагомер телефона";
    const label = tl.sources?.find((s) => s.source_id === srcId)?.label_ru;
    if (label && label !== srcId) return label;
    const ids = Object.keys(sourceMap || {});
    return ids.length > 1 ? `${I18N.t("Датчик")} ${ids.indexOf(srcId) + 1}` : "Датчик";
  }

  function extractPeriodMetrics(tlData) {
    const dates = tlData.dates || [];
    const tracks = tlData.tracks || {};
    const body = tracks.body || {};
    const env = tracks.environment || {};
    const brain = tracks.brain_attention || {};
    const eventsTrack = tracks.events || {};
    const corridors = tlData.corridors || {};
    const rows = [];

    const pickPrimarySource = (bySrc) => {
      if (!bySrc || typeof bySrc !== "object") return { src: null, arr: [] };
      const keys = Object.keys(bySrc);
      if (!keys.length) return { src: null, arr: [] };
      const preferred = ["apple_health_iphone", "google_health_live", "withings_body_smart"];
      const available = keys.filter(k => bySrc[k]?.some(p => Number.isFinite(p?.value)));
      const chosen = preferred.find(k => available.includes(k)) || available[0] || keys[0];
      return { src: chosen, arr: bySrc[chosen] || [] };
    };

    const pushRow = (key, title, unit, dec, srcLabel, values, corrKey, sourceMap, primarySrc, dayNotes) => {
      const valid = values.filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v)));
      let lastVal = null;
      for (let i = values.length - 1; i >= 0; i--) {
        if (values[i] !== null && values[i] !== undefined && Number.isFinite(Number(values[i]))) {
          lastVal = values[i];
          break;
        }
      }
      const corrRaw = corridors[corrKey] || null;
      const corrMode = corrRaw
        ? (corrRaw.mode || (corrRaw.status === "eligible" ? "current_30d" : "historical_anchor"))
        : null;
      const corr =
        corrRaw && corrMode !== "abstention" && Number.isFinite(corrRaw.p10) && Number.isFinite(corrRaw.p90)
          ? {
              p10: corrRaw.p10,
              p50: corrRaw.p50 ?? corrRaw.median,
              p90: corrRaw.p90,
              mode: corrMode,
              status: corrMode === "current_30d" ? "eligible" : "historical",
              eligible_days: corrRaw.eligible_days,
              required_days: corrRaw.required_days || 24,
              source_id: corrRaw.source_id || null,
            }
          : null;
      rows.push({
        key,
        title,
        unit,
        dec,
        srcLabel: srcLabel ?? periodSourceName(tlData, primarySrc, sourceMap),
        primarySrc: primarySrc || null,
        values,
        count: valid.length,
        total: dates.length,
        lastVal,
        corr,
        sourceMap: sourceMap || null,
        dayNotes: Array.isArray(dayNotes) ? dayNotes : null,
      });
    };

    // 1. Subjective energy (owner's own 1..5 anchor)
    const energyDaily = eventsTrack.energy_daily || [];
    pushRow(
      "energy",
      "Энергия",
      "/5",
      1,
      "Мои отметки дня",
      energyDaily.map((p) => (p && p.value != null ? p.value : null)),
      "energy",
      null,
      "yamir_notes",
      energyDaily.map((p) => (p && p.count > 1 ? `${p.count} отм. (${p.min_score}–${p.max_score}/5)` : null))
    );

    // 2. Sleep (+ nocturnal HR fragmentation badge per night)
    const sleepSource = state.timelineSleepSource;
    const sl = sleepSource && body.sleep_by_source?.[sleepSource]
      ? {src: sleepSource, arr: body.sleep_by_source[sleepSource]} : pickPrimarySource(body.sleep_by_source);
    const noctDaily = body.nocturnal_fragmentation_daily || [];
    pushRow(
      "sleep",
      "Сон",
      "ч",
      1,
      null,
      sl.arr.map((p) => (p ? p.value : null)),
      "sleep",
      body.sleep_by_source,
      sl.src,
      noctDaily.map((nf) => (nf && nf.fragmented ? `ночн. пробужд. ${nf.wake_window_ru || ""} (пик ${fmtNum(nf.peak_bpm, 0)})`.trim() : null))
    );

    // 3. HRV
    const hv = pickPrimarySource(body.hrv_by_source);
    pushRow("hrv", "HRV", "мс", 0, null, hv.arr.map((p) => (p ? p.value : null)), "hrv", body.hrv_by_source, hv.src);

    // 4. Resting HR
    const rh = pickPrimarySource(body.resting_hr_by_source);
    pushRow("resting_hr", "Пульс в покое", "уд/мин", 0, null, rh.arr.map((p) => (p ? p.value : null)), "resting_hr", body.resting_hr_by_source, rh.src);

    // 5. Steps
    const st = pickPrimarySource(body.steps_by_source);
    pushRow("steps", "Шаги", "шагов", 0, null, st.arr.map((p) => (p ? p.value : null)), "steps", body.steps_by_source, st.src);

    // 6. Home / bedroom humidity
    const envDaily = env.daily || [];
    const hasBedroomHum = envDaily.some((p) => p && p.bedroom_humidity != null);
    pushRow(
      "humidity",
      hasBedroomHum ? "Влажность спальни" : "Влажность дома",
      "%",
      0,
      "Дом · климат (Home Assistant)",
      envDaily.map((p) => (hasBedroomHum ? p?.bedroom_humidity : p?.humidity) ?? null),
      "humidity",
      null,
      "home_assistant"
    );

    // 7. Nightly skin temperature delta (early strain / illness cue)
    const skinT = pickPrimarySource(body.skin_temp_delta_by_source);
    pushRow(
      "skin_temp_delta",
      "Δt° кожи ночью",
      "°C",
      2,
      null,
      skinT.arr.map((p) => (p ? p.value : null)),
      "skin_temp_delta",
      body.skin_temp_delta_by_source,
      skinT.src
    );

    // 8. Digital / communication load Z8 (metadata-only)
    const commDaily = brain.comm_daily || [];
    pushRow(
      "comm_z8",
      "Нагрузка чатов Z8",
      "сообщ.",
      0,
      "Telegram Z8 · метаданные",
      commDaily.map((p) => (p && p.outgoing_total != null ? p.outgoing_total : null)),
      "comm_z8",
      null,
      "tg_z8",
      commDaily.map((p) => (p ? `тихие часы ${fmtNum(p.quiet_hours_share_pct, 0)}% · пауза ${fmtNum(p.deep_work_max_gap_min, 0)} мин` : null))
    );

    // 9. Muse sessions
    const museDaily = brain.muse_daily || [];
    pushRow("mind", "Muse", "мин", 0, "Сеансы Muse S Athena", museDaily.map((p) => (p ? (p.total_minutes ?? p.total_duration_min ?? null) : null)), "mind", null, "muse_athena");

    // 10. PVT-60s reaction time (objective alertness test)
    const pvtDaily = brain.pvt_daily || [];
    pushRow("pvt", "Реакция PVT-60s", "мс", 0, "Проверка внимания · C4", pvtDaily.map((p) => (p && p.value != null ? p.value : null)), "pvt", null, "yamir_cog");

    // 11. Weight (long-window trend)
    const bc = body.body_composition_by_metric || {};
    const wtPicked = Array.isArray(bc.weight_kg) ? { src: "withings_body_smart", arr: bc.weight_kg } : pickPrimarySource(bc.weight_kg);
    pushRow("weight", "Вес", "кг", 1, null, wtPicked.arr.map((p) => (p ? p.value : null)), "weight", Array.isArray(bc.weight_kg) ? null : bc.weight_kg, wtPicked.src);

    return rows;
  }

  function getCorridorForSource(row, selectedSourceId) {
    if (!row || !row.corr) return null;
    if (row.corr.source_id && selectedSourceId && row.corr.source_id !== selectedSourceId) return null;
    return row.corr;
  }

  function renderTimelinePeriodModeMobile(container) {
    const tl = state.timelineData;
    if (!tl) return;
    const rows = extractPeriodMetrics(tl);
    let active = rows.find((r) => r.key === state.timelineDetailMetric);
    if (!active || (!state.timelineMetricPicked && state.timelinePinnedMetric !== active.key && active.count === 0)) {
      active = rows.find((r) => r.count > 0) || rows[0];
    }
    if (!active) return;
    state.timelineDetailMetric = active.key;

    const dates = tl.dates || [];
    const srcKeys = timelineSourceKeys(active);
    let selectedSrc = active.primarySrc;
    let values = active.values;
    if (srcKeys.length > 0) {
      if (!srcKeys.includes(state.timelineDetailSource)) {
        state.timelineDetailSource = srcKeys.includes(active.primarySrc) ? active.primarySrc : srcKeys[0];
      }
      selectedSrc = state.timelineDetailSource;
      values = (active.sourceMap?.[selectedSrc] || []).map((p) => (p ? p.value : null));
    }
    const activeCorr = getCorridorForSource(active, selectedSrc);
    const srcDisplay = srcKeys.length ? periodSourceName(tl, selectedSrc, active.sourceMap) : humanSourceName(selectedSrc, active.srcLabel);
    const validCount = values.filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v))).length;

    const metricSel = el(
      "select",
      {
        className: "select-input",
        "aria-label": "Показатель",
        onChange: (e) => {
          state.timelineMetricPicked = true;
          state.timelineDetailMetric = e.target.value;
          state.timelineDetailSource = null;
          renderTimeline();
        },
      },
      rows.map((r) => el("option", { value: r.key, textContent: r.title }))
    );
    metricSel.value = active.key;

    const mainCard = el("section", { className: "panel mob-period-card" });
    let focusIdx;
    if (state.timelineMode === "detail") {
      // The row supplies the index. After a range change, recover the same calendar day.
      focusIdx = dates[state.timelineDetailIdx] ? state.timelineDetailIdx : dates.indexOf(state.timelineCompareDate);
      const date = dates[focusIdx];
      const en = I18N.isEn();
      const back = el("button", {
        type: "button", className: "link-btn is-accent",
        onClick: () => {
          state.timelineMode = "period";
          state.timelinePinnedMetric = null;
          renderTimeline();
          container.querySelector(".yl-axis-input")?.focus({ preventScroll: true });
          window.scrollTo({ top: 0, behavior: "instant" });
        },
      }, makeIcon("left", 17), en ? "Back to charts" : "К графикам");
      const value = values[focusIdx];
      const readout = date
        ? el("span", null, el("time", { datetime: date, textContent: formatShortDateRu(date) }), " · ",
            el("strong", { textContent: value != null && Number.isFinite(Number(value))
              ? formatPeriodMetricValue(active, value) : (en ? "No data" : "Нет замера") }))
        : el("small", { textContent: en ? "Selected day outside this period" : "Выбранный день вне периода" });
      mainCard.appendChild(el("div", { className: "between mob-period-focus" }, back, readout));
      if (date) {
        state.timelineDetailIdx = focusIdx;
        state.timelineCompareDate = date;
        if (values.length !== dates.length) values = dates.map((_, i) => values[i]);
      }
      window.scrollTo({ top: 0, behavior: "instant" });
    }

    mainCard.appendChild(metricSel);
    if (srcKeys.length > 1) {
      const devSel = el(
        "select",
        {
          id: "timelineDetailSourceSel",
          name: "timeline_detail_source",
          className: "select-input",
          "aria-label": "Прибор (источник)",
          onChange: (e) => {
            state.timelineDetailSource = e.target.value;
            if (active.key === "sleep") state.timelineSleepSource = e.target.value;
            renderTimeline();
          },
        },
        srcKeys.map((sk) => el("option", { value: sk, textContent: periodSourceName(tl, sk, active.sourceMap) }))
      );
      devSel.value = selectedSrc;
      mainCard.appendChild(devSel);
    }

    mainCard.appendChild(
      el("div", { className: "between" }, el("small", { textContent: srcDisplay }), el("small", { className: "tabular", textContent: `${validCount} из ${dates.length} дней` }))
    );

    if (!validCount) {
      mainCard.appendChild(
        el("div", { className: "context-box", textContent: `За выбранный период (${dates.length} дн.) замеров по этому прибору нет.` })
      );
      mainCard.appendChild(makeRowBtn("receiver", "Проверить приёмщики", "Источники и свежесть", "", openReceiversSheet));
    } else {
      if (focusIdx !== -1) mainCard.appendChild(
        el("div", { className: "mob-period-plot" }, buildSparklineSvg(values, { width: 320, height: 126, seriesKey: active.key, corridor: activeCorr, focusIdx, showGrid: true }))
      );
      mainCard.appendChild(
        el("div", { className: "between" }, el("small", { textContent: formatShortDateRu(tl.from_date) }), el("small", { textContent: formatShortDateRu(tl.to_date) }))
      );

      if (activeCorr) {
        const corrTitle = activeCorr.mode === "current_30d" ? "Личный коридор (30 дней)" : "Архивный коридор";
        const loStr = formatPeriodMetricValue(active, activeCorr.p10);
        const hiStr = formatPeriodMetricValue(active, activeCorr.p90);
        const midStr = activeCorr.p50 != null ? formatPeriodMetricValue(active, activeCorr.p50) : "—";
        const daysMeta = activeCorr.eligible_days != null
          ? `${srcDisplay} · ${activeCorr.eligible_days} из 30 дней`
          : `${srcDisplay} · один прибор`;
        mainCard.appendChild(
          el(
            "div",
            { className: "mob-corridor-box" },
            el("strong", { textContent: corrTitle }),
            el("p", { textContent: `P10–P90 · ${loStr} – ${hiStr}` }),
            el("p", { textContent: `Пунктир · медиана ${midStr}` }),
            el("small", { textContent: `${daysMeta}. Разрывы на линии — дни без замеров.` })
          )
        );
      } else {
        mainCard.appendChild(
          el("small", { textContent: "Для личного коридора нужно ≥ 24 дней с замерами за 30 дней по одному прибору." })
        );
      }

      const openDailyValuesSheet = () => {
        openSheet(active.title, () => {
          const list = [el("small", { textContent: `${srcDisplay} · ${formatShortDateRu(tl.from_date)} – ${formatShortDateRu(tl.to_date)} · Пропуск ≠ 0` })];
          for (let i = dates.length - 1; i >= 0; i--) {
            const v = values[i];
            const baseTxt = v == null ? "Нет данных" : formatPeriodMetricValue(active, v);
            const noteStr = active.dayNotes && active.dayNotes[i] ? ` · ${active.dayNotes[i]}` : "";
            list.push(makePairRow(formatShortDateRu(dates[i]), `${baseTxt}${noteStr}`));
          }
          return list;
        }, `daily_values:${active.key}`);
      };

      mainCard.appendChild(
        el("button", { type: "button", className: "choice-btn mob-full-btn", textContent: "Значения по дням", onClick: openDailyValuesSheet })
      );
    }

    container.appendChild(mainCard);

    const othersCard = el("section", { className: "panel" }, el("h2", { textContent: "Другие показатели" }));
    rows
      .filter((r) => r.key !== active.key)
      .forEach((r) => {
        const endTxt = formatPeriodMetricValue(r, r.values[focusIdx]);
        othersCard.appendChild(
          el(
            "button",
            {
              type: "button",
              className: "mob-other-metric-btn",
              onClick: () => {
                state.timelineMetricPicked = true;
                state.timelineDetailMetric = r.key;
                state.timelineDetailSource = null;
                renderTimeline();
                window.scrollTo({ top: 0, behavior: "smooth" });
              },
            },
            el("span", { className: "grow" }, el("strong", { textContent: r.title }), el("small", { textContent: r.srcLabel })),
            r.count > 0
              ? el("span", { className: "mob-mini-spark" }, buildSparklineSvg(r.values, { width: 110, height: 34, seriesKey: r.key }))
              : el("small", { textContent: "Нет данных" }),
            r.count > 0 ? el("span", { className: "mob-other-val tabular", textContent: endTxt }) : null,
            makeIcon("right", 16)
          )
        );
      });
    container.appendChild(othersCard);
  }

  function moreLineMetrics(container, rows) {
    const en = I18N.isEn();
    const fold = el("details", {className:"yl-more"},el("summary",null,en?"All metrics":"Все показатели"));
    const list = el("div",{className:"yl-metrics"});
    for (const row of rows) {
      const action = () => {
        if (row.key === "mind") { state.labSubTab="sensor"; switchTab("lab"); }
        else if (!row.count) openReceiversSheet();
        else openTimelineMetric(row.key,row.primarySrc,false,state.timelineCompareDate);
      };
      list.appendChild(el("button",{type:"button",className:"trend-row",onClick:action},
        el("span",{className:"tname","data-series":row.key},row.title,el("small",null,row.srcLabel)),
        el("span", {className:"yl-count"},row.count ? (en ? `${row.count} of ${row.total} days` : `${row.count} из ${row.total} дн.`) :
          (row.key==="mind"?"SensorLab":en?"Check source":"Проверить источник")),makeIcon("right",16)));
    }
    fold.appendChild(list);
    fold.appendChild(makeRowBtn("receiver","Приёмщики","Источники и свежесть","",openReceiversSheet));
    fold.appendChild(makeRowBtn("lab", en ? "My hypotheses":"Мои гипотезы","Лаборатория","",()=>switchTab("lab")));
    fold.appendChild(makeRowBtn("clock",en?"My notes":"Мои отметки","","",openJournalSheet));
    container.appendChild(fold);
  }


  function renderTimelineDetailMode(container) {
    const tl = state.timelineData;
    if (!tl) return;
    const rows = extractPeriodMetrics(tl);
    const active = rows.find((r) => r.key === state.timelineDetailMetric) || rows[0];
    if (!active) return;

    const dates = tl.dates || [];
    let values = active.values;

    // Separate device switching (e.g. iPhone vs Fitbit) — NEVER blend!
    const srcKeys = timelineSourceKeys(active);
    if (srcKeys.length > 0) {
      if (!srcKeys.includes(state.timelineDetailSource)) {
        state.timelineDetailSource = srcKeys.includes(active.primarySrc) ? active.primarySrc : srcKeys[0];
      }
      values = (active.sourceMap?.[state.timelineDetailSource] || []).map((p) => (p ? p.value : null));
    }

    const idx =
      state.timelineDetailIdx >= 0 && state.timelineDetailIdx < dates.length
        ? state.timelineDetailIdx
        : dates.length - 1;
    state.timelineDetailIdx = idx;
    state.timelineCompareDate = dates[idx] || null;

    const metricSel = el(
      "select",
      {
        className: "select-input",
        "aria-label": "Показатель",
        onChange: (e) => {
          state.timelineDetailMetric = e.target.value;
          state.timelineDetailSource = null;
          renderTimeline();
        },
      },
      rows.map((r) => el("option", { value: r.key, textContent: r.title }))
    );
    metricSel.value = active.key;

    const spanSeg = timelineSpanButtons();

    const panel = el("section", { className: "panel" });
    panel.appendChild(el("div", { className: "between" }, metricSel, spanSeg));

    if (srcKeys.length > 1) {
      const devSel = el(
        "select",
        {
          id: "timelineDetailSourceSel",
          name: "timeline_detail_source",
          className: "select-input",
          "aria-label": "Источник",
          onChange: (e) => {
            state.timelineDetailSource = e.target.value;
            if (active.key === "sleep") state.timelineSleepSource = e.target.value;
            renderTimeline();
          },
        },
        srcKeys.map((sk) => el("option", { value: sk, textContent: periodSourceName(tl, sk, active.sourceMap) }))
      );
      devSel.value = state.timelineDetailSource;
      panel.appendChild(el("div", { className: "form-actions" }, devSel));
    } else {
      panel.appendChild(el("small", { textContent: `Источник: ${srcKeys.length ? periodSourceName(tl, state.timelineDetailSource, active.sourceMap) : active.srcLabel}` }));
    }

    const activeCorr = getCorridorForSource(active, state.timelineDetailSource || active.primarySrc);
    const valid = values.filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v))).map(Number);
    if (!valid.length) {
      panel.appendChild(
        el(
          "div",
          { className: "fold-body" },
          el("h3", { textContent: `За ${dates.length} дн. замеров нет` }),
          el("p", { textContent: "Проверьте источник данных или расширьте период до 90 дней." }),
          el("div", { className: "form-actions" },
            el("button", { type: "button", className: "choice-btn", textContent: "Проверить приёмщики", onClick: openReceiversSheet }),
            el("button", { type: "button", className: "link-btn is-accent", textContent: I18N.isEn() ? "View 90 days" : "Посмотреть 90 дней", onClick: () => selectTimelineSpan(90) })
          )
        )
      );
    } else {
      const metricText = document.createTextNode("");
      const dayLabel = el("b");
      const earlier = el("button", {
        type: "button", className: "square-btn", "aria-label": "Раньше",
        onClick: () => { state.timelineDetailIdx = Math.max(0, state.timelineDetailIdx - 1); renderTimeline(); },
      }, makeIcon("left", 17));
      const later = el("button", {
        type: "button", className: "square-btn", "aria-label": "Позже",
        onClick: () => { state.timelineDetailIdx = Math.min(dates.length - 1, state.timelineDetailIdx + 1); renderTimeline(); },
      }, makeIcon("right", 17));
      const pager = el("div", { className: "choose-date" }, earlier, dayLabel, later);
      panel.appendChild(
        el(
          "div",
          { className: "between" },
          el("div", null, el("div", { className: "focus-metric-val" }, el("i", { className: "series-pin", "data-series": active.key }), metricText), el("small", { textContent: `${valid.length} из ${dates.length} дней с данными` })),
          pager
        )
      );

      const bounds = [...valid];
      if (activeCorr && Number.isFinite(activeCorr.p10) && Number.isFinite(activeCorr.p90)) {
        bounds.push(activeCorr.p10, activeCorr.p90);
      }
      const fmtBound = (b) => active.key === "sleep" ? fmtSleepHours(b) : active.key === "weight" ? fmtNum(I18N.convWeight(b), 1) : active.key === "skin_temp_delta" ? `${I18N.convTempDelta(b) > 0 ? "+" : ""}${fmtNum(I18N.convTempDelta(b), 2)}` : fmtNum(b, active.dec);
      const hiLbl = fmtBound(Math.max(...bounds));
      const loLbl = fmtBound(Math.min(...bounds));

      const slider = el("input", {
        type: "range",
        className: "detail-slider",
        min: 0,
        max: Math.max(0, dates.length - 1),
        value: idx,
        "aria-label": "День измерения",
      });
      const graphHost = el("div", { className: "yl-detail-graph" });
      const plotArea = el(
        "div",
        { className: "detail-plot-area" }, graphHost,
        slider,
        el("div", { className: "detail-axis-x" },
          el("small", { textContent: formatShortDateRu(dates[0]) }),
          el("small", { textContent: formatShortDateRu(dates[Math.floor(dates.length / 2)]) }),
          el("small", { textContent: formatShortDateRu(dates[dates.length - 1]) })
        )
      );
      // Keep the native range connected throughout key repeats and pointer drags.
      let graph;
      const paintDetailDay = () => {
        const at = state.timelineDetailIdx;
        const date = formatShortDateRu(dates[at]);
        const value = values[at];
        const label = value == null ? "Нет замера" : formatPeriodMetricValue(active, value);
        const note = active.dayNotes?.[at];
        I18N.bindText(metricText, note ? `${label} · ${note}` : label);
        setBoundText(dayLabel, date);
        slider.setAttribute("aria-valuetext", date);
        earlier.disabled = at <= 0;
        later.disabled = at >= dates.length - 1;


        graph = buildSparklineSvg(values, { width: 620, height: 184, seriesKey: active.key, corridor: activeCorr, focusIdx: at, showGrid: true });
        if (graphHost.firstChild) clear(graphHost);
        graphHost.appendChild(graph);
      };
      slider.addEventListener("input", () => {
        state.timelineDetailIdx = Number(slider.value);
        state.timelineCompareDate = dates[state.timelineDetailIdx] || null;
        paintDetailDay();
      });
      paintDetailDay();
      panel.appendChild(
        el("div", { className: "detail-plot-wrap" }, el("div", { className: "detail-axis-y" }, el("small", { textContent: hiLbl }), el("small", { textContent: loLbl })), plotArea)
      );
    }

    const aside = el("aside", null, el("h2", { textContent: "Личный коридор (30 дней)" }));
    if (activeCorr) {
      const modeLbl = activeCorr.mode === "current_30d" ? "Текущий 30-дневный коридор" : "Архивный коридор";
      aside.appendChild(el("p", { textContent: `${modeLbl} по одному источнику.` }));
      aside.appendChild(makePairRow("Нижняя граница · P10", formatPeriodMetricValue(active, activeCorr.p10)));
      aside.appendChild(makePairRow("Медиана · P50", activeCorr.p50 != null ? formatPeriodMetricValue(active, activeCorr.p50) : "—"));
      aside.appendChild(makePairRow("Верхняя граница · P90", formatPeriodMetricValue(active, activeCorr.p90)));
    } else {
      aside.appendChild(el("p", { textContent: "Когда накопится минимум 24 дня с замерами за 30 дней по одному прибору, здесь появится полоса личных значений." }));
    }
    aside.appendChild(makeRowBtn("layers", "Сцепка дня", "Все слои на одной шкале", "", openTimelineDay));
    aside.appendChild(makeRowBtn("receiver", "Приёмщики", "Источники и свежесть", "", openReceiversSheet));

    container.appendChild(el("div", { className: "split-2" }, panel, aside));
  }

  function renderTimeline() {
    state.timelinePlotObserver?.disconnect();
    state.timelinePlotObserver = null;
    renderTimelineHeader();
    const content = document.getElementById("timelineContent");
    if (!content) return;
    clear(content);
    if (!state.timelineData) {
      content.appendChild(el("p", { textContent: "Загрузка «Линии»…" }));
      return;
    }
    if (state.timelineMode === "detail") {
      if (isMobileViewport()) renderTimelinePeriodModeMobile(content);
      else renderTimelineDetailMode(content);
      return;
    }
    const tl = state.timelineData;
    const rows = extractPeriodMetrics(tl);
    const page = el("div", { className: "yl" });
    content.appendChild(page);
    if (state.timelineMode === "day") renderLineDay(page, tl, rows);
    else if (state.timelineMode === "compare") renderLineComparison(page, tl, rows);
    else renderLinePeriod(page, tl, rows);
  }

  /* ==================== SCREEN 3: LAB (4 EXPLICIT SUBTABS) ==================== */

  function showLabFeedback(msg, isError) {
    const box = document.getElementById("labFeedback");
    if (!box) return;
    box.textContent = msg;
    box.classList.toggle("is-error", Boolean(isError));
    box.classList.remove("is-hidden");
    notify(msg);
  }

  async function loadLab() {
    try {
      const qs = state.targetDate ? `?date=${encodeURIComponent(state.targetDate)}` : "";
      const [data] = await Promise.all([
        apiGet(`/api/v1/lab${qs}`),
        refreshTrialTimers().catch(() => null),
      ]);
      state.labData = data;
      announceTestWindow();
      if (data && data.cognitive_studio) state.cogStudioData = data.cognitive_studio;
      renderLab();
    } catch (err) {
      showLabFeedback(`Ошибка загрузки «Лаборатории»: ${err.message}`, true);
    }
  }

  async function refreshCognitiveStudio() {
    const refDate = state.targetDate || state.todayLocalDate || "";
    const qs = refDate ? `?date=${encodeURIComponent(refDate)}&limit=20` : "?limit=20";
    const studio = await apiGet(`/api/v1/lab/cognitive-studio${qs}`);
    if (studio && studio.ok) {
      state.cogStudioData = studio;
      if (state.labData) state.labData.cognitive_studio = studio;
    }
    return studio;
  }

  function renderLabSubTabs() {
    const nav = document.getElementById("labSubTabs");
    if (!nav) return;
    clear(nav);
    const tabs = [
      {id:"trials",label:I18N.t("Эксперименты")},
      {id:"radar",label:I18N.t("Радар")},
      {id:"sensor",label:"SensorLab"},
      {id:"tests",label:I18N.t("Тесты")}
    ];
    const heading=document.querySelector("#view-lab .page-title h1");
    if(heading)setBoundText(heading,({radar:"Научный радар",tests:"Когнитивная студия",sensor:"SensorLab"})[state.labSubTab]||"Лаборатория");
    const view=document.getElementById("view-lab");
    if(view)view.dataset.section=state.labSubTab;
    tabs.forEach((t) => {
      nav.appendChild(
        el(
          "button",
          {
            type: "button",
            className: "lab-tab",
            "aria-pressed": state.labSubTab === t.id ? "true" : "false",
            onClick: () => {
              stopCogTest();
              state.labSubTab = t.id;
              renderLab();
              window.scrollTo?.({top:0,behavior:"instant"});
            },
          },
          el("span", { textContent: t.label })
        )
      );
    });
  }

  function labConditionTitle(comparison) {
    return comparison
      ? (I18N.isEn() ? "Comparison" : "Для сравнения")
      : (I18N.isEn() ? "Action" : "Действие");
  }

  function labConditionText(tr, comparison) {
    const text = comparison ? tr.comparison_condition : tr.planned_action || tr.prompt_action_short_ru;
    return labPlain(text).trim() || (I18N.isEn() ? "Condition not specified" : "Условие не указано");
  }

  function labConditionButton(tr, comparison, onClick) {
    return el("button", { type: "button", className: "choice-btn lab-condition", onClick },
      el("b", { textContent: labConditionTitle(comparison) }),
      uSpan(labConditionText(tr, comparison)));
  }

  function labRecordedCondition(tr) {
    const entry = tr.today_case;
    if (entry.execution_status === "skipped") return el("b", { textContent: "Пропуск" });
    const known = ["action", "comparison"].includes(entry.planned_arm);
    const comparison = entry.planned_arm === "comparison";
    return el("div", { className: "lab-checked-condition" },
      el("b", null, makeIcon("check", 16),
        known ? labConditionTitle(comparison) : (I18N.isEn() ? "Check-in" : "Отметка"),
        entry.outcome_score == null ? null : " · " + entry.outcome_score + "/5"),
      known ? uSpan(labConditionText(tr, comparison)) : null);
  }

  // One selected topic across the four steps. Only an explicit check-in writes a result.
  const labButton = (label,action,cls="link-btn",attrs={}) =>
    el("button",{type:"button",className:cls,onClick:action,...attrs},label);
  const labBox = (label,...content) => el("div",{className:"xl-box"},el("b",null,label),...content);
  const labActions = (...items) => el("div",{className:"xl-actions"},items);
  const labText = value => uSpan(labPlain(value||""));
  function labNightPlot() {
    const s=state.todayData?.sleep_35d, values=s?.values;
    if (!values?.length || values.length !== s.dates?.length || !values.some(Number.isFinite)) return null;
    const mid=medianOf(values.filter(Number.isFinite));
    const max=Math.max(9,...values.filter(Number.isFinite));
    const line=el("div",{className:"xl-nightbars"});
    const note=el("small",{"aria-live":"polite"});
    const label=i=>formatShortDateRu(s.dates[i])+" · "+(Number.isFinite(values[i])?fmtSleepHours(values[i]):"Нет замера");
    const choose=i=>{setBoundText(note,label(i));};
    values.forEach((v,i)=>{
      const h=Number.isFinite(v)?Math.max(1,100*v/max):3;
      line.appendChild(labButton(svgEl("svg",{viewBox:"0 0 10 100",preserveAspectRatio:"none","aria-hidden":"true"},
        svgEl("rect",{x:0,y:100-h,width:10,height:h,rx:2,fill:"currentColor"})),
        ()=>choose(i),"xl-night"+(!Number.isFinite(v)?" gap":v<7?" short":""),{"aria-label":label(i),onMouseEnter:()=>choose(i),onFocus:()=>choose(i)}));
    });
    choose(values.length-1);
    return el("div",{className:"xl-box xl-nights"},
      labActions(el("b",null,values.length===35?I18N.t("Сон за 35 ночей"):I18N.t("Сон за период")),el("small",null,"Медиана"," · ",fmtSleepHours(mid))),
      line,labActions(el("small",null,formatShortDateRu(s.dates[0])),note,el("small",null,formatShortDateRu(s.dates.at(-1)))));
  }

  function labOutcomes(tr) {
    const review=tr.review||{}, all=Array.isArray(tr.case_series)?tr.case_series:[];
    const sleep=state.todayData?.sleep_35d;
    const byDate=new Map((sleep?.dates||[]).map((d,i)=>[d,sleep.values?.[i]]));
    const canFilter=all.some(r=>Number.isFinite(byDate.get(r.date))) && /сон|сна|спал|просып|подъ[её]м|sleep|wak[ei]/i.test([tr.question,tr.planned_action].join(" "));
    const root=el("div",{className:"xl-stack"});
    const draw=matched=>{
      clear(root);
      if (canFilter) root.appendChild(el("div",{className:"xl-toggle"},["Все ночи",I18N.t("Сон от 7 до 8 ч")].map((t,i)=>
        labButton(t,()=>draw(!!i),"choice-btn",{"aria-pressed":String(!!i===matched)}))));
      const selected=r=>!matched || (byDate.get(r.date)>=7 && byDate.get(r.date)<=8);
      const chart=el("div",{className:"xl-compare"});
      const counts=[];
      ["action","comparison"].forEach((arm,j)=>{
        const scores=all.filter(r=>r.arm===arm && selected(r) && Number.isFinite(r.score)).map(r=>r.score);
        const mid=matched?medianOf(scores):review["median_"+arm]??medianOf(scores);
        const n=all.length?scores.length:review[arm+"_performed"]||0;
        counts.push(n);
        const dots=el("div",{className:"xl-dots","aria-hidden":"true"});
        for(let v=1;v<=5;v++){
          const count=scores.filter(s=>s===v).length;
          dots.appendChild(el("div",null,el("small",null,v),...Array.from({length:Math.min(count,6)},()=>el("i")),count>6?el("small",null,"×",count):null));
        }
        chart.appendChild(el("div",{className:"xl-group"},
          el("div",null,el("b",null,labConditionTitle(!!j)),el("small",null,labText(labConditionText(tr,!!j))),el("small",null,I18N.t("Оценок")," · ",n)),
          scores.length && scores.every(s=>Number.isInteger(s)&&s>=1&&s<=5)?dots:el("span"),
          el("div",null,el("small",null,"Медиана"),el("strong",null,Number.isFinite(mid)?fmtNum(mid,Number.isInteger(mid)?0:1):"—"))));
      });
      root.appendChild(chart);
      root.appendChild(labBox(I18N.t("Что удалось узнать"),
        matched?(Math.min(...counts)<3?I18N.t("Для сравнения не хватает оценок в обеих группах."):I18N.t("Учитываются только даты с записью сна от 7 до 8 часов. Это совпадение, а не доказательство причины.")):
        labCopy(review.verdict_ru || tr.verdict_ru || "Накапливаем наблюдения")));
      if (all.length) {
        const detail=el("div",{className:"xl-case-note","aria-live":"polite"});
        const list=el("div",{className:"xl-cases"});
        const buttons=all.map((r,i)=>{
          const skipped=r.status==="skipped", valid=Number.isFinite(r.score);
          const title=skipped?"Пропуск":valid?fmtNum(r.score,Number.isInteger(r.score)?0:1):I18N.t("Без оценки");
          const inspect=()=>{
            clear(detail);
            detail.appendChild(el("span",null,formatShortDateRu(r.date)," · ",title,
              !skipped && ["action","comparison"].includes(r.arm) ? [" · ",labText(labConditionText(tr,r.arm==="comparison"))] : null,
              !selected(r)?[" · ",I18N.t("Вне диапазона")]:null));
            buttons.forEach((b,k)=>b.setAttribute("aria-pressed",String(k===i)));
          };
          const btn=labButton([el("small",null,formatShortDateRu(r.date)),el("b",null,skipped?"×":valid?title:"—")],inspect,
            "xl-case "+r.arm+(!valid||!selected(r)?" muted":""),{"aria-label":formatShortDateRu(r.date)+" · "+title});
          list.appendChild(btn); return btn;
        });
        root.appendChild(list);root.appendChild(detail);
      }
    };
    draw(false);
    return root;
  }

  function renderLabTrialsSubTab(host) {
    const d=state.labData||{}, trials=d.trials||[];
    const activeTrials=trials.filter(t=>t.status==="active"&&!isRadarIdea(t));
    const ideas=trials.filter(isRadarIdea);
    const pastTrials=trials.filter(t=>t.status!=="active");
    const hyps=(d.hypotheses||[]).filter(h=>!h.triage_status||h.triage_status==="new");
    const topics=[
      ...activeTrials.map(t=>({t,key:"t:"+t.trial_id})),
      ...hyps.map((t,i)=>({t,draft:true,key:"h:"+(t.hypothesis_id||t.question||i)}))
    ];
    const selected=topics.find(x=>x.key===state.labTopic) || topics.find(x=>!x.draft&&x.t.trial_id===state.labFocusedTrialId)
      || topics.find(x=>!x.draft&&getActiveTimerForTrial(x.t)) || topics.find(x=>!x.draft&&!x.t.today_case) || topics[0];
    const go=(step,topic=selected)=>{
      state.labTopic=topic?.key;
      state.labStep=step;
      if(topic&&!topic.draft)state.labFocusedTrialId=topic.t.trial_id;
      renderLab();
      const entry=document.querySelector("#labMainHost .xl-steps [aria-current]");
      entry?.focus({preventScroll:true});
      if(entry && entry.getBoundingClientRect().top<0)entry.scrollIntoView({block:"start"});
    };
    const left=el("section",{className:"panel xl-paper"});
    const side=el("aside",{className:"xl-side"});
    const pickTitle=I18N.t("Что хочется изменить?");
    const name=({t,draft})=>labPlain(draft?t.title_ru||t.question:trialName(t));
    const meta=({t,draft})=>draft?(t.device_tag||I18N.t("Идея")):I18N.t("Отметок")+" · "+(t.review?.total_cases||0)+" / "+(t.duration_days||14);
    if(topics.length){
      const choose=el("select",{className:"select-input xl-pick","aria-label":pickTitle,onChange:e=>go(0,topics[Number(e.target.value)])},
        topics.map((x,i)=>el("option",{value:i,"data-user-text":"1"},name(x))));
      choose.value=String(topics.indexOf(selected));
      left.appendChild(choose);
      side.appendChild(el("h3",null,pickTitle));
      const rows=el("div",{className:"xl-topics"});
      topics.forEach(x=>rows.appendChild(labButton([el("span",null,labText(name(x)),el("small",null,meta(x))),
        el("span",{"aria-hidden":"true"},x===selected?"✓":"›")],()=>go(0,x),"xl-topic",{"aria-pressed":String(x===selected)})));
      side.appendChild(rows);
      const hero=selected.t, draft=selected.draft;
      const title=labPlain(hero.question||"");
      const question=title && !radarPrefix.test(title)?title:name(selected);
      const plan=()=>draft?openTrialDraftSheet({sourceLabel:hero.device_tag||hero.source_ru||"Мои данные",question:hero.question||hero.title_ru,
        planned_action:hero.planned_action||"",comparison_condition:hero.comparison_condition||I18N.t("Обычный режим без изменения"),
        primary_outcome:hero.primary_outcome||I18N.t("Субъективная энергия и ясность (1–5)"),duration_days:hero.duration_days||10}):openTrialDetailSheet(hero);
      const step=state.labStep||0;
      const labels=[I18N.t("Выбор"),"План",I18N.t("Проведение"),I18N.t("Итоги")];
      left.appendChild(el("nav",{className:"xl-steps","aria-label":I18N.t("Путь эксперимента")},
        labels.map((text,i)=>labButton(text,()=>go(i),"",{"aria-current":step===i?"step":null}))));
      const pages=labels.map((_,i)=>el("div",{className:"xl-stack"+(step===i?"":" is-hidden")}));
      const [intro,setup,run,result]=pages;
      const lead=(node,eyebrow,heading)=>{node.appendChild(el("small",{className:"xl-kicker"},eyebrow));node.appendChild(el("h2",null,labText(heading)));};
      const next=(label,fn)=>labButton(label,fn,"primary-btn");
      lead(intro,meta(selected),question);
      if(/сон|сна|спаль|засы|пробужд|встава|просып|sleep|bedroom|wak[ei]/i.test([question,hero.planned_action].join(" "))){
        const plot=labNightPlot(); if(plot) intro.appendChild(plot);
      }
      const why=hero.lab_guide?.why||hero.why_from_data_ru||hero.basis_ru||hero.why_it_matters;
      if(why && labPlain(why)!==question)intro.appendChild(labCopy(why));
      const measure=hero.primary_outcome_definition||hero.primary_outcome;
      const useful=measure&&!/^\s*1\s*[-–—]\s*5\s*$/.test(measure);
      const explanation=hero.lab_guide?.decision;
      intro.appendChild(labBox(explanation?I18N.t("Какое решение можно принять"):I18N.t("Что сравним"),
        explanation?labText(explanation):el("span",null,labText(labConditionText(hero,false))," · ",labText(labConditionText(hero,true)))));
      intro.appendChild(labActions(next(I18N.t("Посмотреть план →"),()=>go(1)),
        draft?labButton(I18N.t("Настроить"),plan):labButton(I18N.t("Отметить за день"),()=>go(2))));
      lead(setup,meta(selected),question);
      setup.appendChild(el("div",{className:"xl-pair"},[false,true].map(c=>labBox(labConditionTitle(c),labText(labConditionText(hero,c))))));
      setup.appendChild(labBox("Что оценивать",useful?labCopy(measure):I18N.t("Оцени результат по шкале от 1 до 5. Без оценки день не войдёт в сравнение.")));
      if(!draft){
        const cad=hero.reminder_cadence||"daily_evening";
        const ch=(hero.ping_channels||[]).map(c=>PING_CHANNEL_LABELS_RU[c]||c).join(", ");
        const hint=cad==="none"?"Напоминание выключено":(ch||"Каналы")+" · "+(cad==="custom_time"&&hero.reminder_time_local?hero.reminder_time_local:CADENCE_LABELS_RU[cad]||cad);
        setup.appendChild(labButton([makeIcon("bell",16),hint],()=>openReminderSheet(hero),"link-btn is-accent"));
      }
      setup.appendChild(labActions(next(draft?I18N.t("Создать эксперимент"):I18N.t("К проведению →"),draft?plan:()=>go(2)),
        draft?labButton("Назад",()=>go(0)):labButton("План эксперимента",plan)));
      if(draft){
        for(const node of [run,result]){
          lead(node,meta(selected),question);
          node.appendChild(labBox(I18N.t("Это гипотеза"),I18N.t("Сначала проверь условия и подтверди создание эксперимента.")));
          node.appendChild(next(I18N.t("Настроить"),plan));
        }
      } else {
        const doneToday=!!hero.today_case;
        const submitHeroArm=async mode=>{
          if(mode!=="undo" && mode!=="skipped")return openTrialScore(hero,mode);
          try{
            const edit=mode==="undo"?{action:"undo"}:{planned_arm:"action",execution_status:"skipped"};
            await apiPost("/api/v1/actions/trial-checkin",{trial_id:hero.trial_id,date:state.targetDate||state.todayLocalDate,...edit});
            await loadLab();await loadToday(state.targetDate);
          }catch(err){showLabFeedback(err.message,true);}
        };
        lead(run,formatShortDateRu(state.targetDate||state.todayLocalDate),name(selected));
        if(useful)run.appendChild(labBox("Что оценивать",labCopy(measure)));
        const tools=labActions();
        if(hero.muse_relevant || /muse|polar|neem/i.test(question+" "+hero.planned_action))tools.appendChild(next("SensorLab →",()=>{
          if(slState.sessionBinding && slState.sessionBinding.trial?.trial_id!==hero.trial_id)return notify(I18N.t("Сначала заверши текущую запись."));
          slState.activeTrialId=hero.trial_id;state.labSubTab="sensor";renderLab();
        }));
        tools.appendChild(labButton(I18N.t("Замеры по плану"),()=>{state.cogPlanTrial=hero.trial_id;state.cogStudioMode="plan";state.labSubTab="tests";renderLab();}));
        run.appendChild(tools);
        if(!doneToday){
          run.appendChild(el("b",null,I18N.t("Что было в этот день?")));
          run.appendChild(el("div",{className:"lab-conditions xl-pair"},labConditionButton(hero,false,()=>submitHeroArm("action")),labConditionButton(hero,true,()=>submitHeroArm("comparison"))));
          run.appendChild(labButton("Пропуск",()=>submitHeroArm("skipped")));
        }else{
          run.appendChild(labRecordedCondition(hero));
          if(hero.today_case.execution_status==="performed"&&hero.today_case.outcome_score==null&&!getActiveTimerForTrial(hero))
            run.appendChild(next("Оценить результат",()=>openTrialScore(hero,hero.today_case.planned_arm)));
          run.appendChild(labButton("Отменить",()=>submitHeroArm("undo")));
        }
        const timer=buildTrialTimerRow(hero,true);if(timer)run.appendChild(timer);
        run.appendChild(labActions(next(I18N.t("Сравнить результаты →"),()=>go(3)),labButton("Напоминания",()=>openReminderSheet(hero))));
        lead(result,meta(selected),question);
        result.appendChild(labOutcomes(hero));
        result.appendChild(labActions(labButton("План эксперимента",plan),labButton(I18N.t("К проведению →"),()=>go(2))));
      }
      pages.forEach(node=>left.appendChild(node));
    }else{
      left.appendChild(el("h2",null,I18N.t("Что хочется изменить?")));
      left.appendChild(labActions(labButton("+ Своя гипотеза",()=>openTrialDraftSheet({}),"primary-btn"),
        labButton("Открыть радар",()=>{state.labSubTab="radar";renderLab();})));
    }


    if (ideas.length) {
      left.appendChild(makeFold(el("span", null, "Идеи из Радара", " · ", ideas.length),
        "Без дневных отметок. Планы остаются активными, настройки напоминаний сохранены.",
        ideas.map((tr) => el("article", { className: "lab-idea" },
          makeRowBtn("book", uSpan(trialName(tr)),
            ["Напоминания", " · ", CADENCE_LABELS_RU[tr.reminder_cadence || "daily_evening"] || "Настроить"],
            "Открыть", () => openTrialDetailSheet(tr)),
          guideCopy(tr.lab_guide)))));
    }
    const candSection=el("section",{className:"xl-archive"});
    if (pastTrials.length) {
      candSection.appendChild(el("h3", { textContent: "Отложенные и завершённые эксперименты" }));
      const previewLimit = 6;
      const visibleTrials = state.pastTrialsExpanded ? pastTrials : pastTrials.slice(0, previewLimit);
      visibleTrials.forEach((pt, index) => {
        const row = makeRowBtn("lab", uSpan(trialName(pt)), pt.review?.verdict_ru || pt.status, `${pt.review?.total_cases || 0} дн.`, () => openTrialDetailSheet(pt));
        if (index === previewLimit) row.id = "pastTrialsFirstExtra";
        candSection.appendChild(row);
      });
      if (pastTrials.length > previewLimit) {
        candSection.appendChild(
          el("button", {
            type: "button",
            id: "pastTrialsToggle",
            className: "module-text",
            "aria-expanded": state.pastTrialsExpanded,
            onClick: () => {
              state.pastTrialsExpanded = !state.pastTrialsExpanded;
              renderLab();
              document.getElementById(state.pastTrialsExpanded ? "pastTrialsFirstExtra" : "pastTrialsToggle")?.focus();
            },
          }, state.pastTrialsExpanded ? "Свернуть" : ["Ещё", ` ${pastTrials.length - previewLimit}`])
        );
      }
    }
    const recentObs=state.todayData?.probe?.recent_observations||[];
    const catalog=getTagCatalog();
    candSection.appendChild(makeFold(I18N.t("Из своего дня"),"",[
      makeRowBtn("timeline", "Сцепка дня", "Перейти к разбору совпадений", "", () => { state.timelineMode = "day"; switchTab("timeline"); }),
      ...recentObs.slice(0, 2).map((o) =>
        makeRowBtn("pen", isCustomTag(o.tag) ? uSpan(catalog[o.tag] || o.tag) : (catalog[o.tag] || o.tag), "Сформулировать вопрос гипотезы", "", () =>
          openTrialDraftSheet({
            sourceLabel: `Моя отметка · ${formatShortDateRu(o.date)}`,
            question: `Как меняется моя энергия после события «${catalog[o.tag] || o.tag}»?`,
            planned_action: `Отмечать «${catalog[o.tag] || o.tag}» и энергию через 30–60 мин`,
          })
        )
      )
    ]));
    if (topics.length) {
      side.appendChild(labButton("+ Своя гипотеза",()=>openTrialDraftSheet({}),"choice-btn"));
      host.appendChild(el("div",{className:"xl-grid xl-trials"},left,side));
    } else {
      host.appendChild(left);
    }
    host.appendChild(candSection);
  }

  const radarTitle = (item) => labPlain(item.title_ru || item.paper_title || item.title || I18N.t("Материал радара"));
  const radarProtocol = (item) => item.personal_digest?.n_of_1_protocol_ru || item.n_of_1_idea_ru || item.proposed_action_ru || item.how_to_test_ru;
  function radarTrialButton(item) {
    const linked = findTrial(item.linked_trial_id);
    if (item.linked_trial_id) {
      return el("button", { type: "button", className: "choice-btn", disabled: !linked,
        textContent: linked ? "Открыть план" : "В гипотезах", onClick: () => { if (linked) openTrialDetailSheet(linked); } });
    }
    const curated = (value) => {
      const s = labPlain(value).trim();
      return item.origin === "curated" && !item.lab_guide && s.length <= 240
        && /[.!?]$/.test(s) && !/не\s*(применим|подходит|рекоменд|имеет смысла)|невозможно|неактуальн|\.\.\.|…|\*\*|not applicable|n\/a/iu.test(s) ? s : "";
    };
    return el("button", { type: "button", className: "primary-btn", textContent: "В гипотезу",
      onClick: () => openTrialDraftSheet({
        radarItemId: item.item_id, radarItem: item,
        question: curated(item.proposed_question_ru),
        planned_action: item.personal_digest ? "" : curated(item.n_of_1_idea_ru),
      }) });
  }

  function renderLabRadarSubTab(host) {
    const d = state.labData || {};
    const allItems = d.science_radar || [];
    const rs = d.radar_status || {};

    const mobile = isMobileViewport();
    const shelves = ["new", "saved", "accepted", "reviewed", "dismissed", "all"];
    const countFor = (k) => (k === "all" ? allItems.length : allItems.filter((it) => (it.triage_status || "new") === k).length);
    const visible = allItems.filter((it) => state.radarFilter === "all" || (it.triage_status || "new") === state.radarFilter);

    const lastRun = rs.last_run || null;
    const translatedCnt = Number(rs.translated_count ?? 0);
    const pendingTransCnt = Number(rs.untranslated_count ?? 0);
    const zdrCnt = Number(rs.personal_digest_count ?? rs.personal_digests_count ?? 0);
    const errMap = (lastRun && lastRun.source_errors_count) || {};
    const errTotal = typeof errMap === "object"
      ? Object.values(errMap).reduce((acc, v) => acc + Number(v || 0), 0)
      : Number(rs.errors_last_run || 0);
    const lastRunStatus = (lastRun && lastRun.status) || rs.last_status || "";
    const lastRunAt = (lastRun && lastRun.finished_at) || rs.last_run_at || null;
    const addedCount = lastRun ? Number(lastRun.inserted_new ?? 0) : Number(rs.inserted_7d ?? 0);
    const fetchedCount = lastRun ? lastRun.fetched_total : null;
    const statusLabel =
      lastRunStatus === "error"
        ? "Сбой последнего сбора"
        : lastRunStatus === "partial"
          ? "Частичный сбор"
          : lastRunAt
            ? "Сбор работает"
            : "Статус радара";

    let filterControl;
    if (mobile) {
      const sel = el(
        "select",
        {
          className: "select-input",
          "aria-label": "Показать статьи радара",
          onChange: (e) => { state.radarFilter = e.target.value; renderLab(); },
        },
        shelves.map((sk) => el("option", { value: sk, textContent: `${TRIAGE_LABELS_RU[sk]} (${countFor(sk)})` }))
      );
      sel.value = state.radarFilter;
      filterControl = el(
        "section",
        { className: "panel mob-radar-head" },
        el("div", { className: "between" }, el("h2", { textContent: "Научный радар" }), el("small", { textContent: statusLabel })),
        el("small", { textContent: `${lastRunAt ? `Обход: ${formatShortDateRu(lastRunAt)}` : (rs.schedule_ru || "Пн и чт · 09:30")} · переведено ${translatedCnt} · ошибок ${errTotal}` }),
        sel
      );
    } else {
      filterControl = el(
        "div",
        { className: "shelf-row" },
        shelves.map((sk) =>
          el("button", {
            type: "button",
            className: "choice-btn",
            "aria-pressed": state.radarFilter === sk ? "true" : "false",
            textContent: `${TRIAGE_LABELS_RU[sk]} ${countFor(sk)}`,
            onClick: () => { state.radarFilter = sk; renderLab(); },
          })
        )
      );
    }

    const left = el(
      "div",
      null,
      filterControl,
      !mobile ? el("small", { textContent: "«В гипотезу» открывает черновик. Условия можно изменить до запуска." }) : null
    );

    // Zero-LLM SQLite FTS5 unified search over verified cards, measurement passports, and radar items
    const enSearch = I18N.isEn();
    const searchInput = el("input", {
      type: "search",
      className: "text-input",
      maxLength: 240,
      value: state.radarSearchQuery || "",
      placeholder: enSearch ? "Search verified cards, passports & radar (FTS5, zero-LLM)…" : "Поиск по карточкам, паспортам и радару (FTS5, без LLM)…",
      "aria-label": enSearch ? "Search science contour" : "Поиск по научному контуру",
    });
    const searchResultsHost = el("div", { className: "radar-search-results" });
    const renderRadarSearchResults = () => {
      clear(searchResultsHost);
      const sr = state.radarSearchResult;
      if (!sr) return;
      if (sr.error) {
        searchResultsHost.appendChild(el("small", { textContent: sr.error }));
        return;
      }
      const hits = Array.isArray(sr.hits) ? sr.hits : [];
      const kindLabels = enSearch
        ? { evidence_finding: "Finding", evidence_source: "Source", measurement_passport: "Measurement passport", science_radar: "Radar" }
        : { evidence_finding: "Находка", evidence_source: "Источник", measurement_passport: "Паспорт метрики", science_radar: "Радар" };
      const er = sr.epistemic_route;
      if (er && typeof er === "object") {
        searchResultsHost.appendChild(el("small", {
          textContent: er.route
            ? (enSearch ? `Route: ${er.route}` : `Маршрут запроса: ${er.route}`) + (er.personal_data_status === "passport_blocked" ? (enSearch ? " · passport blocked" : " · блок по паспорту метрики") : "")
            : "",
        }));
      }
      if (sr.abstain_recommended) {
        searchResultsHost.appendChild(el("small", {
          textContent: enSearch
            ? "Honest abstention: insufficient applicable local evidence, or query concerns a forecast/personal measurement."
            : "Честный отказ: недостаточно применимых локальных доказательств или запрос относится к прогнозу/личному замеру",
        }));
      }
      if (!hits.length) {
        searchResultsHost.appendChild(el("small", { textContent: enSearch ? "No matching local cards or radar papers." : "По запросу локальных карточек и статей радара не найдено." }));
        return;
      }
      if (sr.disclaimer) {
        searchResultsHost.appendChild(el("small", { textContent: sr.disclaimer }));
      }
      hits.forEach((hit) => {
        const badgeVerify = hit.answer_verified === true
          ? (enSearch ? "Verified" : "Проверено")
          : (enSearch ? "Candidate · answer_verified: false" : "Кандидат · answer_verified: false");
        const metaRow = el(
          "div",
          { className: "radar-search-meta" },
          el("span", { className: "radar-search-badge", textContent: kindLabels[hit.source_kind] || hit.source_kind || "Card" }),
          hit.evidence_level ? el("span", { className: "radar-search-badge", textContent: hit.evidence_level }) : null,
          el("span", { className: "radar-search-badge", textContent: badgeVerify })
        );
        const cardNodes = [
          metaRow,
          el("h3", null, uSpan(hit.title || hit.record_id || "")),
          hit.snippet_excerpt ? el("p", null, uSpan(hit.snippet_excerpt)) : null,
          hit.title_alt ? el("small", null, uSpan((enSearch ? "Design / limitations: " : "Дизайн и ограничения: ") + hit.title_alt)) : null,
        ];
        if (hit.url && /^https?:\/\//i.test(String(hit.url))) {
          cardNodes.push(
            el("a", {
              className: "link-btn is-accent",
              href: String(hit.url),
              target: "_blank",
              rel: "noopener noreferrer",
              textContent: enSearch ? "Open original source ↗" : "Открыть оригинал ↗",
            })
          );
        }
        searchResultsHost.appendChild(el("article", { className: "radar-search-card" }, ...cardNodes.filter(Boolean)));
      });
    };
    const runRadarSearch = async (evt) => {
      if (evt) evt.preventDefault();
      const q = searchInput.value.trim();
      state.radarSearchQuery = q;
      if (!q) {
        state.radarSearchResult = null;
        renderRadarSearchResults();
        return;
      }
      try {
        const res = await apiGet(`/api/v1/lab/search?q=${encodeURIComponent(q)}&limit=8&lang=${encodeURIComponent(I18N.getLocale())}`);
        state.radarSearchResult = res;
      } catch (err) {
        state.radarSearchResult = { error: err?.message || (enSearch ? "Search unavailable" : "Поиск недоступен") };
      }
      renderRadarSearchResults();
    };
    const searchForm = el(
      "form",
      { className: "radar-search-form", onSubmit: runRadarSearch },
      searchInput,
      el("button", { type: "submit", className: "choice-btn", textContent: enSearch ? "Search" : "Найти" }),
      state.radarSearchQuery
        ? el("button", {
            type: "button",
            className: "link-btn",
            textContent: enSearch ? "Clear" : "Сбросить",
            onClick: () => {
              state.radarSearchQuery = "";
              state.radarSearchResult = null;
              searchInput.value = "";
              renderRadarSearchResults();
            },
          })
        : null
    );
    renderRadarSearchResults();
    left.appendChild(el("section", { className: "panel radar-search-box", "aria-label": enSearch ? "Science contour search" : "Поиск по научному контуру" }, searchForm, searchResultsHost));

    if (!visible.length) {
      left.appendChild(
        el(
          "div",
          { className: "panel" },
          el("h3", { textContent: "Здесь пока пусто" }),
          el("p", { textContent: "Выберите другую полку или посмотрите все материалы радара." }),
          el("button", { type: "button", className: "link-btn is-accent", textContent: "Показать все материалы", onClick: () => { state.radarFilter = "all"; renderLab(); } })
        )
      );
    } else {
      visible.forEach((item) => {
        const trSt = item.triage_status || "new";
        const transSt = item.translation_status || "pending";
        const isTranslated = transSt === "translated_curated" || transSt === "translated_local" || transSt === "translated";
        const pd = item.personal_digest;
        const pdText = pd ? (pd.in_your_context_ru || pd.personal_context_ru || pd.how_to_apply_ru || pd.summary_ru || "") : "";
        const hasDigest = Boolean(pdText);
        const transBadge = hasDigest
          ? "Выжимка готова"
          : isTranslated
            ? "Перевод готов"
            : transSt === "error"
              ? "Ошибка перевода"
              : "Перевода пока нет";

        const metaBits = [
          item.source_db_ru || item.source_db || "Научный радар",
          item.published_year || (item.published_date ? String(item.published_date).slice(0, 4) : ""),
          item.evidence_badge_ru || item.evidence_level || "C2",
          item.lab_guide ? "Коротко о теме" : transBadge,
        ].filter(Boolean);

        const card = el(
          "article",
          { className: "panel radar-clip" },
          el("small", { textContent: labPlain(metaBits.join(" · ")) }),
          el("h2", null, uSpan(labPlain(item.lab_guide?.title) || radarTitle(item))),
          guideCopy(item.lab_guide) || labCopy(item.summary_ru || item.takeaway_ru || item.abstract_snippet || I18N.t("Перевода пока нет"))
        );

        if (radarProtocol(item) && !item.lab_guide && !/^Неприменимо/i.test(radarProtocol(item))) {
          card.appendChild(makeFold(I18N.t("Что можно проверить"),"",[labCopy(radarProtocol(item))]));
        }
        if (pdText && !item.lab_guide) {
          card.appendChild(
            el(
              "div",
              { className: "context-box" },
              el("b", { textContent: "В моём контексте" }),
              labCopy(pdText)
            )
          );
        }

        card.appendChild(
          el("button", { type: "button", className: "link-btn is-accent", onClick: () => openRadarArticleSheet(item) }, "Метод, ограничения и оригинал", makeIcon("right", 15))
        );

        if (item.linked_trial_id) {
          card.appendChild(radarTrialButton(item));
          left.appendChild(card);
          return;
        }
        const triageAction = async (status) => {
          try {
            await apiPost("/api/v1/actions/radar-triage", { item_id: item.item_id, status });
            notify(status === "saved" ? I18N.t("Материал отложен") : status === "reviewed" ? "Отмечено прочитанным" : "Перенесено в отбракованные");
            await loadLab();
          } catch (err) {
            showLabFeedback(`Ошибка триажа: ${err.message}`, true);
          }
        };

        card.appendChild(
          el(
            "div",
            { className: "triage-grid" },
            radarTrialButton(item),
            el("button", { type: "button", className: "choice-btn", "aria-pressed": trSt === "saved" ? "true" : "false", textContent: I18N.t("Отложить"), onClick: () => triageAction("saved") }),
            el("button", { type: "button", className: "choice-btn", "aria-pressed": trSt === "reviewed" ? "true" : "false", textContent: "Ознакомился", onClick: () => triageAction("reviewed") }),
            el("button", { type: "button", className: "choice-btn", "aria-pressed": trSt === "dismissed" ? "true" : "false", textContent: "Отбраковать", onClick: () => triageAction("dismissed") })
          )
        );
        left.appendChild(card);
      });
    }

    // Right sidebar: LIVE Radar telemetry status panel (separate editorial cards vs SQLite feed)
    const curatedCnt = allItems.filter((it) => it.origin === "curated" || it.source_db === "curated_yamir").length;
    const dbTotalCnt = Number(rs.total_live_items ?? Math.max(0, allItems.length - curatedCnt));
    const telemetryRows = [
      makePairRow("Последний запуск", lastRunAt ? formatShortDateRu(lastRunAt) : "Нет данных"),
      makePairRow("Редакторских карточек", String(curatedCnt)),
      makePairRow("Лента базы (SQLite)", String(dbTotalCnt)),
      makePairRow("Ошибок источников", String(errTotal)),
      makePairRow("Переведено (БД)", `${translatedCnt} / ${dbTotalCnt}`),
      makePairRow("Ожидает перевода (Mac)", String(pendingTransCnt)),
      makePairRow("Персональных выжимок ZDR", String(zdrCnt)),
      rs.next_scheduled_ru ? makePairRow("Следующий обход", rs.next_scheduled_ru) : null,
      el("div", { className: "form-actions" },
        el("button", { type: "button", className: "link-btn is-accent", onClick: () => loadLab() }, makeIcon("receiver", 15), "Обновить статус")
      ),
    ].filter(Boolean);

    const aside = mobile
      ? el("aside", { className: "panel" }, makeFold("Статус и телеметрия радара", `${addedCount} добавлено · ${errTotal} ошибок`, telemetryRows, false))
      : el(
          "aside",
          { className: "panel" },
          el("div", { className: "between" }, el("h2", { textContent: statusLabel }), makeIcon("receiver", 19)),
          el("small", { textContent: rs.schedule_ru || "Пн и чт · 09:30 мск" }),
          el(
            "div",
            { className: "big-counter" },
            el("strong", { textContent: String(addedCount) }),
            el("span", null, "добавлено", el("small", { textContent: fetchedCount != null ? `из ${fetchedCount} найденных` : (I18N.isEn() ? `in 7d · editorial ${curatedCnt} · DB ${dbTotalCnt}` : `за 7 дней · ред. ${curatedCnt} · БД ${dbTotalCnt}`) }))
          ),
          ...telemetryRows
        );

    host.appendChild(el("div", { className: "xl-grid xl-radar" }, left, aside));
  }

  /* ==================== SENSORLAB HARDWARE STUDIO (PERSISTENT HOST) ==================== */

  const slState = {
    mounted: false,
    mode: "local_sim",
    running: false,
    connecting: false,
    pollTimer: null,
    pollIntervalMs: 1000,
    pollInFlight: false,
    simTimer: null,
    simTick: 0,
    simWindows: [],
    startedAtMs: 0,
    startedIso: null,
    activePhase: null,
    bleDevice: null,
    bleChar: null,
    bleSubjectiveBefore: undefined,
    hrSamples: [],
    rrIntervalsMs: [],
    contacts: { AF7: null, AF8: null, TP9: null, TP10: null },
    contactsSig: "",
    bands: { Theta: 0, Alpha: 0, Beta: 0, Gamma: 0 },
    selectedChannel: "AF7",
    waveStrips: { TP9: [], AF7: [], AF8: [], TP10: [] },
    lastWaveKey: null,
    spectrumBins: { TP9: null, AF7: null, AF8: null, TP10: null },
    spectrumDisplay: new Array(80).fill(0),
    signalSource: "idle", // "idle" | "buffering" | "live" | "demo"
    sessionMarkers: [],
    activeTrialId: "",
    sessionBinding: null, // null = idle; { trial: null } = session without a hypothesis
    activeTimerId: null,
    sessionTimerFireAtMs: 0,
    sessionTimerTick: null,
    audioMode: "voice_and_chime",
    audioCtx: null,
    musePresetPref: "auto",
    museLedEnabled: true,
    liveLedEnabled: true,
    museLedOverride: null, // null = auto per template, true/false = explicit manual override
    templateSyncLockUntilMs: 0,
    activePreset: "p1041",
    batteryPct: null,
    lowBatteryGuard: false,
    iosConnected: false,
    powerBenchRunning: false,
    powerBenchmarks: [],
    powerBenchSig: "",
    diskFlushesCount: 0,
  };

  const SL_CHANNELS_CANON = ["TP9", "AF7", "AF8", "TP10"];
  const SL_ELECTRODES_V3 = [
    { id: "AF7", canonIdx: 1, x: 55, y: 50, base: 33, shape: "circle", hint: "Лоб Л" },
    { id: "AF8", canonIdx: 2, x: 131, y: 50, base: 81, shape: "diamond", hint: "Лоб П" },
    { id: "TP9", canonIdx: 0, x: 28, y: 136, base: 129, shape: "square", hint: "Слева" },
    { id: "TP10", canonIdx: 3, x: 158, y: 136, base: 177, shape: "triangle", hint: "Справа" },
  ];
  const SL_WAVE_STRIP_LEN = 192; // ~3.0 s rolling strip at 64 Hz decimated
  const SL_SPEC_BINS = 80; // 0.5..40.0 Hz at 0.5 Hz resolution

  function getActiveTrialsForSensorLab() {
    const fromLab = (state.labData && Array.isArray(state.labData.trials))
      ? state.labData.trials.filter((t) => t.status === "active")
      : [];
    const fromToday = (state.todayData && Array.isArray(state.todayData.active_trials))
      ? state.todayData.active_trials
      : [];
    const list = fromLab.length ? fromLab : fromToday;
    return list.filter((t) => !isRadarIdea(t)).sort((a, b) => Number(Boolean(b.muse_relevant)) - Number(Boolean(a.muse_relevant)));
  }

  function getSelectedSensorTrial() {
    if (slState.sessionBinding) return slState.sessionBinding.trial;
    if (!slState.activeTrialId) return null;
    return getActiveTrialsForSensorLab().find((t) => t.trial_id === slState.activeTrialId) || null;
  }

  function updateSensorSessionTimerBadge() {
    const badgeHost = document.getElementById("slTrialTimerBadge");
    if (!badgeHost) return;
    clear(badgeHost);
    if (!slState.activeTimerId || !slState.sessionTimerFireAtMs) {
      badgeHost.classList.add("is-hidden");
      return;
    }
    const remSec = Math.max(0, Math.round((slState.sessionTimerFireAtMs - Date.now()) / 1000));
    badgeHost.classList.remove("is-hidden");
    const txt = remSec > 0
      ? `Пуш-напоминание через ${formatMmSs(remSec)}`
      : "Время шага по гипотезе!";
    badgeHost.appendChild(el("span", { className: "chip-pill is-brand", textContent: txt }));
    if (remSec > 0) {
      badgeHost.appendChild(
        el("button", {
          type: "button",
          className: "link-btn is-dim",
          textContent: "Отменить",
          onClick: async () => {
            const tid = slState.activeTimerId;
            clearInterval(slState.sessionTimerTick);
            slState.sessionTimerTick = null;
            slState.activeTimerId = null;
            slState.sessionTimerFireAtMs = 0;
            updateSensorSessionTimerBadge();
            try {
              await cancelHypothesisTimer(tid);
            } catch (_) {
              /* ignore */
            }
          },
        })
      );
    }
  }

  function renderSensorLabHypothesisBox() {
    const host = document.getElementById("slHypothesisHost");
    if (!host) return;
    const binding = slState.sessionBinding;
    const previousDelay = document.getElementById("slTrialPushDelay") || binding?.delay;
    const previousChecked = document.getElementById("slTrialPushToggle")?.checked ?? binding?.reminder;
    if (binding) {
      binding.refreshOnUnlock = true;
      if (document.getElementById("slTrialSelect")?.value === (binding.trial?.trial_id || "")) return;
    }
    clear(host);
    const activeTrials = binding ? [binding.trial].filter(Boolean) : getActiveTrialsForSensorLab();
    const selected = binding ? binding.trial : activeTrials.find((t) => t.trial_id === slState.activeTrialId);
    slState.activeTrialId = selected?.trial_id || "";
    if (!binding && !activeTrials.length) {
      host.classList.add("is-hidden");
      return;
    }
    host.classList.remove("is-hidden");

    const trialSel = el(
      "select",
      {
        id: "slTrialSelect",
        className: "select-input",
        disabled: Boolean(binding),
        "aria-label": "Гипотеза в сеансе",
        onChange: (e) => {
          if (slState.sessionBinding) {
            e.target.value = slState.sessionBinding.trial?.trial_id || "";
            return;
          }
          slState.activeTrialId = e.target.value;
          renderSensorLabHypothesisBox();
          syncSensorPhaseUI();
        },
      },
      el("option", { value: "", textContent: "Без привязки к гипотезе" }),
      activeTrials.map((tr) =>
        el("option", {
          value: tr.trial_id,
          "data-user-text": "1",
          textContent: trialName(tr),
        })
      )
    );
    trialSel.value = slState.activeTrialId || "";

    const box = el(
      "div",
      { className: "sl-hyp-box" },
      el("div", { className: "between" }, el("b", { textContent: "Гипотеза в сеансе" }), selected && selected.muse_relevant ? el("span", { id: "slMuseTrialHint", className: "chip-pill is-brand", textContent: "Рекомендовано для Muse" }) : null),
      trialSel
    );

    if (selected) {
      const stepMin = Number(selected.action_delay_min);
      const hasStep = Number.isInteger(stepMin) && stepMin >= 5 && stepMin <= 240;
      const breakMin = typeof selected.session_break_min === "boolean" ? NaN : Number(selected.session_break_min);
      const delays = new Set([15, 20, 25, 30, 45, 60, 90, 120]);
      if (hasStep) delays.add(stepMin);
      if (Number.isInteger(breakMin) && breakMin >= 1 && breakMin <= 180) delays.add(breakMin);
      const preset = selected.session_break_min == null ? stepMin : breakMin;
      const defaultDelay = (selected.session_break_min == null ? hasStep : Number.isInteger(breakMin) && breakMin >= 1 && breakMin <= 180) && delays.has(preset) ? String(preset) : "";

      // Arming refreshes the lab. Keep the choice only for the same trial and settings.
      const delayKey = `${selected.trial_id}:${preset}:${stepMin}`;
      const keepChoice = previousDelay?.dataset.delayKey === delayKey;
      const hint = labPlain(selected.lab_guide?.decision || selected.prompt_action_short_ru || selected.planned_action || selected.question);
      box.appendChild(el("small", { className: "sl-hyp-hint", "data-user-text": "1", textContent: hint }));
      if (hasStep && stepMin !== preset) {
        box.appendChild(el("small", { className: "sl-hyp-hint", textContent: `Таймер шага (через сколько напомнить) · ${stepMin} мин` }));
      }

      const pushToggle = el("input", {
        id: "slTrialPushToggle",
        type: "checkbox",
        checked: keepChoice ? previousChecked : Boolean(defaultDelay && (selected.muse_relevant || selected.action_delay_min)),
      });
      const delaySel = el(
        "select",
        { id: "slTrialPushDelay", className: "select-input sl-delay-select", "data-delay-key": delayKey, "aria-label": "Перерыв · Через сколько напомнить" },
        !defaultDelay ? el("option", { value: "", disabled: true, textContent: "Выбрать" }) : null,
        [...delays].sort((a, b) => a - b).map((m) => el("option", { value: String(m), textContent: `через ${m} мин` }))
      );
      delaySel.value = keepChoice ? previousDelay.value : defaultDelay;

      box.appendChild(
        el(
          "div",
          { className: "sl-hyp-push-row" },
          el("label", { className: "sl-check-label" }, pushToggle, "Перерыв · Пуш-напоминание во время сеанса"),
          delaySel
        )
      );
    }

    const timerBadge = el("div", { id: "slTrialTimerBadge", className: "sl-timer-badge is-hidden" });
    box.appendChild(timerBadge);
    host.appendChild(box);
    syncSensorTrialLabels();
    updateSensorSessionTimerBadge();
  }

  function syncSensorTrialLabels() {
    const muse = isPhysicalMuse();
    document.getElementById("slMuseTrialHint")?.classList.toggle("is-hidden", !muse);
    const sel = document.getElementById("slTrialSelect");
    if (!sel) return;
    const available = slState.sessionBinding ? [slState.sessionBinding.trial].filter(Boolean) : getActiveTrialsForSensorLab();
    available.forEach((tr, i) => {
      if (tr.muse_relevant && sel.children[i + 1]) {
        sel.children[i + 1].textContent = (muse ? "★ Muse · " : "") + trialName(tr);
      }
    });
  }

  async function armSensorLabSessionTimerIfNeeded(selectedTrial) {
    if (!selectedTrial || slState.mode === "local_sim") return;
    const toggle = document.getElementById("slTrialPushToggle");
    if (!toggle || !toggle.checked) return;
    const delayMin = Number(document.getElementById("slTrialPushDelay")?.value);
    if (!Number.isInteger(delayMin) || delayMin < 1 || delayMin > 240) {
      notify("Перерыв · Без напоминания");
      return;
    }
    try {
      const owner = slState.sessionBinding;
      const timer = await armHypothesisTimer(selectedTrial, delayMin, "session_break");
      if (timer?.timer_id && (owner !== slState.sessionBinding || owner?.stopping)) {
        await cancelHypothesisTimer(timer.timer_id, true);
        return;
      }
      if (timer && timer.timer_id) {
        slState.activeTimerId = timer.timer_id;
        const parsedMs = timer.fire_at_utc ? new Date(timer.fire_at_utc).getTime() : Date.now() + delayMin * 60000;
        slState.sessionTimerFireAtMs = Number.isFinite(parsedMs) ? parsedMs : Date.now() + delayMin * 60000;
        clearInterval(slState.sessionTimerTick);
        slState.sessionTimerTick = setInterval(updateSensorSessionTimerBadge, 1000);
        updateSensorSessionTimerBadge();
      }
    } catch (err) {
      notify(`Не удалось поставить пуш-таймер сеанса: ${err.message}`);
    }
  }

  function playSensorTone(freqHz, offsetSec, durSec) {
    if (slState.audioMode === "off") return;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    try {
      if (!slState.audioCtx) slState.audioCtx = new AC();
      if (slState.audioCtx.state === "suspended") slState.audioCtx.resume().catch(() => {});
      const t0 = slState.audioCtx.currentTime + offsetSec;
      const osc = slState.audioCtx.createOscillator();
      const gain = slState.audioCtx.createGain();
      osc.frequency.setValueAtTime(freqHz, t0);
      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.exponentialRampToValueAtTime(0.14, t0 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + durSec);
      osc.connect(gain);
      gain.connect(slState.audioCtx.destination);
      osc.start(t0);
      osc.stop(t0 + durSec + 0.03);
    } catch (_) {
      /* ignore */
    }
  }

  function isSensorMuseMode(mode) {
    return mode === "mac_muse" || mode === "ios:muse_athena" || mode === "local_sim";
  }

  function isPhysicalMuse() {
    return isSensorMuseMode(slState.mode) && slState.mode !== "local_sim";
  }

  function createElectrodeShapeEl(shape, x, y) {
    const markerG = svgEl("g", { transform: `translate(${x} ${y})`, fill: "var(--series)" });
    if (shape === "circle") markerG.appendChild(svgEl("circle", { r: 5.5 }));
    else if (shape === "diamond") markerG.appendChild(svgEl("path", { d: "M0 -7L7 0 0 7 -7 0Z" }));
    else if (shape === "square") markerG.appendChild(svgEl("rect", { x: -5.5, y: -5.5, width: 11, height: 11, rx: 1.5 }));
    else markerG.appendChild(svgEl("path", { d: "M0 -7L7 5.5H-7Z" }));
    return markerG;
  }

  function buildMuseHeadDiagramSvg(contactsMap, mode = "desktop") {
    const isDesktop = mode === "desktop";
    const svg = svgEl("svg", {
      id: isDesktop ? "slMuseHeadSvg" : "slMuseMobileWavesSvg",
      className: isDesktop ? "eeg-svg eeg-svg-wide" : "eeg-svg eeg-svg-mobile",
      viewBox: isDesktop ? "0 0 530 219" : "174 4 354 211",
      role: "img",
      "aria-label": slState.mode === "local_sim" ? "Симулятор ритмов (демо)" : "Схема четырёх контактов Muse S Athena и живые волны ЭЭГ (AF7, AF8, TP9, TP10)",
      fill: "none",
    });

    const gridG = svgEl("g", { stroke: "var(--stroke)" });
    if (isDesktop) {
      gridG.appendChild(svgEl("ellipse", { cx: 93, cy: 106, rx: 70, ry: 81 }));
      gridG.appendChild(svgEl("path", { d: "M75 27L93 12l18 15M23 90q-21-9-9 24t12 12M163 90q21-9 9 24t-12 12M93 25v163M23 106h140", "stroke-dasharray": "4 4" }));
      gridG.appendChild(svgEl("ellipse", { cx: 93, cy: 106, rx: 53, ry: 60 }));
    }
    for (let i = 0; i < 11; i++) {
      gridG.appendChild(svgEl("path", { d: `M${(246 + 27.3 * i).toFixed(1)} 13v190`, opacity: "0.42" }));
    }
    svg.appendChild(gridG);

    SL_ELECTRODES_V3.forEach((e) => {
      const status = contactsMap ? contactsMap[e.id] : null; // true=good, false=bad, null=idle
      const isSelected = slState.selectedChannel === e.id;
      const g = svgEl("g", {
        "data-series": e.id,
        className: isSelected ? "sl-ch-group is-selected" : "sl-ch-group",
        tabIndex: 0,
        role: "button",
        "aria-label": `Канал ${e.id} · показать в спектре`,
        onClick: () => selectSensorSpectrumChannel(e.id),
        onKeydown: (ev) => {
          if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            selectSensorSpectrumChannel(e.id);
          }
        },
      });
      const title = svgEl("title");
      title.textContent = `${e.id} · ${status === true ? "Контакт есть" : status === false ? "Поправьте контакт" : "Не подключён"}`;
      g.appendChild(title);

      if (isDesktop) {
        if (status === false) {
          g.appendChild(svgEl("circle", { cx: e.x, cy: e.y, r: 19, stroke: "var(--series)", "stroke-dasharray": "4 3", "stroke-width": "2.4" }));
        } else if (isSelected) {
          g.appendChild(svgEl("circle", { cx: e.x, cy: e.y, r: 17.5, stroke: "var(--series)", opacity: "0.55", "stroke-width": "1.5" }));
        }
        g.appendChild(svgEl("circle", { cx: e.x, cy: e.y, r: 14, fill: "var(--series)", opacity: status === true ? "0.24" : "0.12" }));
        g.appendChild(createElectrodeShapeEl(e.shape, e.x, e.y));
      }

      g.appendChild(createElectrodeShapeEl(e.shape, 184, e.base));
      const lbl = svgEl("text", {
        x: 197,
        y: e.base + 5,
        fill: "var(--series)",
        "font-size": "14.5",
        "font-weight": isSelected ? "700" : "570",
      });
      lbl.textContent = e.id;
      g.appendChild(lbl);

      const wavePath = svgEl("path", {
        id: `slWavePath_${mode}_${e.id}`,
        className: "sl-wave-path is-idle",
        d: `M246 ${e.base}H520`,
        stroke: "var(--series)",
        "stroke-width": "1.75",
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
      });
      g.appendChild(wavePath);
      svg.appendChild(g);
    });
    return svg;
  }

  function renderSensorWavePaths() {
    const xStart = 246;
    const xSpan = 274;
    SL_ELECTRODES_V3.forEach((e) => {
      const strip = slState.waveStrips[e.id] || [];
      let d = `M${xStart} ${e.base}H${xStart + xSpan}`;
      let idle = true;
      if (strip.length >= 2) {
        idle = false;
        const stepX = xSpan / Math.max(1, strip.length - 1);
        const parts = new Array(strip.length);
        for (let i = 0; i < strip.length; i++) {
          const val = Number.isFinite(strip[i]) ? strip[i] : 0;
          const dy = Math.max(-20, Math.min(20, (val / 75) * 18.5));
          const x = (xStart + i * stepX).toFixed(1);
          const y = (e.base - dy).toFixed(1);
          parts[i] = `${i === 0 ? "M" : "L"}${x} ${y}`;
        }
        d = parts.join("");
      }
      ["desktop", "mobile"].forEach((m) => {
        const pathEl = document.getElementById(`slWavePath_${m}_${e.id}`);
        if (!pathEl) return;
        pathEl.setAttribute("d", d);
        pathEl.classList.toggle("is-idle", idle);
      });
    });

    const cap = document.getElementById("slWaveCaption");
    if (cap) {
      if (slState.signalSource === "live") {
        cap.textContent = "Живые волны ЭЭГ (256 Гц) · нажмите на канал, чтобы переключить спектр ниже.";
      } else if (slState.signalSource === "demo") {
        cap.textContent = "Демо-сигнал (симуляция ритмов · в боевую базу не записывается).";
      } else if (slState.signalSource === "buffering") {
        cap.textContent = "Прибор подключён · набираю буфер ЭЭГ (1–2 с)…";
      } else {
        cap.textContent = slState.mode === "local_sim" ? "" : "Подключите Muse S Athena, чтобы увидеть живые волны ЭЭГ по 4 каналам.";
      }
    }
  }

  function pushSensorWaveforms(rawWaveforms, hopSamples, frameKey, sourceMode) {
    if (!Array.isArray(rawWaveforms) || rawWaveforms.length < 4) return;
    slState.signalSource = sourceMode || "live";
    if (frameKey != null && frameKey === slState.lastWaveKey) {
      renderSensorWavePaths();
      return;
    }
    slState.lastWaveKey = frameKey;

    for (let ch = 0; ch < 4; ch++) {
      const chName = SL_CHANNELS_CANON[ch];
      const src = rawWaveforms[ch];
      if (!Array.isArray(src) || src.length === 0) continue;
      const strip = slState.waveStrips[chName];
      const hop = strip.length === 0
        ? Math.min(src.length, 64)
        : Math.max(4, Math.min(src.length, Number(hopSamples) || 16));
      const tail = src.slice(-hop);
      for (let i = 0; i < tail.length; i++) {
        const cur = Number.isFinite(Number(tail[i])) ? Number(tail[i]) : 0;
        const prev = i > 0 && Number.isFinite(Number(tail[i - 1])) ? Number(tail[i - 1]) : cur;
        const next = i < tail.length - 1 && Number.isFinite(Number(tail[i + 1])) ? Number(tail[i + 1]) : cur;
        const smoothed = (prev + 2 * cur + next) / 4;
        const compressed = Math.tanh(smoothed / 75) * 75;
        strip.push(compressed);
      }
      if (strip.length > SL_WAVE_STRIP_LEN) {
        strip.splice(0, strip.length - SL_WAVE_STRIP_LEN);
      }
    }
    renderSensorWavePaths();
  }

  function buildSensorSpectrumBlock() {
    const chButtons = SL_ELECTRODES_V3.map((e) =>
      el("button", {
        type: "button",
        id: `slSpecChBtn_${e.id}`,
        className: "sl-ch-pill",
        "data-series": e.id,
        "aria-pressed": e.id === slState.selectedChannel ? "true" : "false",
        textContent: e.id,
        onClick: () => selectSensorSpectrumChannel(e.id),
      })
    );

    const specSvg = svgEl("svg", {
      id: "slSpectrumSvg",
      className: "sl-spectrum-svg",
      viewBox: "0 0 490 86",
      "data-series": slState.selectedChannel,
      role: "img",
      "aria-label": "Спектр ЭЭГ от 0 до 40 герц",
      fill: "none",
    });
    specSvg.appendChild(svgEl("line", { x1: 4, y1: 82, x2: 486, y2: 82, className: "sl-spec-base" }));
    for (let i = 0; i < SL_SPEC_BINS; i++) {
      const x = (5 + i * 6.08).toFixed(1);
      // 8.0 .. 13.0 Hz -> bins 15..25 (0-indexed, where bin i is (i+1)*0.5 Hz)
      const isAlpha = i >= 15 && i <= 25;
      specSvg.appendChild(
        svgEl("path", {
          id: `slSpecBin${i}`,
          className: isAlpha ? "sl-spec-bar is-alpha" : "sl-spec-bar",
          d: `M${x} 82v0`,
        })
      );
    }

    const axis = el(
      "small",
      { className: "sl-spec-axis" },
      el("span", { textContent: "0" }),
      el("span", { textContent: "10" }),
      el("span", { textContent: "20" }),
      el("span", { textContent: "30" }),
      el("span", { textContent: "40 Гц" })
    );

    return el(
      "div",
      { id: "slSpectrumBlock", className: "sl-spectrum-block" },
      el(
        "div",
        { className: "between sl-spectrum-head" },
        el("div", { className: "sl-spectrum-title-row" }, el("b", { textContent: "Спектр" }), el("div", { className: "sl-ch-pills", role: "group", "aria-label": "Канал спектра" }, chButtons)),
        el("small", { id: "slSpectrumMeta", textContent: `${slState.selectedChannel} · условная мощность` })
      ),
      specSvg,
      axis,
      el("small", { id: "slSpectrumCaption", className: "sl-signal-caption", textContent: "Спектр 0–40 Гц появится после подключения Muse S Athena." })
    );
  }

  function renderSensorSpectrumSvg(snapImmediate = false) {
    const ch = slState.selectedChannel;
    const rawBins = slState.spectrumBins[ch];
    const hasBins = Array.isArray(rawBins) && rawBins.length >= SL_SPEC_BINS;
    const svg = document.getElementById("slSpectrumSvg");
    if (svg) svg.setAttribute("data-series", ch);

    SL_ELECTRODES_V3.forEach((e) => {
      const btn = document.getElementById(`slSpecChBtn_${e.id}`);
      if (btn) btn.setAttribute("aria-pressed", e.id === ch ? "true" : "false");
    });

    const alpha = snapImmediate ? 1.0 : 0.42;
    for (let i = 0; i < SL_SPEC_BINS; i++) {
      const target = hasBins ? Math.max(0, Math.min(100, Number(rawBins[i]) || 0)) : 0;
      const next = hasBins ? (alpha * target + (1 - alpha) * slState.spectrumDisplay[i]) : 0;
      slState.spectrumDisplay[i] = Number.isFinite(next) ? next : 0;
      const bar = document.getElementById(`slSpecBin${i}`);
      if (bar) {
        const x = (5 + i * 6.08).toFixed(1);
        const h = slState.spectrumDisplay[i] > 0.5 ? Math.max(2.0, (slState.spectrumDisplay[i] / 100) * 76) : 0;
        bar.setAttribute("d", `M${x} 82v-${h.toFixed(1)}`);
      }
    }

    const meta = document.getElementById("slSpectrumMeta");
    if (meta) {
      meta.textContent = slState.signalSource === "demo"
        ? `${ch} · демо-спектр`
        : `${ch} · условная мощность`;
    }
    const cap = document.getElementById("slSpectrumCaption");
    if (cap) {
      if (slState.signalSource === "live" && hasBins) {
        cap.textContent = "Живой FFT 1–40 Гц (шаг 0,5 Гц · ярче выделен Alpha 8–13 Гц).";
      } else if (slState.signalSource === "live" && !hasBins) {
        cap.textContent = "Волны активны · для живого спектра 0–40 Гц перезапустите Mac мост NeuroLab.";
      } else if (slState.signalSource === "demo" && hasBins) {
        cap.textContent = "Демо-спектр 0–40 Гц (синтетика · ярче выделен Alpha 8–13 Гц).";
      } else if (slState.signalSource === "buffering") {
        cap.textContent = "Набираю окно 2 с (512 отсчётов) для расчёта FFT…";
      } else {
        cap.textContent = slState.mode === "local_sim" ? "" : "Спектр 0–40 Гц появится после подключения Muse S Athena.";
      }
    }
  }

  function updateSensorSpectrum(spectrumBinsMap, sourceMode) {
    if (sourceMode) slState.signalSource = sourceMode;
    if (spectrumBinsMap && typeof spectrumBinsMap === "object") {
      SL_CHANNELS_CANON.forEach((ch) => {
        const arr = spectrumBinsMap[ch];
        if (Array.isArray(arr) && arr.length >= SL_SPEC_BINS) {
          slState.spectrumBins[ch] = arr;
        }
      });
    }
    renderSensorSpectrumSvg(false);
  }

  function selectSensorSpectrumChannel(ch) {
    if (!SL_CHANNELS_CANON.includes(ch) || ch === slState.selectedChannel) return;
    slState.selectedChannel = ch;
    slState.contactsSig = "";
    updateSensorContacts(slState.contacts);
    renderSensorSpectrumSvg(true);
  }

  function resetSensorSignalVisuals(sourceMode = "idle") {
    slState.signalSource = sourceMode;
    slState.lastWaveKey = null;
    SL_CHANNELS_CANON.forEach((ch) => {
      slState.waveStrips[ch] = [];
      slState.spectrumBins[ch] = null;
    });
    slState.spectrumDisplay.fill(0);
    renderSensorWavePaths();
    renderSensorSpectrumSvg(true);
    if (sourceMode === "idle") {
      ["Theta", "Alpha", "Beta", "Gamma"].forEach((name) => {
        slState.bands[name] = 0;
        const rect = document.getElementById(`slBandRect${name}`);
        const val = document.getElementById(`slBandVal${name}`);
        if (rect) rect.setAttribute("width", "0");
        if (val) val.textContent = "—";
      });
    }
  }

  const OVERNIGHT_LOW_BATTERY_PCT = 50;

  const MUSE_MODE_PROFILES = {
    office_focus: {
      titleRu: "Рабочий фокус",
      preset: "p1041",
      led: true,
      silentStart: false,
      toneHz: 528,
      autoSummaryRu: "Полный fNIRS (16ch) · LED вкл · короткий сигнал",
    },
    dmn_incubation: {
      titleRu: "Инкубация / Раздумье",
      preset: "p1041",
      led: false,
      silentStart: false,
      toneHz: 432,
      autoSummaryRu: "Полный fNIRS (16ch) · LED выкл · мягкий сигнал",
    },
    breath_reset: {
      titleRu: "Дыхательный сброс",
      preset: "p1035",
      led: false,
      silentStart: true,
      toneHz: 0,
      autoSummaryRu: "Экономичный + оптика · LED выкл · тихо + вибро-ритм",
    },
    evening_winddown: {
      titleRu: "Вечернее торможение",
      preset: "p1035",
      led: false,
      silentStart: true,
      toneHz: 0,
      autoSummaryRu: "Экономичный + оптика · LED выкл · полная тишина",
    },
    overnight_sleep: {
      titleRu: "Ночной сон (Muse)",
      preset: "p1035",
      led: false,
      silentStart: true,
      toneHz: 0,
      autoSummaryRu: "Экономичный + оптика (~11 ч) · LED выкл · тихо · флеш 30с",
    },
  };

  function resolveMuseAutoProfile(templateId, batteryPct) {
    const key = String(templateId || "office_focus");
    const base = MUSE_MODE_PROFILES[key] || MUSE_MODE_PROFILES.office_focus;
    const batNum = typeof batteryPct === "number" && Number.isFinite(batteryPct) ? batteryPct : null;
    const lowBat = key === "overnight_sleep" && (
      slState.running
        ? Boolean(slState.lowBatteryGuard)
        : (Boolean(slState.lowBatteryGuard) || (batNum !== null && batNum >= 0 && batNum < OVERNIGHT_LOW_BATTERY_PCT))
    );
    if (lowBat) {
      return {
        ...base,
        preset: "p1021",
        lowBatteryFallbackActive: true,
        autoSummaryRu: "Заряд < 50% → авто-страховка p1021 (без оптики) · LED выкл · тихо · флеш 30с",
      };
    }
    return { ...base, lowBatteryFallbackActive: false };
  }

  function defaultLedForTemplate(templateId) {
    return resolveMuseAutoProfile(templateId, slState.batteryPct).led;
  }

  function resolveEffectiveMusePreset(templateId, pref, batteryPct) {
    if (pref === "p1041" || pref === "p1035" || pref === "p1021") return pref;
    const bat = batteryPct !== undefined ? batteryPct : slState.batteryPct;
    return resolveMuseAutoProfile(templateId, bat).preset;
  }

  function formatMicroAmpsRu(ua) {
    const n = Number(ua);
    if (!Number.isFinite(n)) return "—";
    const absMa = Math.abs(n) / 1000;
    const sign = n < 0 ? "−" : "";
    const absRounded = Math.round(Math.abs(n)).toLocaleString("ru-RU");
    return `${sign}${absRounded} µA (${absMa.toFixed(1)} мА)`;
  }

  function pushMuseHardwareModeToIos(resetOverrides) {
    if (!hasNativeIOS() || slState.mode !== "ios:muse_athena") return;
    const tpl = document.getElementById("slTemplateSelect")?.value || "office_focus";
    if (resetOverrides) {
      postNativeIOS({
        cmd: "setMuseHardwareMode",
        templateId: tpl,
        resetOverrides: true,
      });
      return;
    }
    const payload = {
      cmd: "setMuseHardwareMode",
      templateId: tpl,
      presetPreference: slState.musePresetPref,
    };
    if (slState.museLedOverride !== null) {
      payload.ledEnabled = Boolean(slState.museLedOverride);
    }
    postNativeIOS(payload);
  }

  function renderPowerBenchTable(benchmarks, activePreset, activeLedEnabled) {
    const host = document.getElementById("slPowerBenchHost");
    if (!host) return;
    const rows = Array.isArray(benchmarks) ? benchmarks : [];
    const sig = JSON.stringify({ rows, activePreset, activeLedEnabled });
    if (sig === slState.powerBenchSig) return;
    slState.powerBenchSig = sig;
    clear(host);
    if (!rows.length) {
      host.classList.add("is-hidden");
      return;
    }
    host.classList.remove("is-hidden");

    let bestAbs = Infinity;
    rows.forEach((r) => {
      const v = Number(r.abs_mean_ua);
      if (Number.isFinite(v) && v > 0 && v < bestAbs) bestAbs = v;
    });

    const card = el(
      "div",
      { className: "sl-bench-card" },
      el(
        "div",
        { className: "between sl-bench-head" },
        el("b", { textContent: "Замер тока ободка (µA)" }),
        el("small", { textContent: "Установившееся среднее по пресетам" })
      )
    );
    const list = el("div", { className: "sl-bench-table" });
    rows.forEach((r) => {
      const preset = String(r.preset || "—");
      const ledOn = Boolean(r.led_enabled);
      const isActive = preset === activePreset && ledOn === Boolean(activeLedEnabled);
      const absVal = Number(r.abs_mean_ua);
      const isBest = rows.length >= 2 && Number.isFinite(absVal) && absVal === bestAbs;
      const cls = `sl-bench-row${isActive ? " is-active" : ""}${isBest ? " is-best" : ""}`;
      const mvTxt = typeof r.mean_mv === "number" && Number.isFinite(r.mean_mv) ? `${(r.mean_mv / 1000).toFixed(2)} В` : "—";
      const hrsTxt = typeof r.est_hours === "number" && Number.isFinite(r.est_hours) ? `~${r.est_hours.toFixed(1)} ч` : "—";
      list.appendChild(
        el(
          "div",
          { className: cls },
          el(
            "div",
            { className: "sl-bench-col-preset" },
            el("strong", { textContent: preset }),
            el("small", { textContent: `LED ${ledOn ? "вкл" : "выкл"} · N=${Number(r.samples || 0)}` })
          ),
          el("span", { className: "tabular sl-bench-col-ua", textContent: formatMicroAmpsRu(r.mean_ua) }),
          el("span", { className: "tabular sl-bench-col-mv", textContent: mvTxt }),
          el("strong", { className: "tabular sl-bench-col-hrs", textContent: hrsTxt })
        )
      );
    });
    card.appendChild(list);
    host.appendChild(card);
  }

  function syncMuseHardwareControlsUi() {
    const isIosMuse = hasNativeIOS() && slState.mode === "ios:muse_athena";
    const tpl = document.getElementById("slTemplateSelect")?.value || "office_focus";
    const profile = resolveMuseAutoProfile(tpl, slState.batteryPct);
    const effPreset = resolveEffectiveMusePreset(tpl, slState.musePresetPref, slState.batteryPct);
    const effLed = slState.museLedOverride !== null ? Boolean(slState.museLedOverride) : profile.led;
    slState.museLedEnabled = effLed;

    const autoRow = document.getElementById("slAutoProfileSummary");
    if (autoRow) {
      autoRow.classList.toggle("is-hidden", !isIosMuse);
      if (isIosMuse) {
        const isManual = slState.museLedOverride !== null || slState.musePresetPref !== "auto";
        autoRow.classList.toggle("is-warn", !isManual && profile.lowBatteryFallbackActive);
        autoRow.textContent = isManual
          ? `Ручной режим (Инженерно): ${effPreset} · LED ${effLed ? "вкл" : "выкл"}`
          : `Авто: ${profile.autoSummaryRu}`;
      }
    }

    const tplSel = document.getElementById("slTemplateSelect");
    if (tplSel) {
      tplSel.disabled = slState.running || slState.powerBenchRunning;
    }

    const engDetails = document.getElementById("slMuseEngDetails");
    if (engDetails) {
      engDetails.classList.toggle("is-hidden", !isIosMuse);
      if (slState.powerBenchRunning) engDetails.open = true;
    }
    document.getElementById("slMuseHwBar")?.classList.toggle("is-hidden", !isIosMuse);
    document.getElementById("slOvernightKpis")?.classList.toggle("is-hidden", !isIosMuse);
    const benchHost = document.getElementById("slPowerBenchHost");
    if (benchHost) {
      const hasBenchRows = Array.isArray(slState.powerBenchmarks) && slState.powerBenchmarks.length > 0;
      benchHost.classList.toggle("is-hidden", !isIosMuse || !hasBenchRows);
    }
    const presetSel = document.getElementById("slMusePresetSelect");
    if (presetSel) {
      presetSel.disabled = slState.running || slState.powerBenchRunning;
      presetSel.value = slState.musePresetPref || "auto";
    }
    const ledBtn = document.getElementById("btnSlLedToggle");
    if (ledBtn) {
      const shownLed = slState.running ? Boolean(slState.liveLedEnabled) : effLed;
      ledBtn.textContent = shownLed ? "LED: вкл" : "LED: выкл";
      ledBtn.setAttribute("aria-pressed", shownLed ? "false" : "true");
      ledBtn.disabled = slState.powerBenchRunning;
    }
    const benchBtn = document.getElementById("btnSlPowerBench");
    if (benchBtn) {
      benchBtn.textContent = slState.powerBenchRunning ? "Стоп замер µA" : "Замер µA (3 пресета)";
      benchBtn.disabled = !slState.powerBenchRunning && (slState.running || !slState.iosConnected);
    }
  }

  function resetSensorModeUi() {
    const mode = slState.mode;
    const demo = mode === "local_sim";
    const muse = isPhysicalMuse();
    document.getElementById("slConnectionChip")?.classList.remove("xl-offline");
    const device = demo ? (I18N.isEn() ? "Simulator" : "Симулятор") : muse ? "Muse S Athena" : "Polar BLE";
    setBoundText(document.getElementById("slTitle"),device);
    setBoundText(document.getElementById("slConnectionChip"), demo ? "Симулятор ритмов (демо)"
      : mode === "mac_muse" ? "Проверка моста…" : "Не подключён");
    setBoundText(document.getElementById("slStatusMsg"), "");
    setBoundText(document.getElementById("slTimerLine"), "00:00");
    setBoundText(document.getElementById("slOvernightOption"), muse ? "Ночной сон (Muse)" : (I18N.isEn() ? "Overnight sleep" : "Ночной сон"));
    setBoundText(document.getElementById("slPrimaryLabel"), muse ? "Фокус / ЧСС" : demo ? "Фокус" : (I18N.isEn() ? "HR" : "ЧСС"));
    setBoundText(document.getElementById("slSecondaryLabel"), muse ? "fNIRS / HRV" : demo ? "fNIRS" : "HRV");
    for (const id of ["slBatteryVal", "slKpiPrimary", "slKpiSecondary", "slKpiCalib"]) {
      const value = document.getElementById(id);
      setBoundText(value, "—");
      const hidden = (id === "slKpiCalib" && !muse) || (mode === "web_ble_hr" && id !== "slKpiPrimary");
      value?.parentElement.classList.toggle("is-hidden", hidden);
    }
    document.getElementById("slIosBlePanel")?.classList.toggle("is-hidden", !mode.startsWith("ios:"));
    document.getElementById("btnSlBackfillEpochs")?.classList.toggle("is-hidden", mode !== "ios:muse_athena");
    document.getElementById("btnSlCalib")?.classList.toggle("is-hidden", !muse);
    syncSensorTrialLabels();
    slState.iosConnected = false;
    slState.batteryPct = null;
    slState.lowBatteryGuard = false;
    slState.contactsSig = "";
    updateSensorContacts({ AF7: null, AF8: null, TP9: null, TP10: null });
    resetSensorSignalVisuals("idle");
  }

  function syncSensorModeVisibility() {
    const showMuse = isSensorMuseMode(slState.mode);
    document.getElementById("slEegVisualWrap")?.classList.toggle("is-hidden", !showMuse);
    document.getElementById("slSpectrumBlock")?.classList.toggle("is-hidden", !showMuse);
    document.getElementById("slBandsSection")?.classList.toggle("is-hidden", !showMuse);
    document.getElementById("slFitStatusLine")?.classList.toggle("is-hidden", !isPhysicalMuse());
    syncMuseHardwareControlsUi();
    const hint = document.getElementById("slBandsHint");
    if (hint) {
      hint.textContent = slState.mode === "local_sim"
        ? "Демо-доли диапазонов"
        : "Относительные доли (4–45 Гц, без Delta)";
    }
  }

  function syncSensorPollCadence() {
    if (slState.mode !== "mac_muse") {
      if (slState.pollTimer) {
        clearInterval(slState.pollTimer);
        slState.pollTimer = null;
      }
      return;
    }
    const wantMs = slState.running ? 250 : 1000;
    if (slState.pollTimer && slState.pollIntervalMs === wantMs) return;
    if (slState.pollTimer) clearInterval(slState.pollTimer);
    slState.pollIntervalMs = wantMs;
    slState.pollTimer = setInterval(() => {
      if (!document.hidden && state.activeTab === "lab" && state.labSubTab === "sensor" && slState.mode === "mac_muse") {
        pollMacSensorLab();
      }
    }, wantMs);
  }

  function updateSensorBandBar(name, pct) {
    const clamped = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
    slState.bands[name] = clamped;
    const rect = document.getElementById(`slBandRect${name}`);
    const val = document.getElementById(`slBandVal${name}`);
    if (rect) rect.setAttribute("width", String(clamped));
    if (val) val.textContent = `${clamped}%`;
  }

  function buildMobileContactsStrip(contactsMap) {
    return el(
      "div",
      { className: "mob-contacts-grid" },
      SL_ELECTRODES_V3.map((sp) => {
        const st = contactsMap ? contactsMap[sp.id] : null;
        const stateCls = st === true ? " is-ok" : st === false ? " is-warn" : "";
        const selCls = slState.selectedChannel === sp.id ? " is-selected" : "";
        const subTxt = st === true ? "Есть связь" : st === false ? "Поправить" : sp.hint;
        return el(
          "button",
          {
            type: "button",
            className: `mob-contact-tile is-shape-${sp.shape}${stateCls}${selCls}`,
            "data-series": sp.id,
            "aria-pressed": slState.selectedChannel === sp.id ? "true" : "false",
            onClick: () => selectSensorSpectrumChannel(sp.id),
          },
          el("span", { className: "mob-contact-shape", "aria-hidden": "true" }),
          el("strong", { textContent: sp.id }),
          el("small", { textContent: subTxt })
        );
      })
    );
  }

  function updateSensorContacts(contactsMap) {
    slState.contacts = { ...contactsMap };
    const sig = `${SL_CHANNELS_CANON.map((k) => String(slState.contacts[k])).join("|")}:${slState.selectedChannel}`;
    if (sig !== slState.contactsSig) {
      slState.contactsSig = sig;
      const headHost = document.getElementById("slHeadDiagramHost");
      if (headHost) {
        clear(headHost);
        headHost.appendChild(buildMuseHeadDiagramSvg(slState.contacts, "desktop"));
      }
      const mobWaveHost = document.getElementById("slMobileWaveHost");
      if (mobWaveHost) {
        clear(mobWaveHost);
        mobWaveHost.appendChild(buildMuseHeadDiagramSvg(slState.contacts, "mobile"));
      }
      const mobHost = document.getElementById("slMobileContactsRow");
      if (mobHost) {
        clear(mobHost);
        mobHost.appendChild(buildMobileContactsStrip(slState.contacts));
      }
      renderSensorWavePaths();
    }
    const fitLine = document.getElementById("slFitStatusLine");
    if (fitLine) {
      const known = Object.entries(slState.contacts).filter(
        ([k, v]) => SL_CHANNELS_CANON.includes(k) && typeof v === "boolean"
      );
      if (!known.length) {
        fitLine.textContent = "Подключите прибор, чтобы проверить посадку электродов";
      } else {
        const okCnt = known.filter(([, v]) => v === true).length;
        const badNames = known.filter(([, v]) => v === false).map(([k]) => k);
        let detail = "данные неполные";
        if (badNames.length) detail = `поправьте ${badNames.join(", ")}`;
        else if (okCnt === SL_CHANNELS_CANON.length) detail = "сигнал чистый";
        fitLine.textContent = `Контакт ${okCnt} из ${SL_CHANNELS_CANON.length} · ${detail}`;
      }
    }
  }

  function getActivePhaseDescriptor(selTrial = getSelectedSensorTrial()) {
    const q = String(selTrial?.question || "").toLowerCase();
    if (/\bneem\b/i.test(q)) {
      return { tagPrefix: "neem", nameRu: "NEEM", isStim: true };
    }
    return { tagPrefix: "intervention", nameRu: "воздействие", isStim: false };
  }

  function syncSensorPhaseUI() {
    syncLabSessionStage();
    updateSessionFocus();
    const startBtn = document.getElementById("btnSlPhaseStart");
    const stopBtn = document.getElementById("btnSlPhaseStop");
    const statusEl = document.getElementById("slPhaseStatus");
    const trial = getSelectedSensorTrial();
    const desc = getActivePhaseDescriptor(trial);
    if (startBtn) {
      startBtn.textContent = I18N.isEn()
        ? (desc.isStim ? "Mark NEEM start" : "Mark start")
        : (desc.isStim ? "Отметить начало NEEM" : "Отметить начало");
      startBtn.disabled = !slState.running || Boolean(slState.activePhase);
    }
    if (stopBtn) {
      stopBtn.textContent = I18N.isEn()
        ? (desc.isStim ? "Mark NEEM end" : "Mark end")
        : (desc.isStim ? "Отметить конец NEEM" : "Отметить конец");
      stopBtn.disabled = !slState.running || !slState.activePhase;
    }
    if (statusEl) {
      if (slState.connecting) {
        statusEl.textContent = I18N.isEn() ? "Waiting for signal" : "Ожидание сигнала";
      } else if (!slState.running) {
        statusEl.textContent = I18N.isEn() ? "Markers will be available during the recording." : "Метки появятся во время записи.";
      } else if (slState.activePhase) {
        const startEl = slState.activePhase.startedElapsedSec || 0;
        const nowEl = slState.startedAtMs ? Math.max(startEl, Math.floor((Date.now() - slState.startedAtMs) / 1000)) : startEl;
        statusEl.textContent = `Идёт фаза «${slState.activePhase.nameRu}» · старт +${formatMmSs(startEl)} · длится ${formatMmSs(nowEl - startEl)}`;
      } else {
        const hadStop = (slState.sessionMarkers || []).some((m) => m.phaseRole === "stop");
        statusEl.textContent = hadStop
          ? (I18N.isEn() ? "End marked. The recording continues." : "Конец отмечен. Запись продолжается.")
          : (I18N.isEn() ? "Recording. Add a marker when the activity starts." : "Идёт запись. Отметьте начало действия, когда оно начнётся.");
      }
    }
  }

  async function logSensorPhaseEvent(phaseRole) {
    if (!slState.running) {
      notify(slState.mode === "local_sim" ? "Начать демосеанс" : "Начать сеанс");
      return;
    }
    // A repeated click must not resend a tag or a possibly queued observation.
    if (phaseRole === "start" ? slState.activePhase : !slState.activePhase) return;
    const desc = getActivePhaseDescriptor();
    const tagKey = `${desc.tagPrefix}_${phaseRole}`;
    const label = phaseRole === "start" ? `Старт ${desc.nameRu}` : `Стоп ${desc.nameRu}`;
    const elapsedSec = slState.startedAtMs ? Math.max(0, Math.floor((Date.now() - slState.startedAtMs) / 1000)) : 0;
    const elapsedText = `+${formatMmSs(elapsedSec)}`;

    if (phaseRole === "start") {
      slState.activePhase = { tagPrefix: desc.tagPrefix, nameRu: desc.nameRu, startedElapsedSec: elapsedSec };
    } else {
      slState.activePhase = null;
    }
    if(localClip?.sync.checked){
      const player=localClip.player;
      if(phaseRole==="start")player.play().catch(()=>notify(I18N.t("Нажми воспроизведение в разделе медиа.")));
      else player.pause();
    }
    const marker = { tag: tagKey, label, phaseRole, elapsedSec, elapsedText };
    if (slState.mode !== "local_sim") marker.label += " · время отмечено локально";
    slState.sessionMarkers.push(marker);
    renderSensorMarkersList();
    syncSensorPhaseUI();

    if (slState.mode === "local_sim") {
      notify(`Демо-фаза: ${label} (${elapsedText})`);
      return;
    }
    let tagRequest = null;
    let sentToIOS = false;
    if (String(slState.mode).startsWith("ios:") && hasNativeIOS()) {
      sentToIOS = postNativeIOS({ cmd: "addPhaseMarker", tag: tagKey, labelRu: label, phaseRole });
    } else if (slState.mode === "mac_muse") {
      tagRequest = apiPost("/api/v1/sensorlab/mac/tag", { tag: tagKey, elapsed_sec: elapsedSec });
    }
    const noteRequest = saveObservation({ tag: "experiment", note: `${label} · SensorLab ${elapsedText}` });
    let tagStatus = "ждём подтверждения метки";
    let noteStatus = "ждём подтверждения заметки";
    const updateMarker = () => {
      if (!slState.sessionMarkers.includes(marker)) return;
      marker.label = `${label} · ${tagStatus} · ${noteStatus}`;
      renderSensorMarkersList();
    };

    // The session tag and the observation can finish in either order.
    await Promise.all([
      Promise.resolve(tagRequest).catch(() => null).then((tag) => {
        tagStatus = sentToIOS ? "метка передана iOS, запись в сеанс не подтверждена" : "метка в сеансе не подтверждена";
        if (tag?.ok === true && !tag.mac_offline && !tag.error) tagStatus = "метка записана в сеанс";
        updateMarker();
      }),
      Promise.resolve(noteRequest).catch(() => null).then((note) => {
        const saved = note?.ok === true && !note.red_flag && !note.error;
        noteStatus = saved ? "заметка сохранена" : "сохранение заметки не подтверждено";
        updateMarker();
      }),
    ]);
    if (slState.sessionMarkers.at(-1) !== marker) return;
    const hint = phaseRole === "stop" && desc.isStim && isPhysicalMuse() ? ". Запись продолжается." : "";
    notify(`${label} (${elapsedText} локально) · ${tagStatus} · ${noteStatus}${hint}`);
  }

  function updateSensorButtons(running, connecting, connected = false) {
    const connection = document.getElementById("slConnectionChip");
    if (connection) connection.dataset.tone = connecting ? "pending" : connected ? "good" : running ? "warn" : "muted";
    if (slState.running !== Boolean(running)) {
      const setup=document.getElementById("slSetup");
      if(setup)setup.open=false;
      if(!running)localClip?.player?.pause();
      document.querySelectorAll(".xl-scale-keys button").forEach(k=>k.setAttribute("aria-pressed","false"));
      for (const id of ["slSubjScore", "slSubjScoreAfter"]) {
        const score = document.getElementById(id);
        if (score) score.value = "";
      }
    }
    slState.running = Boolean(running);
    if (!slState.running) slState.activePhase = null;
    if (typeof connecting === "boolean") slState.connecting = connecting;
    const locked = slState.running || slState.connecting;
    const trialSel = document.getElementById("slTrialSelect");
    if (trialSel) trialSel.disabled = locked;
    if (locked && !slState.sessionBinding) {
      const trial = getSelectedSensorTrial();
      const delay = document.getElementById("slTrialPushDelay");
      slState.sessionBinding = {
        trial: trial && { ...trial },
        delay: delay && { value: delay.value, dataset: { delayKey: delay.dataset?.delayKey } },
        reminder: document.getElementById("slTrialPushToggle")?.checked,
      };
    } else if (!locked && slState.sessionBinding) {
      const { trial, refreshOnUnlock } = slState.sessionBinding;
      slState.activeTrialId = trial?.trial_id || "";
      slState.sessionBinding = null;
      if (refreshOnUnlock || (trial && !getSelectedSensorTrial())) renderSensorLabHypothesisBox();
      else if (trialSel) trialSel.value = slState.activeTrialId;
    }
    const sensorHost = document.getElementById("labSensorHost");
    if (sensorHost) sensorHost.classList.toggle("is-running", slState.running);
    const startBtn = document.getElementById("btnSlStart");
    const stopBtn = document.getElementById("btnSlStop");
    const calibBtn = document.getElementById("btnSlCalib");
    const devModeSel = document.getElementById("slDeviceMode");
    const liveInd = document.getElementById("btnLabLiveSession");
    if (devModeSel) devModeSel.disabled = slState.running || slState.connecting;
    if (startBtn) {
      startBtn.disabled = slState.running || slState.connecting;
      if (slState.connecting) {
        startBtn.textContent = slState.mode === "mac_muse" ? "Ищу Muse по Bluetooth…" : "Ожидание сигнала";
      } else if (slState.mode === "mac_muse") {
        startBtn.textContent = "Подключить Muse и начать";
      } else if (slState.mode === "local_sim") {
        startBtn.textContent = "Начать демосеанс";
      } else {
        startBtn.textContent = "Начать сеанс";
      }
    }
    if (stopBtn) stopBtn.disabled = !slState.running && !(slState.connecting && slState.mode.startsWith("ios:"));
    if (calibBtn) calibBtn.disabled = !isPhysicalMuse() || !slState.running || !connected;
    if (liveInd) liveInd.classList.toggle("is-hidden", !slState.running);
    syncSensorModeVisibility();
    syncSensorPollCadence();
    syncSensorPhaseUI();
    updateMobileStatusStrips();
  }

  function renderSensorMarkersList() {
    const listHost = document.getElementById("slSessionMarkersHost");
    if (!listHost) return;
    clear(listHost);
    if (!slState.sessionMarkers.length) {
      listHost.appendChild(el("p", { textContent: "Пока нет отметок за текущий сеанс." }));
      return;
    }
    slState.sessionMarkers.slice().reverse().forEach((m) => {
      const lblNode = m.audioTitle ? [m.audioPrefix, " ", uSpan(m.audioTitle), m.audioDur || null] : (m.isUserLabel ? uSpan(m.label) : m.label);
      listHost.appendChild(makePairRow(lblNode, m.elapsedText));
    });
  }

  async function logSensorEventTag(tagKey) {
    const catalog = getTagCatalog();
    const label = catalog[tagKey] || tagKey;
    const elapsedSec = slState.running && slState.startedAtMs ? Math.floor((Date.now() - slState.startedAtMs) / 1000) : null;
    const elapsedText = elapsedSec != null ? `+${formatMmSs(elapsedSec)}` : "На Линию";

    if (slState.running) {
      slState.sessionMarkers.push({ tag: tagKey, label, isUserLabel: isCustomTag(tagKey), elapsedSec, elapsedText });
      renderSensorMarkersList();
      if (slState.mode === "local_sim") {
        notify(isCustomTag(tagKey) ? ["Демо-метка:", " ", uSpan(label), " (", elapsedText, ")"] : `Демо-метка: ${label} (${elapsedText})`);
        return;
      }
      if (String(slState.mode).startsWith("ios:") && hasNativeIOS()) {
        postNativeIOS({ cmd: "addTag", tag: tagKey });
      } else if (slState.mode === "mac_muse") {
        apiPost("/api/v1/sensorlab/mac/tag", { tag: tagKey, elapsed_sec: elapsedSec }).catch(() => {});
      }
    }
    await saveObservation({ tag: tagKey, note: elapsedSec != null ? `SensorLab ${elapsedText}` : undefined });
  }

  async function logSensorAudioMarker(role, track, trackElapsedSec) {
    if (!track) return;
    const isStart = role === "start";
    const title = track.title_ru || track.title || track.id;
    const sessionElapsed = slState.running && slState.startedAtMs
      ? Math.max(0, Math.floor((Date.now() - slState.startedAtMs) / 1000))
      : null;
    const elapsedText = sessionElapsed != null ? `+${formatMmSs(sessionElapsed)}` : "На Линию";
    const durSuffix = !isStart && Number.isFinite(Number(trackElapsedSec)) && Number(trackElapsedSec) > 0
      ? ` (${formatMmSs(trackElapsedSec)})`
      : "";
    const label = isStart ? `▶ Аудио: ${title}` : `⏹ Аудио: ${title}${durSuffix}`;
    const markerTag = isStart ? `audio_start:${track.id}` : `audio_end:${track.id}`;

    if (slState.running) {
      slState.sessionMarkers.push({
        tag: markerTag,
        label,
        audioPrefix: isStart ? "▶ Аудио:" : "⏹ Аудио:",
        audioTitle: title,
        audioDur: durSuffix,
        phaseRole: isStart ? "start" : "stop",
        elapsedSec: sessionElapsed,
        elapsedText,
      });
      renderSensorMarkersList();
      if (slState.mode === "local_sim") {
        notify(`Демо-метка: ${label} (${elapsedText})`);
        return;
      }
      if (String(slState.mode).startsWith("ios:") && hasNativeIOS()) {
        postNativeIOS({ cmd: "addPhaseMarker", tag: markerTag, labelRu: label, phaseRole: isStart ? "start" : "stop" });
      } else if (slState.mode === "mac_muse") {
        apiPost("/api/v1/sensorlab/mac/tag", { tag: markerTag, note: label, elapsed_sec: sessionElapsed }).catch(() => {});
      }
    }
    const obsNote = `${isStart ? "Старт" : "Финиш"} аудио-протокола: ${title}${durSuffix}${sessionElapsed != null ? ` · SensorLab ${elapsedText}` : " · Лаборатория"}`;
    await saveObservation({ tag: "experiment", note: obsNote });
  }

  function applyMacSensorState(st) {
    const chip = document.getElementById("slConnectionChip");
    const tm = document.getElementById("slTimerLine");
    const bat = document.getElementById("slBatteryVal");
    const kp1 = document.getElementById("slKpiPrimary");
    const kp2 = document.getElementById("slKpiSecondary");
    const kpCal = document.getElementById("slKpiCalib");
    const msgEl = document.getElementById("slStatusMsg");
    const fitLine = document.getElementById("slFitStatusLine");
    if (chip) chip.classList.toggle("xl-offline",Boolean(st.mac_offline));
    if (st.mac_offline) {
      if (!slState.sessionBinding) updateSensorButtons(false, false);
      if (chip) chip.textContent = I18N.t("Нет связи с Mac");
      if (fitLine)fitLine.textContent=I18N.t("Проверь, открыт ли NeuroLab.");
      updateSensorContacts({ AF7: null, AF8: null, TP9: null, TP10: null });
      resetSensorSignalVisuals("idle");
      return;
    }
    const snap = (st && typeof st.snapshot === "object" && st.snapshot && Object.keys(st.snapshot).length > 0)
      ? st.snapshot
      : st;
    const conn = (snap && typeof snap.connector === "object" && snap.connector) ? snap.connector : {};
    const sess = (snap && typeof snap.session === "object" && snap.session) ? snap.session : {};
    const dsp = (snap && typeof snap.dsp === "object" && snap.dsp) ? snap.dsp : {};
    const cal = (snap && typeof snap.calibration === "object" && snap.calibration) ? snap.calibration : {};

    const running = Boolean(snap.running ?? st.running);
    const isConnecting = !running && (Boolean(snap.connecting) || String(conn.state || "") === "connecting" || slState.connecting);
    const connState = String(conn.state || "");
    const isConnected = Boolean(conn.connected ?? snap.connected ?? st.connected) && !["disconnected", "reconnecting"].includes(connState);
    const isSynthetic = Boolean(st.synthetic) || conn.connector_id === "synthetic";
    const elapsedSec = Number(sess.elapsed_sec ?? snap.elapsed_sec ?? st.elapsed_sec ?? 0);
    const batteryPct = conn.battery_pct ?? snap.battery_pct ?? st.battery_pct;

    updateSensorButtons(running, isConnecting, isConnected && !isSynthetic);
    if (chip) {
      if (isConnecting) {
        chip.textContent = "Ищу Muse по Bluetooth (5–15 с)…";
      } else if (isSynthetic) {
        chip.textContent = "Muse S Athena · демо";
      } else if (running) {
        if (connState === "reconnecting") chip.textContent = "Muse · переподключение…";
        else if (!isConnected) chip.textContent = "Muse · связь потеряна";
        else if (dsp.state_label) chip.textContent = `Muse S Athena · ${dsp.state_label}`;
        else chip.textContent = "Muse S Athena · подключён";
      } else if (isConnected) {
        chip.textContent = "Muse · подключён";
      } else {
        chip.textContent = "Мост Mac готов · не подключён";
      }
    }
    if (tm) tm.textContent = formatMmSs(elapsedSec);
    if (bat) bat.textContent = batteryPct != null ? `${Math.round(Number(batteryPct))}%` : "—";

    const bandsNd = (dsp.bands_no_delta && typeof dsp.bands_no_delta === "object") ? dsp.bands_no_delta : null;
    const bandsAll = (dsp.bands && typeof dsp.bands === "object") ? dsp.bands : null;
    const pickBandPct = (key) => {
      if (dsp[`${key}_pct`] != null) return Number(dsp[`${key}_pct`]);
      if (bandsNd && bandsNd[key] != null) return Number(bandsNd[key]) * 100;
      if (bandsAll && bandsAll[key] != null) return Number(bandsAll[key]) * 100;
      return null;
    };
    const dspReady = running && dsp.ready !== false && (
      dsp.theta_pct != null ||
      (bandsNd && bandsNd.theta != null) ||
      (bandsAll && bandsAll.theta != null)
    );
    if (dspReady) {
      const thPct = pickBandPct("theta");
      const alPct = pickBandPct("alpha");
      const bePct = pickBandPct("beta");
      const gaPct = pickBandPct("gamma");
      if (thPct != null) updateSensorBandBar("Theta", thPct);
      if (alPct != null) updateSensorBandBar("Alpha", alPct);
      if (bePct != null) updateSensorBandBar("Beta", bePct);
      if (gaPct != null) updateSensorBandBar("Gamma", gaPct);
    }
    if (kp1) kp1.textContent = (dspReady && dsp.engagement_index != null) ? `ENG ${Number(dsp.engagement_index).toFixed(2)}` : "—";
    const fnirsVal = dsp.fnirs_load != null ? dsp.fnirs_load : dsp.fnirs_delta;
    if (kp2) kp2.textContent = (dspReady && fnirsVal != null) ? `fNIRS ${Number(fnirsVal).toFixed(2)}` : "—";
    if (kpCal) {
      if (cal.phase === "eyes_open") kpCal.textContent = `Открытые · ${Math.ceil(Number(cal.remaining_sec || 0))}с`;
      else if (cal.phase === "eyes_closed") kpCal.textContent = `Закрытые · ${Math.ceil(Number(cal.remaining_sec || 0))}с`;
      else if (cal.phase === "done") kpCal.textContent = cal.baseline && cal.baseline.berger_effect_detected ? "Бергер ✓" : "Готова";
      else if (st.today_baseline_available) kpCal.textContent = "Есть за сегодня";
      else kpCal.textContent = "—";
    }
    if (msgEl) {
      if (isConnecting) msgEl.textContent = "Ищу Muse S Athena по Bluetooth на Mac (5–15 сек)… держите ободок включённым рядом.";
      else if (conn.error) msgEl.textContent = String(conn.error);
      else if (running && isConnected && !isSynthetic && dsp.state_reason) msgEl.textContent = String(dsp.state_reason);
      else if (running && isConnected && !isSynthetic && !dspReady) msgEl.textContent = "Muse S Athena подключён · набираю буфер ЭЭГ (1–2 с)…";
      else msgEl.textContent = "";
    }

    const eq = (dsp.electrode_quality && typeof dsp.electrode_quality === "object") ? dsp.electrode_quality : {};
    const hasWavePts = Array.isArray(dsp.waveforms)
      && dsp.waveforms.length >= 4
      && dsp.waveforms.some((w) => Array.isArray(w) && w.length >= 2);
    const macWaveKey = dsp.eeg_seq != null ? `mac-${dsp.eeg_seq}` : (dsp.timestamp_utc || null);
    if (running && isConnected && !isSynthetic) {
      if (dsp.ready === false || (Object.keys(eq).length === 0 && dsp.contact_ok == null)) {
        updateSensorContacts({ AF7: null, AF8: null, TP9: null, TP10: null });
        if (fitLine) fitLine.textContent = "Muse подключён · набираю буфер ЭЭГ (1–2 с)…";
        if (hasWavePts) {
          pushSensorWaveforms(dsp.waveforms, 16, macWaveKey, "buffering");
        } else {
          resetSensorSignalVisuals("buffering");
        }
        updateSensorSpectrum(null, "buffering");
      } else {
        updateSensorContacts({
          AF7: typeof eq.AF7?.ok === "boolean" ? eq.AF7.ok : null,
          AF8: typeof eq.AF8?.ok === "boolean" ? eq.AF8.ok : null,
          TP9: typeof eq.TP9?.ok === "boolean" ? eq.TP9.ok : null,
          TP10: typeof eq.TP10?.ok === "boolean" ? eq.TP10.ok : null,
        });
        if (hasWavePts) {
          pushSensorWaveforms(dsp.waveforms, 16, macWaveKey, "live");
        }
        updateSensorSpectrum(dsp.spectrum_bins || null, "live");
      }
    } else {
      updateSensorContacts({ AF7: null, AF8: null, TP9: null, TP10: null });
      resetSensorSignalVisuals("idle");
      if (fitLine) {
        fitLine.textContent = isConnecting
          ? "Подключаюсь к Muse по Bluetooth…"
          : (running && !isConnected
              ? "Связь с Muse потеряна — ожидаю переподключение…"
              : "1. Включите Muse → 2. Нажмите «Подключить Muse и начать»");
      }
    }
  }

  async function pollMacSensorLab() {
    if (slState.mode !== "mac_muse" || slState.pollInFlight) return;
    const { sessionBinding, connecting } = slState;
    slState.pollInFlight = true;
    try {
      const st = await apiGet("/api/v1/sensorlab/mac/state");
      if (slState.mode !== "mac_muse") return;
      if (sessionBinding !== slState.sessionBinding || connecting !== slState.connecting || sessionBinding?.stopping) return;
      applyMacSensorState(st);
    } catch (_) {
      /* fail open when bridge offline */
    } finally {
      slState.pollInFlight = false;
    }
  }

  function readSensorClarity(id) {
    const value = document.getElementById(id)?.value;
    return /^[1-5]$/.test(value) ? Number(value) : undefined;
  }

  async function startSensorLabSession() {
    if (slState.sessionBinding) return;
    if (slState.mode === "web_ble_hr" && (slState.connecting || slState.running)) return;
    const msg = document.getElementById("slStatusMsg");
    const tpl = document.getElementById("slTemplateSelect")?.value || "office_focus";
    const subj = readSensorClarity("slSubjScore");
    const selTrialId = slState.activeTrialId;
    const selectedTrial = getSelectedSensorTrial();
    if(document.getElementById("slTrialPushToggle")?.checked && selectedTrial && !document.getElementById("slTrialPushDelay")?.value && slState.mode!=="local_sim"){
      const setup=document.getElementById("slSetup");
      if(setup)setup.open=true;
      notify(I18N.t("Укажи время напоминания или отключи его."));return;
    }
    if (selTrialId && !selectedTrial) {
      renderSensorLabHypothesisBox();
      if (msg) msg.textContent = "План больше не активен. Проверьте привязку перед запуском.";
      return;
    }
    slState.mode = document.getElementById("slDeviceMode")?.value || slState.mode;
    slState.startedAtMs = Date.now();
    slState.startedIso = new Date().toISOString();
    slState.sessionMarkers = [];
    renderSensorMarkersList();

    if (String(slState.mode).startsWith("ios:") && hasNativeIOS()) {
      const isIosMuse = slState.mode === "ios:muse_athena";
      const profile = resolveMuseAutoProfile(tpl, slState.batteryPct);
      postNativeIOS({ cmd: "selectSensorFamily", family: slState.mode.slice(4) });
      const startPayload = {
        cmd: "startSensorSession",
        templateId: tpl,
        musePreset: slState.musePresetPref,
        ...(subj !== undefined ? { subjectiveBefore: subj } : {}),
        trialId: selTrialId || undefined,
        hypothesisId: (selectedTrial && selectedTrial.hypothesis_id) || undefined,
      };
      if (isIosMuse && slState.museLedOverride !== null) {
        startPayload.ledEnabled = Boolean(slState.museLedOverride);
      }
      if (!postNativeIOS(startPayload)) {
        if (msg) msg.textContent = I18N.isEn() ? "Could not request a session on iPhone." : "Не удалось запросить запуск на iPhone.";
        return;
      }
      updateSensorButtons(false, true);
      if (msg) msg.textContent = I18N.isEn() ? "Session requested on iPhone." : "Запуск сеанса запрошен на iPhone.";
      if (tpl !== "overnight_sleep" && !profile.silentStart && profile.toneHz > 0) {
        playSensorTone(profile.toneHz, 0, profile.toneHz === 432 ? 0.18 : 0.25);
      }
      await armSensorLabSessionTimerIfNeeded(selectedTrial);
      return;
    }

    if (slState.mode === "mac_muse") {
      updateSensorButtons(false, true);
      const binding = slState.sessionBinding;
      const isCurrent = () => binding === slState.sessionBinding && !binding.stopping;
      const chip = document.getElementById("slConnectionChip");
      const fitLine = document.getElementById("slFitStatusLine");
      if (chip) chip.textContent = "Ищу Muse по Bluetooth (5–15 с)…";
      if (fitLine) fitLine.textContent = "Подключаюсь к Muse по Bluetooth…";
      if (msg) msg.textContent = "Ищу Muse S Athena по Bluetooth на Mac (5–15 сек)… держите ободок включённым рядом.";
      try {
        const res = await apiPost("/api/v1/sensorlab/mac/session/start", {
          template_id: tpl,
          connector_id: "muse_athena",
          subjective_before: subj,
          trial_id: selTrialId || undefined,
        });
        if (!isCurrent()) return;
        if (res.mac_offline) {
          updateSensorButtons(false, false);
          if (chip) chip.textContent = I18N.t("Нет связи с Mac");
          if (msg) msg.textContent = "Mac мост NeuroLab (:8797) офлайн — реальный Muse не запущен.";
          return;
        }
        if (res.ok === false) {
          updateSensorButtons(false, false);
          if (chip) chip.textContent = "Мост Mac готов · не подключён";
          if (msg) msg.textContent = `Не удалось запустить Muse: ${res.error || "ошибка моста"}`;
          return;
        }
        binding.sessionId=res.session_id||res.session?.session_id||res.snapshot?.session?.session_id;
        updateSensorButtons(true, false);
        playSensorTone(528, 0, 0.25);
        await armSensorLabSessionTimerIfNeeded(binding.trial);
        if (!isCurrent()) return;
        if (res.snapshot) {
          applyMacSensorState(res);
        } else {
          if (chip) chip.textContent = "Ожидание сигнала";
          if (msg) msg.textContent = "";
          await pollMacSensorLab();
        }
      } catch (err) {
        if (!isCurrent()) return;
        updateSensorButtons(false, false);
        if (chip) chip.textContent = "Мост Mac готов · не подключён";
        if (msg) msg.textContent = `Не удалось запустить Muse: ${err.message}`;
      }
      return;
    }

    if (slState.mode === "web_ble_hr") {
      const chip = document.getElementById("slConnectionChip");
      if (!navigator.bluetooth) {
        if (msg) msg.textContent = "Web Bluetooth доступен в Chrome/Edge или в нативном iOS-приложении.";
        return;
      }
      updateSensorButtons(false, true);
      if (msg) msg.textContent = "";
      const startBtn = document.getElementById("btnSlStart");
      if (startBtn) startBtn.textContent = "Подключаюсь к Polar BLE…";
      let device, ch, onHeartRate;
      try {
        device = await navigator.bluetooth.requestDevice({ filters: [{ services: ["heart_rate"] }] });
        const server = await device.gatt.connect();
        const service = await server.getPrimaryService("heart_rate");
        ch = await service.getCharacteristic("heart_rate_measurement");
        await ch.startNotifications();
        slState.bleDevice = device;
        slState.bleChar = ch;
        slState.bleSubjectiveBefore = subj;
        slState.hrSamples = [];
        slState.rrIntervalsMs = [];
        onHeartRate = (ev) => {
          if (slState.mode !== "web_ble_hr" || slState.bleChar !== ch) return;
          const dv = ev.target.value;
          const flags = dv.getUint8(0);
          const is16 = (flags & 1) !== 0;
          const bpm = is16 ? dv.getUint16(1, true) : dv.getUint8(1);
          if (bpm >= 30 && bpm <= 240) slState.hrSamples.push(bpm);
          const tm = document.getElementById("slTimerLine");
          if (tm) tm.textContent = formatMmSs((Date.now() - slState.startedAtMs) / 1000);
          const kp1 = document.getElementById("slKpiPrimary");
          if (kp1) kp1.textContent = `${bpm} уд/мин`;
        };
        ch.addEventListener("characteristicvaluechanged", onHeartRate);
        updateSensorButtons(true, false, true);
        if (chip) chip.textContent = "Подключён";
        if (msg) msg.textContent = device.name || "Polar BLE";
        device.addEventListener?.("gattserverdisconnected", () => {
          if (slState.mode !== "web_ble_hr" || slState.bleDevice !== device || !slState.running) return;
          if (chip) chip.textContent = "Не подключён";
          if (msg) msg.textContent = "";
        }, { once: true });
      } catch (err) {
        if (onHeartRate) ch.removeEventListener("characteristicvaluechanged", onHeartRate);
        try { await ch?.stopNotifications(); } catch (_) {}
        try { if (device?.gatt?.connected) device.gatt.disconnect(); } catch (_) {}
        slState.bleChar = null;
        slState.bleDevice = null;
        slState.startedAtMs = 0;
        slState.startedIso = null;
        updateSensorButtons(false, false);
        if (msg) msg.textContent = `BLE отменён: ${err.message}`;
      }
      return;
    }

    // Explicit Demo Simulator (never saved to production health_live.db)
    updateSensorButtons(true);
    resetSensorSignalVisuals("demo");
    updateSensorContacts({ AF7: true, AF8: true, TP9: true, TP10: false });
    const batDemo = document.getElementById("slBatteryVal");
    if (batDemo) batDemo.textContent = "82%";
    slState.simTick = 0;

    const emitDemoFrame = () => {
      slState.simTick += 1;
      const sec = (Date.now() - slState.startedAtMs) / 1000;
      const th = 22 + Math.sin(sec * 0.2) * 5;
      const al = 30 + Math.cos(sec * 0.16) * 6;
      const be = 34 + Math.sin(sec * 0.24) * 5;
      const ga = Math.max(4, 100 - th - al - be);
      updateSensorBandBar("Theta", th);
      updateSensorBandBar("Alpha", al);
      updateSensorBandBar("Beta", be);
      updateSensorBandBar("Gamma", ga);
      const tm = document.getElementById("slTimerLine");
      if (tm) tm.textContent = formatMmSs(sec);
      const kp1 = document.getElementById("slKpiPrimary");
      if (kp1) kp1.textContent = `ENG ${(be / Math.max(1, th + al)).toFixed(2)}`;
      const kp2 = document.getElementById("slKpiSecondary");
      if (kp2) kp2.textContent = `fNIRS ${(0.18 + Math.sin(sec * 0.15) * 0.08).toFixed(2)}`;

      // Synthesize 4-channel 64 Hz decimated EEG slices ([TP9, AF7, AF8, TP10]) matching current demo bands
      const dt = 1 / 64;
      const tEnd = slState.simTick * 0.25;
      const demoWaves = SL_CHANNELS_CANON.map((chName, chIdx) => {
        const badFit = slState.contacts[chName] === false;
        const phase = chIdx * 1.15;
        const pts = new Array(64);
        for (let j = 0; j < 64; j++) {
          const t = tEnd - (63 - j) * dt;
          const vTheta = (th * 0.55) * Math.sin(2 * Math.PI * 6.0 * t + phase);
          const vAlpha = (al * 0.78) * Math.sin(2 * Math.PI * (10.5 + chIdx * 0.25) * t + phase * 0.7);
          const vBeta = (be * 0.42) * Math.sin(2 * Math.PI * (19.0 + chIdx * 0.6) * t + phase * 1.3);
          const vGamma = (ga * 0.22) * Math.sin(2 * Math.PI * 31.5 * t + phase * 2.1);
          const jitter = badFit ? 14 * Math.sin(2 * Math.PI * 27.3 * t) + 10 * Math.cos(2 * Math.PI * 13.7 * t) : 3.2 * Math.sin(2 * Math.PI * 14.3 * t + chIdx);
          pts[j] = Math.round((vTheta + vAlpha + vBeta + vGamma + jitter) * 100) / 100;
        }
        return pts;
      });
      pushSensorWaveforms(demoWaves, 16, `sim-${slState.simTick}`, "demo");

      // Matching 80-bin 0.5..40 Hz demo spectrum per channel (Alpha peak 9.5..12.5 Hz + Beta hump 17..23 Hz)
      const demoSpec = {};
      SL_CHANNELS_CANON.forEach((chName, chIdx) => {
        const badFit = slState.contacts[chName] === false;
        const bins = new Array(SL_SPEC_BINS);
        bins[0] = 0;
        for (let i = 1; i < SL_SPEC_BINS; i++) {
          const hz = (i + 1) * 0.5;
          const alphaCenter = 10.5 + chIdx * 0.35 + Math.sin(sec * 0.3 + chIdx) * 0.4;
          const pTheta = (th / 45) * 42 * Math.exp(-(((hz - 5.8) ** 2) / 3.2));
          const pAlpha = (al / 36) * 86 * Math.exp(-(((hz - alphaCenter) ** 2) / 2.8));
          const pBeta = (be / 42) * 52 * Math.exp(-(((hz - 19.5) ** 2) / 16.0));
          const pGamma = (ga / 30) * 34 * Math.exp(-(((hz - 31.0) ** 2) / 18.0));
          const ripple = 5 + 7 * Math.abs(Math.sin(i * 1.37 + sec * 0.9 + chIdx));
          const noiseFloor = badFit && hz > 24 ? 18 : 0;
          bins[i] = Math.max(0, Math.min(100, Math.round(pTheta + pAlpha + pBeta + pGamma + ripple + noiseFloor)));
        }
        demoSpec[chName] = bins;
      });
      updateSensorSpectrum(demoSpec, "demo");
    };

    clearInterval(slState.simTimer);
    emitDemoFrame();
    slState.simTimer = setInterval(emitDemoFrame, 250);
    if (msg) msg.textContent = "Демо-симулятор активен (в боевую базу не записывается).";
  }

  async function stopSensorLabSession() {
    const binding = slState.sessionBinding;
    const awaitingIOS = slState.connecting && slState.mode.startsWith("ios:");
    if (!binding || (!slState.running && !awaitingIOS) || binding.stopping) return;
    if (slState.simTimer) {
      clearInterval(slState.simTimer);
      slState.simTimer = null;
    }
    const msg = document.getElementById("slStatusMsg");
    const subjAfter = readSensorClarity("slSubjScoreAfter");
    const tpl = document.getElementById("slTemplateSelect")?.value || "office_focus";
    const boundTrialId = binding.trial?.trial_id || "";

    if (slState.sessionTimerTick) {
      clearInterval(slState.sessionTimerTick);
      slState.sessionTimerTick = null;
    }
    if (slState.activeTimerId) {
      const pendingTimerId = slState.activeTimerId;
      slState.activeTimerId = null;
      slState.sessionTimerFireAtMs = 0;
      updateSensorSessionTimerBadge();
      cancelHypothesisTimer(pendingTimerId, true).catch(() => {});
    }

    if (String(slState.mode).startsWith("ios:") && hasNativeIOS()) {
      if (!postNativeIOS({ cmd: "stopSensorSession", ...(subjAfter !== undefined ? { subjectiveAfter: subjAfter } : {}) })) {
        if (msg) msg.textContent = I18N.isEn() ? "Could not request a stop on iPhone." : "Не удалось запросить остановку на iPhone.";
        return;
      }
      updateSensorButtons(false, false);
      resetSensorSignalVisuals("idle");
      if (msg) msg.textContent = I18N.isEn() ? "Stop requested on iPhone." : "Остановка сеанса запрошена на iPhone.";
      setBoundText(document.getElementById("slConnectionChip"), "Ожидание сигнала");
      return;
    }
    if (slState.mode === "mac_muse") {
      binding.stopping = true;
      try {
        const res = await apiPost("/api/v1/sensorlab/mac/session/stop", { subjective_after: subjAfter });
        if (res?.mac_offline || res?.ok === false) throw new Error(res.error || "Мост Mac не подтвердил остановку.");
        updateSensorContacts({ AF7: null, AF8: null, TP9: null, TP10: null });
        resetSensorSignalVisuals("idle");
        const completedId = res.session_id || res.session?.session_id || res.result?.session_id || binding.sessionId;
        if (boundTrialId && completedId) {
          await apiPost("/api/v1/actions/sensor-session-link", {
            session_id: completedId,
            trial_id: boundTrialId,
          }).catch(() => notify(I18N.t("Не удалось подтвердить связь с экспериментом.")));
        }
        updateSensorButtons(false, false);
        if (msg && slState.mode === "mac_muse") msg.textContent = I18N.t("Запись остановлена.");
        await loadLab();
        const exact=(state.labData?.sensor_sessions||[]).filter(s=>s.device_family==="muse_athena"&&Math.abs(Date.parse(s.started_at)-slState.startedAtMs)<30000);
        const savedId=completedId||(exact.length===1&&exact[0].session_id);
        if(!completedId&&savedId&&boundTrialId&&!exact[0].trial_id){
          await apiPost("/api/v1/actions/sensor-session-link",{session_id:savedId,trial_id:boundTrialId})
            .then(()=>loadLab()).catch(()=>notify(I18N.t("Не удалось подтвердить связь с экспериментом.")));
        }
        if(savedId)openMuseDebriefSheet(savedId);
        else notify(I18N.t("Проверь сохранение в недавних сеансах."));
      } catch (err) {
        binding.stopping = false;
        if (msg) msg.textContent = `Ошибка остановки: ${err.message}`;
      }
      return;
    }
    if (slState.mode === "web_ble_hr") {
      const subjBefore = slState.bleSubjectiveBefore;
      slState.bleSubjectiveBefore = undefined;
      try {
        await slState.bleChar?.stopNotifications();
        slState.bleDevice?.gatt?.disconnect();
      } catch (_) {}
      updateSensorButtons(false);
      setBoundText(document.getElementById("slConnectionChip"), "Не подключён");
      if (msg) msg.textContent = "";
      const durSec = Math.max(1, (Date.now() - slState.startedAtMs) / 1000);
      if (slState.hrSamples.length) {
        const hrMean = slState.hrSamples.reduce((a, b) => a + b, 0) / slState.hrSamples.length;
        await apiPost("/api/v1/actions/sensor-session", {
          session_id: `webble-${Date.now()}`,
          device_family: "polar_ble",
          device_name: slState.bleDevice?.name || "Polar BLE",
          template_id: tpl,
          trial_id: boundTrialId || undefined,
          started_at_utc: slState.startedIso,
          ended_at_utc: new Date().toISOString(),
          duration_sec: Math.round(durSec * 10) / 10,
          clean_pct: null,
          summary: {
            hr_mean_bpm: Math.round(hrMean * 10) / 10,
            subjective_before: subjBefore,
            subjective_after: subjAfter,
          },
        });
        if (msg && slState.mode === "web_ble_hr") msg.textContent = "Сеанс Polar BLE сохранён.";
        await loadLab();
      }
      return;
    }
    clearInterval(slState.simTimer);
    slState.simTimer = null;
    updateSensorButtons(false);
    updateSensorContacts({ AF7: null, AF8: null, TP9: null, TP10: null });
    resetSensorSignalVisuals("idle");
    for (const id of ["slBatteryVal", "slKpiPrimary", "slKpiSecondary"]) setBoundText(document.getElementById(id), "—");
    if (msg) msg.textContent = "Демо-симуляция остановлена.";
  }

  // The stage follows recording state only. Saving a session requires a separate acknowledgement.
  // Mounted controls persist across locale changes. Bind their source labels only once.
  function labScale(id,ending) {
    // The device payload is clarity (higher means clearer), never tension.
    const node=el("select",{id,className:"is-hidden","aria-hidden":"true",tabindex:-1},
      el("option",{value:""}),[1,2,3,4,5].map(i=>el("option",{value:i},i)));
    const title=ending?"Ясность сейчас":"Ясность до сеанса";
    const keys=[1,2,3,4,5].map(n=>labButton(n,()=>{
      node.value=node.value===String(n)?"":String(n);
      keys.forEach((b,i)=>b.setAttribute("aria-pressed",String(node.value===String(i+1))));
    },"choice-btn",{"aria-pressed":"false"}));
    return el("div",{className:"xl-scale "+(ending?"is-after":"is-before"),role:"group","aria-label":title},
      labActions(el("b",null,title),el("small",null,"По желанию")),node,el("div",{className:"xl-scale-keys"},keys),
      labActions(el("small",null,"Трудно думать"),el("small",null,"Очень ясно")));
  }

  let sensorSphere=null, localClip=null;
  function showSensorSphere(on) {
    const canvas=document.getElementById("slOriginalSphere");
    if(!canvas)return;
    const visible=on&&state.activeTab==="lab"&&state.labSubTab==="sensor"&&!isMobileViewport()&&!slState.hideOrb;
    if(!visible){sensorSphere?.destroy?.();sensorSphere=null;return;}
    if(!sensorSphere && window.YamirLivingSphere?.mount) {
      sensorSphere=window.YamirLivingSphere.mount(canvas);
      sensorSphere?.setState?.("dmn_rest");
      sensorSphere?.setTheme(document.documentElement.dataset.theme||"light");
    }
  }

  function buildLocalMedia(){
    const file=el("input",{type:"file",accept:"audio/*,video/*",className:"is-hidden",tabindex:-1});
    const details=el("div",{className:"xl-clip"});
    const note=el("small",{"aria-live":"polite"});
    const add=labButton("Добавить аудио или видео",()=>file.click(),"link-btn is-accent");
    function reset(){
      if(localClip){
        localClip.player.pause();localClip.player.removeAttribute("src");localClip.player.load();
        URL.revokeObjectURL(localClip.url);localClip=null;
      }
      clear(details);file.value="";clear(note);
      setBoundText(add,"Добавить аудио или видео");
    }
    file.addEventListener("change",()=>{
      const f=file.files?.[0];if(!f)return;
      if(!/^(audio|video)\//.test(f.type)){setBoundText(note,"Выбери файл аудио или видео.");return;}
      reset();
      const video=f.type.startsWith("video/");
      const url=URL.createObjectURL(f);
      const player=el(video?"video":"audio",{controls:"",playsinline:"",preload:"metadata"});
      player.muted=video;player.src=url;
      const sync=el("input",{type:"checkbox"});
      localClip={url,player,sync};
      player.addEventListener("play",()=>window.YamirAudioProtocols?.stopIfActive("manual"));
      player.addEventListener("error",()=>{if(localClip?.url===url)setBoundText(note,"Этот формат не воспроизводится. Выбери другой файл.");});
      details.appendChild(el("div",{className:"xl-stack"},labText(f.name),player,
        el("label",null,sync,"Воспроизводить между метками начала и конца"),
        labButton("Убрать файл",reset)));
      setBoundText(add,"Заменить");
    });
    window.addEventListener("pagehide",e=>{if(!e.persisted)reset();});
    return el("details",{className:"xl-config xl-media"},el("summary",null,"Медиа сеанса"),
      el("div",{className:"xl-stack"},file,details,add,note,el("small",null,"Только в этой вкладке. Файл не загружается на сервер.")));
  }

  function updateSensorSetupSummary(){
    const node=document.getElementById("slSetupSummary");
    if(!node)return;
    const trial=getSelectedSensorTrial();
    const on=!!trial&&document.getElementById("slTrialPushToggle")?.checked&&slState.mode!=="local_sim";
    const delay=document.getElementById("slTrialPushDelay")?.value;
    const device=slState.mode==="local_sim"?"Симулятор":isPhysicalMuse()?"Muse S Athena":"Polar BLE";
    const tpl=document.getElementById("slTemplateSelect")?.selectedOptions?.[0]?.textContent;
    clear(node);
    node.appendChild(el("b",null,device));
    node.appendChild(el("small",null, on&&delay ? ["Напомнить через"," ",delay," ","мин"] : tpl||"Настроить"));
  }
  function updateSessionFocus() {
    updateSensorSetupSummary();
    const host=document.getElementById("slFocus");
    if(!host)return;
    const trial=getSelectedSensorTrial();
    const active=slState.running||slState.connecting;
    const mark=slState.sessionMarkers?.filter(x=>x.phaseRole).at(-1);
    const phase=slState.activePhase?1:slState.running&&mark?.phaseRole==="stop"?2:0;
    const ended=document.getElementById("slStageRail")?.dataset.stage==="after";
    const id=trial?.trial_id||"";
    const plan=scheduledChecks.get(id);
    const key=JSON.stringify([id,trial?.question,slState.mode,active,ended,phase,I18N.isEn(),plan?.kind,plan?.delay,plan?.after,getActiveTrialsForSensorLab().length]);
    if(host.dataset.key===key)return;
    host.dataset.key=key;
    clear(host);
    host.closest?.("#labSensorHost")?.classList.toggle("xl-bound",!!trial);
    const title=trial?labPlain(trial.question||trialName(trial)):I18N.t("Свободный сеанс");
    const available=getActiveTrialsForSensorLab();
    if(!active&&!ended&&available.length){
      const switchMode=bound=>{
        if(slState.sessionBinding)return;
        const setup=document.getElementById("slSetup");
        if(setup)setup.open=bound;
        slState.activeTrialId=bound?(available.find(t=>t.trial_id===state.labFocusedTrialId)||available[0]).trial_id:"";
        renderSensorLabHypothesisBox();syncSensorPhaseUI();
      };
      host.appendChild(el("div",{className:"xl-toggle xl-modes"},
        labButton(I18N.t("По эксперименту"),()=>switchMode(true),"choice-btn",{"aria-pressed":String(!!trial)}),
        labButton(I18N.t("Свободный сеанс"),()=>switchMode(false),"choice-btn",{"aria-pressed":String(!trial)})));
    }
    if(trial||active||!available.length||ended)host.appendChild(el("h2",null,labText(title)));
    if(trial&& !ended){
      const desc=getActivePhaseDescriptor(trial);
      if(desc.isStim){
        const steps=[I18N.t("До NEEM"),I18N.t("Во время"),I18N.t("После")];
        host.appendChild(el("div",{className:"xl-phases"},steps.map((s,i)=>el("span",{"aria-current":i===phase?"step":null},s))));
      }
      if(!active)host.appendChild(el("p",null,labText(labConditionText(trial,false))));
      if(plan?.after)host.appendChild(el("small",null,I18N.t("Замер после записи")," · ",cogShortName(plan.kind)," · ",plan.delay?[plan.delay," ","мин"]:I18N.t("Сразу")));
    }
    if(!active&&trial&&!plan)host.appendChild(labButton(I18N.t("Замеры по плану"),()=>{state.cogPlanTrial=id;state.cogStudioMode="plan";state.labSubTab="tests";renderLab();}));
    if(ended)host.appendChild(labButton(I18N.t("Новый сеанс"),()=>{
      const rail=document.getElementById("slStageRail");rail.dataset.stage="ready-again";
      slState.sessionMarkers=[];renderSensorMarkersList();syncSensorPhaseUI();
    },"choice-btn"));
  }

  function announceTestWindow(){
    const now=Date.now();
    for(const [id,p] of scheduledChecks){
      if(!p.after)continue;
      const s=(state.labData?.sensor_sessions||[]).find(x=>x.trial_id===id&&x.date===state.todayLocalDate&&x.ended_at&&x.recording_status==="completed"&&Date.parse(x.ended_at)>=p.createdAt);
      if(!s||p.skip===s.session_id||p.notified===s.session_id)continue;
      const ms=Date.parse(s.ended_at)+p.delay*60000;
      if(!Number.isFinite(ms)||ms<now-300000||ms>now+86400000)continue;
      if(p.alarm)clearTimeout(p.alarm);
      p.alarm=setTimeout(()=>{
        if(scheduledChecks.get(id)!==p||Date.now()>=ms+300000||p.skip===s.session_id||cogLive)return;
        if(state.labData?.cognitive_assessments?.some(r=>r.linked_session_id===s.session_id&&r.kind===p.kind))return;
        p.notified=s.session_id;
        notify(I18N.t("Пора пройти замер в Когнитивной студии"));
        const link=document.getElementById("xlTestDue");
        if(link)link.remove();
        const btn=labButton([cogShortName(p.kind)," · ",I18N.t("Открыть тест")],()=>{
          state.cogPlanTrial=id;state.labSubTab="tests";state.cogStudioMode="plan";switchTab("lab");btn.remove();
        },"primary-btn",{id:"xlTestDue"});
        document.body.appendChild(btn);setTimeout(()=>btn.remove(),Math.max(1,ms+300000-Date.now()));
      },Math.max(0,ms-now));
    }
  }


  function syncLabSessionStage() {
    const rail = document.getElementById("slStageRail");
    if (!rail) return;
    const sameDevice = rail.dataset.device === slState.mode;
    const ended = sameDevice && (rail.dataset.stage === "live" || rail.dataset.stage === "after");
    const stage = slState.running ? "live" : slState.connecting ? "link" : ended ? "after" : "ready";
    const lang = I18N.isEn() ? "en" : "ru";
    if (sameDevice && rail.dataset.stage === stage && rail.dataset.lang === lang) return;
    rail.dataset.device = slState.mode;
    rail.dataset.stage = stage;
    rail.dataset.lang = lang;
    const labels = lang === "en" ? ["Setup", "Recording", "Afterwards"] : ["Подготовка", "Запись", "После"];
    const index = stage === "after" ? 2 : stage === "live" ? 1 : 0;
    if (stage === "link") labels[0] = lang === "en" ? "Connecting" : "Подключение";
    clear(rail);
    labels.forEach((text, i) => rail.appendChild(el("li", {
      "aria-current": i === index ? "step" : null, textContent: text,
    })));
    const wrap = document.getElementById("labSensorHost");
    if (wrap) {
      wrap.dataset.step = stage;
      wrap.classList.toggle("sl-shows-eeg", isSensorMuseMode(slState.mode));
    }
    const hint = document.getElementById("slStageHint");
    if (hint) {
      hint.textContent = lang === "en"
        ? ["Choose the device and check the experiment before starting.", "Markers record time only. They do not operate the device.", "Check the session status. Saved results appear in Recent sessions."][index]
        : ["Выберите прибор и проверьте связь с экспериментом.", "Метки фиксируют время. Прибором они не управляют.", "Проверьте статус. Сохранённые записи появятся в недавних сеансах."][index];
    }
  }

  function ensureSensorLabMounted() {
    const host = document.getElementById("labSensorHost");
    if (!host) return;
    if (!slState.mounted) {
      slState.mounted = true;
      const devSel = el(
        "select",
        {
          id: "slDeviceMode",
          className: "select-input",
          "aria-label": "Выбор прибора",
          onChange: (e) => {
            if (slState.simTimer) {
              clearInterval(slState.simTimer);
              slState.simTimer = null;
            }
            slState.mode = e.target.value;
            resetSensorModeUi();
            const devList = document.getElementById("slIosDeviceList");
            if (devList) clear(devList);
            if (slState.mode.startsWith("ios:") && hasNativeIOS()) {
              postNativeIOS({ cmd: "selectSensorFamily", family: slState.mode.slice(4) });
            }
            updateSensorButtons(slState.running, slState.connecting);
          },
        },
        hasNativeIOS()
          ? [
              el("option", { value: "ios:muse_athena", textContent: "Muse S Athena (Bluetooth iPhone)" }),
              el("option", { value: "ios:polar_ble", textContent: "Polar BLE (Bluetooth iPhone)" }),
            ]
          : null,
        state.todayData?.neurolab_enabled && el("option", { value: "mac_muse", textContent: "Muse S Athena (Mac мост :8797)" }),
        el("option", { value: "web_ble_hr", textContent: "Polar BLE (Web Bluetooth)" }),
        el("option", { value: "local_sim", textContent: "Симулятор ритмов (демо)" })
      );
      if (hasNativeIOS()) slState.mode = "ios:muse_athena";
      devSel.value = slState.mode;

      const tplSel = el(
        "select",
        {
          id: "slTemplateSelect",
          className: "select-input",
          "aria-label": "Режим сеанса",
          onChange: (e) => {
            const tplVal = String(e.target.value || "office_focus");
            slState.templateSyncLockUntilMs = Date.now() + 1500;
            slState.musePresetPref = "auto";
            slState.museLedOverride = null;
            slState.lowBatteryGuard = false;
            const profile = resolveMuseAutoProfile(tplVal, slState.batteryPct);
            slState.museLedEnabled = profile.led;
            syncMuseHardwareControlsUi();
            pushMuseHardwareModeToIos(true);
            window.YamirAudioProtocols?.setTemplate(tplVal);
            notify(isPhysicalMuse() ? `${profile.titleRu}: ${profile.autoSummaryRu}` : e.target.selectedOptions[0].textContent);
          },
        },
        el("option", { value: "office_focus", textContent: "Рабочий фокус" }),
        el("option", { value: "dmn_incubation", textContent: "Инкубация / Раздумье" }),
        el("option", { value: "breath_reset", textContent: "Дыхательный сброс" }),
        el("option", { value: "evening_winddown", textContent: "Вечернее торможение" }),
        el("option", { id: "slOvernightOption", value: "overnight_sleep", textContent: "Ночной сон (Muse)" })
      );

      const autoProfileRow = el("div", {
        id: "slAutoProfileSummary",
        className: "sl-auto-profile is-hidden",
        textContent: "",
      });

      const musePresetSel = el(
        "select",
        {
          id: "slMusePresetSelect",
          className: "select-input",
          "aria-label": "Пресет Muse S Athena",
          onChange: (e) => {
            slState.musePresetPref = String(e.target.value || "auto");
            const resetAll = slState.musePresetPref === "auto" && slState.museLedOverride === null;
            syncMuseHardwareControlsUi();
            pushMuseHardwareModeToIos(resetAll);
          },
        },
        el("option", { value: "auto", textContent: "Пресет: Авто по режиму" }),
        el("option", { value: "p1041", textContent: "p1041 · День (16ch fNIRS)" }),
        el("option", { value: "p1035", textContent: "p1035 · Сон + 4ch оптика" }),
        el("option", { value: "p1021", textContent: "p1021 · Сон без оптики (макс. ч)" })
      );
      musePresetSel.value = slState.musePresetPref || "auto";

      const museHwBar = el(
        "div",
        { id: "slMuseHwBar", className: "form-actions sl-hw-bar is-hidden" },
        musePresetSel,
        el("button", {
          id: "btnSlLedToggle",
          type: "button",
          className: "choice-btn",
          "aria-pressed": "false",
          textContent: "LED: вкл",
          onClick: () => {
            const curTpl = document.getElementById("slTemplateSelect")?.value || "office_focus";
            const currentEff = slState.running
              ? Boolean(slState.liveLedEnabled)
              : (slState.museLedOverride !== null ? Boolean(slState.museLedOverride) : defaultLedForTemplate(curTpl));
            slState.museLedOverride = !currentEff;
            slState.museLedEnabled = slState.museLedOverride;
            syncMuseHardwareControlsUi();
            pushMuseHardwareModeToIos(false);
          },
        }),
        el("button", {
          id: "btnSlPowerBench",
          type: "button",
          className: "choice-btn",
          disabled: true,
          textContent: "Замер µA (3 пресета)",
          onClick: () => {
            if (!hasNativeIOS()) return;
            if (slState.powerBenchRunning) {
              postNativeIOS({ cmd: "stopPowerBenchmark" });
            } else {
              postNativeIOS({ cmd: "startPowerBenchmark", stepSec: 20 });
              notify("Запущен замер µA: p1041 → p1035 → p1021 (~60 с)");
            }
          },
        })
      );

      const museEngDetails = el(
        "details",
        { id: "slMuseEngDetails", className: "sl-eng-fold is-hidden" },
        el("summary", { textContent: "Инженерно · пресет, LED и замер µA" }),
        museHwBar
      );

      const subjSel=labScale("slSubjScore",false);

      const bandSpecs = [
        { name: "Theta", series: "sleep" },
        { name: "Alpha", series: "steps" },
        { name: "Beta", series: "weight" },
        { name: "Gamma", series: "temp" },
      ];
      const bandsBox = el(
        "div",
        { className: "band-bars" },
        bandSpecs.map((b) =>
          el(
            "div",
            { className: "band-bar-row", "data-series": b.series },
            el("span", { textContent: b.name }),
            svgEl(
              "svg",
              { viewBox: "0 0 100 10", preserveAspectRatio: "none", width: "100%", height: "10", "aria-hidden": "true" },
              svgEl("rect", { x: 0, y: 0, width: 100, height: 10, rx: 5, fill: "var(--sub)" }),
              svgEl("rect", { id: `slBandRect${b.name}`, x: 0, y: 0, width: 0, height: 10, rx: 5, fill: "var(--series)" })
            ),
            el("strong", { id: `slBandVal${b.name}`, className: "tabular", textContent: "—" })
          )
        )
      );

      const iosPanel = el(
        "div",
        { id: "slIosBlePanel", className: hasNativeIOS() ? "form-actions" : "form-actions is-hidden" },
        el("button", { type: "button", className: "choice-btn", textContent: "Поиск BLE на iPhone", onClick: () => postNativeIOS({ cmd: "scanBLE", family: slState.mode.slice(4) }) }),
        el("div", { id: "slIosDeviceList" })
      );

      const eegVisualWrap = el(
        "div",
        { id: "slEegVisualWrap", className: "sl-eeg-visual-wrap" },
        el("div", { id: "slMobileContactsRow", className: "mobile-only sl-mob-contacts-wrap" }, buildMobileContactsStrip(slState.contacts)),
        el("div", { id: "slHeadDiagramHost", className: "desktop-only sl-eeg-stage" }, buildMuseHeadDiagramSvg(slState.contacts, "desktop")),
        el("div", { id: "slMobileWaveHost", className: "mobile-only sl-eeg-stage" }, buildMuseHeadDiagramSvg(slState.contacts, "mobile")),
        el("small", { id: "slWaveCaption", className: "sl-signal-caption", textContent: "Подключите Muse S Athena, чтобы увидеть живые волны ЭЭГ по 4 каналам." })
      );

      const bandsSection = el(
        "div",
        { id: "slBandsSection", className: "sl-bands-section" },
        el("div", { className: "between sl-bands-head" }, el("b", { textContent: "Мощность диапазонов" }), el("small", { id: "slBandsHint", textContent: "Относительные доли (4–45 Гц, без Delta)" })),
        bandsBox
      );

      const phaseBox = el(
        "div",
        { className: "sl-phase-box" },
        el("h3", { textContent: "Отметки сеанса" }),
        el("small", { id: "slPhaseStatus", textContent: "" }),
        el(
          "div",
          { className: "sl-phase-btns" },
          el("button", {
            id: "btnSlPhaseStart",
            type: "button",
            className: "primary-btn",
            textContent: "",
            onClick: () => logSensorPhaseEvent("start"),
          }),
          el("button", {
            id: "btnSlPhaseStop",
            type: "button",
            className: "choice-btn",
            textContent: "",
            onClick: () => logSensorPhaseEvent("stop"),
          }),
          hasNativeIOS()
            ? el("button", {
                id: "btnSlBackfillEpochs",
                type: "button",
                className: "link-btn is-accent",
                textContent: "Догрузить 30с ряды с iPhone",
                onClick: () => {
                  postNativeIOS({ cmd: "syncSavedEpochs" });
                  notify("Запрошена догрузка 30-сек рядов с iPhone…");
                },
              })
            : null
        )
      );

      const leftCard = el(
        "section",
        { className: "panel sensor-panel" },
        el("div",{id:"slFocus",className:"xl-focus"}),
        el("div",{className:"xl-instrument"},
          el("canvas",{id:"slOriginalSphere","aria-hidden":"true"}),
          el("div",null,el("h3",{id:"slTitle"}),el("strong",{id:"slTimerLine",className:"sensor-timer",textContent:"00:00"}))),

        el("ol", { id: "slStageRail", className: "sl-stage-rail", "aria-live": "polite" }),
        el("div", { className: "between sl-status-bar" }, el("span", { id: "slConnectionChip", className: "chip-pill is-brand", textContent: "Проверка моста…" }), el("small", { id: "slFitStatusLine", textContent: "Подключите прибор, чтобы проверить посадку" })),
        el("details",{className:"xl-config xl-settings",id:"slSetup",onChange:updateSensorSetupSummary},
          el("summary",null,el("span",{id:"slSetupSummary"})),
          el("div",{className:"xl-stack"},
            el("div",{className:"form-actions sl-setup-grid"},devSel,tplSel),
            el("div",{id:"slHypothesisHost",className:"sl-hyp-host is-hidden"}))),
        autoProfileRow,
        iosPanel,
        museEngDetails,
        buildLocalMedia(),
        el("small", { id: "slStageHint", className: "sl-stage-hint" }),
        subjSel,
        phaseBox,
        labScale("slSubjScoreAfter",true),
        el("small", { id: "slStatusMsg", textContent: "" }),
        el(
          "div",
          { className: "form-actions sl-primary-actions" },
          el("button", { id: "btnSlStart", type: "button", className: "primary-btn", textContent: slState.mode === "mac_muse" ? "Подключить Muse и начать" : "Начать сеанс", onClick: startSensorLabSession }),
          el("button", { id: "btnSlStop", type: "button", className: "choice-btn", textContent: "Завершить", disabled: true, onClick: stopSensorLabSession }),
          el("button", {
            id: "btnSlCalib",
            type: "button",
            className: "link-btn is-accent",
            textContent: "Калибровать",
            disabled: true,
            onClick: () => {
              if (!isPhysicalMuse()) return;
              if (!slState.running) {
                notify("Сначала подключите Muse и начните сеанс");
                return;
              }
              if (String(slState.mode).startsWith("ios:") && hasNativeIOS()) postNativeIOS({ cmd: "startCalibration" });
              else if (slState.mode === "mac_muse") apiPost("/api/v1/sensorlab/mac/calibration/start", {}).catch(() => {});
              notify(I18N.isEn() ? "Calibration requested." : "Запрос на калибровку отправлен.");
            },
          }),
          el("button", {
            id: "btnSlBreath",
            type: "button",
            className: "link-btn is-dim",
            onClick: () => {
              if (hasNativeIOS()) {
                postNativeIOS({ cmd: "startBreath" });
                notify("Запущен дыхательный ритм (5 мин) на iPhone");
              } else {
                const tplNode = document.getElementById("slTemplateSelect");
                if (tplNode) tplNode.value = "breath_reset";
                window.YamirAudioProtocols?.setTemplate("breath_reset");
                notify("Выбран шаблон «Дыхательный сброс» (цикличный вздох 5 мин)");
              }
            },
          }, makeIcon("wind", 16), "Дыхание 5 мин")
        ),
      );
      const signalCard=el("section",{className:"panel xl-signal"},
        el("h3",null,"Сигнал прибора"),eegVisualWrap,
        el("details", { className: "sl-extra sl-signal-extra" },
          el("summary", null, "Спектр", " · ", "Мощность диапазонов"), buildSensorSpectrumBlock(), bandsSection),
        el(
          "div",
          { className: "sl-kpis" },
          el("div", { className: "sl-kpi" }, el("span", { textContent: "Заряд" }), el("strong", { id: "slBatteryVal", textContent: "—" })),
          el("div", { className: "sl-kpi" }, el("span", { id: "slPrimaryLabel" }), el("strong", { id: "slKpiPrimary", textContent: "—" })),
          el("div", { className: "sl-kpi" }, el("span", { id: "slSecondaryLabel" }), el("strong", { id: "slKpiSecondary", textContent: "—" })),
          el("div", { className: "sl-kpi" }, el("span", { textContent: "Калибровка" }), el("strong", { id: "slKpiCalib", textContent: "—" }))
        ),
        el(
          "div",
          { id: "slOvernightKpis", className: "sl-overnight-kpis is-hidden" },
          el(
            "div",
            { className: "sl-kpi" },
            el("span", { textContent: "Пресет · Ток (µA)" }),
            el("strong", { id: "slPowerVal", className: "tabular", textContent: "p1041 · LED вкл" }),
            el("small", { id: "slPowerSub", className: "sl-kpi-sub", textContent: "" })
          ),
          el(
            "div",
            { className: "sl-kpi" },
            el("span", { textContent: "Поза (акселерометр)" }),
            el("strong", { id: "slPostureVal", textContent: "—" }),
            el("small", { id: "slPostureSub", className: "sl-kpi-sub tabular", textContent: "" })
          ),
          el(
            "div",
            { className: "sl-kpi" },
            el("span", { textContent: "Флеш на диск (30с)" }),
            el("strong", { id: "slDiskFlushVal", className: "tabular", textContent: "Готов (30с)" }),
            el("small", { id: "slDiskFlushSub", className: "sl-kpi-sub", textContent: "0600 + авто-восст." })
          )
        ),
        el("div", { id: "slPowerBenchHost", className: "sl-bench-host is-hidden" })
      );


      const rightAside = el(
        "aside",
        { className: "sl-session-side" },signalCard,
        el("section", { className: "panel sl-events" },
          el("h3", { textContent: "Что происходит?" }),
          el("div", { id: "slQuickTagsHost", className: "sensor-tags-wrap" }),
          el("div", { id: "slSessionMarkersHost" })),
        el("details", { className: "sl-extra sl-audio-extra" },
          el("summary", { textContent: "Аудио-протоколы воздействия" }),
          el("div", { id: "slAudioProtocolsHost", className: "sl-audio-host" })),
        el("section", { className: "panel sl-history" },
          el("h3", { textContent: "Недавние сеансы" }),
          el("div", { id: "slRecentSessionsHost" }))
      );

      host.appendChild(el("div", { className: "xl-grid xl-sensor" }, leftCard, rightAside));
      document.getElementById("slAudioProtocolsHost")?.addEventListener("play",()=>localClip?.player.pause(),true);
      renderSensorMarkersList();
      syncSensorPhaseUI();
      const audioHost = document.getElementById("slAudioProtocolsHost");
      if (audioHost && window.YamirAudioProtocols) {
        window.YamirAudioProtocols.mount(audioHost, {
          getTemplateId: () => document.getElementById("slTemplateSelect")?.value || "office_focus",
          onMarker: (role, track, elapsedSec) => {
            logSensorAudioMarker(role, track, elapsedSec).catch(() => {});
          },
          notify,
        });
      }
      if (Array.isArray(slState.powerBenchmarks) && slState.powerBenchmarks.length) {
        slState.powerBenchSig = "";
        renderPowerBenchTable(slState.powerBenchmarks, slState.activePreset, slState.museLedEnabled);
      }
      if (slState.museLedOverride === null) {
        slState.museLedEnabled = defaultLedForTemplate(tplSel.value);
      }
      resetSensorModeUi();
      updateSensorButtons(slState.running, slState.connecting);
    }

    // Refresh hypothesis box, quick tags & recent sessions dynamically
    renderSensorLabHypothesisBox();
    syncSensorPhaseUI();
    const tagsHost = document.getElementById("slQuickTagsHost");
    if (tagsHost) {
      clear(tagsHost);
      const catalog = getTagCatalog();
      const ordered = [...new Set([...getFavoriteTagKeys(), ...Object.keys(catalog).slice(0, 11)])];
      const more = el("div", { className: "sensor-tags-wrap" });
      ordered.forEach((k, i) => {
        (i < 4 ? tagsHost : more).appendChild(
          el(
            "button",
            { type: "button", className: "stamp-btn", onClick: () => logSensorEventTag(k) },
            el("span", { className: "mobile-only stamp-ic", "aria-hidden": "true" }, makeIcon(tagIconName(k), 15)),
            isCustomTag(k) ? uSpan(catalog[k] || k) : el("span", { textContent: catalog[k] || k })
          )
        );
      });
      if (ordered.length > 4) {
        tagsHost.appendChild(el("details", { className: "sl-extra sl-more-tags" },
          el("summary", null, "Ещё", " · ", ordered.length - 4), more));
      }
      tagsHost.appendChild(el("button", { type: "button", className: "link-btn is-accent", onClick: openTagSetupSheet }, makeIcon("plus", 15), "Свой тег"));
    }

    const recentHost = document.getElementById("slRecentSessionsHost");
    if (recentHost) {
      clear(recentHost);
      const sessions = (state.labData && state.labData.sensor_sessions) || [];
      if (!sessions.length) {
        recentHost.appendChild(el("p", { textContent: "Завершённых сеансов пока нет." }));
      } else {
        sessions.slice(0, 5).forEach((s) => {
          const minsVal = s.duration_min != null ? Number(s.duration_min) : (s.duration_sec != null ? Number(s.duration_sec) / 60 : null);
          const mins = minsVal != null && Number.isFinite(minsVal) ? `${Math.round(minsVal)} мин` : "—";
          recentHost.appendChild(
            makeRowBtn(
              "brain",
              s.device_name || s.device_family || "Сеанс",
              `${formatShortDateRu(s.date)} · ${s.template_id || "сеанс"} · разбор`,
              mins,
              () => {
                if (String(s.device_family || "").includes("muse") || !s.device_family) {
                  openMuseDebriefSheet(s.session_id || "latest");
                } else {
                  state.timelineDate = String(s.date || "").slice(0, 10) || state.todayLocalDate;
                  state.timelineMode = "day";
                  switchTab("timeline");
                }
              }
            )
          );
        });
      }
    }
    pollMacSensorLab();
  }

  /* ==================== COGNITIVE STUDIO (Y2.5 · STATE CHECK + WARMUP TRAINING) ==================== */

  const COG_STUDIO_PRESENTATION = {
    pvt_60s: {
      name: "PVT-Lite",
      sub: "Бдительность и реакция",
      art: "pvt",
      help: "Дождитесь светящегося круга. Пауза между сигналами от 2 до 7 секунд.",
    },
    go_no_go_60s: {
      name: "Go / No-Go",
      sub: "Контроль импульса",
      art: "go",
      help: "Круг — нажимайте. Ромб — пропускайте.",
    },
    dsst_60s: {
      name: "DSST-Lite",
      sub: "Скорость обработки",
      art: "dsst",
      help: "Клавиши 1–9 или касание кнопки.",
    },
    stroop_60s: {
      name: "Строп",
      sub: "Цвет и значение слова",
      art: "stroop",
      help: "Например, для слова «Синий» в зелёном цвете выберите «Зелёный».",
    },
    n_back_2_90s: {
      name: "2-Back",
      sub: "Рабочая память",
      art: "memory",
      help: "В ряду А, Б, А нажмите на третьей букве. Первые две буквы запомните.",
    },
    schulte_5x5: {
      name: "Шульте 5×5",
      sub: "Поиск по порядку",
      art: "schulte",
      help: "Нажимайте числа по порядку от 1 до 25 или набирайте число и Enter.",
    },
  };

  const COG_FALLBACK_SPECS = {
    state_check: [
      {
        kind: "pvt_60s",
        mode: "state_check",
        duration_sec: 60,
        evidence_level: "C4",
        primary_metric_label_ru: "Медиана реакции",
        primary_unit: "ms",
        lower_is_better: true,
        protocol_version: "pvt_lite_v1",
        instruction_ru: "Нажимайте как можно быстрее, как только загорается сигнал. Не нажимайте заранее.",
        scientific_basis_ru: "Золотой стандарт чувствительности к недосыпу и накопленной усталости без эффекта заучивания (C4).",
        when_to_use_ru: "Утром после сна, до/после кофе или после сеанса Muse для объективной точки состояния.",
      },
      {
        kind: "go_no_go_60s",
        mode: "state_check",
        duration_sec: 60,
        evidence_level: "C3",
        primary_metric_label_ru: "Точность контроля",
        primary_unit: "%",
        lower_is_better: false,
        protocol_version: "go_no_go_v1",
        instruction_ru: "На сигнал Go (круг) нажимайте быстро; на редкий сигнал No-Go (ромб) удерживайтесь.",
        scientific_basis_ru: "Фиксирует импульсивность и истощение исполнительного контроля при перегрузке (C3).",
        when_to_use_ru: "После плотной серии встреч, перед сложным решением или в N-of-1 эксперименте.",
      },
      {
        kind: "dsst_60s",
        mode: "state_check",
        duration_sec: 60,
        evidence_level: "C4",
        primary_metric_label_ru: "Верных пар за 60 с",
        primary_unit: "верно",
        lower_is_better: false,
        protocol_version: "dsst_lite_v1",
        instruction_ru: "Сверяйте символ с ключом сверху и выбирайте соответствующую цифру 1–9. Ключ перемешивается каждый раз.",
        scientific_basis_ru: "Чувствительный маркер скорости обработки; рандомизация ключа убирает заучивание (C4).",
        when_to_use_ru: "Для сравнения ясных и «ватных» дней на Линии и в личных экспериментах.",
      },
    ],
    warmup_training: [
      {
        kind: "stroop_60s",
        mode: "warmup_training",
        duration_sec: 60,
        evidence_level: "C3",
        primary_metric_label_ru: "Цена интерференции",
        primary_unit: "ms",
        lower_is_better: true,
        protocol_version: "stroop_60s_v1",
        instruction_ru: "Выбирайте цвет чернил, игнорируя написанное слово.",
        scientific_basis_ru: "Короткое переключение внимания перед работой; не оценивает и не повышает IQ.",
        when_to_use_ru: "Когда нужно переключиться из переписок и созвонов в глубокую работу.",
      },
      {
        kind: "n_back_2_90s",
        mode: "warmup_training",
        duration_sec: 90,
        evidence_level: "C2",
        primary_metric_label_ru: "Точность совпадений",
        primary_unit: "%",
        lower_is_better: false,
        protocol_version: "n_back_2_90s_v1",
        instruction_ru: "Отмечайте совпадение, если текущая буква совпадает с той, что была 2 шага назад.",
        scientific_basis_ru: "Короткий разогрев рабочей памяти перед сложной задачей; перенос на общий IQ не подтверждён (C2).",
        when_to_use_ru: "Перед проектированием, сложным чтением или разбором архитектуры.",
      },
      {
        kind: "schulte_5x5",
        mode: "warmup_training",
        duration_sec: 45,
        evidence_level: "C2",
        primary_metric_label_ru: "Время прохождения",
        primary_unit: "сек",
        lower_is_better: true,
        protocol_version: "schulte_5x5_v1",
        instruction_ru: "Удерживайте взгляд ближе к центру сетки 5×5 и последовательно находите числа от 1 до 25.",
        scientific_basis_ru: "Разминка визуального сканирования; не измеряет интеллект и хранится отдельно от диагностики.",
        when_to_use_ru: "Короткая перезагрузка глаз и фокуса перед чтением документов.",
      },
    ],
  };

  const COG_DSST_SYMBOLS = ["●", "△", "◆", "✚", "☆", "□", "☰", "×", "◎"];
  const COG_STROOP_NAMES = ["Синий", "Зелёный", "Розовый", "Оранжевый"];
  const COG_NBACK_LETTERS = ["А", "К", "М", "Р", "Т", "У", "Ф", "Я"];
  const COG_PLURAL_RU = typeof Intl !== "undefined" && Intl.PluralRules ? new Intl.PluralRules("ru") : null;

  function cogShortName(kind) {
    const p = COG_STUDIO_PRESENTATION[kind];
    return p ? p.name : String(kind || "Проверка");
  }

  function cogHeading(kind) {
    const p = COG_STUDIO_PRESENTATION[kind];
    return p ? p.sub : "";
  }

  function formatCogDuration(spec) {
    return `${spec.kind === "schulte_5x5" ? "≈ " : ""}${spec.duration_sec} ${I18N.isEn() ? "s" : "с"}`;
  }

  function formatCogScoreRu(kind, score, unit) {
    if (score === null || score === undefined || !Number.isFinite(Number(score))) return "—";
    const num = Number(score);
    const numTxt = num.toLocaleString(I18N.isEn() ? "en-US" : "ru-RU", { maximumFractionDigits: 1 });
    if (kind === "dsst_60s") {
      if (I18N.isEn()) return `${numTxt}\u00A0${Math.round(num) === 1 ? "pair" : "pairs"}`;
      const cat = COG_PLURAL_RU ? COG_PLURAL_RU.select(Math.round(num)) : "many";
      const word = cat === "one" ? "пара" : cat === "few" ? "пары" : "пар";
      return `${numTxt}\u00A0${word}`;
    }
    const rawU = String(unit || "").trim();
    const u = I18N.isEn()
      ? (rawU === "мс" ? "ms" : rawU === "сек" || rawU === "с" ? "s" : rawU === "верно" ? "correct" : I18N.t(rawU))
      : (rawU === "ms" ? "мс" : rawU === "сек" ? "с" : rawU === "верно" ? "верно" : rawU);
    return u ? `${numTxt}\u00A0${u}` : numTxt;
  }

  function formatCogBaselineRange(spec, bl) {
    if (!bl || !bl.eligible) {
      const cnt = bl ? Number(bl.count_30d || 0) : 0;
      const req = bl ? Number(bl.min_required || 3) : 3;
      return I18N.t(`Собрано ${cnt} из ${req} замеров`);
    }
    const loTxt = Number(bl.p25_30d).toLocaleString(I18N.isEn() ? "en-US" : "ru-RU", { maximumFractionDigits: 1 });
    return I18N.t(`Обычно ${loTxt}–${formatCogScoreRu(spec.kind, bl.p75_30d, spec.primary_unit)}`);
  }

  function formatCogBaselineVerdict(spec, bl) {
    if (!bl || !bl.eligible) return "Личный диапазон появится после трёх завершённых проверок за 30 дней.";
    if (bl.status === "in_personal_norm") return "В вашем обычном диапазоне";
    if (bl.status === "better_than_norm") return spec.lower_is_better ? "Быстрее обычного" : "Выше обычного диапазона";
    if (bl.status === "slower_than_norm") return spec.lower_is_better ? "Медленнее обычного" : "Ниже обычного диапазона";
    return bl.summary_ru || "";
  }

  function buildModuleArrow() {
    return el("span", { className: "module-arrow", "aria-hidden": "true" });
  }

  function buildCogArt(kind) {
    const pres = COG_STUDIO_PRESENTATION[kind] || { art: "pvt" };
    const id = pres.art;
    const artNode = el("div", { className: `study-art art-${id}`, "aria-hidden": "true" });
    I18N.getCogArtParts(id).forEach((txt) => artNode.appendChild(el("span", { textContent: txt })));
    return artNode;
  }

  function extractLocalTimeFromIso(isoStr) {
    if (!isoStr || typeof isoStr !== "string") return { hhmm: "", minOfDay: null };
    const d = new Date(isoStr);
    if (!Number.isFinite(d.getTime())) return { hhmm: "", minOfDay: null };
    const h = d.getHours();
    const m = d.getMinutes();
    return {
      hhmm: `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`,
      minOfDay: h * 60 + m,
    };
  }

  function shuffleArr(arr) {
    const out = [...arr];
    for (let i = out.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [out[i], out[j]] = [out[j], out[i]];
    }
    return out;
  }

  function medianOf(nums) {
    if (!nums.length) return null;
    const s = [...nums].sort((a, b) => a - b);
    const lo = s[Math.floor((s.length - 1) / 2)];
    const hi = s[Math.floor(s.length / 2)];
    return Math.round(((lo + hi) / 2) * 10) / 10;
  }

  function cogZScore(events, count) {
    const prob = (events + 0.5) / (count + 1);
    let lo = -5;
    let hi = 5;
    for (let i = 0; i < 24; i++) {
      const x = (lo + hi) / 2;
      const t = 1 / (1 + 0.2316419 * Math.abs(x));
      const tail =
        (Math.exp(-0.5 * x * x) / Math.sqrt(2 * Math.PI)) *
        t *
        (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
      if ((x < 0 ? tail : 1 - tail) < prob) lo = x;
      else hi = x;
    }
    return (lo + hi) / 2;
  }

  function makeSafeEventToken(prefix) {
    const raw =
      (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function"
        ? globalThis.crypto.randomUUID()
        : `${Date.now()}-${Math.floor(Math.random() * 1e6)}`)
        .replace(/[^A-Za-z0-9._:-]/g, "");
    return `${prefix}-${raw}`.slice(0, 92);
  }

  let cogLive = null;

  function setAppShellInert(isInert) {
    [
      document.getElementById("mainRegion"),
      document.querySelector(".mobile-nav"),
      document.querySelector(".topbar"),
      document.getElementById("sheetLayer"),
    ].forEach((node) => {
      if (node) node.inert = Boolean(isInert);
    });
  }

  function stopCogTimers() {
    if (cogLive) {
      clearInterval(cogLive.ticker);
      clearTimeout(cogLive.next);
      cogLive.ticker = null;
      cogLive.next = null;
    }
    clearTimeout(state.cogWaitTimer);
    clearInterval(state.cogClockTimer);
  }

  function closeCogOverlay(silentAbort) {
    if (!cogLive) return;
    const { overlay, origin, spec, phase } = cogLive;
    stopCogTimers();
    cogLive = null;
    state.cogRun = null;
    overlay.remove();
    setAppShellInert(false);
    if (!silentAbort && phase === "result") {
      renderLab();
    }
    if (!silentAbort) {
      const target =
        origin && origin.isConnected
          ? origin
          : document.querySelector(`[data-protocol="${spec.kind}"]`);
      if (target) target.focus({ preventScroll: true });
    }
  }

  function abortCogOverlay() {
    if (!cogLive) return;
    const wasRunning = cogLive.phase === "run";
    closeCogOverlay(false);
    if (wasRunning) notify("Попытка прервана без сохранения");
  }

  function stopCogTest() {
    closeCogOverlay(true);
  }

  function jumpToCognitiveTimeline(latestEntry) {
    state.timelineLanes.add("mind");
    state.timelineMode = "day";
    const entryDate = latestEntry && latestEntry.date ? String(latestEntry.date).slice(0, 10) : state.todayLocalDate;
    state.timelineDate = entryDate || state.todayLocalDate;
    const tInfo = latestEntry && latestEntry.measured_at ? extractLocalTimeFromIso(latestEntry.measured_at) : { minOfDay: null };
    if (tInfo.minOfDay != null) {
      state.timelineCursor = Math.max(0, Math.min(1435, Math.round(tInfo.minOfDay / 5) * 5));
      state.timelineCursorDate = state.timelineDate;
    } else {
      state.timelineCursor = null;
      state.timelineCursorDate = null;
    }
    switchTab("timeline");
  }

  function openCogStudioOverlay(spec, originBtn, links={}) {
    if (cogLive) return;
    const warm = spec.mode === "warmup_training";
    const overlay = el("section", {
      className: "cog-overlay",
      role: "dialog",
      "aria-modal": "true",
      "aria-label": cogShortName(spec.kind),
    });
    const dismiss = el("button", {
      type: "button",
      className: "cog-dismiss",
      textContent: "×",
      "aria-label": "Закрыть без сохранения",
      onClick: abortCogOverlay,
    });
    const clock = el("span", { className: "cog-clock tabular", textContent: formatCogDuration(spec) });
    const content = el("div", { className: "cog-content" });
    const bar = el("div", { className: "cog-bar" }, el("b", { textContent: cogShortName(spec.kind) }), clock, dismiss);
    overlay.appendChild(bar);
    overlay.appendChild(content);

    cogLive = {
      spec,
      origin: originBtn || null,
      overlay,
      content,
      clock,
      dismiss,
      warm,
      phase: "instructions",
      ticker: null,
      next: null,
      keys: null,
      respond: null,
      linked_session_id: null,
      linked_trial_id: null,
      pendingPayload: null,
      saving: false,
    };
    state.cogRun = cogLive;
    setAppShellInert(true);
    document.body.appendChild(overlay);

    const pres = COG_STUDIO_PRESENTATION[spec.kind] || {};
    const details = el(
      "details",
      { className: "cog-details" },
      el("summary", { textContent: "Когда и зачем" }),
      spec.when_to_use_ru ? el("p", { textContent: spec.when_to_use_ru }) : null,
      spec.scientific_basis_ru ? el("p", { textContent: spec.scientific_basis_ru }) : null
    );

    const startBtn = el("button", {
      type: "button",
      className: "primary-btn cog-start",
      textContent: "Начать",
      onClick: beginCogSession,
    });

    const cover = el(
      "div",
      { className: "cog-cover" },
      buildCogArt(spec.kind),
      el("small", { className: "cog-mode", textContent: warm ? "Разминка внимания" : `Проверка состояния · ${spec.evidence_level || "C3"}` }),
      el("h2", { textContent: cogHeading(spec.kind) || spec.title_ru }),
      el("p", { textContent: spec.instruction_ru || "" }),
      pres.help ? el("p", { className: "cog-help", textContent: pres.help }) : null,
      details
    );

    if (!warm) {
      const addLinkSelect = (label, field, choices) => {
        if (!choices.size) return;
        const numbered = new Set(choices.values()).size !== choices.size;
        const select = el(
          "select",
          {
            className: "select-input",
            "aria-label": label,
            onChange: (e) => {
              if (cogLive?.overlay === overlay && cogLive.phase === "instructions") cogLive[field] = e.target.value || null;
            },
          },
          el("option", { value: "", textContent: I18N.isEn() ? "No link" : "Без связи" }),
          Array.from(choices, ([value, title], i) =>
            el("option", { value, "data-user-text": "1", textContent: numbered ? `${i + 1}. ${title}` : title })
          )
        );
        if(links[field]&&choices.has(links[field])){select.value=links[field];cogLive[field]=links[field];}
        cover.appendChild(el("label", { className: "cog-option" }, label, select));
      };

      const todayIso = state.todayLocalDate || state.targetDate;
      const sessions = new Map();
      const sensorSessions = state.labData?.sensor_sessions;
      for (const s of Array.isArray(sensorSessions) ? sensorSessions : []) {
        if (typeof s?.session_id !== "string" || !s.session_id.trim()) continue;
        if (s.device_family && s.device_family !== "muse_athena" && s.session_id!==links.linked_session_id) continue;
        if (!todayIso || String(s.date || "").slice(0, 10) !== todayIso) continue;
        const { hhmm } = extractLocalTimeFromIso(s.started_at);
        sessions.set(s.session_id, [hhmm, s.label || s.template_id || "Muse"].filter(Boolean).join(" · "));
      }
      addLinkSelect(links.linked_session_id ? I18N.t("Сеанс SensorLab") : "Сеанс Muse", "linked_session_id", sessions);

      const trials = new Map();
      const excluded = new Set();
      const collectTrials = (rows, defaultStatus) => {
        for (const tr of Array.isArray(rows) ? rows : []) {
          const id = tr?.trial_id;
          if (typeof id !== "string" || !id.trim()) continue;
          if ((tr.status ?? defaultStatus) !== "active" || tr.closed_at || isRadarIdea(tr)) excluded.add(id);
          else trials.set(id, trialName(tr));
        }
      };
      // Today omits status. A closed plan or radar idea must not reappear via a stale copy.
      collectTrials(state.todayData?.active_trials, "active");
      collectTrials(state.labData?.trials);
      for (const id of excluded) trials.delete(id);
      addLinkSelect("Эксперимент", "linked_trial_id", trials);
    }

    cover.appendChild(startBtn);
    cover.appendChild(
      el("small", { textContent: warm ? "Только история разминок · не влияет на норму" : "Результат появится на Линии · Не диагноз" })
    );
    content.appendChild(cover);
    startBtn.focus({ preventScroll: true });
  }

  function cogAfter(delayMs, callback) {
    const session = cogLive;
    if (!session) return;
    clearTimeout(session.next);
    session.next = setTimeout(() => {
      if (cogLive !== session || session.phase !== "run") return;
      if (performance.now() >= session.end) finishCogSession();
      else callback();
    }, delayMs);
  }

  function cogAnswer(value) {
    if (!cogLive || cogLive.phase !== "run") return;
    const now = performance.now();
    if (now >= cogLive.end) {
      finishCogSession();
      return;
    }
    if (typeof cogLive.respond === "function") cogLive.respond(value, now - cogLive.shown);
  }

  function beginCogSession() {
    if (!cogLive || cogLive.phase !== "instructions") return;
    const s = cogLive;
    const spec = s.spec;
    const start = performance.now();
    const untimed = spec.kind === "schulte_5x5";
    const totalSec = untimed ? 300 : Number(spec.duration_sec || 60);

    const tip = el("p", { className: "cog-tip", role: "status" });
    const stage = el("div", { className: "cog-stage" });
    const progress = el("progress", { className: "cog-progress", max: totalSec, value: 0, "aria-label": "Прошло времени" });

    Object.assign(s, {
      phase: "run",
      start,
      end: start + totalSec * 1000,
      tip,
      stage,
      progress,
      times: [],
      hits: 0,
      correct: 0,
      misses: 0,
      errors: 0,
      early: 0,
      trials: 0,
      falseAlarms: 0,
      shown: start,
      keys: null,
      respond: null,
    });
    s.overlay.dataset.kind = spec.kind;
    s.content.scrollTop = 0;
    clear(s.content);
    s.content.appendChild(progress);
    s.content.appendChild(el("div", { className: "cog-work" }, stage, tip));
    s.content.tabIndex = -1;
    s.content.focus({ preventScroll: true });

    const tick = () => {
      if (cogLive !== s || s.phase !== "run") return;
      const now = performance.now();
      if (now >= s.end) {
        finishCogSession();
        return;
      }
      const elapsedSec = (now - start) / 1000;
      progress.value = elapsedSec;
      s.clock.textContent = untimed
        ? `${(Math.round(elapsedSec * 10) / 10).toLocaleString(I18N.isEn() ? "en-US" : "ru-RU", { maximumFractionDigits: 1 })} ${I18N.isEn() ? "s" : "с"}`
        : formatMmSs(Math.ceil((s.end - now) / 1000));
    };
    s.ticker = setInterval(tick, 100);
    tick();

    if (spec.kind === "pvt_60s") runCogPvt(s);
    else if (spec.kind === "go_no_go_60s") runCogGoNoGo(s);
    else if (spec.kind === "dsst_60s") runCogDsst(s);
    else if (spec.kind === "stroop_60s") runCogStroop(s);
    else if (spec.kind === "n_back_2_90s") runCogNBack(s);
    else if (spec.kind === "schulte_5x5") runCogSchulte(s);
  }

  function makeCogTapField(s, restCaption) {
    const signal = el("span", { className: "cue-mark" });
    const text = el("span", { className: "cue-caption", textContent: restCaption });
    const area = el("button", { type: "button", className: "tap-field", onClick: () => cogAnswer(0) }, signal, text);
    s.stage.appendChild(area);
    s.keys = (e) => {
      if (e.code === "Space" || e.key === "Enter") cogAnswer(0);
    };
    return (cueState) => {
      area.dataset.cue = cueState;
      const labels = { rest: restCaption, go: "Нажать", skip: "Удержаться", hit: "Принято", early: "Рано", miss: "Пропуск" };
      text.textContent = labels[cueState] || restCaption;
    };
  }

  function runCogPvt(s) {
    const paint = makeCogTapField(s, "Ждите сигнала");
    const wait = (hint) => {
      s.lit = false;
      paint("rest");
      s.tip.textContent = hint || "Пробел или касание";
      cogAfter(2000 + Math.floor(Math.random() * 5001), () => {
        s.shown = performance.now();
        s.lit = true;
        paint("go");
        cogAfter(3000, () => {
          s.misses += 1;
          wait("Пропуск · дождитесь следующего круга");
        });
      });
    };
    s.respond = (_, rt) => {
      if (!s.lit || rt < 80) {
        s.early += 1;
        wait("Рано · подождите, пока загорится круг");
        return;
      }
      if (rt > 3000) {
        s.misses += 1;
        wait("Пробел или касание");
        return;
      }
      s.times.push(rt);
      wait("Ответ принят · ждите следующего сигнала");
    };
    wait("Пробел или касание");
  }

  function runCogGoNoGo(s) {
    const paint = makeCogTapField(s, "Смотрите в центр");
    const pattern = shuffleArr(Array(36).fill(true).concat(Array(12).fill(false)));
    let index = 0;
    const next = () => {
      if (index >= pattern.length) return;
      const isGo = pattern[index++];
      s.hit = false;
      s.ready = true;
      s.shown = performance.now();
      paint(isGo ? "go" : "skip");
      cogAfter(950, () => {
        s.ready = false;
        if (isGo && !s.hit) s.misses += 1;
        if (!isGo && s.hit) s.falseAlarms += 1;
        if (s.hit === isGo) s.correct += 1;
        s.trials += 1;
        paint("rest");
        cogAfter(290, next);
      });
    };
    s.respond = (_, rt) => {
      if (!s.ready || s.hit) return;
      s.hit = true;
      if (pattern[index - 1] && rt >= 80 && rt <= 3000) s.times.push(rt);
      paint("hit");
    };
    s.tip.textContent = "Круг — нажмите. Ромб — пропустите. Пробел или касание.";
    cogAfter(250, next);
  }

  function makeCogKeypad(s, labels, className) {
    const pad = el("div", { className });
    labels.forEach((lbl, idx) => {
      pad.appendChild(
        el("button", {
          type: "button",
          className: "answer-key",
          textContent: String(lbl),
          "data-index": String(idx + 1),
          onClick: () => cogAnswer(idx),
        })
      );
    });
    s.stage.appendChild(pad);
    s.keys = (e) => {
      if (/^[1-9]$/.test(e.key) && Number(e.key) <= labels.length) cogAnswer(Number(e.key) - 1);
    };
  }

  function runCogDsst(s) {
    const key = shuffleArr(COG_DSST_SYMBOLS);
    const legend = el(
      "div",
      { className: "cipher-legend" },
      key.map((sym, i) => el("span", null, el("b", { textContent: sym }), el("small", { textContent: String(i + 1) })))
    );
    const symbolNode = el("div", { className: "test-symbol" });
    const indices = [0, 1, 2, 3, 4, 5, 6, 7, 8];
    const next = () => {
      const choices = indices.filter((x) => x !== s.target);
      s.target = choices[Math.floor(Math.random() * choices.length)];
      symbolNode.textContent = key[s.target];
      s.tip.textContent = `Клавиши 1–9 · ответов ${s.trials}`;
    };
    s.respond = (i) => {
      if (i === s.target) s.correct += 1;
      else s.errors += 1;
      s.trials += 1;
      if (s.trials >= 300) {
        s.respond = () => {};
        s.tip.textContent = "Достигнут предел ответов. Дождитесь окончания таймера.";
        return;
      }
      next();
    };
    s.stage.appendChild(legend);
    s.stage.appendChild(symbolNode);
    makeCogKeypad(s, [1, 2, 3, 4, 5, 6, 7, 8, 9], "cipher-pad");
    next();
  }

  function runCogStroop(s) {
    const stroopNames = I18N.getStroopNames();
    const wordNode = el("div", { className: "ink-word" });
    s.stage.appendChild(wordNode);
    makeCogKeypad(s, stroopNames, "ink-pad");
    const times = [[], []]; // [incongruent, congruent]
    let deck = [];
    const next = () => {
      if (!deck.length) deck = shuffleArr([true, true, false, false, false, false]);
      s.same = deck.pop();
      const colors = [0, 1, 2, 3];
      const avail = colors.filter((i) => i !== s.target);
      s.target = avail[Math.floor(Math.random() * avail.length)];
      const otherColors = colors.filter((i) => i !== s.target);
      const written = s.same ? s.target : otherColors[Math.floor(Math.random() * otherColors.length)];
      wordNode.textContent = stroopNames[written];
      wordNode.dataset.inkColor = String(s.target);
      s.shown = performance.now();
    };
    s.respond = (i, rt) => {
      if (rt < 80) return;
      if (i === s.target) s.correct += 1;
      s.trials += 1;
      if (rt <= 4000) times[Number(s.same)].push(rt);
      if (s.trials >= 300) {
        s.respond = () => {};
        s.tip.textContent = "Достигнут предел ответов. Дождитесь окончания таймера.";
        return;
      }
      next();
    };
    s.inkTimes = times;
    s.tip.textContent = "Выберите цвет букв · клавиши 1–4";
    next();
  }

  function runCogNBack(s) {
    const nbackLetters = I18N.getNBackLetters();
    const sequence = [];
    const letterNode = el("div", { className: "memory-letter" });
    const matchBtn = el("button", {
      type: "button",
      className: "primary-btn match-letter",
      textContent: "Совпадает с 2 шага назад",
      onClick: () => cogAnswer(0),
    });
    s.stage.appendChild(letterNode);
    s.stage.appendChild(matchBtn);
    const targets = shuffleArr(Array(10).fill(true).concat(Array(18).fill(false)));

    const next = () => {
      const pos = sequence.length;
      const prior = pos >= 2 ? sequence[pos - 2] : null;
      const isTarget = pos >= 2 && Boolean(targets[pos - 2]);
      const nonPrior = nbackLetters.filter((x) => x !== prior);
      const current = isTarget ? prior : nonPrior[Math.floor(Math.random() * nonPrior.length)];
      sequence.push(current);
      s.hit = false;
      matchBtn.disabled = pos < 2;
      matchBtn.textContent = "Совпадает с 2 шага назад";
      letterNode.textContent = current;
      s.tip.textContent =
        pos < 2 ? `Запомните букву · ${pos + 1} из 2` : "Если совпадения нет, дождитесь следующей буквы";
      cogAfter(2700, () => {
        if (pos >= 2) {
          if (isTarget && s.hit) s.hits += 1;
          if (isTarget && !s.hit) s.misses += 1;
          if (!isTarget && s.hit) s.falseAlarms += 1;
          if (s.hit === isTarget) s.correct += 1;
          s.trials += 1;
        }
        matchBtn.disabled = true;
        letterNode.textContent = "·";
        if (sequence.length < 30) {
          cogAfter(Math.max(0, s.start + sequence.length * 3000 - performance.now()), next);
        } else {
          finishCogSession();
        }
      });
    };
    s.keys = (e) => {
      if (e.code === "Space" || e.key === "Enter") cogAnswer(0);
    };
    s.respond = () => {
      if (matchBtn.disabled || s.hit) return;
      s.hit = true;
      matchBtn.textContent = "Отмечено";
    };
    next();
  }

  function runCogSchulte(s) {
    const grid = el("div", { className: "number-grid" });
    const promptNode = el("h2", { className: "next-number" });
    const vals = shuffleArr(Array.from({ length: 25 }, (_, i) => i + 1));
    let typed = "";
    s.getSchulteTyped = () => typed;
    vals.forEach((v) => {
      grid.appendChild(
        el("button", {
          type: "button",
          className: "answer-key",
          textContent: String(v),
          "data-value": String(v),
          onClick: (ev) => {
            if (ev.currentTarget) ev.currentTarget.blur();
            cogAnswer(v);
          },
        })
      );
    });
    const updateHint = () => {
      promptNode.textContent = `Следующее число · ${s.correct + 1}`;
      s.tip.textContent = typed ? `Ввод · ${typed} ↵` : "Нажимайте по порядку от 1 до 25";
    };
    s.stage.appendChild(promptNode);
    s.stage.appendChild(grid);
    s.keys = (e) => {
      if (e.key === "Backspace") typed = typed.slice(0, -1);
      else if (/^[0-9]$/.test(e.key)) typed = (typed + e.key).slice(-2);
      else if (e.key === "Enter" && typed) {
        cogAnswer(Number(typed));
        return;
      }
      updateHint();
    };
    s.respond = (n) => {
      typed = "";
      if (n !== s.correct + 1) {
        s.errors += 1;
        s.tip.textContent = `Попробуйте ещё раз · ищите ${s.correct + 1}`;
        return;
      }
      s.correct += 1;
      const btn = grid.querySelector(`[data-value="${n}"]`);
      if (btn) {
        btn.classList.add("found");
        btn.disabled = true;
      }
      if (s.correct === 25) finishCogSession();
      else updateHint();
    };
    updateHint();
  }

  function buildCogPayload(s) {
    const spec = s.spec;
    const kind = spec.kind;
    const durSec = Number(spec.duration_sec || 60);
    const pct = s.trials > 0 ? Math.round((1000 * s.correct) / s.trials) / 10 : 0;
    const nowIso = new Date().toISOString();

    if (!s.warm) {
      const ev = {
        kind,
        completed: true,
        assessment_id: makeSafeEventToken(`asmt-${kind}`),
        measured_at: nowIso,
        source_id: "yamir_hub",
      };
      if (s.linked_session_id) ev.linked_session_id = s.linked_session_id;
      if (s.linked_trial_id) ev.linked_trial_id = s.linked_trial_id;
      const metrics = {
        protocol_version: spec.protocol_version || (kind === "pvt_60s" ? "pvt_lite_v1" : kind === "go_no_go_60s" ? "go_no_go_v1" : "dsst_lite_v1"),
        duration_sec: durSec,
      };
      if (kind === "pvt_60s") {
        const med = medianOf(s.times);
        if (med === null || med < 80 || med > 3000) return null;
        ev.primary_score = med;
        Object.assign(metrics, {
          median_rt_ms: med,
          lapses_count: s.times.filter((t) => t >= 500).length + s.misses,
          false_starts: s.early,
          misses: s.misses,
          trials_count: s.times.length + s.misses,
        });
      } else if (kind === "go_no_go_60s") {
        const med = medianOf(s.times);
        if (!s.trials || med === null) return null;
        ev.primary_score = pct;
        Object.assign(metrics, {
          trials_count: s.trials,
          correct_count: s.correct,
          false_alarms: s.falseAlarms,
          misses: s.misses,
          median_rt_ms: med,
        });
      } else {
        if (!s.trials) return null;
        ev.primary_score = s.correct;
        Object.assign(metrics, {
          correct_count: s.correct,
          errors_count: s.errors,
          trials_count: s.trials,
          accuracy_pct: pct,
        });
      }
      ev.metrics = metrics;
      return ev;
    }

    const warmEv = {
      kind,
      completed: true,
      client_event_id: makeSafeEventToken(`warm-${kind}`),
      completed_at: nowIso,
      duration_sec: durSec,
      source_id: "yamir_hub",
    };
    if (kind === "stroop_60s") {
      const incong = medianOf(s.inkTimes[0]);
      const cong = medianOf(s.inkTimes[1]);
      if (incong === null || cong === null || s.trials < 5) return null;
      const interf = Math.round((incong - cong) * 10) / 10;
      if (incong < 80 || incong > 4000 || cong < 80 || cong > 4000 || interf < -1000 || interf > 2500) return null;
      warmEv.metrics = {
        congruent_rt_ms: cong,
        incongruent_rt_ms: incong,
        interference_ms: interf,
        accuracy_pct: pct,
        trials_count: s.trials,
      };
    } else if (kind === "n_back_2_90s") {
      if (s.trials < 5) return null;
      const targets = s.hits + s.misses;
      const rawDp = cogZScore(s.hits, targets) - cogZScore(s.falseAlarms, Math.max(0, s.trials - targets));
      const dp = Math.max(-5, Math.min(5, Math.round(rawDp * 100) / 100));
      warmEv.metrics = {
        hits: s.hits,
        false_alarms: s.falseAlarms,
        misses: s.misses,
        accuracy_pct: pct,
        d_prime: dp,
        trials_count: s.trials,
      };
    } else {
      const compSec = Math.round(((performance.now() - s.start) / 1000) * 10) / 10;
      if (s.correct !== 25 || compSec < 5 || compSec > 300) return null;
      warmEv.duration_sec = compSec;
      warmEv.metrics = {
        completion_sec: compSec,
        errors_count: Math.min(100, s.errors),
        grid_size: 5,
      };
    }
    return warmEv;
  }

  async function submitCogPayload(s, payload) {
    if (!cogLive || cogLive !== s || s.saving) return;
    s.saving = true;
    const spec = s.spec;
    const endpoint = s.warm ? "/api/v1/actions/cognitive-warmup" : "/api/v1/actions/assessments";

    const renderSaving = () => {
      const box = el(
        "div",
        { className: "cog-cover cog-result" },
        buildCogArt(spec.kind),
        el("h2", { textContent: "Сохраняем результат…" }),
        el("p", { textContent: "Сохраняем завершённую попытку на локальный узел." })
      );
      clear(s.content);
      s.content.appendChild(box);
    };
    renderSaving();

    try {
      await apiPost(endpoint, payload);
      let refreshed = null;
      try {
        refreshed = await refreshCognitiveStudio();
      } catch (_) {
        refreshed = state.cogStudioData;
      }
      loadLab().catch(() => {});
      if (!s.warm) loadToday(state.targetDate).catch(() => {});

      if (cogLive !== s) return;
      s.saving = false;
      const panel = el("div", { className: "cog-cover cog-result" }, buildCogArt(spec.kind));
      if (s.warm) {
        panel.appendChild(el("h2", { textContent: "Разминка завершена" }));
        panel.appendChild(
          el("p", {
            textContent: "Сохранили в истории разминок. Личная норма и Линия дня остались без изменений.",
          })
        );
      } else {
        const modeObj = refreshed && refreshed.modes && refreshed.modes.state_check;
        const proto = modeObj && Array.isArray(modeObj.protocols) ? modeObj.protocols.find((p) => p.kind === spec.kind) : null;
        const bl = proto ? proto.baseline_30d : null;
        const latestRec = (modeObj && Array.isArray(modeObj.recent) && modeObj.recent[0]) || {
          date: state.todayLocalDate || state.targetDate,
          measured_at: payload.measured_at,
        };
        panel.appendChild(el("small", { className: "cog-mode", textContent: spec.primary_metric_label_ru || "Результат" }));
        panel.appendChild(el("h2", { className: "cog-score", textContent: formatCogScoreRu(spec.kind, payload.primary_score, spec.primary_unit) }));
        panel.appendChild(el("p", { textContent: formatCogBaselineVerdict(spec, bl) }));
        const rangeTxt = formatCogBaselineRange(spec, bl);
        const medTxt =
          bl && bl.eligible && bl.median_30d != null
            ? ` · медиана ${formatCogScoreRu(spec.kind, bl.median_30d, spec.primary_unit)} за 30 дней`
            : "";
        panel.appendChild(el("p", { className: "cog-help", textContent: `${rangeTxt}${medTxt}` }));
        panel.appendChild(el("small", { textContent: "Войдёт в утренний разбор · Не диагноз" }));
        panel.appendChild(
          el("button", {
            type: "button",
            className: "module-text",
            textContent: "Показать на Линии",
            onClick: () => {
              closeCogOverlay(true);
              jumpToCognitiveTimeline(latestRec);
            },
          })
        );
      }
      const doneBtn = el("button", {
        type: "button",
        className: "primary-btn cog-start",
        textContent: "Готово",
        onClick: () => closeCogOverlay(false),
      });
      panel.appendChild(doneBtn);
      clear(s.content);
      s.content.appendChild(panel);
      s.content.scrollTop = 0;
      doneBtn.focus({ preventScroll: true });
    } catch (err) {
      if (cogLive !== s) return;
      s.saving = false;
      const errPanel = el(
        "div",
        { className: "cog-cover cog-result" },
        buildCogArt(spec.kind),
        el("h2", { textContent: "Не удалось сохранить" }),
        el("div", { className: "cog-error-box", textContent: `Сервер не принял результат: ${err.message}` }),
        el("p", { className: "cog-help", textContent: "Повторная отправка использует тот же идентификатор и не создаст дубль." })
      );
      const retryBtn = el("button", {
        type: "button",
        className: "primary-btn cog-start",
        textContent: "Повторить отправку",
        onClick: () => submitCogPayload(s, payload),
      });
      const closeBtn = el("button", {
        type: "button",
        className: "module-text",
        textContent: "Закрыть без сохранения",
        onClick: () => closeCogOverlay(false),
      });
      errPanel.appendChild(retryBtn);
      errPanel.appendChild(closeBtn);
      clear(s.content);
      s.content.appendChild(errPanel);
      retryBtn.focus({ preventScroll: true });
    }
  }

  function finishCogSession() {
    if (!cogLive || cogLive.phase !== "run") return;
    const s = cogLive;
    stopCogTimers();
    s.phase = "result";
    s.clock.textContent = "";
    s.dismiss.setAttribute("aria-label", "Закрыть итог");

    const payload = buildCogPayload(s);
    if (!payload) {
      const panel = el(
        "div",
        { className: "cog-cover cog-result" },
        buildCogArt(s.spec.kind),
        el("h2", { textContent: "Мало данных" }),
        el("p", { textContent: "Попытка не сохранена. Можно пройти упражнение ещё раз." }),
        el("button", {
          type: "button",
          className: "module-text",
          textContent: "Попробовать ещё раз",
          onClick: () => {
            const specRef = s.spec;
            const origRef = s.origin;
            closeCogOverlay(true);
            openCogStudioOverlay(specRef, origRef, s);
          },
        }),
        el("button", {
          type: "button",
          className: "primary-btn cog-start",
          textContent: "Готово",
          onClick: () => closeCogOverlay(false),
        })
      );
      clear(s.content);
      s.content.appendChild(panel);
      s.content.scrollTop = 0;
      return;
    }

    s.pendingPayload = payload;
    submitCogPayload(s, payload);
  }

  document.addEventListener(
    "keydown",
    (e) => {
      if (!cogLive) return;
      e.stopPropagation();
      if (e.key === "Escape") {
        e.preventDefault();
        abortCogOverlay();
        return;
      }
      if (e.key === "Tab") {
        const controls = [...cogLive.overlay.querySelectorAll("button:not(:disabled),input:not(:disabled),summary")];
        if (controls.length) {
          const first = controls[0];
          const last = controls[controls.length - 1];
          if (e.shiftKey && document.activeElement === first) {
            last.focus();
            e.preventDefault();
          } else if (!e.shiftKey && document.activeElement === last) {
            first.focus();
            e.preventDefault();
          }
        }
        return;
      }
      if (cogLive.phase !== "run" || e.ctrlKey || e.metaKey || e.altKey || e.target === cogLive.dismiss) return;
      if (e.code === "Space" || e.key === "Enter" || e.key === "Backspace" || /^[0-9]$/.test(e.key)) {
        const isSchulteTypedEnter =
          cogLive.spec.kind === "schulte_5x5" &&
          e.key === "Enter" &&
          typeof cogLive.getSchulteTyped === "function" &&
          Boolean(cogLive.getSchulteTyped());
        if (
          !isSchulteTypedEnter &&
          e.target &&
          e.target.matches &&
          e.target.matches("button") &&
          (e.code === "Space" || e.key === "Enter") &&
          !e.target.matches(".tap-field,.match-letter")
        ) {
          return;
        }
        e.preventDefault();
        if (!e.repeat && typeof cogLive.keys === "function") cogLive.keys(e);
      }
    },
    true
  );

  document.addEventListener("visibilitychange", () => {
    if (document.hidden && cogLive && cogLive.phase === "run") abortCogOverlay();
  });

  window.addEventListener("pagehide", () => {
    if (cogLive) closeCogOverlay(true);
  });

  // A plan belongs to one experiment. No assessment is inferred from an elapsed timer.
  const scheduledChecks=new Map();
  function renderTestPlan(root,protocols) {
    const trials=getActiveTrialsForSensorLab();
    const tr=trials.find(x=>x.trial_id===state.cogPlanTrial)||trials.find(x=>x.trial_id===state.labFocusedTrialId)||trials[0];
    const main=el("section",{className:"panel xl-paper xl-stack"});
    const side=el("aside",{className:"xl-side xl-stack"});
    root.appendChild(el("div",{className:"xl-grid"},main,side));
    if(!tr){
      main.appendChild(el("h2",null,I18N.t("Нет активного эксперимента")));
      main.appendChild(labButton(I18N.t("Измерить сейчас"),()=>{state.cogStudioMode="state_check";renderLab();},"primary-btn"));
      side.appendChild(labButton(I18N.t("Выбрать эксперимент"),()=>{state.labSubTab="trials";renderLab();},"choice-btn"));
      return;
    }
    const id=tr.trial_id;
    const plan=scheduledChecks.get(id)||{before:true,after:true,delay:5,kind:"pvt_60s"};
    const spec=protocols.find(p=>p.kind===plan.kind)||protocols[0];
    const label=trialName(tr);
    const select=el("select",{className:"select-input","aria-label":"Эксперимент",onChange:e=>{state.cogPlanTrial=e.target.value;renderLab();}},
      trials.map(t=>el("option",{value:t.trial_id,"data-user-text":"1"},trialName(t))));
    select.value=id;
    side.appendChild(el("h3",null,labText(label)));
    side.appendChild(select);
    const today=state.todayLocalDate||state.targetDate;
    const records=(state.labData?.cognitive_assessments||[]).filter(a=>a.linked_trial_id===id&&a.kind===spec.kind&&a.date===today);
    const sess=(state.labData?.sensor_sessions||[]).filter(s=>s.trial_id===id&&s.date===today&&s.ended_at&&s.recording_status==="completed"&&Date.parse(s.ended_at)>=plan.createdAt).sort((a,b)=>Date.parse(b.ended_at)-Date.parse(a.ended_at))[0];
    const ended=sess?Date.parse(sess.ended_at):null;
    const start=sess?Date.parse(sess.started_at):null;
    const after=sess&&records.find(r=>r.linked_session_id===sess.session_id&&Date.parse(r.measured_at)>=ended);
    const prior=(state.labData?.sensor_sessions||[]).filter(s=>s.trial_id===id&&s.ended_at&&Date.parse(s.ended_at)<=start).map(s=>Date.parse(s.ended_at));
    const before=records.filter(r=>Date.parse(r.measured_at)>=plan.createdAt&&!r.linked_session_id&&(!sess||(Date.parse(r.measured_at)<=start&&Date.parse(r.measured_at)>Math.max(0,...prior)))).sort((a,b)=>Date.parse(b.measured_at)-Date.parse(a.measured_at))[0];
    const score=r=>r?formatCogScoreRu(r.kind,r.primary_score,r.primary_unit):"—";
    const clock=ms=>formatIsoClockRu(new Date(ms).toISOString());
    const due=ended==null?null:ended+plan.delay*60000;
    const end=due==null?null:due+300000;
    const enabled=scheduledChecks.has(id);
    const slot=(t,val)=>side.appendChild(el("div",{className:"xl-slot"},el("b",null,t),el("span",null,val)));
    const none=I18N.t("Не назначено");
    const redraw=()=>{if(state.activeTab==="lab"&&state.labSubTab==="tests"&&state.cogStudioMode==="plan")renderLab();};
    const showTest=(isAfter)=>labButton(I18N.t("Открыть тест"),ev=>{
      document.getElementById("xlTestDue")?.remove();
      if(isAfter && (Date.now()<due||Date.now()>=end)){redraw();return;}
      openCogStudioOverlay(spec,ev.currentTarget,{linked_trial_id:id,linked_session_id:isAfter?sess.session_id:null});
    },"primary-btn");
    main.appendChild(el("small",{className:"xl-kicker"},cogShortName(spec.kind)," · ",formatCogDuration(spec)));
    main.appendChild(el("div",{className:"xl-plan-label"},labText(label)));
    if(enabled){
      slot(I18N.t("До сеанса"),plan.before?score(before):none);
      slot("SensorLab",sess?clock(ended):I18N.t("Ожидает завершения"));
      slot(I18N.t("После сеанса"),!plan.after?none:after?score(after):sess?clock(due)+" – "+clock(end):plan.delay+" "+I18N.t("мин"));
      let title,body,action,skip;
      if(!sess&&plan.before&&!before){
        title=I18N.t("Сделай замер до сеанса");body=spec.instruction_ru||cogHeading(spec.kind);action=showTest(false);
      }else if(!sess){
        title=I18N.t("Можно переходить к записи");
        body=I18N.t("Замер после записи привяжется только к сеансу этого эксперимента.");
        action=labButton("SensorLab →",()=>{
          if(slState.sessionBinding&&slState.sessionBinding.trial?.trial_id!==id)return notify(I18N.t("Сначала заверши текущую запись."));
          slState.activeTrialId=id;state.labSubTab="sensor";renderLab();
        },"primary-btn");
      }else if(after||!plan.after){
        title=I18N.t("Сеанс завершён");
        body=before&&after?[score(before)," → ",score(after)]:I18N.t("Для сравнения нужны оба замера.");
      }else if(Date.now()>=end||plan.skip===sess.session_id){
        title=plan.skip===sess.session_id?I18N.t("Замер пропущен"):I18N.t("Окно замера закрыто");
        body=I18N.t("Сеанс сохранён. Поздний замер можно пройти отдельно.");
        action=labButton(I18N.t("Измерить сейчас"),()=>{state.cogStudioMode="state_check";renderLab();},"choice-btn");
      }else{
        const ready=Date.now()>=due;
        title=ready?I18N.t("Сделай замер после сеанса"):I18N.t("До замера есть время");
        body=[I18N.t("Окно замера")," · ",clock(due)," – ",clock(end)];
        if(ready)action=showTest(true);
        clearTimeout(state.cogRefresh);state.cogRefresh=setTimeout(redraw,Math.max(50,(ready?end:due)-Date.now()+30));
        skip=labButton("Пропустить",()=>{plan.skip=sess.session_id;document.getElementById("xlTestDue")?.remove();redraw();});
      }
      main.appendChild(el("h2",null,title));
      main.appendChild(labBox(cogHeading(spec.kind),el("span",null,body)));
      if(action)main.appendChild(action);
      if(skip)main.appendChild(skip);
    }else{
      main.appendChild(el("h2",null,I18N.t("Когда делать замер?")));
      main.appendChild(el("p",null,I18N.t("Выбери тест и время для этого эксперимента. Для сравнения пройди один и тот же тест до и после записи.")));
    }
    const box=el("details",{open:!enabled,className:"xl-config"},el("summary",null,I18N.t("Настроить замеры")));
    const kind=el("select",{className:"select-input","aria-label":"Тест"},protocols.map(p=>el("option",{value:p.kind},cogShortName(p.kind)+" · "+formatCogDuration(p))));
    kind.value=spec.kind;
    const pre=el("input",{type:"checkbox",checked:plan.before}),post=el("input",{type:"checkbox",checked:plan.after});
    const delay=el("select",{className:"select-input","aria-label":I18N.t("От завершения записи")},
      [0,2,5,10,20].map(v=>el("option",{value:v},v?[v," ","мин"]:I18N.t("Сразу"))));
    delay.value=String(plan.delay);delay.disabled=!post.checked;post.addEventListener("change",()=>{delay.disabled=!post.checked;});
    box.appendChild(el("div",{className:"xl-stack"},kind,
      el("label",null,pre,I18N.t("До сеанса")),el("label",null,post,I18N.t("После сеанса")),
      el("label",null,I18N.t("От завершения записи"),delay),
      el("small",null,I18N.t("План действует в этой вкладке. Для замера после сеанса есть пять минут. Уведомления эксперимента настраиваются отдельно.")),
      labButton(I18N.t("Применить"),()=>{
        if(plan.alarm)clearTimeout(plan.alarm);
        document.getElementById("xlTestDue")?.remove();
        if(!pre.checked&&!post.checked){scheduledChecks.delete(id);}
        else scheduledChecks.set(id,{createdAt:Date.now(),before:pre.checked,after:post.checked,delay:Number(delay.value),kind:kind.value});
        state.cogPlanTrial=id;redraw();
      },"primary-btn")));
    main.appendChild(box);
    side.appendChild(labButton(I18N.t("Уведомления эксперимента"),()=>openReminderSheet(tr),"link-btn is-accent"));
    side.appendChild(labButton("План эксперимента",()=>openTrialDetailSheet(tr)));
  }


  function renderLabTestsSubTab(host) {
    const studio = state.cogStudioData || (state.labData && state.labData.cognitive_studio) || null;
    const isCheck = state.cogStudioMode !== "warmup_training";
    const modeKey = isCheck ? "state_check" : "warmup_training";
    const modeData = studio && studio.modes && studio.modes[modeKey] ? studio.modes[modeKey] : null;
    const protocols = (modeData && Array.isArray(modeData.protocols) && modeData.protocols.length)
      ? modeData.protocols
      : COG_FALLBACK_SPECS[modeKey];
    const recent = (modeData && Array.isArray(modeData.recent))
      ? modeData.recent
      : (isCheck ? ((state.labData && state.labData.cognitive_assessments) || []) : []);
    const counts = (studio && studio.counts) || {};
    const counterTxt = isCheck
      ? `За 30 дней · ${counts.state_check_runs_30d != null ? counts.state_check_runs_30d : recent.length}`
      : `За 7 дней · ${counts.warmup_runs_7d != null ? counts.warmup_runs_7d : recent.length}`;

    const root = el("div", { className: "cog-studio-root", "data-mode": state.cogStudioMode });

    const switcher = el(
      "div",
      { className: "segment module-switch", role: "group", "aria-label": "Режим когнитивной студии" },
      [
        ["plan",I18N.t("По плану")],
        ["state_check",I18N.t("Измерить сейчас")],
        ["warmup_training",I18N.t("Разминка")],
      ].map(([k, lbl]) =>
        el("button", {
          type: "button",
          textContent: lbl,
          "aria-pressed": state.cogStudioMode === k ? "true" : "false",
          onClick: () => {
            if (state.cogStudioMode === k) return;
            state.cogStudioMode = k;
            state.cogHistoryExpanded = false;
            renderLab();
          },
        })
      )
    );

    root.appendChild(el("div", { className: "study-head" }, switcher,state.cogStudioMode==="plan"?null:el("small", { textContent: counterTxt })));
    if(state.cogStudioMode==="plan"){renderTestPlan(root,protocols);host.appendChild(root);return;}

    const introTxt = isCheck
      ? "Проверки попадают на Линию и в утренний разбор. Результаты сравниваются с вашими замерами за 30 дней."
      : "Разминки хранятся отдельно. Они не влияют на личную норму и Линию дня. Упражнения не оценивают и не повышают IQ.";
    root.appendChild(el("p", { className: "study-intro", textContent: introTxt }));

    if (isCheck && studio && studio.post_muse_recommendation_ru) {
      root.appendChild(el("p", { className: "muse-nudge", textContent: studio.post_muse_recommendation_ru }));
    }

    const cardsGrid = el("div", { className: "study-cards" });
    protocols.forEach((spec) => {
      const kind = spec.kind;
      const measure = el("span", { className: "study-measure" });
      if (isCheck) {
        const bl = spec.baseline_30d || null;
        const latestScore = bl && bl.latest ? bl.latest.primary_score : null;
        measure.appendChild(
          el("strong", { textContent: latestScore != null ? formatCogScoreRu(kind, latestScore, spec.primary_unit) : "Нет замеров" })
        );
        measure.appendChild(el("small", { textContent: formatCogBaselineRange(spec, bl) }));
      } else {
        const latest = spec.latest || recent.find((r) => r.kind === kind) || null;
        measure.appendChild(el("strong", { textContent: formatCogDuration(spec) }));
        measure.appendChild(
          el("small", { textContent: latest && latest.date ? `Последний раз · ${formatShortDateRu(latest.date)}` : "Первая разминка" })
        );
      }
      const metaTxt = isCheck ? `${formatCogDuration(spec)} · ${spec.evidence_level || "C3"}` : "Разминка";
      const cardBtn = el(
        "button",
        {
          type: "button",
          className: "study-card",
          "data-protocol": kind,
          onClick: (ev) => openCogStudioOverlay(spec, ev.currentTarget),
        },
        buildCogArt(kind),
        el("span", { className: "study-title" }, el("b", { textContent: cogShortName(kind) }), el("span", { textContent: cogHeading(kind) || spec.short_title_ru || "" })),
        measure,
        el("span", { className: "study-link" }, el("span", { className: "study-meta", textContent: metaTxt }), el("b", null, "Открыть", buildModuleArrow()))
      );
      cardsGrid.appendChild(cardBtn);
    });
    root.appendChild(cardsGrid);

    // Bottom: Recent history + Honest Science Aside
    const historyWrap = el("div", { className: "study-history" });
    const recentHead = el("section", { className: "study-recent" }, el("h2", { textContent: isCheck ? "Последние проверки" : "Последние разминки" }));
    if (!recent.length) {
      recentHead.appendChild(el("p", { textContent: "Здесь появятся завершённые попытки." }));
    }
    historyWrap.appendChild(recentHead);

    const listBox = el("div", null);
    const limit = state.cogHistoryExpanded ? 20 : 3;
    recent.slice(0, limit).forEach((entry) => {
      const tsIso = isCheck ? entry.measured_at : entry.completed_at;
      const tInfo = extractLocalTimeFromIso(tsIso);
      const stamp = `${formatShortDateRu(entry.date)}${tInfo.hhmm ? ` · ${tInfo.hhmm}` : ""}`;
      const titleTxt = `${cogShortName(entry.kind)}${isCheck && entry.linked_session_id ? " · Muse" : ""}`;
      const valTxt = isCheck ? formatCogScoreRu(entry.kind, entry.primary_score, entry.primary_unit) : "Завершено";
      listBox.appendChild(
        el("div", { className: "past-run" }, el("span", { textContent: titleTxt }), el("small", { textContent: stamp }), el("b", { textContent: valTxt }))
      );
    });
    if (recent.length > 3) {
      listBox.appendChild(
        el("button", {
          type: "button",
          className: "module-text",
          textContent: state.cogHistoryExpanded ? "Свернуть" : (isCheck ? "Ещё проверки" : "Ещё разминки"),
          onClick: () => {
            state.cogHistoryExpanded = !state.cogHistoryExpanded;
            renderLab();
          },
        })
      );
    }
    historyWrap.appendChild(listBox);

    const sideAside = el(
      "aside",
      { className: "study-note" },
      el("h3", { textContent: isCheck ? "Личный диапазон" : "Перед началом работы" }),
      el("p", {
        textContent: isCheck
          ? "От 25-го до 75-го процентиля лежит средняя половина ваших результатов. Для каждого теста нужны три завершённые проверки за 30 дней."
          : "В истории видны только время и название упражнения. Можно остановиться в любой момент. Прерванная попытка не сохранится.",
      }),
      studio && studio.honest_science_note_ru ? el("small", { textContent: studio.honest_science_note_ru }) : null,
      el("small", { textContent: "Не диагноз · 100% локально на вашем узле" })
    );
    if (isCheck && recent.length > 0) {
      sideAside.appendChild(
        el("button", {
          type: "button",
          className: "module-text",
          textContent: "Показать на Линии",
          onClick: () => jumpToCognitiveTimeline(recent[0]),
        })
      );
    }

    root.appendChild(el("div", { className: "study-bottom" }, historyWrap, sideAside));
    host.appendChild(root);
  }

  function renderLab() {
    clearTimeout(state.cogRefresh);
    if(state.labSubTab!=="sensor")showSensorSphere(false);
    renderLabSubTabs();
    updateMobileStatusStrips();
    const mainHost = document.getElementById("labMainHost");
    const sensorHost = document.getElementById("labSensorHost");
    if (!mainHost || !sensorHost) return;

    if (state.labSubTab === "sensor") {
      mainHost.classList.add("is-hidden");
      sensorHost.classList.remove("is-hidden");
      ensureSensorLabMounted();
      showSensorSphere(true);
      return;
    }

    sensorHost.classList.add("is-hidden");
    mainHost.classList.remove("is-hidden");
    clear(mainHost);

    if (!state.labData) {
      mainHost.appendChild(el("p", { textContent: "Загрузка «Лаборатории»…" }));
      return;
    }
    if (state.labSubTab === "trials") renderLabTrialsSubTab(mainHost);
    else if (state.labSubTab === "radar") renderLabRadarSubTab(mainHost);
    else if (state.labSubTab === "tests") renderLabTestsSubTab(mainHost);
  }

  /* ==================== SCREEN 4: ME (2 LAYERS: HEALTH & SYSTEM) ==================== */

  function showMeFeedback(msg, isError) {
    const box = document.getElementById("meFeedback");
    if (!box) return;
    box.textContent = msg;
    box.classList.toggle("is-error", Boolean(isError));
    box.classList.remove("is-hidden");
    notify(msg);
  }

  function countBodyPendingReconciliation() {
    if (state.reconRequest || state.reconDecision) return null;
    if (state.reconData && state.reconData.spheres) {
      let cnt = 0;
      Object.entries(state.reconData.spheres).forEach(([spKey, grp]) => {
        if (!YAMIR_BODY_SPHERES.has(spKey)) return;
        [...(grp.user_facts || []), ...(grp.system_proposals || [])].forEach((it) => {
          if (!isD022ArchivedItem(it) && (it.approval_status || "pending_review") === "pending_review") cnt += 1;
        });
      });
      return cnt;
    }
    return pendingFromReconciliationSummary(state.meData?.reconciliation_summary, state.todayData?.reconciliation_summary);
  }

  function pendingFromReconciliationSummary(...summaries) {
    for (const key of ["yamir_body_pending_total", "pending_count", "pending_total"]) {
      for (const summary of summaries) {
        const value = summary?.[key];
        if (Number.isSafeInteger(value) && value >= 0) return value;
      }
    }
    return null;
  }

  function refreshReconciliation({ summaryOnly = false } = {}) {
    const pending = state.activeTab !== "me" && !state.reconDecision && !state.reconRequest
      ? pendingFromReconciliationSummary(state.todayData?.reconciliation_summary) ?? countBodyPendingReconciliation()
      : countBodyPendingReconciliation();
    ["meTabBadge", "mobileMeTabBadge"].forEach((id) => {
      const badge = document.getElementById(id);
      if (badge) {
        badge.textContent = pending === null ? "" : String(pending);
        badge.classList.toggle("is-hidden", !pending);
      }
    });
    if (summaryOnly && (state.reconData || state.reconRequest || state.reconDecision)) return;
    const card = document.getElementById("meReconCard");
    if (card) card.replaceWith(makeReconciliationCard());
    if (state.currentSheet?.key === "reconciliation") refreshCurrentSheet();
  }

  function reconciliationNotice() {
    if (state.reconDecision === "saving" || state.reconRequest) {
      return el("p", { role: "status", textContent: state.reconRequest ? "Загружаем список согласования…" : "Сохраняем решение…" });
    }
    const pending = countBodyPendingReconciliation();
    const summary = pending === null ? "" : `На проверке по сводке — ${pending}. `;
    const message = state.reconDecision === "unconfirmed"
      ? "Не удалось подтвердить решение. Загрузите список, чтобы проверить статус."
      : summary + "Не удалось загрузить список согласования.";
    return makeRowBtn("info", "Картина жизни", message, "Повторить загрузку", loadReconciliation);
  }

  function hasReconciliationList(data) {
    const spheres = data?.spheres;
    if (data?.ok === false || !spheres || typeof spheres !== "object" || Array.isArray(spheres)) return false;
    const groups = Object.entries(spheres).filter(([key]) => YAMIR_BODY_SPHERES.has(key));
    return groups.length > 0 && groups.every(([, group]) => {
      const lists = [group?.user_facts, group?.system_proposals].filter((rows) => rows !== undefined);
      return lists.length > 0 && lists.every((rows) => Array.isArray(rows) &&
        rows.every((it) => it && typeof it === "object" && !Array.isArray(it)));
    });
  }

  async function loadReconciliation() {
    if (state.reconDecision === "saving") return;
    const qs = state.targetDate ? `?date=${encodeURIComponent(state.targetDate)}` : "";
    const request = apiGet(`/api/v1/reconciliation${qs}`).catch(() => null);
    state.reconRequest = request;
    state.reconData = null;
    refreshReconciliation();
    const data = await request;
    if (state.reconRequest !== request) return;
    state.reconRequest = null;
    if (hasReconciliationList(data)) {
      state.reconData = data;
      state.reconDecision = null;
    }
    refreshReconciliation();
  }

  function makeReconciliationCard() {
    const pendingR2 = countBodyPendingReconciliation();
    let card;
    if (!state.reconData || state.reconDecision) {
      card = reconciliationNotice();
    } else if (pendingR2 > 0) {
      const next = Object.entries(state.reconData.spheres || {})
        .filter(([key]) => YAMIR_BODY_SPHERES.has(key))
        .flatMap(([, group]) => [...(group.user_facts || []), ...(group.system_proposals || [])])
        .find((item) => !isD022ArchivedItem(item) && (item.approval_status || "pending_review") === "pending_review");
      const preview = next && (next.title || next.name);
      card = el(
        "section",
        { className: "panel agreement-card" },
        el("div", { className: "agreement-kicker", textContent: `Осталось на проверке: ${pendingR2}` }),
        el("h2", null, preview ? el("span", { "data-user-text": "1", textContent: preview }) : "Согласование картины жизни"),
        el("p", { textContent: "Неподтверждённые позиции не попадают в ежедневный план и приёмы, пока вы не примете решение." }),
        el(
          "div",
          { className: "form-actions" },
          el("button", { type: "button", className: "primary-btn", textContent: "Рассмотреть", onClick: () => { state.reconSphere = "all"; openReconciliationSheet(); } }),
          el("button", { type: "button", className: "link-btn is-dim", textContent: "Позже", onClick: () => notify("Согласование доступно в любое время в «Я»") })
        )
      );
    } else {
      card = makeRowBtn("check", "Картина жизни", "Все пункты согласованы · история решений и опросник", "Ок", openReconciliationSheet);
    }
    card.id = "meReconCard";
    return card;
  }

  const GUIDE_SHORT_TITLES_RU = {
    vitamin_d3: "Витамин D3",
    magnesium: "Магний",
    soluble_fiber_psyllium: "Псиллиум",
    omega_3: "Омега-3",
    vitamin_b12: "Витамин B12",
    iron_ferritin: "Железо и ферритин",
    creatine: "Креатин",
    zinc: "Цинк",
  };

  const GUIDE_NIH_SOURCES = {
    zinc: "https://ods.od.nih.gov/factsheets/Zinc-HealthProfessional/",
    omega_3: "https://ods.od.nih.gov/factsheets/omega3fattyacids-consumer/",
    magnesium: "https://ods.od.nih.gov/factsheets/Magnesium-HealthProfessional/",
    vitamin_d3: "https://ods.od.nih.gov/factsheets/VitaminD-HealthProfessional/",
    vitamin_b12: "https://ods.od.nih.gov/factsheets/VitaminB12-HealthProfessional/",
    iron_ferritin: "https://ods.od.nih.gov/factsheets/Iron-HealthProfessional/",
  };

  const GUIDE_LAB_NAMES_RU = {
    vitamin_d: "25(OH)D",
    magnesium: "Магний",
    ldl: "ЛПНП",
    glucose: "Глюкоза",
    hba1c: "Гликированный гемоглобин",
    triglycerides: "Триглицериды",
    hdl: "ЛПВП",
    hs_crp: "вч-СРБ",
    b12: "Витамин B12",
    ferritin: "Ферритин",
    hemoglobin: "Гемоглобин",
    serum_iron: "Сывороточное железо",
    creatinine: "Креатинин",
  };

  const GUIDE_REF_STATUS_RU = {
    normal: "В референсе",
    high: "Выше референса",
    above_reference: "Выше референса",
    low: "Ниже референса",
    below_reference: "Ниже референса",
    out_of_reference: "Вне референса",
    critical_low: "Критично низкий",
    critical_high: "Критично высокий",
    unknown: "Без оценки",
    missing: "Нет данных",
  };

  const GUIDE_MONTH_NAMES_RU = [
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
  ];

  async function refreshSupplementGuide() {
    const refDate = state.targetDate || state.todayLocalDate || "";
    const qs = refDate ? `?date=${encodeURIComponent(refDate)}` : "";
    const gd = await apiGet(`/api/v1/me/supplement-guide${qs}`);
    if (gd && gd.ok) {
      state.guideData = gd;
      if (state.meData) state.meData.supplement_guide = gd;
    }
    return gd;
  }

  async function toggleDoctorQuestion(questionText, remove) {
    if (state.guideSavingQuestion) return;
    const clean = String(questionText || "").trim();
    if (!clean) return;
    const cur = Array.isArray(getPrefs().doctor_questions) ? getPrefs().doctor_questions.map((x) => String(x || "").trim()).filter(Boolean) : [];
    const deduped = [...new Set(cur)];
    let next;
    if (remove) {
      next = deduped.filter((x) => x !== clean);
    } else {
      if (deduped.includes(clean)) {
        notify("Вопрос уже в списке");
        return;
      }
      if (Array.from(clean).length > 180) {
        notify("Вопрос не должен превышать 180 символов");
        return;
      }
      if (deduped.length >= 12) {
        notify("В списке уже 12 вопросов. Уберите один в блоке «Вопросы врачу», чтобы добавить новый.");
        return;
      }
      next = [...deduped, clean];
    }
    state.guideSavingQuestion = true;
    try {
      const res = await apiPost("/api/v1/actions/prefs", { doctor_questions: next });
      if (res && res.prefs) state.prefs = res.prefs;
      if (state.meData && res && res.prefs) state.meData.user_prefs = res.prefs;
      renderMe();
      notify(remove ? "Вопрос убран из списка" : "Вопрос сохранён для приёма врача");
    } catch (err) {
      notify(`Не удалось сохранить вопрос (можно повторить): ${err.message}`);
    } finally {
      state.guideSavingQuestion = false;
    }
  }

  function buildMeMedsSwitch() {
    return el(
      "div",
      { className: "segment module-switch", role: "group", "aria-label": "Препараты и добавки" },
      [
        ["courses", "Мои приёмы"],
        ["guide", "Справочник"],
      ].map(([key, label]) =>
        el("button", {
          type: "button",
          textContent: label,
          "aria-pressed": state.meMedsView === key ? "true" : "false",
          onClick: async () => {
            if (state.meMedsView === key) return;
            state.meMedsView = key;
            if (key === "guide" && !state.guideData) {
              try {
                await refreshSupplementGuide();
              } catch (_) {
                /* fallback to embedded meData.supplement_guide or static */
              }
            }
            renderMe();
            showMeSection(document.getElementById(key === "guide" ? "supplements" : "meCourses"));
          },
        })
      )
    );
  }

  function buildDoctorQuestionsAsideCard() {
    const list = Array.isArray(getPrefs().doctor_questions) ? getPrefs().doctor_questions : [];
    const card = el("aside", { className: "guide-questions-card" }, el("h3", { textContent: `Вопросы врачу · ${list.length}` }));
    if (!list.length) {
      card.appendChild(el("p", { textContent: "В справочнике можно сохранить вопросы к следующему приёму врача." }));
    } else {
      list.forEach((qText) => {
        const rmBtn = el("button", {
          type: "button",
          className: "guide-remove",
          textContent: "×",
          "aria-label": `Убрать вопрос «${qText}»`,
          onClick: () => toggleDoctorQuestion(qText, true),
        });
        card.appendChild(el("div", { className: "guide-question" }, uSpan(qText), rmBtn));
      });
    }
    if (state.meMedsView !== "guide") {
      card.appendChild(el("button", {type:"button",className:"link-btn is-accent", onClick:()=>{
        state.meMedsView="guide"; renderMe(); showMeSection(document.getElementById("supplements"));
      }},meText("Открыть справочник →","Open guide →")));
    }
    return card;
  }

  function renderSupplementGuideView(host, allInterventions) {
    const gd = state.guideData || (state.meData && state.meData.supplement_guide) || null;
    const savedQuestions = Array.isArray(getPrefs().doctor_questions) ? getPrefs().doctor_questions.map((x) => String(x || "").trim()) : [];
    const wrap = el("div", { id: "supplements" });
    wrap.appendChild(el("div", { className: "guide-head" }, el("h2", { textContent: "Добавки и совместимость" }), buildMeMedsSwitch()));

    if (!gd || !Array.isArray(gd.items) || !gd.items.length) {
      wrap.appendChild(el("p", { className: "guide-disclaimer", textContent: "Справочник с сервера пока недоступен. Показаны базовые справочные темы (C3–C4, не назначение)." }));
      const fbList = el("div", { className: "guide-list" });
      SUPPLEMENT_GUIDE.forEach((g) => {
        const isSaved = savedQuestions.includes(g.question);
        fbList.appendChild(makeRowBtn("book", g.title, g.subtitle, isSaved ? "В вопросах" : "", () => openEvidenceSheet(g)));
      });
      wrap.appendChild(el("div", { className: "guide-columns" }, fbList, el("aside", { className: "guide-aside" }, buildDoctorQuestionsAsideCard())));
      host.appendChild(wrap);
      return;
    }

    wrap.appendChild(el("p", { className: "guide-disclaimer", textContent: gd.disclaimer_ru || "Не диагноз и не назначение. Выбор добавок, форм и доз обсудите с врачом." }));

    const listCol = el("div", { className: "guide-list" });
    const expandSlug = (slug, scrollToCard) => {
      state.guideOpenedSlug = slug;
      renderMe();
      if (slug && scrollToCard) {
        requestAnimationFrame(() => {
          const btn = document.getElementById(`guide-${slug}`);
          if (btn) {
            btn.scrollIntoView({ block: "start", behavior: "smooth" });
            btn.focus({ preventScroll: true });
          }
        });
      }
    };

    const alerts = Array.isArray(gd.spacing_alerts) ? gd.spacing_alerts : [];
    alerts.forEach((al) => {
      const slugs = Array.isArray(al.related_slugs) ? al.related_slugs : [];
      const actions = el(
        "div",
        { className: "guide-alert-actions" },
        slugs.map((slug) =>
          el(
            "button",
            {
              type: "button",
              className: "guide-show",
              "aria-label": `Подробнее · ${GUIDE_SHORT_TITLES_RU[slug] || slug}`,
              onClick: () => expandSlug(slug, true),
            },
            buildModuleArrow()
          )
        )
      );
      listCol.appendChild(
        el(
          "div",
          { className: "guide-alert", "data-severity": al.severity || "attention" },
          el("span", { className: "guide-alert-icon", textContent: "i", "aria-hidden": "true" }),
          el("div", null, el("b", { textContent: al.title_ru }), el("p", { textContent: al.detail_ru })),
          actions
        )
      );
    });

    const byItemId = new Map((allInterventions || []).map((it) => [String(it.item_id || ""), it]));

    gd.items.forEach((item) => {
      const slug = item.slug;
      const isOpen = state.guideOpenedSlug === slug;
      const titleTxt = GUIDE_SHORT_TITLES_RU[slug] || item.title_ru;
      const headerBtn = el(
        "button",
        {
          type: "button",
          id: `guide-${slug}`,
          className: "guide-line",
          "aria-expanded": isOpen ? "true" : "false",
          "aria-controls": `detail-${slug}`,
          onClick: () => {
            expandSlug(isOpen ? null : slug, false);
            requestAnimationFrame(() => {
              document.getElementById(`guide-${slug}`)?.focus({ preventScroll: true });
            });
          },
        },
        el("b", { className: "guide-name", textContent: titleTxt }),
        el("small", { className: "guide-grade", textContent: item.evidence_level || "C3" }),
        el("span", { className: "guide-badge", "data-status": item.status || "reference_only", textContent: item.status_label_ru || "Справочно" }),
        el("small", { className: "guide-why", textContent: item.why_for_you_ru || "" }),
        buildModuleArrow()
      );

      const rowCard = el("section", { className: "guide-row" }, headerBtn);

      if (isOpen) {
        const associated = el("div", { className: "guide-associated" });
        const matched = Array.isArray(item.matched_interventions) ? item.matched_interventions : [];
        matched.forEach((m) => {
          const fullIt = byItemId.get(String(m.item_id || ""));
          const slotTxt = SCHEDULE_RU[m.schedule || m.schedule_slot] || "";
          const lblParts = joinParts(["Мой план", m.name ? uSpan(m.name) : null, slotTxt]);
          if (fullIt) {
            associated.appendChild(
              el("button", { type: "button", className: "module-text", onClick: () => openMedicineSheet(fullIt) }, ...lblParts)
            );
          } else {
            associated.appendChild(el("small", null, ...lblParts));
          }
        });
        if (GUIDE_NIH_SOURCES[slug]) {
          associated.appendChild(
            el("a", {
              className: "module-text",
              href: GUIDE_NIH_SOURCES[slug],
              target: "_blank",
              rel: "noopener noreferrer",
              textContent: "Материал NIH ODS · на английском ↗",
            })
          );
        }

        const factsDl = el("dl", { className: "guide-facts" });
        [
          ["Для чего", item.what_for_ru],
          ["Когда", item.timing_ru],
          ["Формы", item.preferred_forms_ru],
          ["Совместимость", item.spacing_rules_ru],
          ["ЖКТ и безопасность", item.gerd_and_safety_ru],
        ].forEach(([dtTxt, ddTxt]) => {
          if (!ddTxt) return;
          factsDl.appendChild(el("dt", { textContent: dtTxt }));
          factsDl.appendChild(el("dd", { textContent: ddTxt }));
        });

        const slotsTxt = !item.lab_gated && Array.isArray(item.preferred_slots) && item.preferred_slots.length
          ? item.preferred_slots.map((k) => SCHEDULE_RU[k] || k).join(" · ")
          : "";
        const infoCol = el(
          "div",
          { className: "guide-info" },
          el("p", { textContent: item.why_for_you_ru || "" }),
          slotsTxt ? el("small", { textContent: slotsTxt }) : null,
          associated,
          factsDl
        );

        const labsCol = el("div", { className: "guide-labs" });
        const linkedLabs = Array.isArray(item.linked_labs) ? item.linked_labs : [];
        if (linkedLabs.length > 0) {
          labsCol.appendChild(el("h3", { textContent: "Связанные анализы" }));
          linkedLabs.forEach((lb) => {
            const lbName = GUIDE_LAB_NAMES_RU[lb.marker_key] || lb.display_ru || lb.marker_key;
            const valTxt = lb.present && lb.latest_value != null
              ? fmtLabMarkerValue(lb.marker_key, lb.latest_value, lb.unit, lb.display_variants)
              : "Нет данных";
            const dateRu = lb.latest_date ? lb.latest_date.split("-").reverse().join(".") : "";
            const statusRu = GUIDE_REF_STATUS_RU[lb.reference_status] || "Без оценки";
            const metaLine = lb.present ? [dateRu, statusRu].filter(Boolean).join(" · ") : "";
            labsCol.appendChild(
              el(
                "div",
                { className: "guide-lab" },
                el("span", { textContent: lbName }),
                el("b", { textContent: valTxt }),
                metaLine ? el("small", { textContent: metaLine }) : null
              )
            );
          });
          if (item.retest_suggested) {
            labsCol.appendChild(el("p", { className: "guide-retest", textContent: "Повторный анализ стоит обсудить с врачом." }));
          }
          labsCol.appendChild(
            el("button", {
              type: "button",
              className: "module-text",
              textContent: "Загрузить анализ",
              onClick: openVlmWizardSheet,
            })
          );
        }

        const qStr = String(item.doctor_question_ru || "").trim();
        const isSaved = Boolean(qStr && savedQuestions.includes(qStr));
        const askBtn = el("button", {
          type: "button",
          className: "primary-btn",
          "aria-pressed": isSaved ? "true" : "false",
          textContent: isSaved ? "Убрать из вопросов" : "Добавить вопрос врачу",
          onClick: () => toggleDoctorQuestion(qStr, isSaved),
        });
        labsCol.appendChild(
          el(
            "div",
            { className: "guide-ask" },
            el("h3", { textContent: "К приёму у врача" }),
            el("p", { textContent: qStr }),
            askBtn,
            el("small", { textContent: "Не диагноз и не назначение. Без самоназначений и дозировок." })
          )
        );

        rowCard.appendChild(el("div", { id: `detail-${slug}`, className: "guide-detail" }, infoCol, labsCol));
      } else {
        rowCard.appendChild(el("div", { id: `detail-${slug}`, className: "is-hidden" }));
      }
      listCol.appendChild(rowCard);
    });

    const prefs = getPrefs();
    const seas = gd.seasonality || {};
    const monthName = seas.month >= 1 && seas.month <= 12 ? GUIDE_MONTH_NAMES_RU[seas.month - 1] : "";
    const seasonLabel = seas.low_uvb_season ? "Сезон низкого солнца (октябрь–апрель)" : "Обычная инсоляция";
    const seasonCard = el(
      "aside",
      { className: "guide-season-card" },
      el("h3", { textContent: "Сезонность и контекст" }),
      el("small", { textContent: [getCityLabel(prefs), monthName].filter(Boolean).join(" · ") }),
      el("small", { textContent: seasonLabel })
    );

    const asideCol = el("aside", { className: "guide-aside" }, buildDoctorQuestionsAsideCard(), seasonCard);
    wrap.appendChild(el("div", { className: "guide-columns" }, listCol, asideCol));
    host.appendChild(wrap);
  }

  function fmtLabMarkerValue(markerKey, val, unit, variants) {
    const sys = I18N.getLabUnitSystem();
    const dv = variants && variants[sys];
    if (dv && dv.value != null) return `${fmtNum(dv.value, dv.unit === "mg/dL" ? 1 : 2)} ${I18N.t(dv.unit || "")}`.trim();
    const cv = I18N.convertLabMarker(markerKey, val, unit, sys);
    return cv.value != null ? `${fmtNum(cv.value, cv.dec)} ${cv.unit}`.trim() : "—";
  }

  async function applyLocaleOrUnitsChange(patch) {
    if (patch.locale) I18N.setLocale(patch.locale, true);
    if (patch.unit_system) I18N.setUnitSystem(patch.unit_system, true);
    if (patch.lab_unit_system) I18N.setLabUnitSystem(patch.lab_unit_system, true);
    apiPost("/api/v1/actions/prefs", { locale: I18N.getLocale(), unit_system: I18N.getUnitSystem(), lab_unit_system: I18N.getLabUnitSystem() })
      .then((res) => { if (res && res.prefs) state.prefs = res.prefs; }).catch(() => {});
    I18N.translateDom(document.documentElement);
    if (yamirAtlas && typeof yamirAtlas.setLang === "function") {
      yamirAtlas.setLang(I18N.isEn() ? "en" : "ru");
    }
    refreshCurrentSheet();
    loadToday(state.targetDate);
    if (state.activeTab === "timeline") loadTimeline();
    if (state.activeTab === "lab") loadLab();
    if (state.activeTab === "me" || state.meLoaded) loadMePreview();
  }

  function buildLangAndUnitsControls() {
    const seg = (lbl, cur, opts, fn) => el("div", null, el("small", { textContent: lbl }), el("div", { className: "segment", role: "group", "aria-label": lbl },
      opts.map(([v, txt]) => el("button", { type: "button", textContent: txt, "aria-pressed": cur === v ? "true" : "false", onClick: () => fn(v) }))));
    return [
      seg("Язык", I18N.getLocale(), [["ru", "RU"], ["en", "EN"]], (v) => applyLocaleOrUnitsChange({ locale: v })),
      seg("Единицы", I18N.getUnitSystem(), [["metric", "°C · кг"], ["imperial", "°F · lb"]], (v) => applyLocaleOrUnitsChange({ unit_system: v })),
      seg("Единицы анализов", I18N.getLabUnitSystem(), [["si", "mmol/L"], ["conventional", "mg/dL"]], (v) => applyLocaleOrUnitsChange({ lab_unit_system: v })),
    ];
  }

  // Profile comparisons are read-only. The baseline uses minutes for sleep,
  // while both the daily card and the timeline expose hours.
  function meText(ru, en) {
    return I18N.isEn() ? en : ru;
  }

  function goMeLayer(layer, section) {
    state.meLayer = layer;
    state.meMedsView = "courses";
    renderMe();
    const target = section && document.getElementById(section);
    if (target) showMeSection(target);
    else document.querySelector('#meLayerSegment button[data-me-layer="' + layer + '"]')?.focus();
  }

  const profileHabit = it => it.kind === "habit_good" || it.kind === "habit";
  function courseTiming(it) {
    const schedule = SCHEDULE_RU[it.schedule] || it.schedule || "";
    const rule = String(it.timing_rule ?? "").trim();
    const timing = Object.hasOwn(SCHEDULE_RU,rule) ? SCHEDULE_RU[rule] : rule;
    const details = [];
    const seen = new Set([schedule.toLowerCase(), ""]);
    for (const raw of [it.dose_text, timing, it.spacing_notes]) {
      const t = String(raw ?? "").trim();
      if (!seen.has(t.toLowerCase())) {
        details.push(t === timing && Object.hasOwn(SCHEDULE_RU,rule) ? t : uSpan(t));
        seen.add(t.toLowerCase());
      }
    }
    return { schedule, details, rule:timing && timing.toLowerCase() !== schedule.toLowerCase() ?
      (Object.hasOwn(SCHEDULE_RU,rule) ? timing : uSpan(timing)) : null };
  }

  function sourceSummary(ch, day) {
    const received = ch.active_today === true;
    const onDemand = ["muse","polar","omron"].includes(ch.key);
    const session = ch.key === "muse" || ch.key === "polar";
    const status = String(ch.status_ru || "").trim();
    const stamp = String(ch.stamp_ru || "").trim();
    const paused = !received &&  /пауз|paused/i.test(status);
    const disconnected = !received &&  /отключ|не подключ|disconnected|offline/i.test(status);
    const outgoing = ch.key === "tg_z8" || ch.key === "comm_z8";
    let caption = received ? (session ? meText("Есть сеанс","Session saved") : meText("Получено","Received"))
      : paused ? meText("На паузе","Paused") : disconnected ? status
      : session ? meText("Нет сеанса","No session") : ch.key === "calendars" ? meText("Нет событий","No events")
      : meText("Нет записи","No reading");
    const precise = stamp && !/сегодня|today|^жд|waiting|отключ|пауза|есть замер|есть данные|есть сеанс|^—$/i.test(stamp);
    if (ch.active_today == null && !paused && !disconnected) caption = meText("Нет данных","No data");
    if (received && precise) caption = stamp;
    const extra = [];
    if (!received && !paused && !disconnected) {
      if (ch.key === "withings" && day?.body_scale?.date) extra.push(meText("Последний замер · ","Last reading · ") + formatShortDateRu(day.body_scale.date));
      else if (precise && stamp !== (day?.target_date ? formatShortDateRu(day.target_date) : '')) extra.push(stamp);
    }
    const label = outgoing ? meText("Исходящие в Telegram","Outgoing Telegram messages") : ch.full_ru || ch.short_ru || ch.key;
    const how = outgoing ? meText("Количество сообщений без текста","Message count only") : ch.how_ru;
    const tone = received ? "good" : paused ? "muted" : disconnected ? "warn" : onDemand ? "muted" : "missing";
    const detail = {...ch, full_ru:label, how_ru:how, status_ru:received && precise ?
      meText("Получено","Received") : caption, stamp_ru: received && precise ? stamp : extra.join(" · "), tone};
    return {label, how, extra, caption, detail, tone, outgoing};
  }

  function profileSource(ch, day) {
    const {label, how, extra, caption, detail, tone} = sourceSummary(ch,day);
    const row = makeRowBtn(ch.icon || "receiver",label,joinParts([how,...extra]),caption,()=>openSourceSheet(detail));
    row.classList.add("me-source",tone==="good"?"has-reading":tone==="muted"?"is-manual":"no-reading");
    row.dataset.tone=tone;
    return row;
  }

  function showMeSection(node) {
    if (!node) return;
    node.setAttribute("tabindex","-1");
    node.focus?.({preventScroll:true});
    node.scrollIntoView?.({block:"start"});
  }

  function meNumber(value) {
    if (typeof value !== "number" && (typeof value !== "string" || !value.trim())) return null;
    const n = Number(value);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }

  function meRange(key, family) {
    const current = family.mode === "current_30d" || (!family.mode && family.status === "eligible");
    const source = current ? family : (family.historical_anchor || family);
    const origin = source.source_id || null;
    const days = meNumber(source.eligible_days);
    const minimum = meNumber(source.required_days) || 24;
    const lo = meNumber(source.p10), hi = meNumber(source.p90);
    const mid = meNumber(source.p50 ?? source.median);
    const hasRange = lo !== null && hi !== null && lo <= hi &&
      (current ? (days === null || days >= minimum) : (Boolean(family.historical_anchor) || family.mode !== "abstention"));
    const median = hasRange && mid !== null && lo <= mid && mid <= hi ? mid : null;
    const today = state.todayData;
    const date = state.targetDate || today?.target_date || state.todayLocalDate;
    const card = Array.isArray(today?.metrics_cards) && today.target_date === date
      ? today.metrics_cards.find((entry) => entry?.key === key && entry.status === "observed") : null;
    const sourceId = origin || card?.source_id || null;
    const label = sourceId === "wearable_watch" ? meText("Часы", "Watch") : humanSourceName(sourceId, sourceId || meText("Источник не указан", "Source unknown"));
    const timeSeries = state.timelineData;
    const dayIndex = date && Array.isArray(timeSeries?.dates) ? timeSeries.dates.indexOf(date) : -1;
    const series = sourceId && timeSeries?.tracks?.body?.[key + "_by_source"]?.[sourceId];
    // No implicit switch to a different device, day or last non-empty value.
    const observed = card && card.source_id && card.source_id === sourceId && (!card.date || card.date === date)
      ? meNumber(card.value) : null;
    const seriesReading = dayIndex >= 0 && Array.isArray(series) ? meNumber(series[dayIndex]?.value) : null;
    // The family reports the target day in native units (sleep in minutes).
    // Only use it when the observed card for this exact source is unavailable.
    const sameDay = date && state.meDataDate === date && (!state.meData?.target_date || state.meData.target_date === date);
    const familyReading = current && origin && sameDay ? meNumber(family.target_day_value) : null;
    const display = raw => raw !== null && date ? (key === "sleep" ? Math.round(raw * 60) : raw) : null;
    const obsVal = display(observed);
    // Recover exact native-minute familyReading when todayData card was quantized to 0.1 h (<= 3 min drift),
    // while keeping a genuinely newer todayData reading intact.
    const value = (key === "sleep" && obsVal !== null && familyReading !== null && Math.abs(obsVal - familyReading) <= 3
      ? familyReading
      : (obsVal ?? familyReading)) ?? display(seriesReading);
    const partial = key === "steps" && (!state.todayLocalDate || date >= state.todayLocalDate);
    const compare = Boolean(origin && hasRange && current && !partial && value !== null);
    return { key, sourceId, label, date, current, days, minimum, lo, hi, median, hasRange, value, compare, partial };
  }

  function meRangePlot(r) {
    const svg = svgEl("svg", { class: "me-range-plot", "aria-hidden": "true", width: "100%", height: 24 });
    const spread = Math.max(r.hi - r.lo, r.hi * 0.05, 1);
    const min = Math.max(0, Math.min(r.lo, r.compare ? r.value : r.lo) - spread * 0.32);
    const max = Math.max(r.hi, r.compare ? r.value : r.hi) + spread * 0.32;
    const pos = (v) => 6 + 88 * (v - min) / (max - min);
    const pct = (v) => pos(v).toFixed(2) + "%";
    svg.appendChild(svgEl("line", { x1: "2%", x2: "98%", y1: 12, y2: 12, stroke: "var(--stroke)", "stroke-width": 3, "stroke-linecap": "round" }));
    if (r.hi > r.lo) {
      svg.appendChild(svgEl("rect", { x: pct(r.lo), y: 6, width: (pos(r.hi) - pos(r.lo)).toFixed(2) + "%", height: 12, rx: 4, class: "me-range-band" }));
    } else {
      svg.appendChild(svgEl("line", { x1: pct(r.lo), x2: pct(r.lo), y1: 6, y2: 18, stroke: "var(--brand)", "stroke-width": 4 }));
    }
    if (r.median !== null) svg.appendChild(svgEl("line", { x1: pct(r.median), x2: pct(r.median), y1: 1, y2: 23, stroke: "var(--brand)", "stroke-width": 2.5 }));
    if (r.compare) svg.appendChild(svgEl("circle", { cx: pct(r.value), cy: 12, r: 5.5, fill: "var(--accent)" }));
    return svg;
  }

  function openMeRange(r) {
    if (r.date) {
      state.timelineDate = r.date;
      state.timelineFrom = shiftIsoDate(r.date, -29);
      state.timelineTo = r.date;
      state.timelineSpan = 30;
    }
    openTimelineMetric(r.key, r.sourceId, true);
  }

  // In the profile the day and the reference window must refer to one device.
  function meDuration(mins) {
    const n = Math.round(Math.abs(mins));
    const h = Math.floor(n / 60), m = n % 60;
    const hours = h + meText(" ч", " h");
    const minutes = m + meText(" мин", " min");
    return h ? hours + (m ? " " + minutes : "") : minutes;
  }

  function meValue(r, v) {
    if (r.key === "sleep") return meDuration(v);
    const unit = { steps: "", resting_hr: meText("уд/мин", "bpm"), hrv: meText("мс", "ms") }[r.key];
    return fmtNum(v, Number.isInteger(v) || r.key === "steps" ? 0 : 1) + (unit ? " " + unit : "");
  }

  function meRangeState(r) {
    if (r.value === null) return meText("Нет замера за дату", "No reading for date");
    if (r.partial) return meText("День ещё идёт", "Day in progress");
    if (!r.hasRange) return meText("Мало данных", "Not enough data");
    if (!r.current) return meText("Архив", "Archive");
    if (!r.compare) return meText("Без сравнения", "No comparison");
    return r.value < r.lo ? meText("Ниже обычного", "Below usual") :
      r.value > r.hi ? meText("Выше обычного", "Above usual") : meText("В диапазоне", "Within range");
  }

  function meExplanation(r, title) {
    const coverage = r.days === null ? "" : r.days + meText(" из 30 дней", " of 30 days");
    let summary = meRangeState(r);
    const parts = [];
    if (!r.hasRange) {
      parts.push(meText("Для сравнения нужно дней · ", "Days needed for comparison · ") + r.minimum);
    } else {
      if (!r.current) parts.push(meText("Диапазон из архива. Текущий замер с ним не сравнивается.", "Archived range. No comparison with the current reading."));
      if (r.partial && r.value !== null) parts.push(meText("Сравнение шагов появится после завершения дня.", "Step totals can be compared once the day ends."));
      if (r.median !== null) {
        parts.push(meText("Медиана · ", "Median · ") + meValue(r, r.median));
        if (r.compare) {
          const delta = Math.round((r.value - r.median) * (r.key === "sleep" || r.key === "steps" ? 1 : 10)) /
            (r.key === "sleep" || r.key === "steps" ? 1 : 10);
          const amount = meValue(r, Math.abs(delta)) + (r.key === "steps" && I18N.isEn() ? " steps" : "");
          summary = !delta ? meText("На уровне медианы", "At the median") :
            (delta < 0 ? meText("Ниже медианы на ", "Below median by ") : meText("Выше медианы на ", "Above median by ")) + amount;
        }
      }
    }
    if (coverage && r.hasRange) parts.push(coverage);
    return el("div", { className: "me-explainer" },
      el("b", null, title, " · ", summary),
      parts.length ? el("small", null, parts.join(" · ")) : null,
      el("button", {type:"button",className:"link-btn is-accent", onClick:()=>openMeRange(r)},
        meText("На Линию", "Timeline"), r.sourceId ? " · " + r.label : "", " →"));
  }

  function meRanges(baselines, date) {
    const rows = [
      ["sleep", meText("Сон", "Sleep")], ["resting_hr", meText("Пульс в покое", "Resting HR")],
      ["steps", meText("Шаги", "Steps")], ["hrv", meText("HRV за ночь", "Night HRV")]
    ].map(([key,title]) => ({title, r:meRange(key, baselines[key] || {})}));
    const block = el("section", { className:"panel me-ranges" },
      el("div",{className:"between"}, el("h2",null,meText("Мои обычные значения","My usual ranges")), el("small",null,date)),
      el("div", {className:"me-range-key"},
        el("span", null, el("i",{className:"me-range-band"}), meText("Личный диапазон · 80 %", "10th–90th percentile")),
        el("span", null, el("i",{className:"me-range-line"}), meText("Медиана","Median")),
        el("span", null, el("i",{className:"me-range-dot"}), meText("Замер","Reading"))));
    const interactive = !/(?:^|[?&])classicProfile(?:=1)?(?:&|$)/.test(window.location?.search || "");
    const buttons = [];
    const detail = el("div", { id:"meMetricDetail", "aria-live":"polite" });
    function select(row) {
      state.meMetric = row.r.key;
      buttons.forEach((b,i) => b.setAttribute("aria-pressed", String(rows[i] === row)));
      clear(detail);
      detail.appendChild(meExplanation(row.r, row.title));
    }
    rows.forEach(row => {
      const {r,title} = row;
      const reading = r.value !== null ? meValue(r,r.value) : "—";
      const label = r.current ? r.label : r.hasRange ? r.label + meText(" · архив"," · archive") : r.label;
      const limits = r.hasRange ? meValue(r,r.lo) + " – " + meValue(r,r.hi) :
        (r.days === null ? meText("Нужно дней · ","Days needed · ") + r.minimum :
          meText("Дней с данными · ","Days recorded · ") + r.days + " / " + r.minimum);
      const b = el("button", { type:"button",className:"me-range-row","data-metric":r.key,
        "aria-controls":interactive?"meMetricDetail":null,
        onClick:()=>interactive ? select(row) : openMeRange(r) },
        el("span",{className:"me-range-name"},el("b",null,title),el("small",null,label)),
        el("span",{className:"me-range-values"}, r.hasRange?meRangePlot(r):null,el("small",null,limits)),
        el("span",{className:"me-range-reading"},el("b",null,reading),el("small",null,meRangeState(r))));
      buttons.push(b);
      block.appendChild(el("div",{className:"me-metric"}, b,
        el("button",{type:"button",className:"me-metric-link","aria-label":title + meText(" на Линии", " on Timeline"), onClick:()=>openMeRange(r)},makeIcon("right",17))));
    });
    if (interactive) {
      select(rows.find(x=>x.r.key===state.meMetric)||rows[0]);
      block.appendChild(detail);
    }
    return block;
  }

  function renderMeOverview(host, baselines, recon, verdictTitle, verdictCls, latestLabDate, courses, questions) {
    const sleep = meRange("sleep", baselines.sleep || {});
    const date = sleep.date ? formatShortDateRu(sleep.date) : meText("Дата не указана", "Date unavailable");
    const medianReady = sleep.current && sleep.median !== null;
    const headline = medianReady ? meText("Обычный сон", "Usual sleep") : meText("Сон", "Sleep");
    const duration = medianReady ? sleep.median : sleep.value;
    const delta = sleep.compare && medianReady ? Math.round(sleep.value - sleep.median) : null;
    const detail = delta !== null ? meDuration(sleep.value) + " · " + (delta === 0
      ? meText("на уровне медианы", "at the median")
      : (delta < 0 ? meText("меньше на ", "less by ") : meText("больше на ", "more by ")) + meDuration(delta))
      : medianReady ? meText("Нет сопоставимого замера за дату", "No comparable reading for this date")
      : meRangeState(sleep);
    const hero = el("section", { className:"panel me-profile-hero" },
      el("div", {className:"me-hero-text"},
        el("small", {className:"me-kicker"}, date, sleep.sourceId ? " · " + sleep.label : ""),
        el("h2", null, duration === null ? meText("Мой ритм", "My patterns") : headline,
          duration === null ? null : el("span", {className:"me-duration"},meDuration(duration))),
        el("p", null, detail),
        medianReady ? el("small", null, meText("Медиана", "Median"), " · ", sleep.days != null ?
          sleep.days + meText(" из 30 дней", " of 30 days") : meText("30 дней", "30 days")) : null,
        el("button",{type:"button",className:"link-btn is-accent", onClick:()=>openMeRange(sleep)},meText("Сон на Линии →","Sleep on Timeline →"))),
      el("div", { id:"meSphereSlot" }));
    const ranges = meRanges(baselines,date);

    const health = el("section", { className: "panel" },
      el("h2", { textContent: meText("Здоровье", "Health") }),
      makeRowBtn("drop", meText("Анализы", "Lab results"), el("span", { className: verdictCls, textContent: verdictTitle }),
        latestLabDate ? formatShortDateRu(latestLabDate) : "", () => goMeLayer("health", "meLabResults")),
      makeRowBtn("pill", meText("Курсы и привычки", "Courses and habits"), courses.length === 1 && courses[0].name ? uSpan(courses[0].short_name || courses[0].name) : meText("Подтверждённые правила", "Confirmed rules"), String(courses.length), () => goMeLayer("health", "meCourses")),
      makeRowBtn("book", meText("Вопросы врачу", "Questions for a clinician"), questions.length ? meText("Сохранено в профиле", "Saved to profile") : meText("Добавить из справочника", "Add from guide"), String(questions.length), () => goMeLayer("health", "meDoctor")),
      makeRowBtn("pen", "Мои записи", "Журнал отметок и наблюдений", "", openJournalSheet));
    const exchange = el("section", { className: "panel" },
      el("h2", { textContent: meText("Обмен данными", "Data exchange") }),
      makeRowBtn("receiver", meText("Источники и обмен", "Sources and sync"), meQueueLabel(), "", () => goMeLayer("system")),
      makeRowBtn("bell", "Напоминания", meText("Расписание и каналы", "Schedule and channels"), "", () => goMeLayer("settings", "meReminders")));
    host.appendChild(el("div", { className: "personal-grid me-grid me-overview" },
      el("div", null, hero, ranges), el("div", null, recon, health, exchange)));
  }

  function renderMeHealthLayer(host) {
    const d = state.meData || {};
    const interventions = Array.isArray(d.interventions?.items) ? d.interventions.items.filter(Boolean) : [];

    if (state.meLayer === "health" && state.meMedsView === "guide") {
      renderSupplementGuideView(host, interventions);
      return;
    }

    const labsSummary = d.labs_summary || {};
    const labs = d.labs || {};
    const rawMarkers = labs.markers || labs.latest_markers || [];
    const markers = Array.isArray(rawMarkers) ? rawMarkers.filter(Boolean) : [];
    const ratios = Array.isArray(labs.derived_ratios) ? labs.derived_ratios.filter(Boolean) : [];
    const baselines = (d.baselines_30d && d.baselines_30d.families) || {};
    const activeCourses = interventions.filter(
      (it) => it.status === "active" && !isD022ArchivedItem(it) && ["confirmed", "edited"].includes(it.approval_status || "confirmed")
    );
    const savedQuestions = Array.isArray(getPrefs().doctor_questions) ? getPrefs().doctor_questions : [];

    // Left Column: R2 Agreement (collapsing), Blood Labs verdict, Personal Corridors A-033
    const left = el("div", null);
    left.appendChild(makeReconciliationCard());

    // Blood Labs Card (compact verdict + expandable markers + VLM 2-step wizard)
    const latestLabDate = labsSummary.latest_collected_date || labsSummary.latest_date || null;
    const statuses = [labsSummary.status_kind, labsSummary.status].filter((s) => s != null);
    const items = Array.isArray(labsSummary.attention_items) ? labsSummary.attention_items : [];
    const criticalItem = items.some((item) => item?.severity === 0);
    let hasCritical = labs.has_critical_flag || labsSummary.has_critical_flag || criticalItem || statuses.includes("critical");
    const retestOnly = items.length > 0 && items.every((item) => item?.severity === 3);
    let needsAttention = (statuses.includes("attention") && !retestOnly) ||
      items.some((item) => item?.severity === 1 || item?.severity === 2);
    let needsRetest = statuses.includes("needs_retest") || labs.retest_due_count > 0 ||
      labsSummary.retest_due_count > 0 || items.some((item) => item?.severity === 3);
    let inRef = 0;
    for (const m of markers) {
      const a = m.assessment || {};
      const ref = a.reference_status || a.lab_status || m.reference_status;
      const opt = a.optimal_status || a.optimum_status;
      if (a.is_critical || m.is_critical || ["critical_low", "critical_high"].includes(ref) ||
          opt === "suppressed_critical") hasCritical = true;
      if (["low", "high", "below_reference", "above_reference", "out_of_reference"].includes(ref) ||
          ["below_optimal", "above_optimal", "below_optimum", "above_optimum"].includes(opt)) needsAttention = true;
      if (m.stale_for_retest) needsRetest = true;
      if (["normal", "in_reference", "within_reference"].includes(ref)) inRef++;
    }

    // The compact summary can say all_ok even for markers without a reference assessment.
    const complete = Array.isArray(rawMarkers) && rawMarkers.length === markers.length &&
      [labs.markers_tracked, labsSummary.total_markers].every((n) => n == null || n === markers.length) &&
      (labsSummary.in_ref_count == null || labsSummary.in_ref_count === inRef) &&
      (labsSummary.attention_items == null || Array.isArray(labsSummary.attention_items));
    let verdictStatus = "unknown";
    if (hasCritical) verdictStatus = "critical";
    else if (needsAttention) verdictStatus = "attention";
    else if (needsRetest) verdictStatus = "needs_retest";
    else if (complete && !items.length && inRef === markers.length) {
      if (markers.length && statuses.every((s) => s === "all_ok")) verdictStatus = "all_ok";
      if (!markers.length && !latestLabDate && statuses.every((s) => s === "empty")) verdictStatus = "empty";
    }
    const verdictCls =
      verdictStatus === "critical"
        ? "blood-verdict is-danger"
        : verdictStatus === "attention" || verdictStatus === "needs_retest"
          ? "blood-verdict is-attention"
          : "blood-verdict";
    const verdictTitle = {
      critical: "Критическое значение",
      attention: "Обратить внимание",
      needs_retest: "Пора пересдать",
      all_ok: "Показатели в пределах нормы",
      empty: "Анализы ещё не загружены",
      unknown: inRef ? "Мало данных" : "Без оценки",
    }[verdictStatus];
    const attentionStatus = criticalItem ? "critical" : retestOnly ? "needs_retest" : "attention";
    const matchingSummary = statuses.length && statuses.every((s) =>
      (s === "attention" ? attentionStatus : s) === verdictStatus);
    // The all_ok headline claims all markers are on target, which is stronger than in reference.
    const headline = complete && matchingSummary && verdictStatus !== "unknown" &&
      (verdictStatus !== "all_ok" || labsSummary.optimal_count === markers.length) && labsSummary.headline_ru;

    if (state.meLayer === "overview") {
      renderMeOverview(host, baselines, left.firstChild, verdictTitle, verdictCls, latestLabDate, activeCourses, savedQuestions);
      return;
    }

    const bloodCard = el(
      "section",
      { className: "panel", id: "meLabResults" },
      el("div", { className: "between" }, el("h2", { textContent: "Анализы крови" }), makeIcon("drop", 20)),
      latestLabDate ? el("small", { textContent: `${formatShortDateRu(latestLabDate)} · ${markers.length} маркеров` }) : null,
      el("div", { className: verdictCls, textContent: verdictTitle }),
      headline || verdictStatus === "empty"
        ? el("p", { textContent: headline || (I18N.isEn() ? "Upload a PDF or paste the report. Review the values before saving." : "Загрузите PDF или вставьте текст бланка. Проверьте значения перед сохранением.") })
        : null
    );

    if (markers.length > 0) {
      const markerRows = markers.map((m) => {
        const name = m.display_name || m.display_ru || m.marker_key || m.marker || "Маркер";
        const val = m.latest_value != null ? m.latest_value : m.value;
        const ass = m.assessment || {};
        const tagParts = [];
        const ref = ass.reference_status || ass.lab_status || m.reference_status;
        const opt = ass.optimal_status || ass.optimum_status;
        if (ass.is_critical || m.is_critical || ["critical_low", "critical_high"].includes(ref) || opt === "suppressed_critical") tagParts.push("критично");
        else if (["low", "high", "below_reference", "above_reference", "out_of_reference"].includes(ref)) tagParts.push("вне референса");
        else if (["below_optimal", "above_optimal", "below_optimum", "above_optimum"].includes(opt)) tagParts.push("вне оптимума");
        else if (opt === "optimal") tagParts.push("оптимум");
        if (m.stale_for_retest) tagParts.push("пересдать");
        if (m.latest_date) tagParts.push(formatShortDateRu(m.latest_date));
        const valDisp = val != null && String(val).trim() ? fmtLabMarkerValue(m.marker_key || m.marker, val, m.unit, m.display_variants) : `— ${m.unit || ""}`.trim();
        const before = !m.is_qualitative && m.previous_date && m.previous_date < m.latest_date && meNumber(m.previous_value) !== null
          ? formatShortDateRu(m.previous_date) + " · " + fmtLabMarkerValue(m.marker_key || m.marker,m.previous_value,m.canonical_unit || m.unit) : "";
        const mKey = m.marker_key || m.marker || "";
        const hasAtlasLabel = Boolean(mKey && window.LabLabels && Object.prototype.hasOwnProperty.call(window.LabLabels, mKey));
        const atlasJumpBtn = hasAtlasLabel
          ? el("button", {
              type: "button",
              className: "me-marker-atlas-btn",
              "aria-label": "Открыть в Атласе",
              title: "Открыть в Атласе",
              textContent: "В Атласе",
              onClick: () => openAtlasMarker(mKey, meText("Здоровье · Анализы", "Health · Labs")),
            })
          : null;
        return el("div", {className:"me-marker"},
          el("div", null, el("div", {className:"me-marker-head"}, el("b",null,name), atlasJumpBtn), before ? el("small",null,before) : null),
          el("div", null, el("b",null,valDisp), tagParts.length ? el("small",null,tagParts.join(" · ")) : null));
      });
      if (ratios.length > 0) {
        markerRows.push(el("h3", { textContent: "Производные индексы" }));
        ratios.forEach((rt) => markerRows.push(makePairRow(rt.label_ru || rt.name || rt.key, `${fmtNum(rt.value, 2)}${rt.verdict_ru ? ` · ${rt.verdict_ru}` : ""}`)));
      }
      const fold = makeFold("Все показатели", meText("Показателей · ","Results · ") + markers.length, markerRows, state.labsDetailsExpanded);
      fold.addEventListener("toggle", () => { if (fold.isConnected) state.labsDetailsExpanded = fold.open; });
      bloodCard.appendChild(fold);
    }

    bloodCard.appendChild(
      el("div", { className: "form-actions" },
        el("button", { type: "button", className: "link-btn is-accent", onClick: openVlmWizardSheet }, makeIcon("grid", 17), meText("Загрузить анализы","Upload lab results")),
        el("button", { type: "button", className: "link-btn", onClick: () => { state.meLayer = "atlas"; renderMe(); } }, makeIcon("layers", 17), meText("Открыть Атлас","Open Atlas"))
      )
    );
    left.appendChild(bloodCard);

    // Personal Corridors (30 days / archive per source)
    const corrSection = el(
      "section",
      { className: "fold-body" },
      el("h2", { textContent: "Личные коридоры" }),
      el("p", { textContent: "Границы P10–P90 и медиана за 30 дней по каждому прибору отдельно." })
    );
    [
      { key: "sleep", title: "Сон", icon: "sleep", div: 60, dec: 1, unit: "ч" },
      { key: "resting_hr", title: "Пульс в покое", icon: "heart", div: 1, dec: 0, unit: "уд/мин" },
      { key: "steps", title: "Шаги", icon: "steps", div: 1, dec: 0, unit: "шагов" },
      { key: "hrv", title: "HRV (ночь)", icon: "pulse", div: 1, dec: 0, unit: "мс" },
    ].forEach((spec) => {
      const r = meRange(spec.key, baselines[spec.key] || {});
      const show = (v) => spec.key === "sleep" ? fmtSleepHours(v / 60) : fmtNum(v, 0) + " " + I18N.t(spec.unit);
      const tail = r.hasRange ? show(r.lo) + " – " + show(r.hi) : "Мало данных";
      const sub = [r.label, r.hasRange ? (r.current ? meText("30 дней", "30 days") : meText("Архив", "Archive")) : null,
        r.median != null ? meText("Медиана · ", "Median · ") + show(r.median) : null].filter(Boolean).join(" · ");
      corrSection.appendChild(makeRowBtn(spec.icon, spec.title, sub, tail, () => openMeRange(r)));
    });
    left.appendChild(makeFold("Личные коридоры", meText("Открыть на Линии", "View on Timeline"), [corrSection], false));

    // Right Column: Active Courses («Мои приёмы» | «Справочник» switch), Saved Doctor Questions, Journal
    const right = el("div", null);
    const coursesPanel = el("section", { className: "panel", id: "meCourses" });
    coursesPanel.appendChild(
      el(
        "div",
        { className: "between" },
        el("h2", { textContent: activeCourses.some(profileHabit) ? "Курсы и привычки" : "Препараты и добавки" }),
        el("button", { type: "button", className: "link-btn is-accent", textContent: "+ Добавить", onClick: openAddInterventionSheet })
      )
    );
    coursesPanel.appendChild(el("div", { className: "me-meds-head" }, buildMeMedsSwitch()));
    if (d.interventions && d.interventions.interaction_disclaimer_ru) {
      coursesPanel.appendChild(el("small", { textContent: d.interventions.interaction_disclaimer_ru }));
    }
    if (!activeCourses.length) {
      coursesPanel.appendChild(el("p", { textContent: "Активных подтверждённых курсов пока нет." }));
    } else {
      activeCourses.forEach((it) => {
        const timing = courseTiming(it);
        const habit = profileHabit(it);
        const subNodes = joinParts([habit ? "Привычка" : null, timing.schedule, ...timing.details]);
        coursesPanel.appendChild(makeRowBtn(habit ? "check" : "pill", uSpan(it.short_name || it.name),
          subNodes.length ? subNodes : meText("Условия не указаны", "Instructions unavailable"),
          !habit && it.days_remaining != null ? "~" + it.days_remaining + meText(" дн."," d") : "", () => openMedicineSheet(it)));
      });
    }
    const reviewQs = (d.interventions && d.interventions.review_questions) || [];
    if (reviewQs.length) {
      coursesPanel.appendChild(el("small", null, "Пора пересмотреть с врачом (>6 мес):", " ", ...joinParts(reviewQs.map((q) => uSpan(q.name)), ", ")));
    }
    const guideObj = state.guideData || d.supplement_guide || null;
    const alertCnt = guideObj && Array.isArray(guideObj.spacing_alerts) ? guideObj.spacing_alerts.length : 0;
    if (alertCnt > 0) {
      coursesPanel.appendChild(
        el("button", {
          type: "button",
          className: "module-text",
          textContent: `Справочник: предупреждений по совместимости · ${alertCnt} →`,
          onClick: () => {
            state.meMedsView = "guide";
            renderMe();
            showMeSection(document.getElementById("supplements"));
          },
        })
      );
    }
    right.appendChild(coursesPanel);

    const questions = buildDoctorQuestionsAsideCard();
    questions.id = "meDoctor";
    right.appendChild(questions);
    right.appendChild(makeRowBtn("pen", "Мои записи", "Журнал отметок и наблюдений", "", openJournalSheet));

    host.appendChild(el("div", { className: "personal-grid me-grid me-health" }, left, right));
  }

  function meReceipt(rc) {
    const count = meNumber(rc.records_accepted);
    const status = new Map([
      ["accepted",meText("Принято","Accepted")], ["ok",meText("Принято","Accepted")],
      ["partial",meText("Частично","Partial")], ["error",meText("Ошибка","Error")],
      ["failed",meText("Ошибка","Error")], ["rejected",meText("Отклонено","Rejected")]
    ]).get(rc.status) || rc.status || "—";
    const source = humanSourceName(rc.source_kind,rc.source_kind || "—");
    return makePairRow([source, " · ", status], count === null ? "—" : meText("Записей · ","Records · ") + fmtNum(count,0));
  }

  function meQueueLabel() {
    return state.outbox.length
      ? meText("В этой вкладке · ", "Pending in this tab · ") + state.outbox.length
      : meText("Локальный SQLite · без очереди браузера", "Local SQLite · no persistent browser queue");
  }

  function mePlanReminders() {
    const plan = state.todayData?.day_plan;
    const groups = new Map();
    for (const bucket of [plan?.today,plan?.tomorrow]) {
      if (!Array.isArray(bucket?.steps)) continue;
      for (const step of bucket.steps) {
        if (!step?.step_id || !step.plan_date || step.status === "done" || !step.remind_at_utc || !step.remind_local_hhmm) continue;
        if (!groups.has(step.plan_date)) groups.set(step.plan_date, []);
        groups.get(step.plan_date).push(step);
      }
    }
    const rows = [];
    groups.forEach((steps, date) => {
      rows.push(el("h3",null, meText("Шаги плана", "Plan steps"), " · ", formatShortDateRu(date)));
      for (const step of steps.sort((a,b) => a.remind_local_hhmm.localeCompare(b.remind_local_hhmm))) {
        const row = makeRowBtn("bell",uSpan(planTitle(step)), "", planReminderLabel(step), () => openPlanStepReminderSheet(step));
        row.setAttribute("aria-label", [formatShortDateRu(date), planReminderLabel(step), planTitle(step)].join(" · "));
        rows.push(row);
      }
    });
    return rows;
  }

  function renderMeExchange(host, channels) {
    const day = !state.targetDate || state.todayData?.target_date === state.targetDate ? state.todayData : null;
    const manual = new Set(["muse", "polar", "omron"]);
    const groups = [
      [meText("Фоновые источники", "Background sources"), channels.filter((ch) => !manual.has(ch.key))],
      [meText("По запросу", "On demand"), channels.filter((ch) => manual.has(ch.key))],
    ];
    const sources = el("section", { className: "panel" },
      el("div", { className: "between" },
        el("h2", { textContent: meText("Откуда приходят данные", "Data sources") }),
        day?.target_date ? el("small", { textContent: formatShortDateRu(day.target_date) }) : null),
      state.offline ? el("p", { className: "me-missing", textContent: meText("Нет связи с узлом. Показаны последние доступные сведения.", "Offline. Showing the last available details.") }) : null);
    if (!channels.length) {
      sources.appendChild(el("p", { textContent: meText("Сведения об источниках недоступны.", "Source details unavailable.") }));
    }
    groups.forEach(([heading, rows]) => {
      if (!rows.length) return;
      sources.appendChild(el("h3", { textContent: heading }));
      rows.forEach((ch) => sources.appendChild(profileSource(ch, day)));
    });
    sources.appendChild(makeRowBtn("receiver", "Приёмщики", "Источник, последний замер, способ передачи", "", openReceiversSheet));
    const receipts = !state.meDataDate || state.meDataDate === state.targetDate ? state.meData?.ingest_status?.recent_receipts : null;
    const sync = el("section", { className: "panel me-sync" + (state.outbox.length ? " has-queue" : "") },
      el("h2", { textContent: meText("Приём и очередь", "Sync and queue") }),
      state.outbox.length ? el("p", null, meText("Записи пока на этом устройстве. Подтверждения от ЯМИРа ещё нет.", "Saved on this device. No confirmation from YAMIR yet.")) : null,
      makeRowBtn("clock", "Синхронизация и Apple Health", meQueueLabel(), "", openSyncSheet),
      state.lastOutboxSummary ? el("p", { role: "status", textContent: state.lastOutboxSummary }) : null,
      el("h3", { textContent: "Последние квитанции обмена" }));
    const cq = state.meData?.compute_queue;
    if (cq) {
      sync.appendChild(makePairRow(
        "Очередь Mac Burst",
        !cq.available
          ? "Очередь не инициализирована"
          : (cq.queued > 0 ? `Mac выключен · в очереди ${cq.queued}` : `Очередь пуста · выполнено ${cq.succeeded || 0}`)
      ));
    }
    const rows = Array.isArray(receipts) ? receipts.filter(Boolean) : [];
    if (!rows.length) {
      sync.appendChild(el("small", { textContent: Array.isArray(receipts)
        ? "Квитанций обмена пока нет." : meText("Данных о приёме пока нет.", "Receipt details unavailable.") }));
    } else {
      rows.slice(0, 3).forEach(rc => sync.appendChild(meReceipt(rc)));
      if (rows.length > 3) sync.appendChild(el("button", { type: "button", className: "link-btn is-accent",
        textContent: meText("Ещё квитанции", "More receipts"), onClick: openSyncSheet }));
    }
    const rules = el("section", { className: "panel" },
      el("h2", { textContent: meText("Куда сохраняется", "Where data goes") }),
      makeRowBtn("pen", "Мои записи", meText("Отметки и наблюдения", "Check-ins and notes"), "", openJournalSheet),
      makeRowBtn("pill", meText("Курсы и привычки", "Courses and habits"), meText("Подтверждённые правила", "Confirmed rules"), "", () => goMeLayer("health", "meCourses")),
      makeRowBtn("book", meText("Вопросы врачу", "Questions for a clinician"), meText("Личный список в профиле", "Private list in your profile"), "", () => goMeLayer("health", "meDoctor")),
      makeRowBtn("lab", "Лаборатория", meText("Эксперименты", "Experiments"), "", () => { state.labSubTab = "trials"; switchTab("lab"); }),
      el("h3", { textContent: meText("Отправка", "Delivery") }),
      el("small", { textContent: meText("Квитанция подтверждает приём данных ЯМИР. Здесь нет сведений о доставке конкретному адресату.", "A receipt confirms data intake by YAMIR. Delivery to a recipient is not shown here.") }),
      makeRowBtn("bell", "Расписание и каналы", meText("Настроить уведомления", "Notification settings"), "", () => goMeLayer("settings", "meReminders")));
    host.appendChild(el("div", { className: "personal-grid me-grid me-exchange" },
      el("div", null, sources), el("div", null, sync, rules)));
  }

  function renderMeSystemLayer(host) {
    const prefs = getPrefs();
    const goals = prefs.goals || {};
    const notifs = prefs.notifications || {};
    const channels = Array.isArray(state.todayData?.channels_9) && (!state.targetDate || state.targetDate === state.todayData.target_date) ? state.todayData.channels_9.filter(Boolean) : [];
    if (state.meLayer === "system") {
      renderMeExchange(host, channels);
      return;
    }
    const focusKey = getTodayFocusKey();
    const catalog = getTagCatalog();
    const favLabelNodes = joinParts(getFavoriteTagKeys().map((k) => (isCustomTag(k) ? uSpan(catalog[k] || k) : (catalog[k] || k))));
    const curPal = PALETTES.find((p) => p.key === state.look.current) || PALETTES[0];
    const activeTrials = Array.isArray(state.todayData?.active_trials) ? state.todayData.active_trials.filter(Boolean) : [];
    const planReminders = mePlanReminders();

    const left = el(
      "div",
      null,
      el(
        "section",
        { className: "panel" },
        el("h2", { textContent: "Главный экран" }),
        makeRowBtn(
          "grid",
          isMobileViewport() ? "Главный показатель" : "Конструктор виджета",
          FOCUS_CATALOG[focusKey]?.title || "Тело и весы",
          "",
          isMobileViewport() ? openFocusMobileSheet : openFocusSettingsSheet
        ),
        makeRowBtn("pen", "Быстрые теги", favLabelNodes, "", openTagSetupSheet),
        makeRowBtn("palette", "Знак и цвет", SIGN_NAMES[state.look.sign || 0] + " · " + curPal.label, "", openLookSheet),
        el("button",{type:"button",className:"link-btn is-accent",onClick:()=>switchTab("today")},meText("На «Сегодня» →","Open Today →"))
      ),
      el("section", { className: "panel me-units" },
        el("h2", { textContent: meText("Язык и единицы", "Language and units") }), ...buildLangAndUnitsControls())
    );

    const chName = PING_CHANNEL_LABELS_RU[notifs.default_channel];
    const pushLimitRu = notifs.unrestricted_pushes ? meText("без лимита", "no limit") : notifs.max_pushes_per_day != null
      ? meText("до ", "up to ") + notifs.max_pushes_per_day + meText(" в день", " per day") : null;
    const quiet = notifs.quiet_start && notifs.quiet_end ? meText("тишина ", "quiet ") + notifs.quiet_start + "–" + notifs.quiet_end : null;
    const right = el(
      "div",
      null,
      el(
        "section",
        { className: "panel" },
        el("h2", { textContent: "Город и цели" }),
        makeRowBtn("rise", getCityLabel(prefs), "Солнце (NOAA) и погода за окном", "", openPreferencesSheet),
        makeRowBtn(
          "target",
          "Цели",
          joinParts([goals.target_weight_kg != null ? I18N.fmtWeight(goals.target_weight_kg, 0) : "Цель веса не задана",
            goals.target_bedtime_local && goals.target_wake_local ? meText("Сон · ", "Sleep · ") + goals.target_bedtime_local + " – " + goals.target_wake_local : null]),
          "",
          openPreferencesSheet
        )
      ),
      el(
        "section",
        { className: "panel", id: "meReminders" },
        el("h2", { textContent: "Напоминания" }),
        makeRowBtn("bell", "Расписание и каналы", joinParts([chName, pushLimitRu, quiet]), "", openPushPrefsSheet),
        makeRowBtn("rise", "Утренний разбор", meText("События прошедшего дня", "Previous day's events"), notifs.day_synthesis_time || "—", openPushPrefsSheet),
        planReminders.length || activeTrials.length ? el("small", {className:"me-delivery-note"}, meText("Здесь показано расписание. Доставка уведомлений не подтверждена.", "Scheduled times only. Delivery is not confirmed.")) : null,
        ...planReminders,
        activeTrials.length ? el("h3", { textContent: meText("Эксперименты", "Experiments") }) : null,
        ...activeTrials.map((tr) =>
          makeRowBtn("lab", uSpan(trialName(tr)), CADENCE_LABELS_RU[tr.reminder_cadence] || "Настроить", tr.reminder_time_local || "", () => openReminderSheet(tr))
        )
      )
    );

    host.appendChild(el("div", { className: "personal-grid me-grid me-settings" }, left, right));
  }

  let yamirAtlas = null;

  function ensureAtlas() {
    const host = document.getElementById("meAtlasHost");
    if (!host || !window.YamirAtlas || typeof window.YamirAtlas.mount !== "function") return null;
    if (!yamirAtlas) {
      yamirAtlas = window.YamirAtlas.mount(host, {
        lang: I18N.isEn() ? "en" : "ru",
        assetBase: window.YamirDemo ? "." : "/static",
        platePrefix: "atlas-",
        dark: document.documentElement.dataset.theme === "dark",
      });
    }
    return yamirAtlas;
  }

  function openAtlasMarker(markerKey, sourceLabel) {
    state.meLayer = "atlas";
    if (state.activeTab !== "me") switchTab("me");
    else renderMe();
    const inst = ensureAtlas();
    if (inst && markerKey) inst.openMarker(markerKey, sourceLabel || "");
  }

  function drawProfileLayers() {
    const hHost = document.getElementById("meHealthHost");
    const sHost = document.getElementById("meSystemHost");
    const aHost = document.getElementById("meAtlasHost");
    if (!hHost || !sHost) return;
    document.querySelectorAll("#meLayerSegment button").forEach((b) => {
      b.setAttribute("aria-pressed", b.dataset.meLayer === state.meLayer ? "true" : "false");
    });

    const rf = document.getElementById("meRedFlagBanner");
    if (rf) {
      if (state.meData?.red_flag && (!state.meDataDate || state.meDataDate === state.targetDate)) {
        rf.textContent = state.meData.red_flag_guidance || "Зафиксировано критическое значение — нужна очная оценка врача.";
        rf.classList.remove("is-hidden");
      } else {
        rf.classList.add("is-hidden");
      }
    }

    if (state.meLayer === "atlas") {
      hHost.classList.add("is-hidden");
      sHost.classList.add("is-hidden");
      if (aHost) {
        aHost.classList.remove("is-hidden");
        const inst = ensureAtlas();
        if (inst) {
          inst.setLang(I18N.isEn() ? "en" : "ru");
          inst.setDark(document.documentElement.dataset.theme === "dark");
        } else {
          clear(aHost);
          aHost.appendChild(el("p", { role: "status", textContent: meText("Атлас недоступен", "Atlas unavailable") }));
        }
        return;
      }
    }

    aHost?.classList.add("is-hidden");
    if (state.meLayer === "health" || state.meLayer === "overview") {
      sHost.classList.add("is-hidden");
      hHost.classList.remove("is-hidden");
      clear(hHost);
      if (!state.meData || (state.meDataDate && state.targetDate && state.meDataDate !== state.targetDate)) {
        hHost.appendChild(state.meReadFailed
          ? makeRowBtn("info", meText("Профиль недоступен", "Profile unavailable"), "", "Повторить загрузку", loadMePreview)
          : el("p", { role: "status", textContent: "Загрузка профиля здоровья…" }));
        return;
      }
      renderMeHealthLayer(hHost);
    } else {
      hHost.classList.add("is-hidden");
      sHost.classList.remove("is-hidden");
      clear(sHost);
      renderMeSystemLayer(sHost);
    }
  }

  function renderMe() {
    drawProfileLayers();
    placeYamirScene();
  }

  async function loadMePreview() {
    const date = state.targetDate;
    const request = {};
    state.meReadRequest = request;
    state.meReadFailed = false;
    const current = () => state.meReadRequest === request && state.targetDate === date;
    const reading = loadReconciliation();
    try {
      const qs = state.targetDate ? `?date=${encodeURIComponent(state.targetDate)}` : "";
      const meData = await apiGet(`/api/v1/me${qs}`);
      if (!current()) return;
      if (!meData || meData.ok === false) throw new Error(meText("Нет данных профиля", "Profile unavailable"));
      state.meLoaded = true;
      state.meData = meData;
      state.meDataDate = date;
      document.getElementById("meFeedback")?.classList.add("is-hidden");
      state.guideData = meData.supplement_guide || null;
      if (Array.isArray(meData.marker_catalog)) state.markerCatalog = meData.marker_catalog;
      if (meData.user_prefs) { state.prefs = meData.user_prefs; I18N.syncFromPrefs(meData.user_prefs); }
      refreshReconciliation({ summaryOnly: true });
      renderMe();
    } catch (err) {
      if (!current()) return;
      state.meReadFailed = true;
      showMeFeedback(meText("Не удалось обновить профиль.", "Could not refresh the profile."), true);
      if (!state.meData || state.meDataDate !== date) renderMe();
    }
    await reading;
  }

  /* ==================== SLIDE-OVER INSPECTOR SHEETS ==================== */

  function openDayPickerSheet() {
    openSheet("День наблюдений", () => {
      const todayIso = state.todayLocalDate || new Date().toISOString().slice(0, 10);
      const curIso = state.targetDate || todayIso;
      const inp = el("input", {
        type: "date",
        className: "date-input",
        value: curIso,
        max: todayIso,
        "aria-label": "Дата наблюдений",
      });
      const goDate = (iso) => {
        if (!iso) return sheetInvalid(inp,"Выберите дату");
        if (iso > todayIso) {
          sheetInvalid(inp,"Выберите прошедший день или сегодня");
          return;
        }
        closeSheet(false);
        loadToday(iso);
      };
      return [
        el("label", { className: "field-label" }, "Дата", inp),
        el("div", { className: "form-actions" },
          el("button", { type: "button", className: "primary-btn", textContent: "Показать день", onClick: () => goDate(inp.value) }),
          curIso !== todayIso
            ? el("button", { type: "button", className: "choice-btn", textContent: "Вернуться к сегодня", onClick: () => goDate(todayIso) })
            : null
        ),
        el("div", { className: "form-actions" },
          el("button", { type: "button", className: "choice-btn", textContent: "‹ Вчера / раньше", onClick: () => goDate(shiftIsoDate(curIso, -1)) }),
          curIso < todayIso
            ? el("button", { type: "button", className: "choice-btn", textContent: "Следующий день ›", onClick: () => goDate(shiftIsoDate(curIso, 1)) })
            : null
        ),
      ];
    }, "daypicker");
  }

  function openMobileSettingsSheet() {
    openSheet("Вид и настройки", () => {
      const isDark = document.documentElement.dataset.theme === "dark";
      const curPal = PALETTES.find((p) => p.key === state.look.current) || PALETTES[0];
      const prefs = getPrefs();
      const focusMeta = FOCUS_CATALOG[getTodayFocusKey()] || FOCUS_CATALOG.weight;
      return [
        el("div", { className: "segment", role: "group", "aria-label": "Тема интерфейса" },
          el("button", {
            type: "button",
            textContent: "Морской воздух",
            "aria-pressed": !isDark ? "true" : "false",
            onClick: () => { applyLook(state.look.light || "mist", true); refreshCurrentSheet(); },
          }),
          el("button", {
            type: "button",
            textContent: "Полярная ночь",
            "aria-pressed": isDark ? "true" : "false",
            onClick: () => { applyLook(state.look.dark || "polar", true); refreshCurrentSheet(); },
          })
        ),
        ...buildLangAndUnitsControls(),
        makeRowBtn("palette", "Знак и палитра", `${SIGN_NAMES[state.look.sign || 0]} · ${curPal.label}`, "", openLookSheet),
        makeRowBtn(focusMeta.icon, "Главный показатель", focusMeta.title, "", openFocusMobileSheet),
        makeRowBtn("tag", "Быстрые теги", "Избранные теги на «Сегодня»", "", openTagSetupSheet),
        makeRowBtn("rise", "Город и цели", getCityLabel(prefs), "", openPreferencesSheet),
        makeRowBtn("bell", "Уведомления", "Расписание, каналы и лимиты", "", openPushPrefsSheet),
        makeRowBtn("receiver", "Приёмщики", "Источники и свежесть 9 каналов", "", openReceiversSheet),
        makeRowBtn("clock", "Синхронизация и Apple Health", state.outbox.length ? `В очереди · ${state.outbox.length}` : "Квитанции обмена", "", openSyncSheet),
      ];
    }, "mobile_settings");
  }

  function openFocusMobileSheet() {
    openSheet("Главный показатель", () => {
      const curFocus = getTodayFocusKey();
      const scale = (state.todayData && state.todayData.body_scale) || {};
      const nodes = [
        el("small", { textContent: "Отображается слева от шара на «Сегодня» и в виджете «Главный фокус»" }),
      ];

      Object.entries(FOCUS_CATALOG).forEach(([k, meta]) => {
        const info = getFocusShortDisplay(k);
        const isSelected = curFocus === k;
        nodes.push(
          el(
            "button",
            {
              type: "button",
              className: `row-btn${isSelected ? " is-selected" : ""}`,
              "aria-pressed": isSelected ? "true" : "false",
              onClick: async () => {
                const old = curFocus;
                const curShort = getTodayShortMetrics().map((s) => (s === k ? old : s)).filter((s) => s !== k).slice(0, 3);
                try {
                  const res = await apiPost("/api/v1/actions/prefs", {
                    today_focus_widget: k === "weight" ? "body_scale" : k,
                    today_focus_key: k,
                    today_short_metrics: curShort,
                  });
                  state.prefs = res.prefs;
                  renderTodayReadings();
                  renderTodayFocusCard();
                  if (state.todayData) renderMobileTodayChrome(state.todayData);
                  notify(`Выбрано · ${meta.title}`);
                  refreshCurrentSheet();
                } catch (err) {
                  notify(`Ошибка сохранения: ${err.message}`);
                }
              },
            },
            makeIcon(meta.icon, 20),
            el("span", { className: "grow" }, meta.title, el("small", { textContent: info.src })),
            el("span", { className: "row-tail tabular", textContent: info.val }),
            isSelected ? makeIcon("check", 17) : makeIcon("right", 16)
          )
        );
      });

      if (curFocus === "weight" && scale.available && scale.water_mass_kg != null) {
        nodes.push(makePairRow("Вода · тот же замер", I18N.fmtWeight(scale.water_mass_kg, 1)));
      }
      nodes.push(makeRowBtn("scale", "Состав тела и весы (Withings)", "Жир, мышцы, вода, 6 BIA-метрик", scale.available && scale.weight_kg != null ? I18N.fmtWeight(scale.weight_kg, 1) : "—", openBodySheet));
      if (curFocus !== "home_env") {
        nodes.push(makeRowBtn("timeline", "Открыть на Линии", FOCUS_CATALOG[curFocus]?.title || "Динамика", "", () => openTimelineMetric(curFocus)));
      } else {
        nodes.push(makeRowBtn("house", "Среда и комнаты дома", "Open-Meteo и Home Assistant", "", openEnvironmentSheet));
      }
      nodes.push(makeRowBtn("options", "Настроить короткие показатели (десктоп)", "3 показателя под сигналом", "", openFocusSettingsSheet));
      return nodes;
    }, "focus_mobile");
  }

  function openEnvironmentSheet() {
    openSheet("Среда", () => {
      const env = (state.todayData && state.todayData.environment) || {};
      const solar = (state.todayData && state.todayData.circadian && state.todayData.circadian.solar) || {};
      const outdoor = env.outdoor || {};
      const rooms = env.rooms || {};
      const prefs = getPrefs();
      const city = getCityLabel(prefs);
      const nodes = [];

      const outTitle = outdoor.available && outdoor.temperature_c != null
        ? `${I18N.fmtTemp(outdoor.temperature_c, 1)}${outdoor.cloud_cover_pct != null ? ` · облачность ${Math.round(outdoor.cloud_cover_pct)}%` : ""}`
        : "Погода за окном недоступна";
      nodes.push(
        el(
          "div",
          { className: "sky-card" },
          makeIcon("sky", 34),
          el("strong", { textContent: outTitle }),
          el("small", { textContent: `${city} · Open-Meteo · ${formatHumanDateRu(state.targetDate)}` })
        )
      );

      nodes.push(makePairRow("Восход / закат", solar.sunrise_local ? `${solar.sunrise_local} / ${solar.sunset_local || "—"}` : "—"));
      if (solar.daylight_label_ru) nodes.push(makePairRow("Световой день", solar.daylight_label_ru));
      if (outdoor.available) {
        if (outdoor.humidity_pct != null) nodes.push(makePairRow("Влажность на улице", `${Math.round(outdoor.humidity_pct)} %`));
        if (outdoor.pressure_hpa != null) nodes.push(makePairRow("Давление", `${Math.round(outdoor.pressure_hpa)} гПа`));
      }

      const roomEntries = Object.entries(rooms);
      if (roomEntries.length) {
        nodes.push(el("small", { textContent: `Дома · Home Assistant (${env.readings_count || 0} показаний). Данные комнаты не означают присутствие без отметки.` }));
        roomEntries.forEach(([rKey, sensors]) => {
          nodes.push(el("h3", { textContent: ROOM_LABELS_RU[rKey] || rKey }));
          const arr = Array.isArray(sensors)
            ? sensors
            : Object.entries(sensors || {}).map(([sk, val]) => ({ sensor_kind: sk, ...(typeof val === "object" ? val : { value_num: val }) }));
          arr.forEach((s) => {
            const r = extractReading(s);
            if (!r) return;
            const isT = String(s.sensor_kind || "").toLowerCase() === "temperature" || r.unit === "°C";
            const v = r.num !== null ? (isT ? I18N.fmtTemp(r.num, 1) : `${fmtNum(r.num, 1)} ${r.unit}`.trim()) : r.text;
            if (v) nodes.push(makePairRow(s.label_ru || s.sensor_kind || "Датчик", v));
          });
        });
      } else {
        nodes.push(el("div", { className: "context-box", textContent: "Показаний комнатных датчиков Home Assistant за этот день нет." }));
      }

      if ((env.observations || []).length) {
        nodes.push(el("h3", { textContent: "Наблюдения среды (C2)" }));
        env.observations.forEach((o) => nodes.push(el("p", { textContent: typeof o === "string" ? o : (o.message_ru || o.text || "") })));
      }

      nodes.push(makeRowBtn("pin", "Изменить город", city, "", openPreferencesSheet));
      nodes.push(makeRowBtn("layers", "Сопоставить на Линии", "Сцепка дома, погоды и энергии", "", () => { closeSheet(false); state.timelineMode = "day"; switchTab("timeline"); }));
      return nodes;
    }, "environment");
  }

  function openReceiversSheet() {
    openSheet("Приёмщики", () => {
      const channels = (state.todayData && state.todayData.channels_9) || [];
      const activeCnt = channels.filter((c) => c.active_today).length;
      const onDemandKeys = new Set(["muse", "polar", "omron"]);
      const background = channels.filter((c) => !onDemandKeys.has(c.key));
      const onDemand = channels.filter((c) => onDemandKeys.has(c.key));
      const nodes = [
        el("p", { textContent: `На ${formatShortDateRu(state.targetDate)} поступили данные от ${activeCnt} из ${channels.length || 9} источников.` }),
      ];
      if (background.length) {
        nodes.push(el("h3", { textContent: "Фоновые источники" }));
        background.forEach(ch=>nodes.push(profileSource(ch,state.todayData)));
      }
      if (onDemand.length) {
        nodes.push(el("h3", { textContent: "По запросу" }));
        onDemand.forEach(ch=>nodes.push(profileSource(ch,state.todayData)));
      }
      nodes.push(makeRowBtn("clock", "Синхронизация и Apple Health", state.outbox.length ? `В очереди · ${state.outbox.length}` : "Квитанции обмена и очередь", "", openSyncSheet));
      nodes.push(makeRowBtn("lab", "Подключить прибор", "SensorLab · Muse / Polar", "", () => { closeSheet(false); state.labSubTab = "sensor"; switchTab("lab"); }));
      return nodes;
    }, "receivers");
  }

  function openSourceSheet(ch) {
    openSheet(ch.full_ru || "Источник", () => {
      const nodes = [
        el("div", { className: "between source-state", "data-tone":ch.tone||"muted" }, makeIcon(ch.icon || "receiver", 28), el("div", { className: "grow me-source-detail" }, el("b", { textContent: ch.status_ru }), ch.stamp_ru ? el("small", { textContent: ch.stamp_ru }) : null)),
        el("p", { textContent: ch.how_ru || "" }),
      ];
      if (ch.key === "withings") {
        if (!ch.active_today) nodes.push(el("p", {textContent: I18N.isEn()
          ? "No Withings reading arrived for this day. This does not indicate whether the scale is connected."
          : "За выбранный день ЯМИР не получил замер Withings. По этому признаку нельзя определить, подключены ли весы."}));
        nodes.push(makeRowBtn("scale", "Тело и весы", "Состав тела и динамика за 14 дней", "", openBodySheet));
      } else if (ch.key === "muse" || ch.key === "polar") {
        nodes.push(makeRowBtn("brain", "Открыть SensorLab", "Проверить контакт и начать сеанс", "", () => { closeSheet(false); state.labSubTab = "sensor"; switchTab("lab"); }));
      } else if (ch.key === "ha_env") {
        nodes.push(makeRowBtn("house", "Среда дома", "Датчики комнат и воздух", "", openClimateSheet));
      } else if (ch.key === "iphone" || ch.key === "fitbit") {
        const sourceId = ch.key === "fitbit" ? "google_health_live" : "apple_health_iphone";
        nodes.push(makeRowBtn("timeline", "Показать на Линии", "Раздельные графики по приборам", "", () => openTimelineMetric("sleep", sourceId, true)));
      }
      if (ch.ref_id || ch.via_ru) {
        const info = [];
        if (ch.via_ru) info.push(el("p",{textContent:ch.via_ru}));
        if (ch.ref_id) info.push(makePairRow("Код источника",uSpan(ch.ref_id)));
        nodes.push(makeFold("Как поступают данные", "", info));
      }
      return nodes;
    }, `source:${ch.key}`);
  }

  function openSleepAnalysisSheet() {
    openSheet("Разбор сна (Fitbit + ЧСС + ЭЭГ)", () => {
      const sleepCard = getMetricCardByKey("sleep");
      const sa = (state.todayData && state.todayData.sleep_analysis) || (sleepCard && sleepCard.sleep_analysis) || {};
      const fb = sa.fitbit || {};
      const hr = sa.hr_crosscheck || {};
      const muse = sa.muse_eeg || {};
      const nodes = [];

      if (!sa.available) {
        if (sleepCard && sleepCard.status === "observed") {
          nodes.push(makePairRow("Сумма Fitbit за ночь", fmtSleepHours(sleepCard.value)));
          nodes.push(el("p", { className: "muted", textContent: "Подробные стадии за эту ночь ещё не подтянулись — обновятся при следующем опросе Fitbit." }));
        } else {
          nodes.push(el("p", { textContent: "За выбранный день данных сна ещё нет." }));
        }
        nodes.push(makeRowBtn("timeline", "Показать на Линии", "Графики сна по приборам", "", () => openTimelineMetric("sleep")));
        return nodes;
      }

      if (sa.short_summary_ru) {
        nodes.push(el("p", { textContent: sa.short_summary_ru }));
      }

      if (fb.available) {
        nodes.push(el("h3", { textContent: "Структура ночи (Fitbit)" }));
        nodes.push(makePairRow("Окно в кровати", `${fb.start_local || "—"} – ${fb.end_local || "—"} (${fmtSleepHours((fb.minutes_in_period || 0) / 60)})`));
        if (fb.biphasic && Array.isArray(fb.blocks) && fb.blocks.length >= 2) {
          const bTxt = fb.blocks.slice(0, 3).map((b) => `${b.start_local}–${b.end_local} (${fmtSleepHours((b.asleep_min || 0) / 60)})`).join(" + ");
          nodes.push(makePairRow("Двухфазные блоки сна", bTxt));
        } else {
          if (fb.main_consolidated_min != null) {
            const winSuffix = fb.main_window_local ? ` (${fb.main_window_local})` : "";
            nodes.push(makePairRow("Основной непрерывный сон", `${fmtSleepHours(fb.main_consolidated_min / 60)}${winSuffix}`));
          }
          if ((fb.post_break_tail_min || 0) >= 1) {
            const tailTag = sa.tail_verified_by_eeg ? "подтверждён ЭЭГ" : "только часы, без ЭЭГ";
            nodes.push(makePairRow(`Добор после разрыва (${tailTag})`, fmtSleepHours(fb.post_break_tail_min / 60)));
          }
        }
        if ((fb.trailing_awake_min || 0) >= 25 && fb.last_sleep_end_local) {
          nodes.push(makePairRow("Финальное пробуждение", `~${fb.last_sleep_end_local} (+${fmtSleepHours(fb.trailing_awake_min / 60)} в кровати)`));
        }
        nodes.push(makePairRow("Итого Fitbit (minutesAsleep)", fmtSleepHours((fb.minutes_asleep || 0) / 60)));
        nodes.push(makePairRow("Бодрствование ночью (WASO)", fmtSleepHours((fb.minutes_awake || 0) / 60)));
        if (fb.efficiency_pct != null) {
          nodes.push(makePairRow("Эффективность сна", `${Math.round(fb.efficiency_pct)} %`));
        }
        if (fb.deep_minutes != null || fb.rem_minutes != null || fb.light_minutes != null) {
          const stageBits = [];
          if (fb.deep_minutes != null) stageBits.push(`Глубокий ${fmtSleepHours(fb.deep_minutes / 60)}`);
          if (fb.rem_minutes != null) stageBits.push(`REM ${fmtSleepHours(fb.rem_minutes / 60)}`);
          if (fb.light_minutes != null) stageBits.push(`Лёгкий ${fmtSleepHours(fb.light_minutes / 60)}`);
          nodes.push(makePairRow("Стадии Fitbit", stageBits.join(" · ")));
        }
        if (Array.isArray(fb.major_awakenings) && fb.major_awakenings.length) {
          nodes.push(el("h3", { textContent: "Длинные пробуждения (≥ 25 мин)" }));
          fb.major_awakenings.forEach((aw) => {
            nodes.push(makePairRow(`${aw.start_local} – ${aw.end_local}`, fmtSleepHours((aw.duration_min || 0) / 60)));
          });
        }
      }

      if (muse.available) {
        nodes.push(el("h3", { textContent: "Сверка по ЭЭГ Muse S Athena" }));
        if (muse.summary_only) {
          const sumRange = `${muse.start_local || "—"} – ${muse.session_end_local || "—"}`;
          nodes.push(makePairRow("Импорт итога Muse App", `${sumRange} (${fmtSleepHours((muse.summary_duration_min || 0) / 60)})`));
        } else {
          const liveRange = `${muse.start_local || "—"} – ${muse.last_live_local || "—"}`;
          nodes.push(makePairRow("Живой поток ЭЭГ", `${liveRange} (${fmtSleepHours((muse.live_minutes || 0) / 60)})`));
          if (muse.coverage_of_night_pct != null) {
            nodes.push(makePairRow("Покрытие ночи ЭЭГ", `${Math.round(muse.coverage_of_night_pct)} %`));
          }
          if (muse.battery_start_pct != null || muse.battery_last_live_pct != null) {
            const bStr = `${muse.battery_start_pct ?? "—"}% → ${muse.battery_last_live_pct ?? "—"}%`;
            const drStr = muse.real_drain_pct_per_hr != null ? ` (${muse.real_drain_pct_per_hr}%/ч)` : "";
            nodes.push(makePairRow("Заряд Muse (старт → последний сигнал)", `${bStr}${drStr}`));
          }
          if (muse.eeg_deep_n3_min != null) {
            nodes.push(makePairRow("Глубокий сон N3 по ЭЭГ (Delta/χ)", fmtSleepHours(muse.eeg_deep_n3_min / 60)));
          }
          if (muse.fitbit_agreement_pct != null) {
            nodes.push(makePairRow(`Совпадение ЭЭГ и Fitbit (${fmtSleepHours((muse.overlap_minutes || 0) / 60)})`, `${Math.round(muse.fitbit_agreement_pct)} %`));
          }
        }
      }

      if (hr.available) {
        nodes.push(el("h3", { textContent: "Сверка по минутному пульсу" }));
        nodes.push(makePairRow("Ночная медиана / мин / пик ЧСС", `${hr.baseline_bpm} / ${hr.min_bpm} / ${hr.peak_bpm} уд/мин`));
        if (Array.isArray(hr.hidden_arousals) && hr.hidden_arousals.length) {
          const listStr = hr.hidden_arousals.slice(0, 6).map((a) => `${a.time_local} (${Math.round(a.peak_bpm)}, ${a.fitbit_stage})`).join(" · ");
          nodes.push(makePairRow(`Скрытые всплески ЧСС ≥ ${Math.round(hr.arousal_threshold_bpm)}`, listStr));
        }
      }

      if (Array.isArray(sa.caveats_ru) && sa.caveats_ru.length) {
        nodes.push(el("h3", { textContent: "На что обратить внимание (C2)" }));
        sa.caveats_ru.forEach((c) => nodes.push(el("p", { textContent: c })));
      }

      nodes.push(makeRowBtn("timeline", "Показать на Линии", "Раздельные графики сна по приборам (14–90 дней)", "", () => openTimelineMetric("sleep")));
      return nodes;
    }, "sleep_analysis");
  }

  function openBodySheet() {
    openSheet("Тело и весы", () => {
      const scale = (state.todayData && state.todayData.body_scale) || {};
      const nodes = [buildBodyScaleCard(true)];
      if (!scale.available || scale.weight_kg == null) {
        nodes.push(makeRowBtn("receiver", "Проверить приёмщики", "Withings BLE → Home Assistant", "", openReceiversSheet));
        return nodes;
      }
      if (scale.target_weight_kg != null && scale.distance_to_goal_kg != null) {
        nodes.push(el("p", { textContent: `Цель ${I18N.fmtWeight(scale.target_weight_kg, 1)}. Разница с целью: ${I18N.fmtWeight(scale.distance_to_goal_kg, 1, true)}.` }));
      }
      nodes.push(makeRowBtn("timeline", "Динамика веса", "7, 14, 30 и 90 дней", "", () => openTimelineMetric("weight")));
      nodes.push(el("h3", { textContent: "Состав тела (медианы двух недель)" }));
      const wm = scale.weekly_medians || {};
      [
        { key: "body_fat_pct", title: "Жир", unit: "%", ds: "п. п." },
        { key: "muscle_mass_kg", title: "Мышцы", unit: "кг", ds: "кг" },
        { key: "water_mass_kg", title: "Вода", unit: "кг", ds: "кг" },
      ].forEach((m) => {
        const w = wm[m.key] || {};
        const isKg = m.unit === "кг";
        const sub = w.eligible ? `${fmtNum(isKg ? I18N.convWeight(w.previous_week_median) : w.previous_week_median, 1)} → ${fmtNum(isKg ? I18N.convWeight(w.recent_week_median) : w.recent_week_median, 1)} ${isKg ? I18N.weightUnit() : m.unit}` : "Нужно ≥ 3 замеров в каждой неделе";
        const valStr = scale[m.key] != null ? (isKg ? I18N.fmtWeight(scale[m.key], 1) : `${fmtNum(scale[m.key], 1)} ${m.unit}`) : "Нет замера";
        nodes.push(makePairRow(`${m.title} (${sub})`, valStr));
      });
      const extraRows = [
        ["Висцеральный жир", scale.visceral_fat_index, "индекс", 1],
        ["Масса жира", scale.fat_mass_kg, "кг", 1],
        ["Сухая масса", scale.fat_free_mass_kg, "кг", 1],
        ["Костная масса", scale.bone_mass_kg, "кг", 1],
        ["Базовый обмен (BMR)", scale.bmr_kcal, "ккал", 0],
        ["Метаболический возраст", scale.metabolic_age_years, "лет", 0],
      ].map(([lbl, v, u, dec]) => makePairRow(lbl, v != null ? (u === "кг" ? I18N.fmtWeight(v, dec) : `${fmtNum(v, dec)} ${u}`) : "—"));
      nodes.push(makeFold("Ещё 6 показателей BIA", "Висцеральный жир, обмен, костная масса", extraRows));
      nodes.push(makePairRow("Пульс стоя (отдельно от ночного RHR)", scale.standing_hr_bpm != null ? `${fmtNum(scale.standing_hr_bpm, 0)} уд/мин` : "—"));
      nodes.push(makeFold("Основание и целостность сеанса", scale.source_id || "withings_body_smart", [
        el("p", { textContent: "Все показатели берутся строго из одного завершённого сеанса весов; отсутствующие в сеансе поля остаются прочерком." }),
      ]));
      return nodes;
    }, "body");
  }

  function openSunSheet() {
    openSheet("Солнце и погода", () => {
      const solar = (state.todayData && state.todayData.circadian && state.todayData.circadian.solar) || {};
      const outdoor = (state.todayData && state.todayData.environment && state.todayData.environment.outdoor) || {};
      const prefs = getPrefs();
      const sky = el(
        "div",
        { className: "sky-card" },
        makeIcon("rise", 32),
        el("strong", { textContent: solar.sunrise_local ? `Восход ${solar.sunrise_local} · Закат ${solar.sunset_local || "—"}` : "Солнечный цикл" }),
        el("small", { textContent: `${getCityLabel(prefs)} · ${formatHumanDateRu(state.targetDate)}` })
      );
      const nodes = [
        sky,
        makePairRow("Начало сумерек", solar.civil_dawn_local || "—"),
        makePairRow("Восход", solar.sunrise_local || "—"),
        makePairRow("Солнечный полдень", solar.solar_noon_local || "—"),
        makePairRow("Закат", solar.sunset_local || "—"),
        makePairRow("Конец сумерек", solar.civil_dusk_local || "—"),
        makePairRow("Световой день", solar.daylight_label_ru || "—"),
      ];
      if (outdoor.available) {
        nodes.push(el("h3", { textContent: "За окном (Open-Meteo · city_outdoor)" }));
        nodes.push(makePairRow("Температура", outdoor.temperature_c != null ? I18N.fmtTemp(outdoor.temperature_c, 1) : "—"));
        nodes.push(makePairRow("Влажность", outdoor.humidity_pct != null ? `${Math.round(outdoor.humidity_pct)} %` : "—"));
        nodes.push(makePairRow("Давление", outdoor.pressure_hpa != null ? `${Math.round(outdoor.pressure_hpa)} гПа` : "—"));
        if (outdoor.cloud_cover_pct != null) nodes.push(makePairRow("Облачность", `${Math.round(outdoor.cloud_cover_pct)} %`));
      }
      const bio = state.todayData?.biophysics;
      if (bio && bio.available) {
        nodes.push(el("h3", { textContent: "Биофизика дня (C2 ODE proxy)" }));
        nodes.push(makePairRow("Окно утреннего света", bio.circadian?.advance_window_local || "—"));
        nodes.push(makePairRow("Окно осторожности вечером", bio.circadian?.delay_caution_local || "—"));
        nodes.push(makePairRow("Вечерняя отсечка кофеина", bio.caffeine_cutoff_local || "—"));
        nodes.push(el("small", { textContent: "C2 ODE proxy ≠ лабораторный DLMO; расчёт ориентировочный." }));
      }
      const syn = state.todayData?.synoptic_episodes;
      if (syn && syn.available && syn.episode_count > 0) {
        const lastEp = Array.isArray(syn.episodes) && syn.episodes.length ? syn.episodes[syn.episodes.length - 1] : null;
        const epDir = lastEp ? (lastEp.direction === "drop" ? "спад" : "рост") : "";
        const epTxt = lastEp ? `${syn.episode_count} · посл. ${epDir} ΔP24h ${lastEp.peak_delta_24h} гПа` : String(syn.episode_count);
        nodes.push(makePairRow("Барические эпизоды (14 дн.)", epTxt));
      }
      nodes.push(makeRowBtn("house", "Среда дома", "Температура, влажность, воздух и свет", "", openClimateSheet));
      nodes.push(makeRowBtn("options", "Изменить город", getCityLabel(prefs), "", openPreferencesSheet));
      return nodes;
    }, "sun");
  }

  function openClimateSheet() {
    openSheet("Среда дома", () => {
      const env = (state.todayData && state.todayData.environment) || {};
      const rooms = env.rooms || {};
      const nodes = [
        el("p", { textContent: `Home Assistant · активных показаний: ${env.readings_count || 0}. Данные комнаты не описывают местонахождение человека без отдельной отметки.` }),
      ];
      Object.entries(rooms).forEach(([rKey, sensors]) => {
        nodes.push(el("h3", { textContent: ROOM_LABELS_RU[rKey] || rKey }));
        const arr = Array.isArray(sensors) ? sensors : Object.entries(sensors || {}).map(([sk, val]) => ({ sensor_kind: sk, ...(typeof val === "object" ? val : { value_num: val }) }));
        arr.forEach((s) => {
          const r = extractReading(s);
          if (!r) return;
          const isT = String(s.sensor_kind || "").toLowerCase() === "temperature" || r.unit === "°C";
          const v = r.num !== null ? (isT ? I18N.fmtTemp(r.num, 1) : `${fmtNum(r.num, 1)} ${r.unit}`.trim()) : r.text;
          if (v) nodes.push(makePairRow(s.label_ru || s.sensor_kind || "Датчик", v));
        });
      });
      if ((env.observations || []).length) {
        nodes.push(el("h3", { textContent: "Наблюдения среды (C2)" }));
        env.observations.forEach((o) => nodes.push(el("p", { textContent: typeof o === "string" ? o : (o.message_ru || o.text || "") })));
      }
      nodes.push(makeRowBtn("rise", "Солнце и погода за окном", "NOAA и Open-Meteo", "", openSunSheet));
      nodes.push(makeRowBtn("layers", "Сопоставить на Линии", "Сцепка дома, погоды и энергии", "", () => { closeSheet(false); state.timelineMode = "day"; switchTab("timeline"); }));
      return nodes;
    }, "climate");
  }

  function openBasisSheet() {
    openSheet("Основание и прибор", () => {
      const probe = (state.todayData && state.todayData.probe) || {};
      const sleepCard = getMetricCardByKey("sleep");
      const nodes = [];
      if ((probe.decision === "question" || probe.decision === "red_flag") && probe.question) {
        nodes.push(el("p", { textContent: probe.question.text || probe.question.question_ru || "Замечено устойчивое отклонение относительно личной базы." }));
        const si = probe.question.suggested_intervention;
        if (si && si.hint_ru) {
          nodes.push(el("p", { className: "muted", textContent: si.hint_ru }));
          if (si.tag_key) {
            nodes.push(
              makeRowBtn(
                "lab",
                `Отметить «${si.mode_ru || "NEEM"}»`,
                "Поставить метку сеанса на Линию дня (1 тап)",
                "Контур В",
                async () => {
                  try {
                    await apiPost("/api/v1/actions/observe", {
                      date: state.targetDate || state.todayLocalDate,
                      tag: si.tag_key,
                      note: `Healbe NEEM · ${si.mode_ru || "Нейробаланс"}`,
                    });
                    notify("Сеанс Healbe NEEM отмечен на Линии дня");
                    closeSheet(false);
                    await loadToday();
                  } catch (err) {
                    notify("Не удалось записать отметку: " + (err.message || err));
                  }
                }
              )
            );
          }
        }
        if (probe.question.evidence_level) nodes.push(makePairRow("Уровень доказательности", probe.question.evidence_level));
      } else if (sleepCard && sleepCard.status === "observed") {
        nodes.push(el("p", { textContent: "Сравниваем длительность сна за выбранный день с вашим личным коридором по одному источнику." }));
        nodes.push(makePairRow("За ночь", fmtSleepHours(sleepCard.value)));
        if (sleepCard.corridor && sleepCard.corridor.p50 != null) {
          nodes.push(makePairRow("Личная медиана (P50)", fmtSleepHours(sleepCard.corridor.p50)));
        }
        nodes.push(makePairRow("Источник", sleepCard.source_label_ru || sleepCard.source_id || "—"));
      } else {
        nodes.push(el("p", { textContent: "В полученных данных заметных отклонений нет. Свежесть приёмщиков и пропуски показаны отдельно." }));
      }
      const sp = state.todayData?.biophysics?.sleep_pressure;
      if (sp) {
        const spVal = sp.state_certainty === "uncertain_missing_sleep"
          ? `[${sp.s_min ?? "—"}..${sp.s_max ?? "—"}] (пропуск сна)`
          : String(sp.s_current ?? "—");
        nodes.push(makePairRow("Давление сна (Borbély, C2)", spVal));
      }
      nodes.push(makeRowBtn("timeline", "Показать на Линии", "Многослойная сцепка и периоды", "", () => { closeSheet(false); switchTab("timeline"); }));
      nodes.push(makeRowBtn("receiver", "Приёмщики", "Проверить свежесть 9 каналов", "", openReceiversSheet));
      return nodes;
    }, "basis");
  }

  function openFocusSettingsSheet() {
    openSheet("На главном экране", () => {
      let curFocus = getTodayFocusKey();
      let curShort = [...getTodayShortMetrics()];

      const saveFocus = async () => {
        const widgetMode = curFocus === "weight" ? "body_scale" : curFocus;
        try {
          const res = await apiPost("/api/v1/actions/prefs", {
            today_focus_widget: widgetMode,
            today_focus_key: curFocus,
            today_short_metrics: curShort,
          });
          state.prefs = res.prefs;
          renderTodayReadings();
          renderTodayFocusCard();
          if (state.todayData) renderMobileTodayChrome(state.todayData);
          if (state.activeTab === "me") renderMe();
          refreshCurrentSheet();
        } catch (err) {
          notify(`Ошибка сохранения: ${err.message}`);
        }
      };

      const focusOpts = el(
        "div",
        { className: "options-wrap" },
        Object.entries(FOCUS_CATALOG).map(([k, meta]) =>
          el(
            "button",
            {
              type: "button",
              className: "choice-btn",
              "aria-pressed": curFocus === k ? "true" : "false",
              onClick: async () => {
                const old = curFocus;
                curFocus = k;
                curShort = curShort.map((s) => (s === k ? old : s)).filter((s) => s !== k).slice(0, 3);
                await saveFocus();
              },
            },
            makeIcon(meta.icon, 16),
            meta.title
          )
        )
      );

      const shortOpts = el(
        "div",
        { className: "options-wrap" },
        Object.entries(FOCUS_CATALOG)
          .filter(([k]) => k !== curFocus)
          .map(([k, meta]) =>
            el(
              "button",
              {
                type: "button",
                className: "choice-btn",
                "aria-pressed": curShort.includes(k) ? "true" : "false",
                onClick: async () => {
                  if (curShort.includes(k)) curShort = curShort.filter((s) => s !== k);
                  else if (curShort.length < 3) curShort.push(k);
                  else { notify("Сначала снимите один из трёх показателей"); return; }
                  await saveFocus();
                },
              },
              makeIcon(meta.icon, 16),
              meta.short
            )
          )
      );

      return [
        el("h3", { textContent: "Главная карточка" }),
        focusOpts,
        el("h3", { textContent: `Под сигналом · ${curShort.length} из 3` }),
        el("p", { textContent: "Выберите до трёх других показателей для быстрой строки. Весы всегда остаются доступны через приёмщики." }),
        shortOpts,
        el("div", { className: "form-actions" }, el("button", { type: "button", className: "primary-btn", textContent: "Готово", onClick: () => closeSheet(false) })),
      ];
    }, "focus");
  }

  function openLookSheet() {
    openSheet("Знак и цвет", () => {
      const preview = el(
        "div",
        { className: "sky-card" },
        el("div", { className: "brand-btn" }, makeBrandGlyph(state.look.sign || 0, 44), el("span", { className: "brand-wordmark", textContent: "ЯМИР" }))
      );
      const signsGrid = el(
        "div",
        { className: "signs-grid" },
        SIGN_NAMES.map((name, idx) =>
          el(
            "button",
            {
              type: "button",
              className: "symbol-tile",
              "aria-pressed": (state.look.sign || 0) === idx ? "true" : "false",
              onClick: () => {
                state.look.sign = idx;
                applyLook(state.look.current, true);
                refreshCurrentSheet();
              },
            },
            makeBrandGlyph(idx, 28),
            el("span", { textContent: name })
          )
        )
      );
      const swatchesGrid = el(
        "div",
        { className: "swatches-grid" },
        PALETTES.map((p) =>
          el(
            "button",
            {
              type: "button",
              className: "swatch-btn",
              "aria-pressed": state.look.current === p.key ? "true" : "false",
              onClick: () => {
                applyLook(p.key, true);
                refreshCurrentSheet();
              },
            },
            el("span", { className: `swatch-bar sw-${p.key}` }, el("i"), el("i"), el("i")),
            p.label
          )
        )
      );
      const nodes = [preview, ...buildLangAndUnitsControls(), el("h3", { textContent: "Знак" }), signsGrid, el("h3", { textContent: "Палитра" }), swatchesGrid];
      if (state.look.current === "mist") {
        nodes.push(el("h3", { textContent: "Акцент «Морского воздуха»" }));
        nodes.push(
          el(
            "div",
            { className: "sea-accents" },
            SEA_ACCENTS.map((a) =>
              el("button", {
                type: "button",
                className: "choice-btn",
                "aria-pressed": (state.look.accent || "cobalt") === a.key ? "true" : "false",
                textContent: a.label,
                onClick: () => {
                  state.look.accent = a.key;
                  applyLook("mist", true);
                  refreshCurrentSheet();
                },
              })
            )
          )
        );
      }
      nodes.push(el("div", { className: "form-actions" }, el("button", { type: "button", className: "primary-btn", textContent: "Применить", onClick: () => closeSheet(false) })));
      return nodes;
    }, "look");
  }

  function openContextSheet() {
    openSheet("Контекст отметки", () => {
      const owner = state.currentSheet;
      const catalog = getTagCatalog();
      const tagSet = el(
        "div",
        { className: "options-wrap" },
        Object.entries(catalog).slice(0, 14).map(([k, lbl]) =>
          el("button", {
            type: "button",
            className: "choice-btn",
            "aria-pressed": state.draft.tag === k ? "true" : "false",
            ...(isCustomTag(k) ? { "data-user-text": "1" } : {}),
            textContent: lbl,
            onClick: () => {
              state.draft.tag = state.draft.tag === k ? "" : k;
              renderQuickObserveControls();
              refreshCurrentSheet();
            },
          })
        )
      );
      const ta = el("textarea", {
        className: "text-area",
        rows: 4,
        maxlength: 400,
        placeholder: "Что вы заметили?",
        value: state.draft.note,
        onInput: (e) => { state.draft.note = e.target.value; renderQuickObserveControls(); },
      });
      return [
        tagSet,
        el("label", { className: "field-label" }, "Заметка", ta),
        el("div", { className: "form-actions" },
          el("button", { type: "button", className: "primary-btn", textContent: "Готово", onClick: () => closeSheet(false) }),
          el("button", {
            type: "button",
            className: "link-btn is-dim",
            textContent: "Отложить сигнал на 4 ч",
            onClick: sheetSubmit(async () => {
              const result = await apiPost("/api/v1/actions/observe", { action: "snooze", snooze_seconds: 14400 });
              if (result?.ok === false || result?.red_flag) throw new Error("snooze");
              notify("Сигнал отложен на 4 часа");
              if (state.currentSheet === owner) closeSheet(false);
            }),
          })
        ),
      ];
    }, "context");
  }

  function openEventTagsSheet() {
    let pendingNote = state.draft.note || "";
    let selectedTag = state.draft.tag || "";
    openSheet("Событие на Линии", () => {
      const catalog = getTagCatalog();
      const ordered = [...new Set([...getFavoriteTagKeys(), ...Object.keys(catalog).slice(0, 16)])];
      const noteInp = el("textarea", { className:"text-area", rows:2, maxlength:300,
        placeholder:"Что произошло?", value:pendingNote });
      const hint = el("small", {className:"event-hint"});
      const buttons = new Map();
      const save = el("button", {type:"button",className:"primary-btn",onClick:sheetSubmit(()=>submit())});
      function syncEntry() {
        const writing = Boolean(pendingNote.trim());
        save.disabled = !writing;
        setBoundText(hint, writing ? "Выберите тег для заметки или сохраните её без тега." : "Нажмите тег, чтобы сразу записать событие.");
        for (const [k,b] of buttons) {
          if (writing) b.setAttribute("aria-pressed",String(k===selectedTag));
          else b.removeAttribute("aria-pressed");
        }
        setBoundText(save, writing && selectedTag ? "Сохранить с тегом" : "Сохранить заметку");
      }
      async function submit(instantTag) {
        const submitted = noteInp.value;
        const text = submitted.trim();
        if (!text && !instantTag) return sheetInvalid(noteInp,"Добавьте текст заметки");
        const saved = await saveQuickObservation({
          tag: instantTag || selectedTag || "work_task",
          energy: !instantTag && state.draft.energy || undefined,
          note: text || undefined,
          location_context: state.draft.location_context || undefined
        });
        if (!saved || !noteInp.isConnected || noteInp.value !== submitted) return;
        if (text) { state.draft.note = ""; renderQuickObserveControls(); }
        closeSheet(false);
      }
      noteInp.addEventListener("input",()=>{
        pendingNote=noteInp.value;
        if (!pendingNote.trim()) selectedTag="";
        syncEntry();
      });
      noteInp.addEventListener("keydown", (e) => {
        if (e.key==="Enter" && !e.shiftKey && !e.isComposing && !isMobileViewport()) {
          e.preventDefault();
          save.click();
        }
      });
      const options = el("div", {className:"options-wrap event-options"});
      for (const k of ordered) {
        const sendTag = sheetSubmit(()=>submit(k));
        const b=el("button", {type:"button", className:"stamp-btn",onClick:(event)=>{
          if (!noteInp.value.trim()) return sendTag(event);
          selectedTag = selectedTag === k ? "" : k;
          syncEntry();
        }}, isCustomTag(k) ? uSpan(catalog[k] || k) : (catalog[k] || k));
        buttons.set(k,b);
        options.appendChild(b);
      }
      syncEntry();
      return [
        el("label", {className:"field-label"}, "Заметка", noteInp),
        el("div",{className:"form-actions"},save),
        hint, options,

        makeRowBtn("options", "Изменить быстрые теги", "Избранные 3–6 тегов и свои метки", "", openTagSetupSheet),
        makeRowBtn("clock", "Мои отметки", "История наблюдений", "", openJournalSheet),
      ];
    }, "eventTags");
  }

  function openJournalSheet() {
    openSheet("Мои отметки", () => {
      const catalog = getTagCatalog();
      const recent = (state.todayData && state.todayData.probe && state.todayData.probe.recent_observations) || [];
      const nodes = [];
      if (state.outbox.length) {
        nodes.push(
          el("div", { className: "context-box" },
            el("b", { textContent: `В локальной очереди: ${state.outbox.length}` }),
            el("button", { type: "button", className: "link-btn is-accent", textContent: "Повторить отправку", onClick: async () => { await flushOutbox(); await loadToday(state.targetDate); refreshCurrentSheet(); } })
          )
        );
      }
      if (!recent.length) {
        nodes.push(el("p", { textContent: "Отметок пока нет. На экране «Сегодня» выберите уровень энергии или нажмите быстрый тег." }));
      } else {
        recent.forEach((r) => {
          const titleNodes = joinParts([isCustomTag(r.tag) ? uSpan(catalog[r.tag] || r.tag) : (catalog[r.tag] || r.tag), r.energy_score ? `Энергия ${r.energy_score}/5` : ""]);
          nodes.push(
            el("article", { className: "moment-entry" }, el("b", null, ...titleNodes), el("small", { textContent: formatShortDateRu(r.date) }), r.note ? el("p", { "data-user-text": "1", textContent: r.note }) : null)
          );
        });
      }
      return nodes;
    }, "journal");
  }

  function openCoursesSheet() {
    openSheet("Мои приёмы", () => {
      const intakes = (state.todayData && state.todayData.intakes_today) || [];
      const nodes = [];
      if (!intakes.length) {
        nodes.push(el("p", { textContent: "Активных приёмов на сегодня нет." }));
      } else {
        intakes.forEach((it) => {
          const st = it.status === "taken" ? "Отмечено" : "Ожидает";
          if (it.kind === "habit_good") {
            nodes.push(makeHabitRow(it, st));
            return;
          }
          nodes.push(makeRowBtn("pill", uSpan(it.short_name || it.name), joinParts([it.card_slot_ru || SCHEDULE_RU[it.schedule] || it.schedule, (it.short_hint || it.dose_text) ? uSpan(it.short_hint || it.dose_text) : null]), st, () => openMedicineSheet(it)));
        });
      }
      nodes.push(makeRowBtn("me", "Курсы и привычки в «Я»", "Правила, остатки и доказательный гид", "", () => { closeSheet(false); state.meLayer = "health"; switchTab("me"); }));
      return nodes;
    }, "courses");
  }

  function makeHabitRow(it, status = "") {
    return makeRowBtn("check", uSpan(it.name), joinParts(["Привычка", SCHEDULE_RU[it.schedule] || it.schedule]), status, () => openMedicineSheet(it));
  }

  function openMedicineSheet(it) {
    const isHabit = profileHabit(it);
    const timing = courseTiming(it);
    const date = state.targetDate || state.todayLocalDate;
    const itemId = it.item_id;
    const slotOf = (row) => row?.slot || row?.schedule;
    const requestedSlot = slotOf(it);
    let saving = false;

    // Статус курса относится к плану. Отметку берём только из выбранного дня.
    function currentIntake() {
      const day = state.todayData;
      if (!itemId || !date || date !== (state.targetDate || state.todayLocalDate) || (it.date && it.date !== date)) return null;
      if (!Array.isArray(day?.intakes_today) || (day.target_date && day.target_date !== date)) return null;
      const matches = day.intakes_today.filter((row) =>
        row?.item_id === itemId && (row.date || day.target_date) === date &&
        (!requestedSlot || slotOf(row) === requestedSlot)
      );
      return matches.length === 1 ? matches[0] : null;
    }

    openSheet(it.name ? uSpan(it.name) : isHabit ? "Привычка" : "Приём", () => {
      const sheet = state.currentSheet;
      const intake = currentIntake();
      const slot = slotOf(intake);
      const previous = intake?.status;
      const isTaken = previous === "taken";
      const nodes = [
        el("small", {className:"sheet-subhead", textContent:isHabit ? "Полезная привычка" : "Правила приёма"}),
        makePairRow("Расписание", it.card_slot_ru || timing.schedule || "По плану"),
      ];
      if (isHabit && timing.details.length) nodes.push(makePairRow(meText("Условия", "Details"),el("span", null,...joinParts(timing.details))));
      if (!isHabit) nodes.push(
        makePairRow("Доза", it.dose_text ? uSpan(it.dose_text) : "—"),
        ...(timing.rule ? [makePairRow("Правило приёма",timing.rule)] : []),
        ...(it.spacing_notes ? [makePairRow("Разнос",uSpan(it.spacing_notes))] : []),
        makePairRow("Остаток", it.remaining_units != null ? `${it.remaining_units} ед.${it.days_remaining != null ? ` (~${it.days_remaining} дн.)` : ""}` : "Не указан"),
      );
      nodes.push(
        el(
          "div",
          { className: "form-actions" },
          !slot ? el("button", {type:"button",className:"primary-btn",textContent:"Открыть «Сегодня»",
            onClick:()=>{closeSheet(false);switchTab("today");}}) : el("button", {
            type: "button",
            className: "primary-btn",
            disabled: saving,
            textContent: isTaken ? "Отменить отметку" : isHabit ? "Отметить выполнение" : "Отметить приём",
            onClick: async (event) => {
              if (!slot || saving || state.currentSheet !== sheet) return;
              const current = currentIntake();
              if (slotOf(current) !== slot || current.status !== previous) return refreshCurrentSheet();
              saving = true;
              event.currentTarget.disabled = true;
              const status = isTaken ? "skipped" : "taken";
              try {
                const result = await apiPost("/api/v1/actions/intake-log", { item_id: itemId, date, slot, status });
                if (date === (state.targetDate || state.todayLocalDate)) await loadToday(date);
                const updated = currentIntake();
                if (result?.ok !== false && slotOf(updated) === slot && updated.status === status) {
                  notify(isTaken ? "Отметка снята" : isHabit ? "Привычка отмечена" : "Приём отмечен");
                } else {
                  notify("Не удалось подтвердить отметку. Проверьте «Сегодня».");
                }
                if (state.currentSheet === sheet) closeSheet(false);
              } catch (err) {
                notify(`Ошибка приёма: ${err.message}`);
              } finally {
                saving = false;
                if (state.currentSheet === sheet) refreshCurrentSheet();
              }
            },
          }),
          isHabit ? null : el("button", {
            type: "button",
            className: "choice-btn",
            textContent: "Пополнить запас на 30 ед.",
            onClick: async () => {
              await apiPost("/api/v1/actions/stock-replenish", { item_id: it.item_id, added_units: 30 });
              notify("Запас обновлён");
              await loadToday(state.targetDate);
              if (state.meLoaded) await loadMePreview();
              closeSheet(false);
            },
          })
        )
      );
      return nodes;
    }, `med:${it.item_id}`);
  }

  function openAddInterventionSheet() {
    openSheet("Новый курс или привычка", () => {
      const owner = state.currentSheet;
      const courseExample = "Название курса";
      const inpName = el("input", { type: "text", className: "text-input", maxlength: 160, placeholder: courseExample });
      const saveLabel = el("span", { textContent: "Сохранить курс" });
      const selKind = el("select", {
        className: "select-input",
        onChange: () => {
          const isHabit = selKind.value === "habit_good";
          courseFields.forEach((field) => field.classList.toggle("is-hidden", isHabit));
          I18N.bindAttr(inpName, "placeholder", isHabit ? "Например, прогулка" : courseExample);
          setBoundText(saveLabel, isHabit ? "Сохранить привычку" : "Сохранить курс");
        },
      },
        el("option", { value: "supplement", textContent: "Добавка (БАД)" }),
        el("option", { value: "medication", textContent: "Препарат" }),
        el("option", { value: "habit_good", textContent: "Полезная привычка" })
      );
      const selSched = el("select", { className: "select-input" },
        el("option", { value: "morning", textContent: "Утром" }),
        el("option", { value: "evening", textContent: "Вечером" }),
        el("option", { value: "with_food", textContent: "С едой" }),
        el("option", { value: "prn", textContent: "По ситуации" })
      );
      const inpDose = el("input", { type: "text", className: "text-input", placeholder: "Напр. 2000 МЕ / 1 капс." });
      const inpTiming = el("input", { type: "text", className: "text-input", placeholder: "Напр. с завтраком" });
      const inpSpacing = el("input", { type: "text", className: "text-input", placeholder: "Напр. ≥2 ч от псиллиума" });

      const courseFields = [
        el("label", { className: "field-label" }, "Доза", inpDose),
        el("label", { className: "field-label" }, "Когда и с чем принимать", inpTiming),
        el("label", { className: "field-label" }, "Интервалы и совместимость", inpSpacing),
      ];
      return [
        el("label", { className: "field-label" }, "Название", inpName),
        el("label", { className: "field-label" }, "Тип", selKind),
        el("label", { className: "field-label" }, "Когда", selSched),
        ...courseFields,
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            onClick: sheetSubmit(async () => {
              const name = inpName.value.trim();
              if (!name) { sheetInvalid(inpName,"Укажите название"); return; }
              const isHabit = selKind.value === "habit_good";
              const result = await apiPost("/api/v1/actions/interventions", {
                name,
                kind: selKind.value,
                schedule: selSched.value,
                started_date: state.todayLocalDate,
                status: "active",
                ...(isHabit ? {} : {
                  prescriber: "self",
                  dose_text: inpDose.value.trim() || null,
                  timing_rule: inpTiming.value.trim() || null,
                  spacing_notes: inpSpacing.value.trim() || null,
                }),
              });
              if (result?.ok === false || result?.red_flag) throw new Error("course");
              notify(isHabit ? "Привычка добавлена" : "Курс добавлен");
              await loadMePreview();
              await loadToday(state.targetDate);
              if (state.currentSheet === owner) closeSheet(false);
            }),
          }, saveLabel)
        ),
      ];
    }, "add_intervention");
  }

  function openTrialDraftSheet(seed) {
    openSheet("Черновик гипотезы", () => {
      const owner = state.currentSheet;
      const inpQ = el("textarea", { className: "text-area", rows: 3, value: labPlain(seed.question), placeholder: "Какую связь хотите проверить?" });
      const inpAct = el("textarea", { className: "text-area", rows: 3, value: labPlain(seed.planned_action), placeholder: "Например, гулять после обеда" });
      const inpComp = el("input", { type: "text", className: "text-input", value: labPlain(seed.comparison_condition) || I18N.t("Обычный режим без изменения") });
      const inpOut = el("input", { type: "text", className: "text-input", value: labPlain(seed.primary_outcome) || I18N.t("Субъективная ясность и энергия (1–5)") });
      const inpDays = el("input", { type: "number", className: "num-input", min: 3, max: 60, value: String(seed.duration_days || 14) });

      return [
        seed.sourceLabel ? el("small", { textContent: `Источник: ${seed.sourceLabel}` }) : null,
        seed.radarItem ? el("h3", null, uSpan(labPlain(seed.radarItem.lab_guide?.title) || radarTitle(seed.radarItem))) : null,
        guideCopy(seed.radarItem?.lab_guide),
        seed.radarItem && !seed.planned_action ? el("p", { textContent: "Сформулируйте свой вопрос и выберите одно действие для сравнения." }) : null,
        el("p", { textContent: "После запуска план появится на «Сегодня»." }),
        el("label", { className: "field-label" }, "Что хочу проверить", inpQ),
        el("label", { className: "field-label" }, "Действие в дни А", inpAct),
        el("label", { className: "field-label" }, "С чем сравнивать (дни Б)", inpComp),
        el("label", { className: "field-label" }, "Что оценивать", inpOut),
        el("label", { className: "field-label" }, "Длительность (дней)", inpDays),
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Начать эксперимент",
            onClick: sheetSubmit(async () => {
              const q = inpQ.value.trim();
              const act = inpAct.value.trim();
              if (!q || !act) return sheetInvalid(!q ? inpQ : inpAct, !q ? "Задайте вопрос" : "Опишите действие");
              const over = [inpQ,inpAct,inpComp,inpOut].find(b=>[...b.value.trim()].length > 360);
              if (over) return sheetInvalid(over,"Сократите текст до 360 знаков");
              if (!inpDays.value || !inpDays.validity.valid) return sheetInvalid(inpDays,"Укажите от 3 до 60 дней");
              let result;
              if (seed.radarItemId) {
                result = await apiPost("/api/v1/actions/radar-triage", {
                  item_id: seed.radarItemId,
                  status: "accepted",
                  create_trial: true,
                  question: q,
                  planned_action: act,
                  comparison_condition: inpComp.value.trim(),
                  primary_outcome: inpOut.value.trim(),
                  duration_days: Number(inpDays.value || 14),
                });
                if (result.trial?.reused) { notify("Этот материал уже в гипотезах"); if (state.currentSheet === owner) closeSheet(false); return loadLab(); }
              } else if (seed.synthesisDate && seed.synthesisDraftId) {
                result = await apiPost("/api/v1/actions/synthesis-to-hypothesis", {
                  date: seed.synthesisDate,
                  draft_id: seed.synthesisDraftId,
                  question: q,
                  planned_action: act,
                  comparison_condition: inpComp.value.trim(),
                  primary_outcome: inpOut.value.trim(),
                  duration_days: Number(inpDays.value || 14),
                });
              } else {
                result = await apiPost("/api/v1/actions/trial-create", {
                  question: q,
                  planned_action: act,
                  comparison_condition: inpComp.value.trim(),
                  primary_outcome: inpOut.value.trim(),
                  duration_days: Number(inpDays.value || 14),
                });
              }
              if (result.red_flag) { notify(result.red_flag_guidance || I18N.t("План не создан")); return; }
              if (result?.ok === false) throw new Error("trial");
              notify("Эксперимент одобрен и добавлен на «Сегодня»");
              if (state.currentSheet === owner) closeSheet(false);
              state.labSubTab = "trials";
              state.labFocusedTrialId=result.trial?.trial_id||result.trial_id||null;
              state.labTopic=null;state.labStep=state.labFocusedTrialId?1:0;
              await loadLab();
              await loadToday(state.targetDate);
            }),
          }),
          el("button", { type: "button", className: "link-btn is-dim", textContent: "Отмена", onClick: () => closeSheet(false) })
        ),
      ];
    }, "trial_draft");
  }

  function openTrialDetailSheet(tr) {
    if (state.sheetStack.at(-1)?.key === `trial:${tr.trial_id}`) return closeSheet(true);
    const idea = isRadarIdea(tr);
    const original = [
      ["Вопрос гипотезы", tr.question], [labConditionTitle(false), tr.planned_action || tr.prompt_action_short_ru],
      [labConditionTitle(true), tr.comparison_condition], ["Что оценивать", tr.primary_outcome_definition || tr.primary_outcome],
    ].filter(([, text]) => text).map(([label, text]) => el("div", null, el("h3", { textContent: label }), labCopy(text)));
    const article = state.labData?.science_radar?.find((item) => item.linked_trial_id === tr.trial_id);
    openSheet(tr.lab_guide?.title ? uSpan(trialName(tr)) : "План эксперимента", () => {
      const rev = tr.review || {};
      const doneToday = Boolean(tr.today_case);
      const armed = getActiveTimerForTrial(tr);
      const triggerModeLabel = TRIGGER_MODE_LABELS_RU[tr.trigger_mode] || "Ежедневная отметка";
      const quickDelays = [30, 45, 60, 90];
      const timerPanel = (!idea || armed) && (tr.status === "active" || tr.status === undefined)
        ? el(
            "div",
            { className: "analysis-section" },
            el("b", { textContent: "Запуск и таймер на сегодня" }),
            state.calendarWindow && state.calendarWindow.window_label_ru && tr.calendar_aware !== false
              ? el("small", { textContent: `Календарь: ${state.calendarWindow.window_label_ru}` })
              : null,
            armed
              ? el(
                  "div",
                  { className: "form-actions" },
                  el("span", { className: "chip-pill is-brand", textContent: `Таймер до ${formatIsoClockRu(armed.fire_at_utc) || "скоро"}` }),
                  doneToday ? null : el("button", {
                    type: "button",
                    className: "primary-btn",
                    textContent: I18N.isEn() ? "Rate the action" : "Оценить действие",
                    onClick: async () => {
                      openTrialScore(tr, "action", { timerId: armed.timer_id });
                    },
                  }),
                  el("button", {
                    type: "button",
                    className: "link-btn is-dim",
                    textContent: "Отменить таймер",
                    onClick: async () => {
                      await cancelHypothesisTimer(armed.timer_id);
                      tr = { ...tr, active_timer: null };
                      refreshCurrentSheet();
                    },
                  })
                )
              : el(
                  "div",
                  { className: "options-wrap" },
                  quickDelays.map((m) =>
                    el("button", {
                      type: "button",
                      className: Number(tr.action_delay_min || 60) === m ? "choice-btn is-active" : "choice-btn",
                      textContent: `Напомнить через ${m} мин`,
                      onClick: async () => {
                        try {
                          await armHypothesisTimer(tr, m, "day_experiment");
                          refreshCurrentSheet();
                        } catch (err) {
                          notify(err.message);
                        }
                      },
                    })
                  )
                ),
            !idea && tr.muse_relevant
              ? el("button", {
                  type: "button",
                  className: "link-btn is-accent",
                  textContent: "Открыть SensorLab / Muse с этой гипотезой →",
                  onClick: () => {
                    if (!slState.sessionBinding) slState.activeTrialId = tr.trial_id;
                    closeSheet(false);
                    state.labSubTab = "sensor";
                    switchTab("lab");
                  },
                })
              : null
          )
        : null;

      return [
        el("small", { textContent: `R-01Q · ${tr.duration_days || 14} дней · ${rev.personal_support || "C1"}` }),
        idea && !tr.lab_guide?.title ? el("h3", null, uSpan(trialName(tr))) : null,
        idea ? el("p", { textContent: "План из Радара остаётся активным. Дневных отметок пока нет. Можно настроить напоминания или завершить эксперимент." }) : null,
        guideCopy(tr.lab_guide),
        ...(idea || tr.lab_guide ? [makeFold("Исходный план", "", original)] : original),
        article ? makeRowBtn("book", "Исследование и ограничения", "", "", () => openRadarArticleSheet(article)) : null,
        !idea ? makePairRow("Режим проверки", `${triggerModeLabel}${tr.action_delay_min ? ` · ${tr.action_delay_min} мин` : ""}`) : null,
        !idea ? makePairRow("Итог на сейчас", rev.verdict_ru || tr.verdict_ru || "Накапливаем наблюдения") : null,
        (() => {
          const ss = rev.state_space;
          if (!ss) return null;
          if (ss.suppressed_by_owner_stop || tr.status === "stopped_by_owner") {
            return el("small", { textContent: "Проба остановлена владельцем — статистический вывод не применяется." });
          }
          const rows = [
            makePairRow("89% CrI", Array.isArray(ss.cri_89) ? `[${ss.cri_89[0]}, ${ss.cri_89[1]}]` : "—"),
            makePairRow("95% CrI", Array.isArray(ss.cri_95) ? `[${ss.cri_95[0]}, ${ss.cri_95[1]}]` : "—"),
            makePairRow("Эффективная выборка (N_eff)", ss.n_eff != null ? String(ss.n_eff) : "—"),
            makePairRow("Пропуски Калмана (K=0)", ss.kalman_missing_skips != null ? String(ss.kalman_missing_skips) : "—"),
          ];
          if (ss.carryover_warning) rows.push(makePairRow("Последействие (carryover)", "Заметно → рекомендуются блоки AABB"));
          return makeFold("Модель с памятью состояний (N-of-1)", "", rows);
        })(),
        timerPanel,
        makeRowBtn("bell", "Настроить напоминание и триггер", CADENCE_LABELS_RU[tr.reminder_cadence || "daily_evening"] || "", tr.reminder_time_local || (tr.action_delay_min ? `${tr.action_delay_min}м` : ""), () => openReminderSheet(tr)),
        tr.status === "active" || tr.status === undefined
          ? el("div", { className: "form-actions" },
              el("button", {
                type: "button",
                className: doneToday ? "link-btn" : "choice-btn lab-condition",
                onClick: async () => {
                  if (!doneToday) return openTrialScore(tr, "action");
                  await apiPost("/api/v1/actions/trial-checkin", { trial_id: tr.trial_id, date: state.targetDate || state.todayLocalDate, action: "undo" });
                  notify("Отметка отменена");
                  await loadLab();
                  await loadToday(state.targetDate);
                  closeSheet(false);
                },
              }, doneToday ? "Отменить отметку сегодня" : [el("b", { textContent: labConditionTitle(false) }), uSpan(labConditionText(tr, false))]),
              !doneToday ? labConditionButton(tr, true, () => openTrialScore(tr, "comparison")) : null,
              tr.today_case?.execution_status === "performed" && tr.today_case.outcome_score == null
                ? el("button", { type: "button", className: "choice-btn", textContent: "Оценить результат",
                    onClick: () => openTrialScore(tr, tr.today_case.planned_arm) }) : null,
              el("button", {
                type: "button",
                className: "link-btn is-dim",
                textContent: "Завершить эксперимент",
                onClick: async () => {
                  await apiPost("/api/v1/actions/trial-stop", { trial_id: tr.trial_id, status: "completed" });
                  notify("Эксперимент завершён");
                  await loadLab();
                  await loadToday(state.targetDate);
                  closeSheet(false);
                },
              })
            )
          : null,
      ];
    }, `trial:${tr.trial_id}`);
  }

  function openReminderSheet(tr) {
    openSheet("Напоминание и режим проверки", () => {
      const owner = state.currentSheet;
      let curCadence = tr.reminder_cadence || "daily_evening";
      let curTriggerMode = tr.trigger_mode || "daily_checkin";
      let curDelayMin = String(tr.action_delay_min || 60);
      let curMuseRel = Boolean(tr.muse_relevant);
      let curCalAware = tr.calendar_aware !== false;
      let curWinStart = tr.day_window_start || "09:00";
      let curWinEnd = tr.day_window_end || "20:30";
      let curShortAction = labPlain(tr.prompt_action_short_ru);
      let curTime = tr.reminder_time_local || "19:00";
      let curSnooze = String(tr.snooze_minutes || 0);
      const selectedChannels = new Set(Array.isArray(tr.ping_channels) && tr.ping_channels.length ? tr.ping_channels : ["push", "telegram", "voice"]);

      const cadSel = el(
        "select",
        {
          className: "select-input",
          onChange: (e) => {
            curCadence = e.target.value;
            timeWrap.classList.toggle("is-hidden", curCadence !== "custom_time");
          },
        },
        ["calendar_window", "interval_timer", "custom_time", "daily_morning", "daily_evening", "on_session_start", "after_session", "none"].map((c) =>
          el("option", { value: c, textContent: CADENCE_LABELS_RU[c] })
        )
      );
      cadSel.value = curCadence;

      const modeSel = el(
        "select",
        { className: "select-input", onChange: (e) => { curTriggerMode = e.target.value; } },
        ["calendar_window", "interval_timer", "muse_session", "fixed_time", "daily_checkin"].map((m) =>
          el("option", { value: m, textContent: TRIGGER_MODE_LABELS_RU[m] })
        )
      );
      modeSel.value = curTriggerMode;

      const delaySel = el(
        "select",
        { className: "select-input", onChange: (e) => { curDelayMin = e.target.value; } },
        [15, 20, 25, 30, 45, 60, 90, 120].map((m) => el("option", { value: String(m), textContent: `${m} минут` }))
      );
      delaySel.value = [15, 20, 25, 30, 45, 60, 90, 120].includes(Number(curDelayMin)) ? curDelayMin : "60";

      const timeInp = el("input", { type: "time", className: "time-input", value: curTime, onChange: (e) => { curTime = e.target.value; } });
      const timeWrap = el("label", { className: `field-label${curCadence === "custom_time" ? "" : " is-hidden"}` }, "Время напоминания (вне тихих часов 22:30–06:00)", timeInp);

      const winStartInp = el("input", { type: "time", className: "time-input", value: curWinStart, onChange: (e) => { curWinStart = e.target.value; } });
      const winEndInp = el("input", { type: "time", className: "time-input", value: curWinEnd, onChange: (e) => { curWinEnd = e.target.value; } });

      const museCb = el("input", { type: "checkbox", checked: curMuseRel, onChange: (e) => { curMuseRel = e.target.checked; } });
      const calCb = el("input", { type: "checkbox", checked: curCalAware, onChange: (e) => { curCalAware = e.target.checked; } });

      const actionInp = el("input", {
        type: "text",
        className: "text-input",
        maxlength: "120",
        placeholder: "Например: «встать и пройтись на 5 мин» (без мед. терминов)",
        value: curShortAction,
        onInput: (e) => { curShortAction = e.target.value; },
      });

      const snoozeSel = el(
        "select",
        { className: "select-input", onChange: (e) => { curSnooze = e.target.value; } },
        [["0", "Без повтора"], ["15", "Через 15 минут"], ["30", "Через 30 минут"], ["60", "Через 1 час"]].map(([v, l]) => el("option", { value: v, textContent: l }))
      );
      snoozeSel.value = curSnooze;

      const chBtns = el(
        "div",
        { className: "options-wrap" },
        ["push", "telegram", "voice"].map((ch) => {
          const b = el("button", {
            type: "button",
            className: "choice-btn",
            "aria-pressed": selectedChannels.has(ch) ? "true" : "false",
            textContent: PING_CHANNEL_LABELS_RU[ch],
            onClick: () => {
              if (selectedChannels.has(ch)) selectedChannels.delete(ch);
              else selectedChannels.add(ch);
              b.setAttribute("aria-pressed", selectedChannels.has(ch) ? "true" : "false");
            },
          });
          return b;
        })
      );

      const zeroPhiPreview = el(
        "div",
        { className: "push-preview" },
        el("small", null, makeIcon("lock", 14), "На экране блокировки"),
        el("b", { textContent: "Окно для эксперимента" }),
        el("small", { textContent: "Безопасный текст без медицинских показателей. Детали — внутри ЯМИР." })
      );

      return [
        el("h3", null, uSpan(trialName(tr))),
        el("label", { className: "field-label" }, "Когда предлагать / напоминать", cadSel),
        el("label", { className: "field-label" }, "Тип проверки гипотезы", modeSel),
        el("label", { className: "field-label" }, "Таймер шага (через сколько напомнить)", delaySel),
        timeWrap,
        el("div", { className: "sl-win-grid" },
          el("label", { className: "field-label" }, "Окно дня · с", winStartInp),
          el("label", { className: "field-label" }, "Окно дня · до", winEndInp)
        ),
        el("label", { className: "sl-check-label" }, museCb, "Показывать в SensorLab (сеансы Muse)"),
        el("label", { className: "sl-check-label" }, calCb, "Сверяться с календарём (не беспокоить на встречах)"),
        el("label", { className: "field-label" }, "Короткая подсказка для пуша (опционально)", actionInp),
        el("h3", { textContent: "Каналы доставки" }),
        chBtns,
        el("label", { className: "field-label" }, "Интервал повтора", snoozeSel),
        zeroPhiPreview,
        (() => {
          const nf = (getPrefs().notifications) || {};
          const qS = nf.quiet_start || "22:30";
          const qE = nf.quiet_end || "06:00";
          const cap = nf.unrestricted_pushes ? meText("Без лимита","No limit") :
            meText("Внеплановых уведомлений в день","Daily unscheduled notification limit") + " · " + (nf.max_pushes_per_day ?? 3);
          const capMsg = cap + " · " + meText("Тихие часы","Quiet hours") + " " + qS + "–" + qE + ". " +
            meText("Расписание не подтверждает доставку.","Scheduling does not confirm delivery.");
          return el("p", { textContent: capMsg });
        })(),
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Сохранить",
            onClick: sheetSubmit(async () => {
              if (curCadence === "custom_time" && !timeWrap.querySelector("input").value) return sheetInvalid(timeWrap.querySelector("input"),"Укажите время");
              const result = await apiPost("/api/v1/actions/trial-ping-prefs", {
                trial_id: tr.trial_id,
                reminder_cadence: curCadence,
                ping_channels: [...selectedChannels],
                reminder_time_local: curCadence === "custom_time" ? curTime : null,
                snooze_minutes: Number(curSnooze || 0),
                trigger_mode: curTriggerMode,
                action_delay_min: Number(curDelayMin || 60),
                muse_relevant: curMuseRel,
                calendar_aware: curCalAware,
                day_window_start: curWinStart || "09:00",
                day_window_end: curWinEnd || "20:30",
                prompt_action_short_ru: curShortAction.trim() || null,
              });
              if (result?.ok === false || result?.red_flag) throw new Error("reminder");
              notify("Параметры напоминания сохранены");
              await loadLab();
              await loadToday(state.targetDate);
              if (state.currentSheet === owner) closeSheet(false);
            }),
          }),
          el("button", {
            type: "button",
            className: "link-btn is-dim",
            textContent: "Отключить",
            onClick: sheetSubmit(async () => {
              const result = await apiPost("/api/v1/actions/trial-ping-prefs", { trial_id: tr.trial_id, reminder_cadence: "none", ping_channels: [...selectedChannels] });
              if (result?.ok === false || result?.red_flag) throw new Error("reminder");
              notify("Напоминание выключено");
              await loadLab();
              await loadToday(state.targetDate);
              if (state.currentSheet === owner) closeSheet(false);
            }),
          })
        ),
      ];
    }, `reminder:${tr.trial_id}`);
  }

  function openRadarArticleSheet(item) {
    if (state.sheetStack.at(-1)?.key === `article:${item.item_id}`) return closeSheet(true);
    openSheet(item.lab_guide?.title ? uSpan(labPlain(item.lab_guide.title)) : "Материал радара", () => {
      const pd = item.personal_digest;
      const dg = item.digest_ru || {};
      const pdMain = pd ? (pd.in_your_context_ru || pd.personal_context_ru || pd.how_to_apply_ru || pd.summary_ru || "") : "";
      const meta = [item.source_db_ru || item.source_db || "Радар", item.evidence_badge_ru || item.evidence_level || "C2", item.authors_year || item.venue || ""].filter(Boolean).join(" · ");
      const nodes = [
        el("h3", null, uSpan(radarTitle(item))),
        el("small", null, uSpan(labPlain(meta))),
        el("h3", { textContent: "Что увидели исследователи" }),
        labCopy(item.summary_ru || dg.what_they_did || item.takeaway_ru || item.abstract_snippet || I18N.t("Перевода пока нет")),
        dg.key_numbers ? labCopy(dg.key_numbers) : null,
        el("h3", { textContent: "Ограничения" }),
        labCopy(item.caveat_ru || dg.limits || item.limitations_ru || I18N.t("Нет данных")),
      ].filter(Boolean);
      if (/^https?:\/\//i.test(item.url)) {
        nodes.push(
          el("a", { className: "row-btn", href: item.url, target: "_blank", rel: "noopener noreferrer" }, makeIcon("book", 19), el("span", { className: "grow" }, "Оригинал публикации", el("small", null, uSpan(labPlain(item.paper_title || item.title || item.url)))), makeIcon("diagonal", 16))
        );
      }
      nodes.push(el("h3", { textContent: "В моём контексте (ZDR)" }));
      if (pdMain) {
        const boxKids = [labCopy(pdMain)];
        if (pd.evidence_verdict_ru) boxKids.push(labCopy(pd.evidence_verdict_ru));
        if (pd.watchouts_ru) boxKids.push(labCopy(pd.watchouts_ru));
        nodes.push(el("div", { className: "context-box" }, boxKids));
      } else {
        const genBtn = el("button", {
          type: "button",
          className: "choice-btn",
          textContent: "Сделать выжимку «в моём контексте» (ZDR)",
          onClick: async () => {
            genBtn.disabled = true;
            genBtn.textContent = "Собираем разбор…";
            try {
              await apiPost("/api/v1/actions/radar-personal-digest", { item_id: item.item_id });
              notify("Персональная выжимка готова");
              await loadLab();
              closeSheet(false);
            } catch (err) {
              notify(`ZDR недоступен: ${err.message}`);
              genBtn.disabled = false;
              genBtn.textContent = "Повторить выжимку";
            }
          },
        });
        nodes.push(genBtn);
      }
      if (radarProtocol(item)) nodes.push(makeFold("Первоначальное предложение", "", [labCopy(radarProtocol(item))]));
      if (item.lab_guide) {
        const original = makeFold("Исходный материал", "", nodes.splice(0));
        nodes.push(guideCopy(item.lab_guide), original);
      }
      nodes.push(
        el("div", { className: "form-actions" },
          radarTrialButton(item),
          item.linked_trial_id ? null : el("button", {
            type: "button",
            className: "choice-btn",
            textContent: I18N.t("Отложить"),
            onClick: async () => { await apiPost("/api/v1/actions/radar-triage", { item_id: item.item_id, status: "saved" }); notify(I18N.t("Материал отложен")); await loadLab(); closeSheet(false); },
          })
        )
      );
      return nodes;
    }, `article:${item.item_id}`);
  }

  function renderDeepDayCard(deepAn, targetDate, onUpdated) {
    const box = el("div", { className: "deep-llm-card" });
    const statusSmall = el("small", {
      textContent: deepAn
        ? (deepAn.companion_included ? "Углублённый разбор · LLM + Компаньон" : "Углублённый разбор · LLM (Cloud-ZDR)")
        : "Углублённый разбор (LLM) · по запросу",
    });
    box.appendChild(statusSmall);

    const runDeep = async (force) => {
      statusSmall.textContent = "Сопоставляю день ЯМИРа с контекстом ритма (Cloud-ZDR)…";
      try {
        const res = await apiPost("/api/v1/actions/day-deep-analysis", {
          date: targetDate,
          force: Boolean(force),
        });
        if (res && res.deep_analysis) {
          if (state.timelineData && state.timelineData.day_synthesis) {
            state.timelineData.day_synthesis.deep_analysis = res.deep_analysis;
          }
          notify(res.cached ? "Показан сохранённый разбор LLM" : "Готов углублённый разбор дня");
          if (onUpdated) onUpdated(res.deep_analysis);
        }
      } catch (err) {
        statusSmall.textContent = `Не удалось запустить LLM-разбор: ${err.message}`;
        notify(`LLM-разбор недоступен: ${err.message}`);
      }
    };

    if (deepAn && deepAn.headline_ru) {
      box.appendChild(el("strong", { textContent: deepAn.headline_ru }));
      if (Array.isArray(deepAn.interesting_patterns_ru) && deepAn.interesting_patterns_ru.length) {
        const ul = el("ul", { className: "analysis-bullets" });
        deepAn.interesting_patterns_ru.forEach((p) => ul.appendChild(el("li", { textContent: p })));
        box.appendChild(ul);
      }
      if (deepAn.companion_cross_check_ru) {
        box.appendChild(el("p", { textContent: `Контекст ритма: ${deepAn.companion_cross_check_ru}` }));
      }
      if (Array.isArray(deepAn.next_steps_ru) && deepAn.next_steps_ru.length) {
        box.appendChild(el("small", { textContent: `Идеи проверки: ${deepAn.next_steps_ru.join(" · ")}` }));
      }
      if (deepAn.caveats_ru) {
        box.appendChild(el("small", { textContent: deepAn.caveats_ru }));
      }
      box.appendChild(
        el("div", { className: "form-actions" },
          el("button", { type: "button", className: "choice-btn", textContent: "Обновить разбор LLM", onClick: () => runDeep(true) })
        )
      );
    } else {
      box.appendChild(
        el("p", {
          textContent: "Подключить LLM (Cloud-ZDR) для поиска неочевидных перекрёстных связок между линиями ЯМИРа, гипотезами и дневным ритмом.",
        })
      );
      box.appendChild(
        el("div", { className: "form-actions" },
          el("button", { type: "button", className: "primary-btn", textContent: "Запросить разбор LLM", onClick: () => runDeep(false) })
        )
      );
    }
    return box;
  }

  function openDaySynthesisSheet(syn) {
    const targetD = (syn && syn.date) || state.timelineDate || state.todayLocalDate;
    openSheet(`Анализ дня · ${formatShortDateRu(targetD)}`, () => {
      const liveSyn = (state.timelineData && state.timelineData.day_synthesis) || syn || {};
      const dayAn = liveSyn.day_analysis || null;
      const coocs = Array.isArray(liveSyn.co_occurrences) ? liveSyn.co_occurrences : [];
      const drafts = Array.isArray(liveSyn.hypothesis_drafts) ? liveSyn.hypothesis_drafts : [];
      const nodes = [
        el("small", { textContent: "Честный разбор по направленному порядку времени и месту (C1–C2, не диагноз)" }),
        el("p", { textContent: (dayAn && dayAn.headline_ru) || liveSyn.headline_ru || "Автоматический разбор слоёв выбранного дня." }),
      ];

      if (dayAn && dayAn.presence_summary_ru) {
        nodes.push(el("div", { className: "analysis-presence-pill", textContent: dayAn.presence_summary_ru }));
      }

      if (dayAn && Array.isArray(dayAn.sections) && dayAn.sections.length) {
        dayAn.sections.forEach((sec) => {
          const secEl = el(
            "div",
            { className: "analysis-section" },
            el(
              "div",
              { className: "analysis-section-head" },
              el("b", { textContent: sec.title_ru || "Раздел" }),
              el("small", { textContent: sec.evidence_level || "C1" })
            )
          );
          if (Array.isArray(sec.bullets_ru) && sec.bullets_ru.length) {
            const ul = el("ul", { className: "analysis-bullets" });
            sec.bullets_ru.forEach((b) => ul.appendChild(el("li", { textContent: b })));
            secEl.appendChild(ul);
          }
          nodes.push(secEl);
        });
      } else {
        coocs.forEach((c) => {
          const cTitle = c.title_ru || (c.time_window_ru ? `Связка · ${c.time_window_ru}` : "Связка слоёв");
          nodes.push(
            el("div", { className: "context-box" }, el("b", { textContent: cTitle }), el("p", { textContent: c.summary_ru || c.detail_ru || "" }))
          );
        });
      }

      if (dayAn && Array.isArray(dayAn.muse_sessions_compact) && dayAn.muse_sessions_compact.length) {
        nodes.push(el("h3", { textContent: "Сессии Muse за этот день" }));
        dayAn.muse_sessions_compact.forEach((ms) => {
          const roleRu = ms.role === "recovery" ? "восстановление" : "фокус/работа";
          nodes.push(
            makeRowBtn(
              "brain",
              `${ms.label || "Muse"} (${Math.round(Number(ms.duration_min || 0))} мин)`,
              `${ms.time_local || "—"}–${ms.end_time_local || "—"} · ${roleRu}` + (ms.clean_pct != null ? ` · чистота ${Math.round(ms.clean_pct)}%` : ""),
              "Разбор",
              () => openMuseDebriefSheet(ms.session_id)
            )
          );
        });
      }

      nodes.push(
        renderDeepDayCard(liveSyn.deep_analysis || null, targetD, () => {
          renderTimeline();
          refreshCurrentSheet();
        })
      );

      if (drafts.length) {
        const d0 = drafts[0];
        nodes.push(
          el("div", { className: "form-actions" },
            el("button", {
              type: "button",
              className: "primary-btn",
              textContent: "В гипотезу (открыть черновик)",
              onClick: () => openTrialDraftSheet({
                sourceLabel: `Анализ дня · ${formatShortDateRu(targetD)}`,
                question: d0.question || liveSyn.headline_ru,
                planned_action: d0.planned_action || "Проверить условие в течение 10 дней",
                comparison_condition: d0.comparison_condition || "Обычный режим",
                primary_outcome: d0.primary_outcome || "Энергия и ясность (1–5)",
                synthesisDate: targetD,
                synthesisDraftId: d0.draft_id || null,
              }),
            })
          )
        );
      }
      return nodes;
    }, "day_synthesis");
  }

  function buildDebriefEpochChartSvg(epochSeries, hrSeries, phaseMarkers, durationSec) {
    const numberOrNull = (raw) => {
      const n = typeof raw === "string" && raw.trim() ? Number(raw) : raw;
      return Number.isFinite(n) ? n : null;
    };
    const timeOf = (row) => {
      const sec = numberOrNull(row?.elapsed_sec);
      return sec != null && sec >= 0 ? sec : null;
    };
    const segmentsFor = (rows, key, stepSec) => {
      const segments = [];
      let prev = null;
      for (const row of rows) {
        const sec = timeOf(row);
        const value = numberOrNull(row?.[key]);
        if (sec == null || value == null || (key === "bpm" && value <= 0)) {
          prev = null;
          continue;
        }
        if (prev == null || sec <= prev || sec - prev > 1.5 * stepSec) segments.push([]);
        segments[segments.length - 1].push([sec, value]);
        prev = sec;
      }
      return segments;
    };

    // Keep the two-row threshold used by the chart title and legend.
    const epochs = Array.isArray(epochSeries) && epochSeries.length >= 2 ? epochSeries : [];
    const pulses = Array.isArray(hrSeries) && hrSeries.length >= 2 ? hrSeries : [];
    const endSec = (rows) => rows.reduce((end, row) => Math.max(end, timeOf(row) ?? 0), 0);
    let epochStep = 30;
    if (epochs.length === 240) {
      // The API downsamples to 240 points. Use P95 of adjacent intervals to ignore isolated gaps.
      const steps = Array.from(epochs, timeOf).map((sec, i, times) =>
        sec != null && times[i - 1] != null ? sec - times[i - 1] : 0
      ).sort((a, b) => a - b);
      epochStep = Math.max(30, steps[Math.floor(steps.length * 0.95)]);
    }
    const bands = ["alpha", "beta", "gamma"].map((name) => ({
      name, segments: segmentsFor(epochs, `${name}_nd_pct`, epochStep),
    }));
    const hrSegments = segmentsFor(pulses, "bpm", 60);
    const hasEp = bands.some((band) => band.segments.length);
    const hasHr = hrSegments.length > 0;
    if (!hasEp && !hasHr) return null;

    const svgNS = "http://www.w3.org/2000/svg";
    const W = 560;
    const H = 172;
    const padL = 34;
    const padR = 34;
    const padT = 18;
    const padB = 24;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const maxSec = Math.max(
      60,
      numberOrNull(durationSec) ?? 0,
      hasEp ? endSec(epochs) : 0,
      hasHr ? endSec(pulses) : 0
    );

    const xOf = (sec) => padL + (Math.max(0, Math.min(maxSec, Number(sec || 0))) / maxSec) * plotW;
    const yPct = (pct) => padT + plotH - (Math.max(0, Math.min(100, Number(pct || 0))) / 100) * plotH;

    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("class", "debrief-chart-svg");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Динамика сессии по 30-секундным эпохам и пульсу Fitbit");

    const addSvg = (tag, attrs, text) => {
      const n = document.createElementNS(svgNS, tag);
      Object.entries(attrs || {}).forEach(([k, v]) => n.setAttribute(k, String(v)));
      if (text != null) n.textContent = String(text);
      svg.appendChild(n);
      return n;
    };

    // Horizontal grid lines (0%, 50%, 100%)
    [0, 50, 100].forEach((val) => {
      const y = yPct(val);
      addSvg("line", { x1: padL, y1: y, x2: W - padR, y2: y, class: "debrief-grid-line" });
      if (hasEp) {
        addSvg("text", { x: padL - 5, y: y + 3, "text-anchor": "end", class: "debrief-axis-lbl" }, `${val}%`);
      }
    });

    // Shaded intervention window if start/stop markers exist
    const markers = Array.isArray(phaseMarkers) ? phaseMarkers.filter((m) => timeOf(m) != null) : [];
    const startM = markers.find((m) => m.phase_role === "start");
    const stopM = startM ? markers.find((m) => m.phase_role === "stop" && Number(m.elapsed_sec) > Number(startM.elapsed_sec)) : null;
    if (startM) {
      const sx = xOf(startM.elapsed_sec);
      const ex = xOf(stopM ? stopM.elapsed_sec : maxSec);
      if (ex > sx) {
        addSvg("rect", { x: sx, y: padT, width: ex - sx, height: plotH, class: "debrief-phase-shade" });
      }
    }

    const polyFrom = (segment, yOf, className) => {
      const pts = segment.map(([sec, value]) => [xOf(sec), yOf(value)]);
      if (pts.length === 1) {
        const [[cx, cy]] = pts;
        addSvg("circle", { cx, cy, r: 1.5, fill: "none", class: className });
        return;
      }
      const d = pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
      addSvg("path", { d, fill: "none", class: className });
    };

    bands.forEach(({ name, segments }) => {
      segments.forEach((segment) => polyFrom(segment, yPct, `debrief-line-${name}`));
    });

    if (hasHr) {
      const bpms = hrSegments.flat().map(([, bpm]) => bpm);
      const minBpm = Math.max(40, Math.floor(Math.min(...bpms) - 4));
      const maxBpm = Math.min(200, Math.ceil(Math.max(...bpms) + 4));
      const span = Math.max(1, maxBpm - minBpm);
      const yHr = (bpm) => padT + plotH - ((bpm - minBpm) / span) * plotH;
      hrSegments.forEach((segment) => polyFrom(segment, yHr, "debrief-line-hr"));
      addSvg("text", { x: W - padR + 4, y: padT + 4, "text-anchor": "start", class: "debrief-axis-lbl is-hr" }, `${maxBpm}`);
      addSvg("text", { x: W - padR + 4, y: padT + plotH + 3, "text-anchor": "start", class: "debrief-axis-lbl is-hr" }, `${minBpm}`);
    }

    // Phase markers vertical lines
    markers.forEach((m) => {
      const mx = xOf(m.elapsed_sec);
      addSvg("line", { x1: mx, y1: padT, x2: mx, y2: padT + plotH, class: "debrief-marker-line" });
      const shortLbl = `${m.label_ru || m.tag} (${Math.round(Number(m.elapsed_sec || 0) / 60)}м)`;
      const anchor = mx > W - 110 ? "end" : "start";
      const dx = anchor === "end" ? -4 : 4;
      addSvg("text", { x: mx + dx, y: padT + 11, "text-anchor": anchor, class: "debrief-marker-lbl" }, shortLbl);
    });

    // X-axis minute ticks
    const totalMin = Math.max(1, Math.round(maxSec / 60));
    const tickCount = 4;
    for (let i = 0; i <= tickCount; i += 1) {
      const frac = i / tickCount;
      const x = padL + frac * plotW;
      const minLbl = `${Math.round(frac * totalMin)}м`;
      addSvg("text", { x, y: H - 6, "text-anchor": i === 0 ? "start" : i === tickCount ? "end" : "middle", class: "debrief-axis-lbl" }, minLbl);
    }
    return svg;
  }

  function labSessionReview(data) {
    const s=data.session||{},tr=findTrial(s.trial_id),sm=s.summary||{};
    const ep=(data.epoch_series||[]).filter(p=>Number.isFinite(p.elapsed_sec)&&p.elapsed_sec>=0);
    const hr=(data.fitbit_hr_series||[]).filter(p=>Number.isFinite(p.elapsed_sec)&&p.elapsed_sec>=0);
    const markers=data.phase_markers||[], comparison=data.phase_comparison||{};
    const start=markers.find(m=>m.phase_role==="start")?.elapsed_sec;
    const stop=markers.find(m=>m.phase_role==="stop"&&m.elapsed_sec>start)?.elapsed_sec;
    const marked=Number.isFinite(start)&&Number.isFinite(stop);
    const duration=Math.max(1,s.duration_sec||0,...ep.map(p=>p.elapsed_sec),...hr.map(p=>p.elapsed_sec));
    const atRisk=t=>comparison.is_stimulation_context && Number.isFinite(start)&&t>start&&(stop==null||t<=stop);
    const root=el("section",{className:"xl-review"});
    const plots=el("div",{className:"xl-stack"});
    const side=el("div",{className:"xl-stack"});
    const grid=el("div",{className:"xl-grid"},plots,side);
    const pairs=el("div",{className:"xl-stack is-hidden"});
    const tab=(label,show)=>labButton(label,()=>{
      grid.classList.toggle("is-hidden",show);pairs.classList.toggle("is-hidden",!show);
      single.setAttribute("aria-pressed",String(!show));multi.setAttribute("aria-pressed",String(show));
    },"choice-btn",{"aria-pressed":String(!show)});
    const single=tab(I18N.t("Ход сеанса"),false), multi=tab(I18N.t("Сравнение сеансов"),true);
    root.appendChild(el("div",{className:"xl-toggle"},single,multi));root.appendChild(grid);root.appendChild(pairs);
    const rating=r=>Number.isFinite(r)?r+"/5":"—";
    side.appendChild(labBox(I18N.t("Ясность до и после"),
      el("strong",null,rating(sm.subjective_before)," → ",rating(sm.subjective_after)),
      el("small",null,I18N.t("Две отдельные оценки. ЭЭГ не измеряет субъективную ясность."))));
    const phases=comparison.phases||[];
    if(phases.length)side.appendChild(labBox(I18N.t("Средний пульс по этапам, уд/мин"),phases.map(p=>el("div",null,labText(p.label_ru)," · ",Number.isFinite(p.hr_mean)?fmtNum(p.hr_mean,1):"—"))));
    if(!marked)side.appendChild(el("small",null,I18N.t("Для сравнения этапов нужны обе метки.")));
    const similar=(state.labData?.sensor_sessions||[]).filter(x=>s.trial_id&&x.trial_id===s.trial_id&&x.device_family===s.device_family);
    const examples=similar.filter(x=>x.recording_status==="completed"&&Number.isFinite(x.summary?.subjective_before)&&Number.isFinite(x.summary?.subjective_after));
    pairs.appendChild(el("b",null,I18N.t("Изменение ясности в одном эксперименте")));
    if(!examples.length)pairs.appendChild(el("p",null,I18N.t("Для сравнения нужны связанные сеансы с двумя оценками ясности.")));
    for(const arm of ["action","comparison"]){
      const ids=new Set((tr?.case_series||[]).filter(r=>r.status==="performed"&&r.arm===arm).map(r=>r.date));
      const rows=examples.filter(x=>ids.has(x.date)&&similar.filter(y=>y.date===x.date).length===1);
      const med=medianOf(rows.map(r=>r.summary.subjective_after-r.summary.subjective_before));
      pairs.appendChild(labBox(labConditionTitle(arm==="comparison"),
        tr?labText(labConditionText(tr,arm==="comparison")):null,
        labActions(el("b",null,"Медиана"," · ",med==null?"—":fmtNum(med,1)),el("small",null,I18N.t("Сеансов")," · ",rows.length)),
        rows.map(r=>labActions(el("small",null,formatShortDateRu(r.date)),el("b",null,rating(r.summary.subjective_before)," → ",rating(r.summary.subjective_after))))));
    }
    pairs.appendChild(el("small",null,I18N.t("Учитываем только дни с известным условием и одним сеансом этого типа. Разница не доказывает причину.")));
    if(!ep.length&&!hr.length){plots.appendChild(el("p",null,I18N.t("Нет временных рядов этого сеанса.")));return root;}
    const bandNames=[I18N.t("Альфа"),I18N.t("Бета"),I18N.t("Гамма")], keys=["alpha_nd_pct","beta_nd_pct","gamma_nd_pct"];
    const tracks=el("div",{className:"xl-stack"});
    const input=el("input",{type:"range",min:0,max:Math.ceil(duration),step:1,value:0,"aria-label":I18N.t("Секунды от начала записи")});
    const note=el("div",{className:"xl-box","aria-live":"polite"});
    const reveal=el("input",{type:"checkbox"});
    let band=0,cursors=[];
    const update=()=>{
      const t=Number(input.value);
      clear(note);
      const point=ep.find(r=>r.elapsed_sec>=t&&r.elapsed_sec<t+30);
      const pulse=hr.find(r=>r.elapsed_sec<=t&&t-r.elapsed_sec<60);
      const read=(n,u)=>Number.isFinite(n)?fmtNum(n,1)+u:"—";
      const risk=!!point&&atRisk(point.elapsed_sec);
      note.appendChild(el("b",null,formatMmSs(t)," · ",I18N.t("Пульс")," ",read(pulse?.bpm,"")));
      note.appendChild(el("div",null,bandNames[band]," ",read(risk&&!reveal.checked?null:point?.[keys[band]],"%")," · ",I18N.t("Чистота сигнала")," ",read(point?.clean_pct,"%")));
      if(risk)note.appendChild(el("small",null,I18N.t("Возможны помехи от стимуляции.")));
      cursors.forEach(c=>{c.setAttribute("x1",String(t/duration*600));c.setAttribute("x2",String(t/duration*600));});
    };
    const plot=(rows,key,step,name)=>{
      const known=rows.filter(r=>Number.isFinite(r[key])&&(key!=="bpm"||r[key]>0));
      if(!known.length){tracks.appendChild(el("small",null,name," · ","Нет замера"));return;}
      const axis=known.map(x=>x[key]);
      const low=key==="clean_pct"?0:Math.floor(Math.min(...axis)-1);
      const high=key==="clean_pct"?100:Math.ceil(Math.max(...axis)+1);
      const svg=svgEl("svg",{viewBox:"0 0 600 78",preserveAspectRatio:"none",class:"xl-plot "+key,"aria-hidden":"true"});
      if(marked)svg.appendChild(svgEl("rect",{x:600*start/duration,width:600*(stop-start)/duration,height:78,fill:"var(--accent)",opacity:0.09}));
      let prev=null;
      for(const row of rows){
        const t=row.elapsed_sec, v=row[key], risky=key.endsWith("nd_pct")&&atRisk(t);
        if(!Number.isFinite(v)||(key==="bpm"&&v<=0)||(risky&&!reveal.checked)){prev=null;continue;}
        const x=600*t/duration,y=74-(v-low)/(high-low)*70;
        if(prev&&t>prev.t&&t-prev.t<=step*1.5)svg.appendChild(svgEl("line",{x1:prev.x,y1:prev.y,x2:x,y2:y,stroke:"currentColor","stroke-width":2,"stroke-dasharray":risky||prev.risky?"4 3":"none"}));
        svg.appendChild(svgEl("circle",{cx:x,cy:y,r:1.55,fill:"currentColor"}));prev={x,y,t,risky};
      }
      const cursor=svgEl("line",{x1:0,x2:0,y1:0,y2:78,stroke:"var(--ink)","stroke-dasharray":"3 2"});
      svg.appendChild(cursor);cursors.push(cursor);
      svg.addEventListener("click",ev=>{const box=svg.getBoundingClientRect();input.value=String(Math.round((ev.clientX-box.left)*duration/box.width));update();});
      tracks.appendChild(el("div",null,labActions(el("b",null,name),el("small",null,low," – ",high)),svg));
    };
    const redraw=()=>{
      clear(tracks);cursors=[];
      plot(hr,"bpm",60,I18N.t("Пульс · Fitbit, уд/мин"));
      plot(ep,keys[band],30,bandNames[band]+" · Muse, %");
      plot(ep,"clean_pct",30,I18N.t("Чистота сигнала, %"));
      update();
    };
    const options=bandNames.map((n,i)=>labButton(n,()=>{band=i;options.forEach((b,j)=>b.setAttribute("aria-pressed",String(i===j)));redraw();},"choice-btn",{"aria-pressed":String(i===0)}));
    plots.appendChild(el("div",{className:"xl-toggle"},options));
    if(marked)plots.appendChild(labActions(el("b",null,labText(comparison.intervention_label||I18N.t("Отмеченный этап"))),el("small",null,formatMmSs(start)," – ",formatMmSs(stop))));
    plots.appendChild(tracks);
    plots.appendChild(labActions(el("small",null,"00:00"),el("small",null,formatMmSs(Math.floor(duration)))));
    plots.appendChild(input);
    if(marked)plots.appendChild(labActions(...[start,stop].map(t=>labButton(formatMmSs(t),()=>{input.value=String(t);update();},"choice-btn"))));
    if(comparison.is_stimulation_context&&Number.isFinite(start))plots.appendChild(el("label",null,reveal,I18N.t("Показать спорную ЭЭГ")));
    plots.appendChild(note);input.addEventListener("input",update);reveal.addEventListener("change",redraw);redraw();
    return root;
  }


  function openMuseDebriefSheet(sessionId = "latest") {
    let debriefData = null;
    let loadErr = null;
    let loading = true;

    const loadDebrief = async () => {
      try {
        const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "";
        debriefData = await apiGet(`/api/v1/sensors/sessions/debrief${qs}`);
        loadErr = null;
      } catch (err) {
        loadErr = err.message || "Не удалось загрузить разбор сессии";
      } finally {
        loading = false;
        refreshCurrentSheet();
      }
    };

    openSheet("Разбор сессии Muse", () => {
      if (loading) {
        return [el("p", { textContent: "Собираем показатели сессии и сравниваем с твоей личной медианой…" })];
      }
      if (loadErr) {
        return [el("p", { textContent: `Ошибка загрузки: ${loadErr}` })];
      }
      if (!debriefData || !debriefData.found) {
        return [el("p", { textContent: (debriefData && debriefData.message_ru) || "Завершённых сессий Muse пока нет." })];
      }

      const sess = debriefData.session || {};
      const qual = debriefData.quality || {};
      const base = debriefData.baseline || {};
      const hyp = debriefData.hypothesis_eval || {};
      const nodes = [];

      nodes.push(
        el(
          "div",
          { className: "debrief-quality-row" },
          el("small", {
            textContent: `${formatShortDateRu(sess.date)} · ${sess.start_local || "—"}–${sess.end_local || "—"} · ${Math.round(Number(sess.duration_min || 0))} мин`,
          }),
          el("span", {
            className: "chip-pill is-brand",
            textContent: qual.clean_pct != null ? `Контакт ${Math.round(qual.clean_pct)}%` : "Muse S Athena",
          })
        )
      );
      nodes.push(el("h3", { textContent: debriefData.headline_ru || "Сессия завершена" }));
      if (qual.note_ru) nodes.push(el("small", { textContent: qual.note_ru }));

      // Phase comparison, stimulation artifact warning, 30s epoch chart & phase marker editor
      const pComp = debriefData.phase_comparison || {};
      const epSeries = Array.isArray(debriefData.epoch_series) ? debriefData.epoch_series : [];
      const hrSeries = Array.isArray(debriefData.fitbit_hr_series) ? debriefData.fitbit_hr_series : [];
      const pMarkers = Array.isArray(debriefData.phase_markers) ? debriefData.phase_markers : [];

      if (pComp.stimulation_artifact_warning_ru) {
        nodes.push(
          el(
            "div",
            { className: "debrief-warn-banner" },
            el("strong", { textContent: "Осторожно: возможна электронаводка стимулятора на ЭЭГ" }),
            el("p", { textContent: pComp.stimulation_artifact_warning_ru })
          )
        );
      }

      nodes.push(labSessionReview(debriefData));
      const chartSvg = buildDebriefEpochChartSvg(epSeries, hrSeries, pMarkers, sess.duration_sec);
      if (chartSvg) {
        const legend = el("div", { className: "debrief-chart-legend" });
        if (epSeries.length >= 2) {
          legend.appendChild(el("span", { className: "debrief-leg-item is-alpha", textContent: "Альфа %" }));
          legend.appendChild(el("span", { className: "debrief-leg-item is-beta", textContent: "Бета %" }));
          legend.appendChild(el("span", { className: "debrief-leg-item is-gamma", textContent: "Гамма %" }));
        }
        if (hrSeries.length >= 2) {
          legend.appendChild(el("span", { className: "debrief-leg-item is-hr", textContent: "ЧСС Fitbit (уд/мин)" }));
        }
        const chartTitle = epSeries.length >= 2
          ? `Динамика по 30-сек эпохам (${debriefData.epochs_count || epSeries.length} точек)`
          : `Динамика ЧСС Fitbit в окне сессии (${hrSeries.length} мин)`;
        nodes.push(
          el(
            "details",
            { className: "debrief-chart-box" },el("summary",null,I18N.t("Все ритмы на одном графике")),
            el("div", { className: "debrief-chart-head" }, el("b", { textContent: chartTitle }), legend),
            chartSvg
          )
        );
      }

      // Phase comparison table (До / Во время / После)
      const phases = Array.isArray(pComp.phases) ? pComp.phases : [];
      if (phases.length >= 2) {
        const tbl = el("table", { className: "debrief-phase-table tabular" });
        const theadRow = el("tr", null, el("th", { textContent: "Показатель" }));
        phases.forEach((p) => {
          theadRow.appendChild(el("th", { textContent: `${p.label_ru} (${p.start_min}–${p.end_min}м)` }));
        });
        tbl.appendChild(el("thead", null, theadRow));
        const tbody = el("tbody");
        const phaseRowsSpec = [
          ["ЧСС Fitbit", "hr_mean", " уд/м", 1],
          ["Альфа", "alpha_nd_pct", "%", 1],
          ["Бета", "beta_nd_pct", "%", 1],
          ["Гамма", "gamma_nd_pct", "%", 1],
          ["Тета", "theta_nd_pct", "%", 1],
          ["Наклон χ (1/f)", "aperiodic_chi_mean", "", 2],
          ["fNIRS (оптика)", "fnirs_mean", "", 2],
          ["Перегрузка ЭЭГ", "overload_pct", "%", 0],
        ];
        let addedRows = 0;
        phaseRowsSpec.forEach(([lbl, key, unit, dec]) => {
          const hasAny = phases.some((p) => p[key] != null);
          if (!hasAny) return;
          addedRows += 1;
          const trEl = el("tr", null, el("td", { textContent: lbl }));
          phases.forEach((p) => {
            const v = p[key];
            trEl.appendChild(el("td", { textContent: v != null ? `${Number(v).toFixed(dec)}${unit}` : "—" }));
          });
          tbody.appendChild(trEl);
        });
        if (addedRows > 0) {
          tbl.appendChild(tbody);
          nodes.push(
            el(
              "div",
              { className: "analysis-section" },
              el("b", { textContent: "Сравнение фаз: До / Во время / После" }),
              el("div", { className: "debrief-table-scroll" }, tbl)
            )
          );
        }
      }

      // Phase marker editor + 1-tap timer hint + iPhone epochs backfill
      {
        const durMinVal = Math.max(1, Math.round(Number(sess.duration_min || 0) * 10) / 10);
        const existingStart = pMarkers.find((m) => m.phase_role === "start");
        const existingStop = pMarkers.find((m) => m.phase_role === "stop");
        const hint = pComp.timer_hint || null;
        const defStart = existingStart ? (Number(existingStart.elapsed_sec || 0) / 60).toFixed(1) : (hint ? String(hint.start_min) : "");
        const defStop = existingStop ? (Number(existingStop.elapsed_sec || 0) / 60).toFixed(1) : (hint ? String(hint.stop_min) : String(durMinVal));
        const hasNeemMarker = [existingStart, existingStop].some((m) => m && /^neem_/i.test(m.tag));
        const defName = String(pComp.intervention_label || "").trim() || (hasNeemMarker ? "NEEM" : "воздействие");

        const startInp = el("input", { type: "number", step: "0.5", min: "0", max: String(Math.ceil(durMinVal)), value: defStart, placeholder: "напр. 15", className: "text-input", "aria-label": "Старт фазы (мин)" });
        const stopInp = el("input", { type: "number", step: "0.5", min: "0", max: String(Math.ceil(durMinVal)), value: defStop, placeholder: String(durMinVal), className: "text-input", "aria-label": "Стоп фазы (мин)" });
        const lblInp = el("input", { type: "text", maxlength: "32", value: defName, placeholder: defName, className: "text-input", "aria-label": "Название воздействия" });

        const savePhases = async (sMin, eMin) => {
          try {
            const label = lblInp.value.trim() || defName;
            await apiPost("/api/v1/actions/sensor-session-markers", {
              session_id: sess.session_id,
              start_min: Number(sMin),
              stop_min: eMin !== "" && eMin != null ? Number(eMin) : undefined,
              label_ru: label,
              tag_prefix: /\bneem\b/i.test(label) ? "neem" : "intervention",
              replace: true,
            });
            notify("Фазы сессии сохранены — пересчитываю сравнение");
            loading = true;
            refreshCurrentSheet();
            await loadDebrief();
          } catch (err) {
            notify(`Не удалось сохранить фазы: ${err.message}`);
          }
        };

        const mBox = el("div", { className: "analysis-section debrief-marker-box" }, el("b", { textContent: "Разметка фаз сессии (До / Во время / После)" }));
        if (!debriefData.has_epochs) {
          mBox.appendChild(
            el("small", {
              textContent: hasNativeIOS()
                ? "30-секундные эпохи этой сессии ещё на iPhone — догрузи их кнопкой ниже, чтобы увидеть полный график ЭЭГ по минутам."
                : "30-секундные эпохи для этой сессии ещё не загружены на локальный узел (после обновления приложения на iPhone они подтянутся автоматически).",
            })
          );
          if (hasNativeIOS()) {
            mBox.appendChild(
              el(
                "div",
                { className: "form-actions" },
                el("button", {
                  type: "button",
                  className: "primary-btn",
                  textContent: "Догрузить 30-сек ряды с iPhone",
                  onClick: () => {
                    postNativeIOS({ cmd: "syncSavedEpochs" });
                    notify("Догружаем 30-сек ряды с iPhone на локальный узел…");
                    setTimeout(() => {
                      loading = true;
                      refreshCurrentSheet();
                      loadDebrief();
                    }, 2200);
                  },
                })
              )
            );
          }
        }
        if (hint && !existingStart) {
          mBox.appendChild(el("small", { textContent: hint.note_ru }));
          mBox.appendChild(
            el(
              "div",
              { className: "form-actions" },
              el("button", {
                type: "button",
                className: "choice-btn",
                textContent: `Применить таймер ${hint.delay_min}:00 → ${hint.stop_min} мин`,
                onClick: () => savePhases(hint.start_min, hint.stop_min),
              })
            )
          );
        }
        mBox.appendChild(
          el(
            "div",
            { className: "debrief-marker-grid" },
            el("label", null, el("small", { textContent: "Старт (мин)" }), startInp),
            el("label", null, el("small", { textContent: "Стоп (мин)" }), stopInp),
            el("label", null, el("small", { textContent: "Фаза" }), lblInp)
          )
        );
        mBox.appendChild(
          el(
            "div",
            { className: "form-actions" },
            el("button", {
              type: "button",
              className: "choice-btn",
              textContent: "Сохранить фазы",
              onClick: () => {
                if (!startInp.value) {
                  notify("Укажи минуту старта воздействия (например 15)");
                  return;
                }
                savePhases(startInp.value, stopInp.value);
              },
            })
          )
        );
        nodes.push(mBox);
      }

      // Metrics vs personal baseline
      const metrics = Array.isArray(debriefData.metrics_vs_baseline) ? debriefData.metrics_vs_baseline : [];
      if (metrics.length) {
        nodes.push(el("small", { textContent: `Сравнение с базой: ${base.scope_ru || "личная медиана"}` }));
        const mList = el("div", { className: "debrief-metric-list" });
        metrics.forEach((m) => {
          const valTxt = m.key === "engagement_mean" ? Number(m.value).toFixed(2) : `${Math.round(Number(m.value))}${m.unit || ""}`;
          const medTxt =
            m.baseline_median != null
              ? `медиана ${m.key === "engagement_mean" ? Number(m.baseline_median).toFixed(2) : `${Math.round(Number(m.baseline_median))}${m.unit || ""}`}`
              : "база собирается";
          const stClass =
            m.status === "higher" ? "debrief-status-higher" : m.status === "lower" ? "debrief-status-lower" : "";
          mList.appendChild(
            el(
              "div",
              { className: "debrief-metric-row" },
              el("div", null, el("strong", { textContent: m.label_ru }), el("div", { className: "debrief-metric-sub", textContent: medTxt })),
              el("span", { className: `tabular ${stClass}`.trim(), textContent: valTxt })
            )
          );
        });
        nodes.push(mList);
      }

      // What stood out / confirmed
      const notable = Array.isArray(debriefData.confirmed_or_notable_ru) ? debriefData.confirmed_or_notable_ru : [];
      if (notable.length) {
        const box = el("div", { className: "analysis-section" }, el("b", { textContent: "Что стало заметно" }));
        const ul = el("ul", { className: "analysis-bullets" });
        notable.forEach((line) => ul.appendChild(el("li", { textContent: line })));
        box.appendChild(ul);
        nodes.push(box);
      }

      // Internal dynamics
      const dyn = Array.isArray(debriefData.session_dynamics_ru) ? debriefData.session_dynamics_ru : [];
      if (dyn.length) {
        const box = el("div", { className: "analysis-section" }, el("b", { textContent: "Динамика внутри сессии" }));
        const ul = el("ul", { className: "analysis-bullets" });
        dyn.forEach((line) => ul.appendChild(el("li", { textContent: line })));
        box.appendChild(ul);
        nodes.push(box);
      }

      // Hypothesis evaluation + 1-tap check-in or link
      const available = (hyp.available_active_trials || []).map((t) => findTrial(t.trial_id) || t).filter((t) => !isRadarIdea(t));
      if (hyp.linked && hyp.trial) {
        const tr = findTrial(hyp.trial.trial_id) || hyp.trial;
        const hBox = el(
          "div",
          { className: "analysis-section" },
          el("b", null, "Гипотеза:", " ", uSpan(trialName(tr))),
          hyp.signal_ru ? el("p", { textContent: hyp.signal_ru }) : null
        );
        const logArm = async (arm) => {
          if (arm !== "skipped") return openTrialScore(tr, arm, { date: sess.date, note: `После сессии Muse (${sess.session_id})` });
          try {
            await apiPost("/api/v1/actions/trial-checkin", {
              trial_id: tr.trial_id,
              date: sess.date,
              planned_arm: "action",
              execution_status: "skipped",
              note: `После сессии Muse (${sess.session_id})`,
            });
            notify("Отметка по гипотезе сохранена");
            await loadLab();
            refreshCurrentSheet();
          } catch (err) {
            notify(`Ошибка отметки: ${err.message}`);
          }
        };
        hBox.appendChild(
          el(
            "div",
            { className: "form-actions" },
            labConditionButton(tr, false, () => logArm("action")),
            labConditionButton(tr, true, () => logArm("comparison")),
            el("button", { type: "button", className: "link-btn is-dim", textContent: "Пропуск", onClick: () => logArm("skipped") })
          )
        );
        nodes.push(hBox);
      } else if (available.length) {
        const trSel = el(
          "select",
          { className: "select-input", "aria-label": "Привязать сессию к гипотезе" },
          available.map((t) => el("option", { value: t.trial_id, "data-user-text": "1", textContent: trialName(t) }))
        );
        nodes.push(
          el(
            "div",
            { className: "analysis-section" },
            el("b", { textContent: "Привязать к активной гипотезе" }),
            trSel,
            el(
              "div",
              { className: "form-actions" },
              el("button", {
                type: "button",
                className: "choice-btn",
                textContent: "Привязать и оценить",
                onClick: async () => {
                  try {
                    await apiPost("/api/v1/actions/sensor-session-link", {
                      session_id: sess.session_id,
                      trial_id: trSel.value,
                    });
                    notify("Сессия привязана к гипотезе");
                    loading = true;
                    refreshCurrentSheet();
                    await loadDebrief();
                  } catch (err) {
                    notify(`Не удалось привязать: ${err.message}`);
                  }
                },
              })
            )
          )
        );
      }

      // On-demand Cloud-ZDR + companion deep debrief
      const deepBox = el("div", { className: "deep-llm-card" });
      const deepData = debriefData.deep_debrief || null;
      const deepStatus = el("small", {
        textContent: deepData
          ? (deepData.companion_included ? "Углублённый разбор Muse · LLM + Компаньон" : "Углублённый разбор Muse · LLM (Cloud-ZDR)")
          : "Углублённый разбор (LLM) · по запросу",
      });
      deepBox.appendChild(deepStatus);

      const runDeepMuse = async (force) => {
        deepStatus.textContent = "Анализирую сессию Muse в контексте дня ЯМИРа…";
        try {
          const res = await apiPost("/api/v1/actions/muse-deep-debrief", {
            session_id: sess.session_id,
            force: Boolean(force),
          });
          if (res && res.deep_debrief) {
            debriefData.deep_debrief = res.deep_debrief;
            notify(res.cached ? "Показан сохранённый разбор LLM" : "Готов углублённый разбор сессии");
            refreshCurrentSheet();
          }
        } catch (err) {
          deepStatus.textContent = `LLM-разбор недоступен: ${err.message}`;
          notify(`LLM-разбор недоступен: ${err.message}`);
        }
      };

      if (deepData && deepData.verdict_ru) {
        deepBox.appendChild(el("strong", { textContent: deepData.verdict_ru }));
        if (deepData.what_confirmed_ru) deepBox.appendChild(el("p", { textContent: `Что подтвердилось: ${deepData.what_confirmed_ru}` }));
        if (deepData.system_and_companion_context_ru) deepBox.appendChild(el("p", { textContent: `Связь с ритмом дня: ${deepData.system_and_companion_context_ru}` }));
        if (deepData.next_experiment_step_ru) deepBox.appendChild(el("small", { textContent: `Следующий шаг: ${deepData.next_experiment_step_ru}` }));
        deepBox.appendChild(
          el("div", { className: "form-actions" },
            el("button", { type: "button", className: "choice-btn", textContent: "Обновить разбор LLM", onClick: () => runDeepMuse(true) })
          )
        );
      } else {
        deepBox.appendChild(
          el("p", {
            textContent: "Подключить LLM (Cloud-ZDR), чтобы сопоставить динамику ЭЭГ со сном, календарём, гипотезами и ритмом дня.",
          })
        );
        deepBox.appendChild(
          el("div", { className: "form-actions" },
            el("button", { type: "button", className: "primary-btn", textContent: "Углублённый разбор LLM", onClick: () => runDeepMuse(false) })
          )
        );
      }
      nodes.push(deepBox);

      const caveats = Array.isArray(debriefData.caveats_ru) ? debriefData.caveats_ru : [];
      if (caveats.length) {
        nodes.push(el("small", { textContent: caveats.join(" ") }));
      }
      nodes.push(
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "choice-btn mob-full-btn",
            textContent: "Перейти к тестам",
            onClick: () => {
              closeSheet(false);
              state.labSubTab = "tests";
              state.cogMode = "state_check";
              switchTab("lab");
            },
          })
        )
      );
      return nodes;
    }, `muse_debrief:${sessionId}`);

    loadDebrief();
  }

  function openVlmWizardSheet() {
    openSheet("Анализы крови · локальный разбор", () => {
      const fileInp = el("input", { type: "file", accept: ".pdf,.png,.jpg,.jpeg,.webp", className: "text-input" });
      const pasteTa = el("textarea", { className: "text-area", rows: 3, maxlength: 32000, placeholder: "Или вставьте текст бланка (напр. Витамин D 25-OH 48,2 нг/мл 30-100; Ферритин 82 мкг/л 30-400)…" });
      const sheet = state.currentSheet;
      const rememberMeta = () => {
        resetConfirmation();
        state.labDraftMeta = { date: dateInp.value, lab: labInp.value };
      };
      const dateInp = el("input", { type: "date", className: "date-input", value: state.labDraftMeta?.date || "", onInput: rememberMeta, onChange: rememberMeta });
      const labInp = el("input", { type: "text", className: "text-input", placeholder: "Инвитро / Хеликс / KDL…", value: state.labDraftMeta?.lab || "", onInput: rememberMeta, onChange: rememberMeta });
      const draftSnapshot = () => JSON.stringify([dateInp.value, labInp.value, state.labDraftRows]);
      let confirmedDraft = null;
      const confirmChk = el("input", {
        type: "checkbox",
        onChange: (e) => { confirmedDraft = e.target.checked ? draftSnapshot() : null; },
      });
      const statusMsg = el("small", { textContent: "0 байт в облако · запись только после вашей ручной сверки значений и единиц." });
      const rowsHost = el("div", null);
      const hasMarkerKey = (c) => typeof c?.key === "string" && c.key.trim() !== "";
      const findMarker = (key) => state.markerCatalog.find((c) => hasMarkerKey(c) && c.key === key);

      function resetConfirmation() {
        confirmChk.checked = false;
        confirmedDraft = null;
      }

      const renderRows = () => {
        resetConfirmation();
        clear(rowsHost);
        if (!state.labDraftRows.length) {
          rowsHost.appendChild(el("p", { textContent: "Черновик пуст — разберите файл/текст на Шаге 1 или добавьте строку вручную." }));
          return;
        }
        const choices = state.markerCatalog.filter(hasMarkerKey);
        state.labDraftRows.forEach((row, idx) => {
          const catItem = findMarker(row.marker);
          const sel = el("select", { className: "select-input", onChange: (e) => {
            const key = findMarker(e.target.value)?.key || "";
            if (key !== row.marker) {
              row.ref_low = "";
              row.ref_high = "";
            }
            row.marker = key;
            row.needs_review = !key || !String(row.unit || "").trim();
            renderRows();
          } });
          if (!catItem) {
            row.needs_review = true;
            const prompt = choices.length ? "Выберите показатель" : "Список показателей пуст";
            sel.appendChild(el("option", { value: "", textContent: row.raw_name == null ? prompt : `Не распознано · ${prompt}` }));
          }
          choices.forEach((c) => {
            const opt = el("option", { value: c.key, textContent: `${c.display_ru} (${c.canonical_unit})` });
            if (c.key === row.marker) opt.selected = true;
            sel.appendChild(opt);
          });
          const valInp = el("input", { type: "number", step: "any", min: "0", className: "num-input", value: row.value != null ? String(row.value) : "", placeholder: "Значение", onInput: (e) => { resetConfirmation(); row.value = e.target.value; } });
          const unitInp = el("input", { type: "text", maxlength: 32, className: "text-input", value: row.unit || "", placeholder: catItem ? `Ед. (напр. ${catItem.canonical_unit})` : "Ед. изм. (обяз.)", onInput: (e) => { resetConfirmation(); row.unit = e.target.value.trim(); row.needs_review = !catItem || !row.unit; } });
          const delBtn = el("button", { type: "button", className: "choice-btn", textContent: "✕", onClick: () => { state.labDraftRows.splice(idx, 1); renderRows(); } });
          const rawName = row.raw_name ? el("small", { "data-user-text": "1", textContent: `В бланке «${row.raw_name}»` }) : null;
          const metaParts = [
            row.extraction_mode === "local_pdf_table2d" ? "2D-таблица" : "",
            row.comparator ? `знак ${row.comparator}` : "",
            row.previous_values_quarantined ? "Предыдущее значение в карантине" : "",
            row.loinc_code ? `LOINC ${row.loinc_code}` : "",
          ].filter(Boolean);
          const metaNote = metaParts.length ? el("small", { "data-user-text": "1", textContent: metaParts.join(" · ") }) : null;
          rowsHost.appendChild(el("div", { className: "recon-item" }, rawName, metaNote, sel, el("div", { className: "form-actions" }, valInp, unitInp, delBtn)));
        });
        if (state.labPendingMarkers && state.labPendingMarkers.length) {
          rowsHost.appendChild(el("small", {
            "data-user-text": "1",
            textContent: `В работе / пустая текущая ячейка: ${state.labPendingMarkers.map((p) => typeof p === "string" ? p : (p.raw_name || p.marker_key || "")).filter(Boolean).join(", ")} — предыдущее значение не подставлено`,
          }));
        }
      };

      const applyExtract = (res) => {
        if (state.currentSheet !== sheet) return;
        statusMsg.textContent = res.message_ru || "Черновик подготовлен — проверьте числа и единицы.";
        state.labPendingMarkers = res.pending_markers || [];
        state.labDraftRows = (res.mapped_markers || []).map((m) => ({
          marker: findMarker(m.mapped_marker_key)?.key || "",
          raw_name: m.raw_name ?? "",
          value: m.numeric_value !== null && m.numeric_value !== undefined ? m.numeric_value : "",
          unit: m.unit || "",
          ref_low: m.ref_low_parsed !== null && m.ref_low_parsed !== undefined ? m.ref_low_parsed : "",
          ref_high: m.ref_high_parsed !== null && m.ref_high_parsed !== undefined ? m.ref_high_parsed : "",
          comparator: m.comparator || "",
          previous_values_quarantined: Boolean(m.previous_values_quarantined),
          loinc_code: m.loinc_code || "",
          bbox: m.bbox || null,
          extraction_mode: res.extraction_mode || "",
          needs_review: Boolean(m.needs_review) || !m.unit || m.numeric_value === null || m.numeric_value === undefined,
        }));
        dateInp.value = res.document_date || "";
        labInp.value = res.lab_name || "";
        rememberMeta();
        renderRows();
      };

      renderRows();

      return [
        statusMsg,
        el("h3", { textContent: "Шаг 1 · Файл бланка или текст" }),
        fileInp,
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "choice-btn",
            textContent: "Разобрать файл локально",
            onClick: async () => {
              const file = fileInp.files && fileInp.files[0];
              if (!file) { notify("Выберите PDF или фото бланка"); return; }
              statusMsg.textContent = "Разбираем файл локально…";
              try {
                const dataUrl = await new Promise((resolve, reject) => {
                  const rdr = new FileReader();
                  rdr.onload = () => resolve(String(rdr.result || ""));
                  rdr.onerror = () => reject(new Error("Ошибка чтения файла"));
                  rdr.readAsDataURL(file);
                });
                const b64 = dataUrl.includes(",") ? dataUrl.split(",", 2)[1] : dataUrl;
                const res = await apiPost("/api/v1/actions/labs/vlm-extract", { filename: file.name, content_base64: b64 });
                applyExtract(res);
              } catch (err) {
                notify(`Ошибка VLM: ${err.message}`);
              }
            },
          }),
          el("button", {
            type: "button",
            className: "link-btn is-accent",
            textContent: "+ Строка вручную",
            onClick: () => {
              state.labDraftRows.push({ marker: "", value: "", unit: "", ref_low: "", ref_high: "", needs_review: true });
              renderRows();
            },
          })
        ),
        pasteTa,
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "choice-btn",
            textContent: "Разобрать текст",
            onClick: async () => {
              const raw = pasteTa.value.trim();
              if (!raw) { notify("Вставьте текст бланка"); return; }
              try {
                const res = await apiPost("/api/v1/actions/labs/vlm-extract", { raw_text: raw });
                applyExtract(res);
              } catch (err) {
                notify(`Ошибка разбора: ${err.message}`);
              }
            },
          })
        ),
        el("h3", { textContent: "Шаг 2 · Сверка значений и единиц" }),
        el("label", { className: "field-label" }, "Дата сдачи", dateInp),
        el("label", { className: "field-label" }, "Лаборатория", labInp),
        rowsHost,
        el("label", { className: "form-actions" }, confirmChk, el("span", { textContent: "Я проверил(а) все значения и единицы измерения" })),
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Подтвердить и сохранить",
            onClick: async () => {
              if (!confirmChk.checked || confirmedDraft !== draftSnapshot()) {
                resetConfirmation();
                notify("Отметьте подтверждение сверки");
                return;
              }
              if (!state.labDraftRows.length) { notify("Добавьте хотя бы один показатель"); return; }
              if (!dateInp.value) { sheetInvalid(dateInp,"Укажите дату сдачи"); return; }
              const parseRef = (value) => {
                if (typeof value !== "number" && typeof value !== "string") return null;
                const raw = String(value).trim();
                if (!raw) return null;
                const num = Number(raw.replace(",", "."));
                return Number.isFinite(num) ? num : null;
              };
              const markersPayload = [];
              for (let i = 0; i < state.labDraftRows.length; i++) {
                const r = state.labDraftRows[i];
                if (!findMarker(r.marker)) {
                  const hint = state.markerCatalog.some(hasMarkerKey) ? "выберите показатель из списка" : "список показателей пуст";
                  notify(`Строка ${i + 1}: ${hint}`);
                  return;
                }
                const rawVal = r.value == null ? "" : String(r.value).trim();
                if (!rawVal) {
                  notify(`Строка ${i + 1}: введите значение (пустое поле не может стать нулём).`);
                  return;
                }
                const numVal = Number(rawVal.replace(",", "."));
                if (!Number.isFinite(numVal) || numVal < 0) { notify(`Строка ${i + 1}: некорректное число`); return; }
                const u = String(r.unit || "").trim();
                if (!u) { notify(`Строка ${i + 1}: укажите единицу измерения как в бланке`); return; }
                markersPayload.push({ marker: r.marker, value: numVal, unit: u, ref_low: parseRef(r.ref_low), ref_high: parseRef(r.ref_high) });
              }
              try {
                const res = await apiPost("/api/v1/actions/labs/commit", {
                  owner_confirmed: true,
                  collected_date: dateInp.value,
                  lab_name: labInp.value.trim() || null,
                  markers: markersPayload,
                });
                state.labDraftRows = [];
                state.labDraftMeta = null;
                state.labPendingMarkers = [];
                notify(`Сохранено показателей: ${res.saved_count}`);
                await loadMePreview();
                closeSheet(false);
              } catch (err) {
                notify(`Ошибка сохранения: ${err.message}`);
              }
            },
          })
        ),
      ];
    }, "vlm_wizard");
  }

  function openReconciliationSheet() {
    openSheet("Согласование картины жизни (R2)", () => {
      const reconData = state.reconData;
      if (!reconData || state.reconDecision) return [reconciliationNotice()];
      const spheresObj = reconData.spheres;
      const nodes = [];

      // Questionnaire toggle inside R2 sheet
      const qState = reconData.questionnaire;
      if (qState && Array.isArray(qState.questions) && qState.questions.length) {
        const qDraft = state.questionnaireDraft || JSON.parse(JSON.stringify(qState.answers || {}));
        state.questionnaireDraft = qDraft;
        const qBody = qState.questions.map((q) =>
          el("div", { className: "recon-item" },
            el("b", { textContent: q.title || q.id }),
            el("div", { className: "options-wrap" }, (q.options || []).map((opt) => {
              const cur = qDraft[q.id];
              const active = q.is_multi_select ? Array.isArray(cur) && cur.includes(opt.id) : cur === opt.id;
              return el("button", {
                type: "button",
                className: "choice-btn",
                "aria-pressed": active ? "true" : "false",
                textContent: opt.label,
                onClick: () => {
                  if (q.is_multi_select) {
                    const arr = Array.isArray(qDraft[q.id]) ? [...qDraft[q.id]] : [];
                    const idx = arr.indexOf(opt.id);
                    if (idx >= 0) arr.splice(idx, 1); else arr.push(opt.id);
                    qDraft[q.id] = arr;
                  } else qDraft[q.id] = opt.id;
                  refreshCurrentSheet();
                },
              });
            }))
          )
        );
        qBody.push(
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Применить профиль ритма",
            onClick: async () => {
              await apiPost("/api/v1/actions/questionnaire", { answers: qDraft });
              state.questionnaireDraft = null;
              notify("Профиль быта и здоровья обновлён");
              await loadMePreview();
              await loadToday(state.targetDate);
            },
          })
        );
        nodes.push(makeFold(qState.title || "Опросник ритма (9 вопросов)", "Настройка базового профиля", qBody, false));
      }

      // Sphere filter pills (body spheres only)
      nodes.push(
        el("div", { className: "shelf-row" }, YAMIR_SPHERE_FILTER_KEYS.map((sk) =>
          el("button", {
            type: "button",
            className: "choice-btn",
            "aria-pressed": state.reconSphere === sk ? "true" : "false",
            textContent: SPHERE_LABELS_RU[sk] || sk,
            onClick: () => { state.reconSphere = sk; refreshCurrentSheet(); },
          })
        ))
      );

      const items = [];
      const archivedD022 = [];
      Object.entries(spheresObj).forEach(([spKey, grp]) => {
        if (!YAMIR_BODY_SPHERES.has(spKey)) return;
        const inFilter = state.reconSphere === "all" || state.reconSphere === spKey;
        if (!inFilter) return;
        [...(grp.user_facts || []), ...(grp.system_proposals || [])].forEach((raw) => {
          const it = { ...raw, sphere: raw.sphere || spKey };
          if (isD022ArchivedItem(it)) archivedD022.push(it);
          else items.push(it);
        });
      });

      if (!items.length) {
        nodes.push(el("p", { textContent: "По выбранной сфере нет активных позиций для согласования." }));
      } else {
        items.forEach((item) => {
          const buyChk = el("input", { type: "checkbox", checked: Boolean(item.purchase_needed || item.inventory_status === "missing" || item.inventory_status === "empty") });
          const postDecision = async (decision, updatesObj) => {
            if (state.reconDecision || state.reconData !== reconData) return;
            const mergedUpdates = { ...(updatesObj || {}) };
            if (buyChk.checked && !mergedUpdates.inventory_status) {
              mergedUpdates.inventory_status = "missing";
            }
            const reqPayload = {
              target_store: item.target_store || "yamir",
              entity_type: item.entity_type,
              item_id: item.item_id,
              decision,
              updates: mergedUpdates,
              inventory_status: mergedUpdates.inventory_status || (buyChk.checked ? "missing" : undefined),
              add_to_shopping: Boolean(buyChk.checked),
            };
            if (item && Number.isInteger(item.version) && item.version >= 1) {
              reqPayload.expected_version = item.version;
            }
            state.reconDecision = "saving";
            refreshReconciliation();
            const result = await apiPost("/api/v1/actions/reconcile", reqPayload).catch(() => null);
            const receipt = result?.reconcile || result;
            const expected = decision === "confirm" ? "confirmed" : "rejected";
            if (result?.ok !== true || result.red_flag || receipt.ok === false ||
                (receipt.item_id != null && receipt.item_id !== item.item_id) ||
                (receipt.approval_status != null && receipt.approval_status !== expected)) {
              state.reconDecision = "unconfirmed";
              state.reconData = null;
              refreshReconciliation();
              return;
            }
            state.reconDecision = null;
            notify(`Решение принято: ${item.title || item.name}`);
            await loadMePreview();
            await loadToday(state.targetDate);
          };

          nodes.push(
            el(
              "div",
              { className: "recon-item" },
              el("div", { className: "between" }, el("b", { "data-user-text": "1", textContent: item.title || item.name || item.item_id }), el("span", { className: "chip-pill is-brand", textContent: APPROVAL_STATUS_RU[item.approval_status || "pending_review"] || item.approval_status })),
              el("small", { textContent: `${SPHERE_LABELS_RU[item.sphere] || item.sphere}${item.inventory_status ? ` · ${INVENTORY_STATUS_RU[item.inventory_status] || item.inventory_status}` : ""}` }),
              el("label", { className: "form-actions" }, buyChk, el("small", { textContent: "Нет дома / докупить" })),
              el("div", { className: "recon-actions" },
                el("button", { type: "button", className: "primary-btn", textContent: "Подтвердить", onClick: () => postDecision("confirm", {}) }),
                el("button", { type: "button", className: "choice-btn", textContent: "Отклонить", onClick: () => postDecision("reject", {}) })
              )
            )
          );
        });
      }

      if (archivedD022.length) {
        nodes.push(
          makeFold(
            `Архив D-022 и отклонённые (${archivedD022.length})`,
            "Не входят в активную сверку",
            archivedD022.map((it) =>
              el("div", { className: "recon-item recon-d022-archive" },
                el("b", { "data-user-text": "1", textContent: it.title || it.name || it.item_id }),
                el("small", { textContent: it.d022_verdict || it.review_notes || D022_VERDICT_FALLBACK_RU[it.item_id] || "Отклонено в архив D-022." })
              )
            )
          )
        );
      }

      return nodes;
    }, "reconciliation");
  }

  function openEvidenceSheet(g) {
    openSheet(g.title, () => {
      const saved = Array.isArray(getPrefs().doctor_questions) ? [...getPrefs().doctor_questions] : [];
      const isSaved = saved.includes(g.question);
      return [
        el("small", { textContent: `${g.sourceDate} · не является диагнозом или назначением` }),
        el("p", { textContent: g.note }),
        el("a", { className: "row-btn", href: g.url, target: "_blank", rel: "noopener noreferrer" }, makeIcon("book", 19), el("span", { className: "grow" }, g.sourceTitle, el("small", { textContent: "Открыть первоисточник (NIH)" })), makeIcon("diagonal", 16)),
        el("h3", { textContent: "Вопрос для очного обсуждения с врачом" }),
        el("p", { textContent: g.question }),
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: isSaved ? "Убрать из вопросов врачу" : "Сохранить в вопросы врачу",
            onClick: async () => {
              await toggleDoctorQuestion(g.question, isSaved);
              refreshCurrentSheet();
            },
          })
        ),
      ];
    }, `evidence:${g.key}`);
  }

  function openTagSetupSheet() {
    openSheet("Быстрые теги", () => {
      const catalog = getTagCatalog();
      let favs = [...getFavoriteTagKeys()];
      const newInp = el("input", { type: "text", className: "text-input", maxlength: 24, placeholder: "Например, Дорога" });

      const persistFavs = async (extraQuickTags) => {
        const patch = { favorite_tag_keys: favs };
        if (extraQuickTags) patch.quick_tags = extraQuickTags;
        const res = await apiPost("/api/v1/actions/prefs", patch);
        state.prefs = res.prefs;
        renderQuickObserveControls();
        if (state.activeTab === "me") renderMe();
        if (state.labSubTab === "sensor") {ensureSensorLabMounted();showSensorSphere(true);}
        refreshCurrentSheet();
      };

      return [
        el("p", { textContent: "Выберите от 3 до 6 избранных. Первые четыре появятся на «Сегодня», все выбранные — на виджете и в SensorLab." }),
        el("div", { className: "options-wrap" }, Object.entries(catalog).slice(0, 16).map(([k, lbl]) =>
          el("button", {
            type: "button",
            className: "choice-btn",
            "aria-pressed": favs.includes(k) ? "true" : "false",
            ...(isCustomTag(k) ? { "data-user-text": "1" } : {}),
            textContent: lbl,
            onClick: async () => {
              if (favs.includes(k)) {
                if (favs.length <= 3) { notify("Оставьте хотя бы 3 тега"); return; }
                favs = favs.filter((x) => x !== k);
              } else {
                if (favs.length >= 6) { notify("Освободите место, сняв один из выбранных"); return; }
                favs.push(k);
              }
              await persistFavs();
            },
          })
        )),
        el("label", { className: "field-label" }, "Добавить свой тег", newInp),
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "choice-btn",
            textContent: "+ Добавить",
            onClick: async () => {
              const title = newInp.value.trim();
              if (!title) { sheetInvalid(newInp,"Введите название тега"); return; }
              const slug = `custom:tag_${Date.now().toString(36).slice(-5)}`;
              const curTags = Array.isArray(getPrefs().quick_tags) ? [...getPrefs().quick_tags] : [];
              curTags.push({ key: slug, label_ru: title, group: "custom" });
              if (favs.length >= 6) favs.pop();
              favs.unshift(slug);
              await persistFavs(curTags);
              notify(`Тег «${title}» добавлен`);
            },
          }),
          el("button", { type: "button", className: "primary-btn", textContent: "Готово", onClick: () => closeSheet(false) })
        ),
      ];
    }, "tagsetup");
  }

  function openPreferencesSheet() {
    openSheet("Город и цели", () => {
      const owner = state.currentSheet;
      const prefs = getPrefs();
      const goals = prefs.goals || {};
      const isImp = I18N.isImperial();
      const cityKey = Object.keys(HOME_CITIES).find((k) => HOME_CITIES[k].city_ru === prefs.city_ru || HOME_CITIES[k].city_en === prefs.city_ru) || "london";
      const citySel = el("select", { className: "select-input" }, Object.entries(HOME_CITIES).map(([k, v]) => el("option", { value: k, textContent: I18N.isEn() ? v.city_en : v.city_ru })));
      citySel.value = cityKey;
      const defWt = goals.target_weight_kg != null ? (isImp ? I18N.kgToLb(goals.target_weight_kg) : goals.target_weight_kg) : (isImp ? 172 : 78);
      const wtInp = el("input", { type: "number", step: "0.1", min: isImp ? 66 : 30, max: isImp ? 550 : 250, className: "num-input", value: String(defWt) });
      const bedInp = el("input", { type: "time", className: "time-input", value: goals.target_bedtime_local || "23:30" });
      const wakeInp = el("input", { type: "time", className: "time-input", value: goals.target_wake_local || "07:30" });

      return [
        ...buildLangAndUnitsControls(),
        el("label", { className: "field-label" }, "Город (солнце и погода)", citySel),
        el("label", { className: "field-label" }, isImp ? "Целевой вес, lb" : "Целевой вес, кг", wtInp),
        el("div", {className:"paired-fields"},
          el("label", { className: "field-label" }, "Отбой", bedInp),
          el("label", { className: "field-label" }, "Подъём", wakeInp)),
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Сохранить",
            onClick: sheetSubmit(async () => {
              const c = HOME_CITIES[citySel.value] || HOME_CITIES.london;
              const rawWt = wtInp.value ? Number(wtInp.value) : null;
              const res = await apiPost("/api/v1/actions/prefs", {
                city_ru: I18N.isEn() ? c.city_en : c.city_ru,
                lat: c.lat,
                lon: c.lon,
                goals: {
                  target_weight_kg: rawWt != null ? (I18N.isImperial() ? I18N.lbToKg(rawWt) : rawWt) : null,
                  target_bedtime_local: bedInp.value || "23:30",
                  target_wake_local: wakeInp.value || "07:30",
                },
              });
              if (!res?.prefs || res.ok === false) throw new Error("preferences");
              state.prefs = res.prefs;
              notify("Город и цели сохранены");
              await loadToday(state.targetDate);
              if (state.meLoaded) renderMe();
              if (state.currentSheet === owner) closeSheet(false);
            }),
          })
        ),
      ];
    }, "preferences");
  }

  function openPushPrefsSheet() {
    openSheet("Расписание уведомлений", () => {
      const owner = state.currentSheet;
      const notifs = (getPrefs().notifications) || {};
      const morningInp = el("input", { type: "time", className: "time-input", value: notifs.day_synthesis_time || "08:45" });
      const chSel = el("select", { className: "select-input" }, ["push", "telegram", "voice"].map((k) => el("option", { value: k, textContent: PING_CHANNEL_LABELS_RU[k] })));
      chSel.value = notifs.default_channel || "push";
      const capSel = el(
        "select",
        { className: "select-input" },
        el("option", { value: "unlimited", textContent: "Без лимита" }),
        ...["1", "2", "3"].map((n) => el("option", { value: n, textContent: `До ${n} в день` }))
      );
      capSel.value = notifs.unrestricted_pushes ? "unlimited" : String(notifs.max_pushes_per_day || 3);
      const qStart = el("input", { type: "time", className: "time-input", value: notifs.quiet_start || "22:30" });
      const qEnd = el("input", { type: "time", className: "time-input", value: notifs.quiet_end || "06:00" });
      const autoZdr = el("input", { type: "checkbox", checked: notifs.radar_auto_zdr_enabled !== false });

      return [
        el("label", { className: "field-label" }, "Утренний разбор «Сцепка дня»", morningInp),
        el("label", { className: "field-label" }, "Канал по умолчанию", chSel),
        el("label", { className: "field-label" }, "Лимит внеплановых уведомлений", capSel),
        el("div", {className:"paired-fields"},
          el("label", { className: "field-label" }, "Тихие часы с", qStart),
          el("label", { className: "field-label" }, "Тихие часы до", qEnd)),
        el("label", { className: "form-actions" }, autoZdr, el("span", { textContent: "Автоматические выжимки «в моём контексте» (Cloud-ZDR)" })),
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Сохранить",
            onClick: sheetSubmit(async () => {
              const t = morningInp.value || "08:45";
              const qs = qStart.value || "22:30";
              const qe = qEnd.value || "06:00";
              const inQuietHours = qs > qe ? (t >= qs || t < qe) : (t >= qs && t < qe);
              if (inQuietHours) {
                sheetInvalid(morningInp, meText("Выберите время вне тихих часов", "Choose a time outside quiet hours") + " · " + qs + "–" + qe);
                return;
              }
              const isUnlimited = capSel.value === "unlimited";
              const res = await apiPost("/api/v1/actions/prefs", {
                notifications: {
                  day_synthesis_time: t,
                  default_channel: chSel.value,
                  unrestricted_pushes: isUnlimited,
                  max_pushes_per_day: isUnlimited ? 3 : Number(capSel.value || 3),
                  quiet_start: qs,
                  quiet_end: qe,
                  radar_auto_zdr_enabled: Boolean(autoZdr.checked),
                },
              });
              if (!res?.prefs || res.ok === false) throw new Error("preferences");
              state.prefs = res.prefs;
              notify("Настройки уведомлений сохранены");
              renderMe();
              if (state.currentSheet === owner) closeSheet(false);
            }),
          })
        ),
      ];
    }, "pushprefs");
  }

  function openSyncSheet() {
    openSheet("Синхронизация и Apple Health", () => {
      const rawReceipts = !state.meDataDate || state.meDataDate === state.targetDate ? state.meData?.ingest_status?.recent_receipts : null;
      const receipts = Array.isArray(rawReceipts) ? rawReceipts.filter(Boolean) : null;
      const nodes = [
        makePairRow("Очередь в браузере", String(state.outbox.length)),
        state.lastOutboxSummary
          ? el("div", { className: "context-box" },
              el("b", { textContent: "Последняя попытка отправки из очереди" }),
              el("p", { textContent: state.lastOutboxSummary })
            )
          : null,
        el("div", { className: "form-actions" },
          el("button", {
            type: "button",
            className: "primary-btn",
            textContent: "Синхронизировать Apple Health",
            onClick: () => {
              if (hasNativeIOS()) {
                postNativeIOS({ cmd: "syncAppleHealth" });
                notify("Запущена синхронизация Apple Health на iPhone");
              } else {
                notify("На iPhone используйте команду «YAMIR Apple Health» или приложение ЯМИР");
              }
            },
          }),
          state.outbox.length
            ? el("button", { type: "button", className: "choice-btn", textContent: "Отправить очередь", onClick: async () => { await flushOutbox(); refreshCurrentSheet(); } })
            : null
        ),
        el("h3", { textContent: "Последние квитанции обмена" }),
      ];
      if (!receipts?.length) {
        nodes.push(el("p", null, receipts ? "Квитанций обмена пока нет." : meText("Данных о приёме пока нет.", "Receipt details unavailable.")));
      } else {
        receipts.slice(0, 8).forEach(rc => nodes.push(meReceipt(rc)));
      }
      return nodes;
    }, "sync");
  }

  /* ==================== NATIVE iOS EVENT BRIDGE & DEEP-LINK ROUTER ==================== */

  function parseDeepLinkParams(rawNav) {
    const out = { ...(rawNav || {}) };
    const link = String(out.deep_link || "").trim();
    if (link.startsWith("yamir://")) {
      try {
        const fakeHttp = "https://" + link.slice("yamir://".length);
        const u = new URL(fakeHttp);
        const host = String(u.hostname || "").toLowerCase();
        if (!out.tab && ["today", "timeline", "lab", "me"].includes(host)) {
          out.tab = host;
        }
        u.searchParams.forEach((val, key) => {
          if (!val) return;
          if (key === "tab" || key === "subtab") {
            if (!out.subtab) out.subtab = val;
          } else if (out[key] === undefined || out[key] === null || out[key] === "") {
            out[key] = val;
          }
        });
      } catch (_) {
        /* ignore malformed link */
      }
    }
    return out;
  }

  function openNotificationContextFallbackSheet(nav, statusLine) {
    const title = String((nav && nav.notif_title) || "Уведомление ЯМИРа");
    const body = String((nav && nav.notif_body) || "");
    openSheet(title, () => [
      body ? el("p", { textContent: body }) : null,
      statusLine ? el("div", { className: "context-box", textContent: statusLine }) : null,
      el("button", {
        type: "button",
        className: "primary-btn",
        textContent: "Понятно",
        onClick: () => closeSheet(false),
      }),
    ], "notif_context");
  }

  function openPlanStepActionSheet(step, nav) {
    openSheet(step.title_ru ? el("span", null, ...planStepTitleNodes(step)) : "Шаг плана дня", () => [
      nav && nav.notif_body ? el("small", { "data-user-text": "1", textContent: nav.notif_body }) : null,
      step.hint_ru ? el("p", isUserPlanHint(step) ? { "data-user-text": "1", textContent: step.hint_ru } : { textContent: step.hint_ru }) : null,
      step.status === "done"
        ? el("div", { className: "context-box", textContent: "Этот шаг уже отмечен выполненным ✓" })
        : el(
            "div",
            { className: "options-wrap" },
            el("button", {
              type: "button",
              className: "primary-btn",
              textContent: "Выполнено ✓",
              onClick: async () => {
                await apiPost("/api/v1/actions/plan-step", {
                  action: "done",
                  step_id: step.step_id,
                  plan_date: step.plan_date,
                  title_ru: step.title_ru,
                  linked_trial_id: step.linked_trial_id || undefined,
                  linked_item_id: step.linked_item_id || undefined,
                });
                notify("Шаг выполнен ✓");
                await loadToday(state.targetDate);
                closeSheet(false);
              },
            }),
            el("button", {
              type: "button",
              className: "choice-btn",
              textContent: "Отложить на 30 мин",
              onClick: async () => {
                await apiPost("/api/v1/actions/plan-step", {
                  action: "remind",
                  step_id: step.step_id,
                  plan_date: step.plan_date,
                  title_ru: step.title_ru,
                  remind_mode: "delay_min",
                  delay_min: 30,
                });
                notify("Напомню через 30 мин");
                await loadToday(state.targetDate);
                closeSheet(false);
              },
            }),
            el("button", {
              type: "button",
              className: "choice-btn",
              textContent: "На завтра →",
              onClick: async () => {
                await apiPost("/api/v1/actions/plan-step", {
                  action: "move_tomorrow",
                  step_id: step.step_id,
                  plan_date: step.plan_date,
                  title_ru: step.title_ru,
                });
                notify("Шаг перенесён на завтра →");
                await loadToday(state.targetDate);
                closeSheet(false);
              },
            })
          ),
    ], `plan_notif:${step.step_id}`);
  }

  async function handleDeepLinkNavigation(rawNav) {
    const nav = parseDeepLinkParams(rawNav);
    const cat = String(nav.category || "").toUpperCase();
    const focus = String(nav.focus || "").toLowerCase();
    const openFlag = String(nav.open || "").toLowerCase();
    let targetTab = String(nav.tab || "").toLowerCase();
    if (!["today", "timeline", "lab", "me"].includes(targetTab)) {
      if (cat === "YAMIR_DAY_SYNTHESIS_READY") targetTab = "timeline";
      else if (cat.startsWith("YAMIR_TRIAL_") || cat === "YAMIR_RADAR_READY" || nav.trial_id) targetTab = "lab";
      else targetTab = "today";
    }

    // 1. Timeline & Day Synthesis («Разбор дня»)
    if (targetTab === "timeline") {
      if (nav.mode === "day" || nav.mode === "period" || cat === "YAMIR_DAY_SYNTHESIS_READY") {
        state.timelineMode = nav.mode || "day";
      }
      if (nav.date && /^\d{4}-\d{2}-\d{2}$/.test(String(nav.date))) {
        state.timelineDate = String(nav.date);
      }
      switchTab("timeline", true);
      await loadTimeline();
      if (openFlag === "synthesis" || cat === "YAMIR_DAY_SYNTHESIS_READY") {
        const syn = state.timelineData && state.timelineData.day_synthesis;
        if (syn && (syn.day_analysis || (Array.isArray(syn.co_occurrences) && syn.co_occurrences.length) || syn.headline_ru)) {
          openDaySynthesisSheet(syn);
        } else {
          openNotificationContextFallbackSheet(nav, `Разбор дня за ${formatShortDateRu(state.timelineDate)} открыт на экране «Линия».`);
        }
      }
      return;
    }

    // 2. Lab: Radar or specific Hypothesis (Offer / Timer / Check-in / Session Ping)
    if (targetTab === "lab") {
      const subtab = String(nav.subtab || "").toLowerCase();
      if (subtab === "radar" || cat === "YAMIR_RADAR_READY") {
        state.labSubTab = "radar";
        if (nav.filter) state.radarFilter = String(nav.filter);
        switchTab("lab", true);
        await loadLab();
        const items = (state.labData && state.labData.science_radar) || [];
        const match = (nav.item_id && items.find((it) => it.item_id === nav.item_id)) || items.find((it) => (it.triage_status || "new") === "new") || items[0];
        if (match) {
          openRadarArticleSheet(match);
        } else if (nav.notif_body) {
          openNotificationContextFallbackSheet(nav, "Все новые материалы радара уже разобраны ✓");
        }
        return;
      }

      state.labSubTab = ["trials", "radar", "sensor", "tests"].includes(subtab) ? subtab : "trials";
      switchTab("lab", true);
      await loadLab();
      if (nav.trial_id || cat.startsWith("YAMIR_TRIAL_")) {
        const trials = (state.labData && state.labData.trials) || [];
        const tr = (nav.trial_id && trials.find((t) => t.trial_id === nav.trial_id)) || trials.find((t) => t.status === "active" && !isRadarIdea(t)) || null;
        if (tr) {
          openTrialDetailSheet(tr);
          if (nav.notif_title) notify(nav.notif_title);
        } else {
          openNotificationContextFallbackSheet(nav, "Эта гипотеза уже завершена или отмечена ✓");
        }
      }
      return;
    }

    // 3. Today: Plan step / Preventive intake / Signal question
    if (targetTab === "today") {
      switchTab("today", true);
      await loadToday(state.targetDate);
      if (focus === "plan" || cat === "YAMIR_PLAN_REMINDER" || nav.step_id) {
        const dp = (state.todayData && state.todayData.day_plan) || {};
        const tSteps = (dp.today && dp.today.steps) || [];
        const tomSteps = (dp.tomorrow && dp.tomorrow.steps) || [];
        let found = nav.step_id ? tSteps.find((s) => s.step_id === nav.step_id) : null;
        if (!found && nav.step_id) {
          found = tomSteps.find((s) => s.step_id === nav.step_id);
          if (found) {
            state.planViewDay = "tomorrow";
            renderDayPlanCard(dp);
          }
        }
        document.getElementById("dayPlanCard")?.scrollIntoView({ block: "center", behavior: "smooth" });
        if (found) {
          openPlanStepActionSheet(found, nav);
        } else if (nav.notif_body) {
          openNotificationContextFallbackSheet(nav, "Шаг плана дня открыт на экране «Сегодня».");
        }
        return;
      }
      if (focus === "intake" || cat === "YAMIR_INTAKE_REMINDER" || nav.item_id) {
        openCoursesSheet();
        if (nav.notif_title) notify(nav.notif_title);
        return;
      }
      if (focus === "signal" || cat === "YAMIR_SIGNAL_QUESTION" || nav.episode_id) {
        const sigEl = document.getElementById("mobSignalCard") || document.getElementById("heroSignalBox");
        sigEl?.scrollIntoView({ block: "center", behavior: "smooth" });
        const probe = (state.todayData && state.todayData.probe) || {};
        if (probe.decision === "question" && probe.question && typeof state.openCurrentSignalMore === "function") {
          state.openCurrentSignalMore();
        } else if (nav.notif_body) {
          openNotificationContextFallbackSheet(nav, "Вопрос дня уже закрыт или данные обновились ✓");
        }
        return;
      }
      if (nav.notif_body) {
        openNotificationContextFallbackSheet(nav, null);
      }
      return;
    }

    // 4. Me
    switchTab("me", true);
    await loadMePreview();
  }

  window.__yamirOnNativeEvent = function (ev) {
    if (!ev || typeof ev !== "object") return;
    if (ev.type === "navigate") {
      handleDeepLinkNavigation(ev).catch((err) => {
        if (ev.notif_body) openNotificationContextFallbackSheet(ev, err && err.message ? err.message : null);
      });
      return;
    }
    if (ev.type === "native_hello") {
      if (slState.mounted) {
        slState.mounted = false;
        slState.powerBenchSig = "";
        slState.contactsSig = "";
        clear(document.getElementById("labSensorHost"));
        if (state.labSubTab === "sensor") {ensureSensorLabMounted();showSensorSphere(true);}
      }
      return;
    }
    if (ev.type === "voice_state") {
      const phase = ev.phase || "idle";
      document.getElementById("btnSphereVoiceMic")?.classList.toggle("is-listening", phase === "listening");
      setMobVoiceListeningUi(phase === "listening");
      const statusEl = document.getElementById("sphereStatusLine");
      if (statusEl && ev.status_hint_ru) statusEl.textContent = ev.status_hint_ru;
      if (state.sphere) {
        state.sphere.setState(["listening", "thinking", "speaking"].includes(phase) ? phase : (ev.sphere_mood || "dmn_rest"));
        state.sphere.setVoiceLevel(Number(ev.voice_level || 0));
      }
      if (ev.reply_text || ev.transcript) {
        voiceState.lastTranscript = ev.transcript || "";
        voiceState.lastReply = ev.reply_text || "";
        const replyEl = document.getElementById("sphereVoiceReply");
        if (replyEl) {
          clear(replyEl);
          if (ev.transcript) replyEl.appendChild(el("small", { textContent: `Ты: «${ev.transcript}»` }));
          if (ev.reply_text) replyEl.appendChild(el("div", { textContent: ev.reply_text }));
          replyEl.classList.remove("is-hidden");
        }
      }
      return;
    }
    if (ev.type === "sensor_devices") {
      if (!slState.mode.startsWith("ios:") || (ev.family && ev.family !== slState.mode.slice(4))) return;
      const list = document.getElementById("slIosDeviceList");
      if (!list) return;
      clear(list);
      (ev.devices || []).forEach((d) => {
        list.appendChild(
          el("button", { type: "button", className: "choice-btn", textContent: `${d.name || "BLE"} (${d.rssi ?? -60} dBm)`, onClick: () => postNativeIOS({ cmd: "connectBLE", deviceId: d.id }) })
        );
      });
      return;
    }
    if (ev.type === "sensor_telemetry") {
      if (!String(slState.mode).startsWith("ios:")) return;
      const expectedFamily = String(slState.mode).slice(4);
      if ((ev.family || "muse_athena") !== expectedFamily) return;
      const isConnected = ev.is_connected !== undefined
        ? Boolean(ev.is_connected)
        : (Boolean(ev.is_recording) || ev.phase_ru === "Подключён" || ev.phase_ru === "Идёт запись");
      const isMuseEv = expectedFamily === "muse_athena";
      slState.iosConnected = isConnected;
      if (!isConnected) {
        slState.batteryPct = null;
        slState.lowBatteryGuard = false;
      } else if (typeof ev.battery_pct === "number" && Number.isFinite(ev.battery_pct)) {
        slState.batteryPct = ev.battery_pct;
      }
      if (typeof ev.low_battery_guard === "boolean") slState.lowBatteryGuard = ev.low_battery_guard;
      if (typeof ev.template_id === "string" && ev.template_id && Date.now() >= (slState.templateSyncLockUntilMs || 0)) {
        const tplNode = document.getElementById("slTemplateSelect");
        if (tplNode && tplNode.value !== ev.template_id && Array.from(tplNode.options || []).some((o) => o.value === ev.template_id)) {
          tplNode.value = ev.template_id;
        }
      }
      if (typeof ev.power_bench_running === "boolean") slState.powerBenchRunning = ev.power_bench_running;
      if (typeof ev.active_preset === "string" && ev.active_preset) slState.activePreset = ev.active_preset;
      if (typeof ev.led_enabled === "boolean") slState.liveLedEnabled = ev.led_enabled;
      if (typeof ev.disk_flushes_count === "number") slState.diskFlushesCount = ev.disk_flushes_count;
      updateSensorButtons(Boolean(ev.is_recording), false, isConnected);
      const chip = document.getElementById("slConnectionChip");
      if (chip) {
        if (isMuseEv && ev.preset_switching) {
          chip.textContent = `iPhone BLE · переключение на ${ev.requested_preset || "…"}`;
        } else {
          const phase = !isConnected && ["Подключён", "Идёт запись"].includes(ev.phase_ru) ? "" : ev.phase_ru;
          const fallback = !isConnected ? "Не подключён" : ev.is_recording ? "Идёт запись" : "Подключён";
          chip.textContent = `iPhone BLE · ${phase || fallback}`;
        }
      }
      const tm = document.getElementById("slTimerLine");
      if (tm) tm.textContent = formatMmSs(ev.elapsed_sec || 0);
      const bat = document.getElementById("slBatteryVal");
      if (bat && !isConnected) bat.textContent = "—";
      else if (bat && typeof ev.battery_pct === "number") {
        const mvPart = typeof ev.battery_mv === "number" && Number.isFinite(ev.battery_mv)
          ? ` · ${(ev.battery_mv / 1000).toFixed(2)} В`
          : "";
        bat.textContent = `${Math.round(ev.battery_pct)}%${mvPart}`;
      }
      const pwrVal = document.getElementById("slPowerVal");
      const pwrSub = document.getElementById("slPowerSub");
      if (pwrVal && isMuseEv) {
        const pr = String(ev.active_preset || slState.activePreset || "p1041");
        const ledTxt = ev.led_enabled === false ? "LED выкл" : "LED вкл";
        if (ev.preset_switching) {
          pwrVal.textContent = `Переход на ${ev.requested_preset || "…"}…`;
          if (pwrSub) pwrSub.textContent = "Переподключение пресета";
        } else if (isConnected && typeof ev.battery_current_ua === "number" && Number.isFinite(ev.battery_current_ua)) {
          pwrVal.textContent = formatMicroAmpsRu(ev.battery_current_ua);
          const tteTxt = typeof ev.battery_tte_hours === "number" && Number.isFinite(ev.battery_tte_hours)
            ? ` · ~${ev.battery_tte_hours.toFixed(1)} ч`
            : "";
          if (pwrSub) pwrSub.textContent = `${pr} · ${ledTxt}${tteTxt}`;
        } else {
          pwrVal.textContent = `${pr} · ${ledTxt}`;
          if (pwrSub) pwrSub.textContent = isConnected ? "Ждём пакет батареи (µA)…" : "Не подключён";
        }
      }
      const posVal = document.getElementById("slPostureVal");
      const posSub = document.getElementById("slPostureSub");
      if (posVal && isMuseEv) {
        if (isConnected && ev.posture_kind && ev.posture_kind !== "unknown" && ev.posture_label_ru) {
          const turns = Number(ev.posture_turns || 0);
          posVal.textContent = turns > 0 ? `${ev.posture_label_ru} · пов. ${turns}` : String(ev.posture_label_ru);
          if (posSub) {
            if (Array.isArray(ev.accel_g) && ev.accel_g.length === 3) {
              posSub.textContent = `g: ${ev.accel_g.map((v) => Number(v).toFixed(2)).join(", ")}`;
            } else {
              posSub.textContent = "акселерометр 52 Гц";
            }
          }
        } else {
          posVal.textContent = "—";
          if (posSub) posSub.textContent = isConnected ? "определение позы…" : "";
        }
      }
      const flushVal = document.getElementById("slDiskFlushVal");
      const flushSub = document.getElementById("slDiskFlushSub");
      if (flushVal) {
        const fc = Number(ev.disk_flushes_count || 0);
        if (fc > 0) {
          flushVal.textContent = `${fc} чанк. (30с)`;
        } else if (ev.is_recording) {
          flushVal.textContent = "Буфер 30с…";
        } else {
          flushVal.textContent = "Готов (30с)";
        }
        if (flushSub) {
          const rec = Number(ev.recovered_sessions_count || 0);
          flushSub.textContent = rec > 0 ? `восстановлено: ${rec}` : "0600 + авто-восст.";
        }
      }
      if (isMuseEv && Array.isArray(ev.power_benchmarks)) {
        slState.powerBenchmarks = ev.power_benchmarks;
        renderPowerBenchTable(ev.power_benchmarks, ev.active_preset || slState.activePreset, ev.led_enabled);
      }
      syncMuseHardwareControlsUi();
      if (isConnected) {
        if (typeof ev.theta_pct === "number") updateSensorBandBar("Theta", ev.theta_pct);
        if (typeof ev.alpha_pct === "number") updateSensorBandBar("Alpha", ev.alpha_pct);
        if (typeof ev.beta_pct === "number") updateSensorBandBar("Beta", ev.beta_pct);
        if (typeof ev.gamma_pct === "number") updateSensorBandBar("Gamma", ev.gamma_pct);
      }
      const kp1 = document.getElementById("slKpiPrimary");
      if (kp1) {
        if (isMuseEv && isConnected && typeof ev.engagement_index === "number") kp1.textContent = `ENG ${ev.engagement_index.toFixed(2)}`;
        else if (isConnected && typeof ev.hr_bpm === "number") kp1.textContent = `${Math.round(ev.hr_bpm)} уд/мин`;
        else if (!isConnected) kp1.textContent = "—";
      }
      const kp2 = document.getElementById("slKpiSecondary");
      if (kp2) {
        if (isMuseEv && isConnected && typeof ev.fnirs_load === "number") kp2.textContent = `fNIRS ${ev.fnirs_load.toFixed(2)}`;
        else if (isConnected && typeof ev.rmssd_ms === "number") kp2.textContent = `${isMuseEv ? "HRV " : ""}${Math.round(ev.rmssd_ms)} ${I18N.isEn() ? "ms" : "мс"}`;
        else if (!isConnected) kp2.textContent = "—";
      }
      const kpCal = document.getElementById("slKpiCalib");
      if (kpCal && ev.calibration_ru) kpCal.textContent = String(ev.calibration_ru);
      const msgEl = document.getElementById("slStatusMsg");
      if (msgEl) {
        const statusTxt = ev.status_msg_ru ? String(ev.status_msg_ru).trim() : "";
        const stateTxt = ev.state_label_ru ? String(ev.state_label_ru).trim() : "";
        if (ev.power_bench_running || !isConnected || !stateTxt || stateTxt === "Ожидание сигнала") {
          msgEl.textContent = statusTxt || stateTxt;
        } else if (statusTxt && statusTxt !== stateTxt) {
          msgEl.textContent = `${stateTxt} · ${statusTxt}`;
        } else {
          msgEl.textContent = stateTxt || statusTxt;
        }
      }
      if (!isConnected || !isMuseEv) {
        updateSensorContacts({ AF7: null, AF8: null, TP9: null, TP10: null });
        if (!isConnected) resetSensorSignalVisuals("idle");
        return;
      }
      if (Array.isArray(ev.contacts) && ev.contacts.length >= 4) {
        // Unified Mac & iOS contact interpretation: [TP9, AF7, AF8, TP10]
        updateSensorContacts({
          TP9: Number(ev.contacts[0]) >= 0.65,
          AF7: Number(ev.contacts[1]) >= 0.65,
          AF8: Number(ev.contacts[2]) >= 0.65,
          TP10: Number(ev.contacts[3]) >= 0.65,
        });
      }
      const hasIosWaves = Array.isArray(ev.waveforms)
        && ev.waveforms.length >= 4
        && ev.waveforms.some((w) => Array.isArray(w) && w.length >= 2);
      if (hasIosWaves) {
        pushSensorWaveforms(
          ev.waveforms,
          Number(ev.waveforms_hop) || 32,
          ev.waveforms_seq != null ? `ios-${ev.waveforms_seq}` : null,
          "live"
        );
      }
      if (ev.spectrum_bins && typeof ev.spectrum_bins === "object") {
        updateSensorSpectrum(ev.spectrum_bins, "live");
      }
      return;
    }
    if (ev.type === "sensor_session_saved" || ev.type === "apple_health_synced" || ev.type === "refresh_data") {
      loadToday(state.targetDate);
      if (state.activeTab === "timeline") loadTimeline();
      if (state.activeTab === "lab") loadLab();
      if (state.activeTab === "me" || state.meLoaded) loadMePreview();
      if (ev.type === "sensor_session_saved" && (!ev.device_family || String(ev.device_family).includes("muse"))) {
        openMuseDebriefSheet(ev.session_id || "latest");
      }
    }
  };

  /* ==================== TAB NAVIGATION, SSE, SW & BOOTSTRAP ==================== */

  function switchTab(tab, skipAutoLoad = false) {
    if (!["today", "timeline", "lab", "me"].includes(tab)) return;
    stopCogTest();
    const entry = document.getElementById("quickEntry");
    if (entry) entry.open = false;
    state.activeTab = tab;
    if(tab!=="lab")showSensorSphere(false);
    placeYamirScene();
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("is-active", v.id === `view-${tab}`));
    document.querySelectorAll(".tab-btn").forEach((b) => {
      const on = b.dataset.tab === tab;
      b.classList.toggle("is-active", on);
      if (on) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    if (!skipAutoLoad) {
      if (tab === "timeline") loadTimeline();
      if (tab === "lab") loadLab();
      if (tab === "me") loadMePreview();
    }
    updateMobileStatusStrips();
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function bindGlobalEvents() {
    document.getElementById("brandHomeBtn")?.addEventListener("click", () => switchTab("today"));
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });
    document.getElementById("btnOpenReceivers")?.addEventListener("click", openReceiversSheet);
    document.getElementById("btnFreshnessReceivers")?.addEventListener("click", openReceiversSheet);
    document.getElementById("btnOpenLook")?.addEventListener("click", openLookSheet);
    document.getElementById("langToggleBtn")?.addEventListener("click", () => {
      applyLocaleOrUnitsChange({ locale: I18N.isEn() ? "ru" : "en" });
    });
    document.getElementById("themeToggle")?.addEventListener("click", () => {
      const isDark = document.documentElement.dataset.theme === "dark";
      applyLook(isDark ? state.look.light : state.look.dark, true);
    });

    // Mobile header, status strips & voicebar controls
    document.getElementById("btnMobileDayPicker")?.addEventListener("click", openDayPickerSheet);
    ["btnMobileSettingsToday", "btnMobileSettingsLab", "btnMobileSettingsMe"].forEach((id) => {
      document.getElementById(id)?.addEventListener("click", openMobileSettingsSheet);
    });
    document.getElementById("mobileOfflineBanner")?.addEventListener("click", openSyncSheet);
    document.getElementById("mobileLiveSessionBanner")?.addEventListener("click", () => {
      state.labSubTab = "sensor";
      switchTab("lab");
    });
    document.getElementById("btnMobVoice")?.addEventListener("click", toggleCircleVoice);
    document.getElementById("btnMobLayers")?.addEventListener("click", openSphereLayersSheet);
    document.getElementById("btnMobileSignalMore")?.addEventListener("click", () => {
      const probe = (state.todayData && state.todayData.probe) || {};
      if (probe.decision === "question" && probe.question && typeof state.openCurrentSignalMore === "function") {
        state.openCurrentSignalMore();
      } else {
        openBasisSheet();
      }
    });

    // Today controls
    document.getElementById("btnPrevDay")?.addEventListener("click", () => {
      if (state.targetDate) loadToday(shiftIsoDate(state.targetDate, -1));
    });
    document.getElementById("btnNextDay")?.addEventListener("click", () => {
      if (state.targetDate) loadToday(shiftIsoDate(state.targetDate, 1));
    });
    document.getElementById("btnJumpToday")?.addEventListener("click", () => {
      if (state.todayLocalDate) loadToday(state.todayLocalDate);
    });
    document.getElementById("btnSunline")?.addEventListener("click", openSunSheet);
    document.getElementById("btnOpenBasis")?.addEventListener("click", openBasisSheet);
    document.getElementById("btnTuneFocus")?.addEventListener("click", openFocusSettingsSheet);
    document.getElementById("btnOpenJournal")?.addEventListener("click", openJournalSheet);
    document.getElementById("btnOpenContext")?.addEventListener("click", openContextSheet);
    document.getElementById("btnOpenCoursesSheet")?.addEventListener("click", openCoursesSheet);
    document.getElementById("btnGoLabFromToday")?.addEventListener("click", () => { state.labSubTab = "trials"; switchTab("lab"); });

    // Sphere & Voice
    document.getElementById("sphereVoiceBtn")?.addEventListener("click", toggleCircleVoice);
    document.getElementById("btnSphereVoiceMic")?.addEventListener("click", toggleCircleVoice);
    document.getElementById("btnOpenVoiceSheet")?.addEventListener("click", openVoiceSheet);
    document.getElementById("btnToggleSphereLayers")?.addEventListener("click", (e) => {
      state.layersOn = !state.layersOn;
      state.sphere?.setCutaway(state.layersOn);
      e.currentTarget.setAttribute("aria-pressed", state.layersOn ? "true" : "false");
      renderSphereLayersPanel((state.todayData && state.todayData.sphere) || {});
      notify(state.layersOn ? "Показан состав шара за день" : "Общий вид шара");
    });

    const note = document.getElementById("quickNote");
    note?.addEventListener("input", () => {
      state.draft.note = note.value;
      const submit = document.getElementById("btnSaveObserve");
      if (submit) submit.disabled = !(state.draft.energy || state.draft.tag || state.draft.note.trim());
    });
    note?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) {
        e.preventDefault();
        document.getElementById("btnSaveObserve")?.click();
      }
    });
    document.getElementById("daylightWindow")?.addEventListener("click", openSunSheet);
    // Quick Observe energy & save (1-tap immediate save on mobile <= 740px; draft+Save on desktop)
    document.querySelectorAll("#energyPills .energy-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        const v = Number(b.dataset.energy);
        if (isMobileViewport()) {
          state.draft.energy = v;
          renderQuickObserveControls();
          const canClear = await saveQuickObservation({
            tag: "energy",
            energy: v,
            location_context: state.draft.location_context || undefined,
          });
          if (canClear) state.draft.energy = null;
          renderQuickObserveControls();
          return;
        }
        state.draft.energy = state.draft.energy === v ? null : v;
        renderQuickObserveControls();
      });
    });
    document.getElementById("btnSaveObserve")?.addEventListener("click", async () => {
      if (!(state.draft.energy || state.draft.tag || state.draft.note.trim())) return;
      const canClear = await saveQuickObservation({
        tag: state.draft.tag || (state.draft.energy ? "energy" : "work_task"),
        energy: state.draft.energy,
        note: state.draft.note,
        location_context: state.draft.location_context || undefined,
      });
      if (!canClear) return;
      state.draft = { energy: null, tag: "", note: "", location_context: "" };
      renderQuickObserveControls();
    });

    // Activity Pulse Banner
    document.getElementById("btnPulseOpen")?.addEventListener("click", () => {
      const link = (state.lastActivityPulse && state.lastActivityPulse.highlight_deep_link) || "";
      if (link) {
        handleDeepLinkNavigation({ deep_link: link }).catch(() => {});
      }
      apiPost("/api/v1/actions/activity-ack", { tab: state.activeTab }).catch(() => {});
      document.getElementById("activityPulseBanner")?.classList.add("is-hidden");
    });
    document.getElementById("btnPulseAck")?.addEventListener("click", () => {
      apiPost("/api/v1/actions/activity-ack", { event_kinds: ["radar_fetch", "radar_translate", "radar_deep_digest", "day_synthesis"] }).catch(() => {});
      document.getElementById("activityPulseBanner")?.classList.add("is-hidden");
    });

    // Lab header actions
    document.getElementById("btnNewHypothesis")?.addEventListener("click", () => openTrialDraftSheet({}));
    document.getElementById("btnLabLiveSession")?.addEventListener("click", () => { state.labSubTab = "sensor"; renderLab(); });

    // Me layer segmented switch & VLM wizard button
    document.querySelectorAll("#meLayerSegment button").forEach((b) => {
      b.addEventListener("click", () => {
        state.meLayer = b.dataset.meLayer || "health";
        state.meMedsView = "courses";
        renderMe();
      });
    });
    document.getElementById("btnOpenLabWizard")?.addEventListener("click", openVlmWizardSheet);

    // Keyboard shortcuts, focus trap inside sheet & accessibility
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && state.currentSheet) {
        closeSheet(true);
        return;
      }
      if (e.key === "Tab" && state.currentSheet) {
        const panel = document.querySelector("#sheetLayer .sheet-panel");
        if (panel) {
          const focusables = sheetFocusables(panel);
          if (focusables.length) {
            const first = focusables[0];
            const last = focusables[focusables.length - 1];
            if (e.shiftKey && (document.activeElement === first || document.activeElement === panel)) {
              e.preventDefault();
              last.focus();
            } else if (!e.shiftKey && document.activeElement === last) {
              e.preventDefault();
              first.focus();
            }
          }
        }
        return;
      }
      if (!state.currentSheet && (e.metaKey || e.ctrlKey) && /^[1-4]$/.test(e.key)) {
        e.preventDefault();
        switchTab(["today", "timeline", "lab", "me"][Number(e.key) - 1]);
      }
    });

    // Live 1s ticker for persistent SensorLab strip & active hypothesis countdowns
    if (!state.clockTicker) {
      state.clockTicker = setInterval(() => {
        if (slState.running && slState.startedAtMs) {
          const sec = Math.floor((Date.now() - slState.startedAtMs) / 1000);
          document.querySelectorAll(".mob-live-clock").forEach((node) => {
            node.textContent = formatMmSs(sec);
          });
        }
        document.querySelectorAll(".trial-due-clock[data-fire-ms]").forEach((node) => {
          const ms = Number(node.dataset.fireMs);
          if (!Number.isFinite(ms)) return;
          const rem = formatCountdownFromMs(ms);
          node.textContent = rem === "00:00"
            ? `Время шага (${node.dataset.fireClock || "сейчас"})`
            : `Таймер · ${rem}`;
        });
      }, 1000);
    }

    // Re-render responsive layouts cleanly when crossing the 740px breakpoint
    if (window.matchMedia) {
      const mql = window.matchMedia("(max-width: 740px)");
      const onBreak = () => {
        if (state.todayData) {
          renderTodayHeroSignal(state.todayData);
          renderQuickObserveControls();
          renderSphereLayersPanel(state.todayData.sphere || {});
        }
        if (state.activeTab === "timeline" && state.timelineData) renderTimeline();
        if (state.activeTab === "lab" && state.labData) renderLab();
        if (state.activeTab === "me" && state.meLoaded) renderMe();
      };
      if (typeof mql.addEventListener === "function") mql.addEventListener("change", onBreak);
      else if (typeof mql.addListener === "function") mql.addListener(onBreak);
    }
  }

  function initSSE() {
    if (typeof EventSource === "undefined") return;
    try {
      const es = new EventSource("/api/v1/stream");
      es.addEventListener("refresh", () => {
        loadToday(state.targetDate);
        if (state.activeTab === "timeline") loadTimeline();
        if (state.activeTab === "lab") loadLab();
        if (state.activeTab === "me" && state.meLoaded) loadMePreview();
      });
      state.sse = es;
    } catch (_) {
      /* ignore */
    }
  }

  function initServiceWorker() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }

  async function init() {
    placeYamirScene();
    const entry = document.getElementById("quickEntry");
    if (entry) {
      document.addEventListener("pointerdown", (event) => {
        if (entry.open && !entry.contains(event.target) && !state.currentSheet) entry.open = false;
      });
      document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape" || !entry.open || state.currentSheet) return;
        entry.open = false;
        entry.querySelector("summary")?.focus();
      });
      entry.addEventListener("focusout", (event) => {
        if (event.relatedTarget && !entry.contains(event.relatedTarget) && !state.currentSheet) entry.open = false;
      });
    }
    loadLocalLook();
    hydrateStaticIcons();
    applyLook(state.look.current, false);
    bindGlobalEvents();

    const canvas = document.getElementById("sphereCanvas");
    if (canvas && window.YamirLivingSphere && typeof window.YamirLivingSphere.mount === "function") {
      state.sphere = window.YamirLivingSphere.mount(canvas);
      state.sphere?.setTheme(document.documentElement.dataset.theme || "light");
    }

    if (hasNativeIOS()) {
      postNativeIOS({ cmd: "ready" });
    }

    await loadToday(null);
    initSSE();
    initServiceWorker();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
