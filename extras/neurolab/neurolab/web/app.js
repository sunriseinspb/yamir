(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const state = {
    catalog: null,
    fnirsHistory: [],
    eegStrip: [[], [], [], []],
    eventSource: null,
    activeTab: "studio",
    activeDigestItem: null,
    sphere: null,
    sessionSignalsCount: 0,
    sessionNotesCount: 0,
    sessionFocusWindows: 0,
    lastDspTs: null,
    activeStimulus: null,
    stimTimerId: null,
    lastBridgeSig: "",
    webAudio: {
      ctx: null,
      gain: null,
      nodes: [],
      mode: null,
      lastBreathStage: null,
    },
    stimAudio: {
      el: null,
      url: null,
      volume: 0.75,
    },
  };

  const FAVICON_OK =
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect x='2' y='2' width='28' height='28' rx='8' fill='%230f172a' stroke='%230ea5e9' stroke-width='2.5'/%3E%3Cpath d='M6 16 Q11 8 16 16 T26 16' fill='none' stroke='%2322d3ee' stroke-width='2.8' stroke-linecap='round'/%3E%3C/svg%3E";
  const FAVICON_WARN =
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect x='2' y='2' width='28' height='28' rx='8' fill='%23290e10' stroke='%23ef4444' stroke-width='2.5'/%3E%3Ccircle cx='16' cy='16' r='6' fill='%23ef4444'/%3E%3C/svg%3E";

  function applyTheme(theme) {
    const t = theme === "dark" ? "dark" : "light";
    document.documentElement.dataset.theme = t;
    localStorage.setItem("neurolab_theme", t);
    $("btnTheme").textContent = t === "dark" ? "Светлая тема" : "Тёмная тема";
    if (state.sphere) state.sphere.setTheme(t);
  }

  function themeCssVar(name, fallback) {
    const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return val || fallback;
  }

  function currentLang() { const i = window.NeuroLabI18n || window.YamirI18n; const r = (i && typeof i.getLocale === "function" && i.getLocale()) || new URLSearchParams(location.search).get("lang") || document.documentElement.lang || "ru"; return String(r).toLowerCase().startsWith("en") ? "en" : "ru"; }
  async function api(path, options = {}) { const lang = currentLang(); const url = path.startsWith("/api/") && !path.includes("lang=") ? `${path}${path.includes("?") ? "&" : "?"}lang=${lang}` : path; const resp = await fetch(url, { ...options, headers: { "Content-Type": "application/json", "Accept-Language": lang, ...(options.headers || {}) } });
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabName);
    });
    document.querySelectorAll(".tab-view").forEach((view) => {
      view.hidden = view.id !== `tab-${tabName}`;
    });
  }

  function fmtDuration(sec) {
    const total = Math.max(0, Math.floor(sec || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
  }

  function renderPromptChips(prompts) {
    const box = $("promptChips");
    box.replaceChildren();
    (prompts || []).forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "prompt-chip";
      const src = document.createElement("small");
      src.textContent = item.source || "Вопрос";
      const txt = document.createElement("span");
      txt.textContent = item.text || ""; if (String(item.id || "").startsWith("note_")) txt.setAttribute("data-user-text", "1");
      btn.appendChild(src);
      btn.appendChild(txt);
      btn.addEventListener("click", () => {
        $("promptText").value = item.text || "";
      });
      box.appendChild(btn);
    });
  }

  function openDigestModal(item) {
    state.activeDigestItem = item;
    const d = item.digest_ru || {};
    $("digestBadge").className = `badge ${item.evidence_tier === "proven" ? "ok" : "violet"}`;
    $("digestBadge").textContent = item.evidence_badge || item.evidence_tier || "";
    $("digestTitle").textContent = item.title_ru || item.paper_title || "";
    $("digestMeta").textContent = `${item.paper_title || ""} · ${item.authors_year || ""} (${item.venue || ""})`;

    $("digestWhat").textContent = d.what_they_did || item.summary_ru || "—";
    $("digestNumbers").textContent = d.key_numbers || "См. первоисточник на PubMed.";
    $("digestWhy").textContent = d.why_it_matters || item.summary_ru || "—";

    const stepsUl = $("digestSteps");
    stepsUl.replaceChildren();
    const steps = Array.isArray(d.self_test_steps) && d.self_test_steps.length > 0
      ? d.self_test_steps
      : [item.n_of_1_idea || "Запусти соответствующий шаблон в Пульте."];
    steps.forEach((st) => {
      const li = document.createElement("li");
      li.textContent = st;
      stepsUl.appendChild(li);
    });

    $("digestLimits").textContent = d.limits || item.caveat_ru || "—";
    $("digestExternalLink").href = item.url || "#";
    $("digestDialog").showModal();
  }

  function applyRadarItemToStudio(item) {
    if (item.template_id) {
      $("templateSelect").value = item.template_id;
      syncTemplateUi();
    }
    if (item.suggested_prompt) {
      $("promptText").value = item.suggested_prompt;
    }
    switchTab("studio");
  }

  function renderRadarCard(item) {
    const card = document.createElement("article");
    card.className = "card radar-card";

    const top = document.createElement("div");
    top.className = "radar-card-top";
    const cat = document.createElement("span");
    cat.className = "badge cyan";
    cat.textContent = item.category || "Наука";
    const ev = document.createElement("span");
    ev.className = `badge ${item.evidence_tier === "proven" ? "ok" : "violet"}`;
    ev.textContent = item.evidence_badge || item.evidence_tier;
    top.appendChild(cat);
    top.appendChild(ev);

    const h4 = document.createElement("h4");
    h4.textContent = item.title_ru || "";

    const meta = document.createElement("div");
    meta.className = "radar-meta";
    meta.textContent = `${item.authors_year || ""} · ${item.venue || ""}`;

    const sum = document.createElement("p");
    sum.className = "muted small";
    sum.textContent = item.summary_ru || "";

    const box = document.createElement("div");
    box.className = "radar-box";
    const boxLbl = document.createElement("strong");
    boxLbl.textContent = "Проба на себе (N-of-1)";
    const boxTxt = document.createElement("span");
    boxTxt.textContent = item.n_of_1_idea || "";
    box.appendChild(boxLbl);
    box.appendChild(boxTxt);

    const cav = document.createElement("div");
    cav.className = "radar-meta";
    cav.textContent = `Ограничение: ${item.caveat_ru || "—"}`;

    const actions = document.createElement("div");
    actions.className = "radar-actions";

    const leftBtns = document.createElement("div");
    leftBtns.className = "radar-actions-left";

    const readBtn = document.createElement("button");
    readBtn.type = "button";
    readBtn.className = "btn btn-secondary btn-sm";
    readBtn.textContent = "Читать выжимку";
    readBtn.addEventListener("click", () => openDigestModal(item));

    const link = document.createElement("a");
    link.className = "btn btn-ghost btn-sm";
    link.href = item.url || "#";
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "PubMed ↗";

    leftBtns.appendChild(readBtn);
    leftBtns.appendChild(link);

    const takeBtn = document.createElement("button");
    takeBtn.type = "button";
    takeBtn.className = "btn btn-primary btn-sm";
    takeBtn.textContent = "В эксперимент";
    takeBtn.addEventListener("click", () => applyRadarItemToStudio(item));

    actions.appendChild(leftBtns);
    actions.appendChild(takeBtn);

    card.appendChild(top);
    card.appendChild(h4);
    card.appendChild(meta);
    card.appendChild(sum);
    card.appendChild(box);
    card.appendChild(cav);
    card.appendChild(actions);
    return card;
  }

  function renderRadar(digest) {
    const errBox = $("radarErrorBox");
    if (!digest || !Array.isArray(digest.items) || digest.items.length === 0) {
      errBox.hidden = false;
      $("radarErrorText").textContent =
        "Выпуск радара не загрузился от сервера (возможно, запущена старая копия сервера в памяти). Нажми «NeuroLab Studio» в Dock или перезапусти сервер.";
      $("radarCount").textContent = "0";
      return;
    }
    errBox.hidden = true;
    $("radarIssueMeta").textContent = `Выпуск #${digest.issue_number || 1} · ${digest.date || ""}`;
    $("radarTitle").textContent = digest.title || "Научный радар Ямира";
    $("radarSubtitle").textContent = digest.subtitle || "";

    const items = digest.items;
    $("radarCount").textContent = String(items.length);

    const provenGrid = $("radarProvenGrid");
    const pilotGrid = $("radarPilotGrid");
    provenGrid.replaceChildren();
    pilotGrid.replaceChildren();

    items.forEach((item) => {
      const card = renderRadarCard(item);
      if (item.evidence_tier === "proven") provenGrid.appendChild(card);
      else pilotGrid.appendChild(card);
    });
  }

  async function viewSessionReport(sid, buildIfMissing) {
    $("sessionViewerTitle").textContent = `Отчёт · ${sid}`;
    $("sessionViewerPre").removeAttribute("data-user-text"); $("sessionViewerPre").textContent = "Загружаю...";
    try {
      if (buildIfMissing) {
        const built = await api(`/api/report/${encodeURIComponent(sid)}/build`, {
          method: "POST",
          body: "{}",
        });
        if (built.report_markdown) $("sessionViewerPre").setAttribute("data-user-text", "1"); $("sessionViewerPre").textContent = built.report_markdown || "Пусто";
      } else {
        const resp = await fetch(`/api/report/${encodeURIComponent(sid)}`);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        $("sessionViewerPre").setAttribute("data-user-text", "1"); $("sessionViewerPre").textContent = await resp.text();
      }
    } catch (e) {
      $("sessionViewerPre").removeAttribute("data-user-text"); $("sessionViewerPre").textContent = `Не удалось загрузить отчёт: ${e.message}`;
    }
  }

  function renderInsights(insights) {
    if (!insights) return;
    $("insightsEvidence").textContent = insights.evidence || "C0";
    const fill = (id, arr) => {
      const ul = $(id);
      ul.replaceChildren();
      const list = arr && arr.length > 0 ? arr : ["Пока мало данных для вывода."];
      list.forEach((txt) => {
        const li = document.createElement("li");
        li.textContent = txt;
        ul.appendChild(li);
      });
    };
    fill("insightsPos", insights.positives);
    fill("insightsNeg", insights.negatives);
    fill("insightsWatch", insights.watch_next);

    const lim = insights.engine_limits || {};
    $("limitMaxFocus").textContent =
      typeof lim.best_focus_streak_min === "number" && lim.best_focus_streak_min > 0
        ? `${lim.best_focus_streak_min.toFixed(1)} мин`
        : "—";
    $("limitMaxOverload").textContent =
      typeof lim.max_overload_streak_min === "number" && lim.max_overload_streak_min > 0
        ? `${lim.max_overload_streak_min.toFixed(1)} мин`
        : "—";

    const effBox = $("limitTagEffects");
    effBox.replaceChildren();
    const effs = Array.isArray(lim.recent_tag_effects) ? lim.recent_tag_effects : [];
    if (effs.length === 0) {
      effBox.textContent = "Пока нет размеченных переходов до → после";
    } else {
      effs.slice().reverse().forEach((e) => {
        const line = document.createElement("div");
        const sign = e.delta_eng >= 0 ? "+" : "";
        const extra = e.note ? ` (${e.note})` : "";
        if (e.note) line.setAttribute("data-user-text", "1"); line.textContent = `#${e.tag}${extra} [${e.window_label}]: ENG ${e.before_eng.toFixed(2)} → ${e.after_eng.toFixed(2)} (${sign}${e.delta_eng.toFixed(2)})`;
        effBox.appendChild(line);
      });
    }
  }

  function renderBridgeStatus(bridge) {
    if (!bridge) return;
    const sig = JSON.stringify({
      state: bridge.state,
      queued_count: bridge.queued_count,
      queued_sessions: bridge.queued_sessions,
      token_configured: bridge.token_configured,
      ca_cert_present: bridge.ca_cert_present,
      last_result: bridge.last_result || null,
    });
    if (sig === state.lastBridgeSig) return;
    state.lastBridgeSig = sig;

    const st = bridge.state || "unknown";
    const qCount = Number(bridge.queued_count || 0);
    const qList = Array.isArray(bridge.queued_sessions) ? bridge.queued_sessions : [];
    const last = bridge.last_result || null;

    const topChip = $("bridgeTopChip");
    const topVal = $("bridgeTopVal");
    const badge = $("bridgeBadge");
    const textEl = $("bridgeStatusText");

    if (topChip) topChip.dataset.state = st;

    if (st === "disabled") {
      const label = currentLang() === "en" ? "Local only" : "Только локально";
      for (const item of [topVal, badge, textEl]) if (item) item.textContent = label;
    } else if (st === "no_token") {
      if (topVal) topVal.textContent = qCount > 0 ? `нет токена (${qCount})` : "нет токена";
      if (badge) {
        badge.className = "badge warn";
        badge.textContent = qCount > 0 ? `Очередь: ${qCount} · нужен токен` : "Токен не задан";
      }
      if (textEl) {
        const queuedInfo = qCount > 0 ? ` В локальной очереди ждут: ${qList.join(", ")}.` : "";
        textEl.textContent =
          `Для отправки нужен токен — сессии сохраняются локально и ждут отправки в YAMIR Hub.${queuedInfo}`;
      }
    } else if (st === "pending") {
      if (topVal) topVal.textContent = `очередь: ${qCount}`;
      if (badge) {
        badge.className = "badge warn";
        badge.textContent = `В очереди: ${qCount}`;
      }
      if (textEl) {
        const errHint = last?.last_error ? ` Последняя попытка: ${last.last_error}.` : "";
        textEl.textContent =
          `Ожидают отправки в YAMIR Hub (${qList.join(", ")}).${errHint} Нажми «Отправить очередь», когда YAMIR Hub на связи.`;
      }
    } else if (st === "ready") {
      if (topVal) topVal.textContent = "ОК";
      if (badge) {
        badge.className = "badge ok";
        badge.textContent = "Синхронизировано";
      }
      if (textEl) {
        const sentNote = last && last.sent > 0 ? ` Последняя отправка: ${last.sent} сесс. (OK).` : "";
        textEl.textContent =
          `Очередь пуста, токен и CA-сертификат готовы — завершённые сессии Muse автоматически уходят в YAMIR Hub.${sentNote}`;
      }
    } else {
      if (topVal) topVal.textContent = "ошибка";
      if (badge) {
        badge.className = "badge bad";
        badge.textContent = "URL запрещён";
      }
      if (textEl) {
        textEl.textContent = `Недопустимый адрес назначения моста: ${bridge.target_url || "—"}.`;
      }
    }
  }

  function renderSessions(sessions) {
    const list = $("sessionsList");
    list.replaceChildren();
    $("sessionsTabCount").textContent = String((sessions || []).length);
    $("sessionsCountHint").textContent = `Сессий: ${(sessions || []).length}`;

    if (!sessions || sessions.length === 0) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "Сохранённых сессий пока нет.";
      list.appendChild(p);
      return;
    }

    sessions.forEach((s) => {
      const row = document.createElement("div");
      row.className = "session-item";

      const info = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = `${s.session_id}`;
      const sub = document.createElement("span");
      const mins = Math.round((s.duration_sec || 0) / 60);
      sub.textContent = `${s.template_id || "—"} · ${mins} мин · чисто ${s.clean_pct || 0}% · ${s.status || ""}`;
      info.appendChild(title);
      info.appendChild(sub);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-ghost btn-sm";
      btn.textContent = s.has_report ? "Открыть отчёт" : "Собрать отчёт";
      btn.addEventListener("click", () => viewSessionReport(s.session_id, !s.has_report));

      row.appendChild(info);
      row.appendChild(btn);
      list.appendChild(row);
    });
  }

  function syncTemplateUi() {
    const tplId = $("templateSelect").value;
    const tpl = (state.catalog?.templates || []).find((t) => t.id === tplId);
    $("templateDesc").textContent = tpl ? tpl.description : "";
  }

  function syncStimulusUi() {
    const pid = $("stimSelect").value;
    const proto = (state.catalog?.stimulus_protocols || []).find((p) => p.id === pid);
    $("stimDesc").textContent = proto ? proto.description : "";
    $("stimCustomBox").hidden = pid !== "custom_media";
    const isTrack = proto?.audio_kind === "audio_track";
    const bar = $("stimTrackControls");
    if (bar) bar.hidden = !isTrack;
    if (isTrack && $("stimTrackLoop")) {
      $("stimTrackLoop").checked = Boolean(proto.loop);
    }
  }

  function stopStimTrackAudio() {
    const sa = state.stimAudio;
    if (sa.el) {
      try {
        sa.el.pause();
        sa.el.currentTime = 0;
      } catch (_) {}
    }
    sa.url = null;
  }

  function startStimTrackAudio(stim) {
    stopStimWebAudio();
    if (!$("stimAudioToggle").checked) return;
    const url = stim?.audio_url || stim?.media_url;
    if (!url) return;
    const sa = state.stimAudio;
    if (!sa.el) {
      sa.el = new Audio();
      sa.el.preload = "auto";
    }
    const vol = Math.max(0.05, Math.min(1.0, Number($("stimTrackVol")?.value || 75) / 100));
    sa.volume = vol;
    const wantLoop = $("stimTrackLoop") ? Boolean($("stimTrackLoop").checked) : Boolean(stim.loop);
    if (sa.url !== url) {
      sa.el.src = url;
      sa.url = url;
    }
    sa.el.loop = wantLoop;
    sa.el.volume = vol;
    sa.el.currentTime = 0;
    const p = sa.el.play();
    if (p && typeof p.catch === "function") {
      p.catch(() => {
        if ($("stimPhaseText")) {
          $("stimPhaseText").textContent = "Нажми «Звук пробы» или проверь автовоспроизведение браузера";
        }
      });
    }
  }

  function stopStimWebAudio() {
    const wa = state.webAudio;
    if (wa.gain && wa.ctx) {
      try {
        wa.gain.gain.setTargetAtTime(0.0001, wa.ctx.currentTime, 0.25);
      } catch (_) {}
    }
    setTimeout(() => {
      wa.nodes.forEach((n) => {
        try { if (typeof n.stop === "function") n.stop(); } catch (_) {}
        try { n.disconnect(); } catch (_) {}
      });
      wa.nodes = [];
      wa.mode = null;
      wa.lastBreathStage = null;
    }, 350);
    if (state.sphere) state.sphere.setBreathAmp(0);
  }

  function ensureWebAudioCtx() {
    if (!state.webAudio.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      state.webAudio.ctx = new AC();
    }
    if (state.webAudio.ctx.state === "suspended") {
      state.webAudio.ctx.resume().catch(() => {});
    }
    return state.webAudio.ctx;
  }

  function startPinkAmbientWebAudio() {
    stopStimWebAudio();
    if (!$("stimAudioToggle").checked) return;
    const ctx = ensureWebAudioCtx();
    if (!ctx) return;

    const bufferSize = ctx.sampleRate * 4;
    const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
    const output = buffer.getChannelData(0);
    let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
    for (let i = 0; i < bufferSize; i++) {
      const white = Math.random() * 2 - 1;
      b0 = 0.99886 * b0 + white * 0.0555179;
      b1 = 0.99332 * b1 + white * 0.0750759;
      b2 = 0.96900 * b2 + white * 0.1538520;
      b3 = 0.86650 * b3 + white * 0.3104856;
      b4 = 0.55000 * b4 + white * 0.5329522;
      b5 = -0.7616 * b5 - white * 0.0168980;
      output[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.06;
      b6 = white * 0.115926;
    }

    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.loop = true;

    const filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.value = 460;

    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.0001, ctx.currentTime);
    gain.gain.setTargetAtTime(0.08, ctx.currentTime, 0.8);

    src.connect(filter);
    filter.connect(gain);
    gain.connect(ctx.destination);
    src.start();

    state.webAudio.gain = gain;
    state.webAudio.nodes = [src, filter, gain];
    state.webAudio.mode = "pink_ambient";
  }

  function playBreathCueTone(freqHz) {
    if (!$("stimAudioToggle").checked) return;
    const ctx = ensureWebAudioCtx();
    if (!ctx) return;
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = freqHz;
    g.gain.setValueAtTime(0.0001, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.045, ctx.currentTime + 0.08);
    g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.75);
    osc.connect(g);
    g.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.8);
  }

  function updateStimulusUi(stim) {
    const prevActive = Boolean(state.activeStimulus && state.activeStimulus.active);
    state.activeStimulus = stim && stim.active ? stim : null;
    const active = Boolean(state.activeStimulus);

    $("btnStimStart").hidden = active;
    $("btnStimStop").hidden = !active;
    $("stimLiveBox").hidden = !active;
    $("stimStatusBadge").textContent = active ? "Идёт проба" : "Готово";
    $("stimStatusBadge").className = `badge ${active ? "ok" : "cyan"}`;

    if (active && !prevActive) {
      if (stim.audio_kind === "audio_track") {
        startStimTrackAudio(stim);
      } else if (stim.audio_kind === "pink_ambient") {
        stopStimTrackAudio();
        startPinkAmbientWebAudio();
      } else {
        stopStimTrackAudio();
        stopStimWebAudio();
      }
      if (!state.stimTimerId) {
        state.stimTimerId = setInterval(tickStimulusAnimation, 150);
      }
    } else if (!active && prevActive) {
      stopStimTrackAudio();
      stopStimWebAudio();
      if (state.stimTimerId) {
        clearInterval(state.stimTimerId);
        state.stimTimerId = null;
      }
    }
    if (active) tickStimulusAnimation();
  }

  function tickStimulusAnimation() {
    const stim = state.activeStimulus;
    if (!stim) return;
    const startedMs = Date.parse(stim.started_at_utc || "");
    const elapsed = Number.isFinite(startedMs)
      ? Math.max(0, (Date.now() - startedMs) / 1000)
      : Number(stim.elapsed_sec || 0);
    const rem = Math.max(0, Number(stim.duration_sec || 0) - elapsed);
    $("stimTimerText").textContent = `Осталось ${fmtDuration(rem)} · ${stim.title || ""}`;

    if (stim.breath_pattern) {
      const bp = stim.breath_pattern;
      const t1 = Number(bp.inhale1_sec || 2.5);
      const t2 = Math.max(0, Number(bp.inhale2_sec ?? 1.5));
      const t3 = Number(bp.exhale_sec || 6.0);
      const cycle = t1 + t2 + t3;
      const pos = elapsed % cycle;
      let stage = "inhale1";
      let scale = 0.85;
      let label = "Вдох носом...";
      if (pos < t1) {
        stage = "inhale1";
        const frac = pos / t1;
        scale = 0.82 + frac * (t2 > 0 ? 0.25 : 0.38);
        label = t2 > 0 ? "Глубокий вдох носом..." : "Плавный вдох носом (4 с)...";
      } else if (t2 > 0 && pos < t1 + t2) {
        stage = "inhale2";
        const frac = (pos - t1) / t2;
        scale = 1.07 + frac * 0.14;
        label = "Короткий довдох...";
      } else {
        stage = "exhale";
        const frac = (pos - t1 - t2) / t3;
        scale = 1.21 - frac * 0.39;
        label = t2 > 0 ? "Длинный мягкий выдох..." : "Длинный мягкий выдох (6 с)...";
      }
      $("breathRing").dataset.scale = String(Math.max(80, Math.min(125, Math.round(scale * 100))));
      $("stimPhaseText").textContent = label;
      if (state.sphere) state.sphere.setBreathAmp((scale - 1.0) * 0.35);
      if (stim.audio_kind !== "audio_track" && state.webAudio.lastBreathStage !== stage) {
        state.webAudio.lastBreathStage = stage;
        playBreathCueTone(stage === "exhale" ? 396 : stage === "inhale2" ? 528 : 432);
      }
    } else {
      const pulse = stim.audio_kind === "audio_track" ? 1.0 + Math.sin(elapsed * 1.1) * 0.06 : 1.0;
      $("breathRing").dataset.scale = String(Math.max(80, Math.min(125, Math.round(pulse * 100))));
      $("stimPhaseText").textContent =
        stim.audio_kind === "audio_track"
          ? "Играет локальный аудио-протокол · метка поставлена"
          : stim.audio_kind === "pink_ambient"
            ? "Закрой глаза и слушай фон"
            : "Проба активна — метка поставлена";
      if (state.sphere) state.sphere.setBreathAmp(Math.sin(elapsed * 0.9) * 0.03);
    }
  }

  function updateLivingSphere(snap) {
    if (!state.sphere) return;
    const dsp = snap?.dsp;
    const sess = snap?.session;
    const events = snap?.events || [];

    if (dsp && dsp.ts && dsp.ts !== state.lastDspTs) {
      state.lastDspTs = dsp.ts;
      if (dsp.state_kind === "focus") state.sessionFocusWindows += 1;
      if (dsp.state_kind === "overload") state.sessionSignalsCount += 1;
    }

    const todayBaseMinutes = Math.round(Number(state.catalog?.personal_insights?.total_minutes || 0));
    const curCleanMins = sess ? Math.round((Number(sess.elapsed_sec || 0) * (Number(sess.clean_pct || 0) / 100)) / 60) : 0;
    const sensorsCount = todayBaseMinutes + curCleanMins;

    const noteEvents = events.filter((e) => e.kind === "tag" || e.kind === "stimulus_start").length;
    const contextCount = Math.round(state.sessionFocusWindows / 20) + (state.activeStimulus ? 4 : 0) + (state.catalog?.personal_insights?.session_count || 0) * 2;
    const signalsCount = Math.round(state.sessionSignalsCount / 20) + (snap?.alerts?.length || 0) * 3;
    const notesCount = state.sessionNotesCount + noteEvents;

    $("legSensors").textContent = `Датчики: ${sensorsCount}`;
    $("legNotes").textContent = `Метки: ${notesCount}`;
    $("legContext").textContent = `Фокус: ${contextCount}`;
    $("legSignals").textContent = `Сигналы: ${signalsCount}`;

    state.sphere.setCounts({
      sensors: sensorsCount,
      notes: notesCount,
      context: contextCount,
      signals: signalsCount,
    });
    state.sphere.setState(dsp?.state_kind || (snap?.running ? "neutral" : "buffering"));
  }

  function syncConnectorUi() {
    const isSim = $("connectorSelect").value === "synthetic";
    $("simModeBox").hidden = !isSim;
  }

  function pushSmoothEeg(waveforms) {
    if (!waveforms || waveforms.length < 4) return;
    const STRIP_LEN = 240;
    const APPEND_PTS = 16; // newest ~0.25s slice at 64 Hz decimated
    for (let ch = 0; ch < 4; ch++) {
      const src = waveforms[ch];
      if (!src || src.length === 0) continue;
      const tail = src.slice(-APPEND_PTS);
      // Light 3-point moving average + soft tanh compression so spikes never flash aggressively
      for (let i = 0; i < tail.length; i++) {
        const prev = i > 0 ? tail[i - 1] : tail[i];
        const next = i < tail.length - 1 ? tail[i + 1] : tail[i];
        const smoothed = (prev + 2 * tail[i] + next) / 4;
        const compressed = Math.tanh(smoothed / 75) * 75;
        state.eegStrip[ch].push(compressed);
      }
      if (state.eegStrip[ch].length > STRIP_LEN) {
        state.eegStrip[ch].splice(0, state.eegStrip[ch].length - STRIP_LEN);
      }
    }
  }

  function drawEeg(waveforms) {
    if (waveforms === null) {
      state.eegStrip = [[], [], [], []];
    } else if (waveforms) {
      pushSmoothEeg(waveforms);
    }

    const canvas = $("eegCanvas");
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const names = ["TP9", "AF7", "AF8", "TP10"];
    const isDark = document.documentElement.dataset.theme === "dark";
    const colors = isDark
      ? ["#22d3ee", "#a78bfa", "#34d399", "#fbbf24"]
      : ["#0284c7", "#7c3aed", "#059669", "#d97706"];
    const rowH = h / 4;

    ctx.strokeStyle = themeCssVar("--canvas-grid", "#e2e8f0");
    ctx.lineWidth = 1;
    for (let x = w / 8; x < w; x += w / 8) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }

    ctx.lineWidth = 1.85;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.font = "11px -apple-system, sans-serif";

    for (let ch = 0; ch < 4; ch++) {
      const midY = rowH * ch + rowH / 2;
      ctx.strokeStyle = themeCssVar("--canvas-mid", "#cbd5e1");
      ctx.beginPath();
      ctx.moveTo(0, midY);
      ctx.lineTo(w, midY);
      ctx.stroke();

      ctx.fillStyle = themeCssVar("--muted", "#5a667a");
      ctx.fillText(names[ch], 8, rowH * ch + 14);

      const pts = state.eegStrip[ch];
      if (!pts || pts.length < 2) continue;

      ctx.strokeStyle = colors[ch];
      ctx.beginPath();
      const maxSlots = 240;
      const offsetSlots = maxSlots - pts.length;
      for (let i = 0; i < pts.length; i++) {
        const x = ((offsetSlots + i) / (maxSlots - 1)) * w;
        const y = midY - (pts[i] / 80) * (rowH * 0.4);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
    }
  }

  function drawFnirs(val) {
    if (typeof val === "number" && Number.isFinite(val)) {
      state.fnirsHistory.push(val);
      if (state.fnirsHistory.length > 120) state.fnirsHistory.shift();
      $("fnirsVal").textContent = `${val >= 0 ? "+" : ""}${val.toFixed(2)}`;
    } else {
      $("fnirsVal").textContent = "—";
    }

    const canvas = $("fnirsCanvas");
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const mid = h / 2;
    ctx.strokeStyle = themeCssVar("--canvas-mid", "#cbd5e1");
    ctx.beginPath();
    ctx.moveTo(0, mid);
    ctx.lineTo(w, mid);
    ctx.stroke();

    const arr = state.fnirsHistory;
    if (arr.length < 2) return;

    const lineColor = themeCssVar("--primary", "#0284c7");
    ctx.strokeStyle = lineColor;
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let i = 0; i < arr.length; i++) {
      const x = (i / Math.max(1, arr.length - 1)) * w;
      const clamped = Math.max(-4, Math.min(4, arr[i]));
      const y = mid - (clamped / 4) * (h * 0.42);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    ctx.lineTo(w, mid);
    ctx.lineTo(0, mid);
    ctx.closePath();
    const isDark = document.documentElement.dataset.theme === "dark";
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, isDark ? "rgba(34, 211, 238, 0.22)" : "rgba(2, 132, 199, 0.16)");
    grad.addColorStop(1, "rgba(2, 132, 199, 0.01)");
    ctx.fillStyle = grad;
    ctx.fill();
  }

  function updateSnapshot(snap) {
    if (!snap) return;

    const running = Boolean(snap.running);
    $("btnStart").hidden = running;
    $("btnStop").hidden = !running;
    $("btnReconnect").disabled = !running;
    $("btnCalStart").disabled = !running;
    $("brandDot").classList.toggle("recording", running);

    const conn = snap.connector || {};
    const pill = $("connPill");
    pill.classList.remove("ok", "warn", "err");
    if (conn.state === "connected") pill.classList.add("ok");
    else if (conn.state === "reconnecting" || conn.state === "connecting") pill.classList.add("warn");
    else if (conn.state === "disconnected" || conn.state === "error") pill.classList.add("err");
    $("connText").textContent = running ? `${conn.device_name} (${conn.state})` : "Ожидание";

    $("batteryPct").textContent = conn.battery_pct != null ? `${Math.round(conn.battery_pct)}%` : "—";

    const sess = snap.session;
    $("cleanPct").textContent = sess ? `${sess.clean_pct}%` : "—";
    $("segmentTimer").textContent = sess ? `S${sess.segment_index} · ${fmtDuration(sess.elapsed_sec)}` : "00:00";

    const hasBleDrop = running && (conn.state === "disconnected" || conn.state === "error");
    const alerts = snap.alerts || [];
    const dsp = snap.dsp;
    const contactBad = Boolean(running && dsp && dsp.ready && !dsp.contact_ok);

    if (hasBleDrop) {
      document.title = "⚠ Muse отключён · NeuroLab";
      $("favicon").href = FAVICON_WARN;
      $("alertBanner").hidden = false;
      $("alertTitle").textContent = "Связь потеряна:";
      $("alertMsg").textContent = conn.error || "Проверь ободок и Bluetooth";
    } else if (alerts.length > 0 && alerts[alerts.length - 1].level === "error") {
      document.title = "⚠ Проверь NeuroLab";
      $("favicon").href = FAVICON_WARN;
      $("alertBanner").hidden = false;
      $("alertTitle").textContent = alerts[alerts.length - 1].title;
      $("alertMsg").textContent = alerts[alerts.length - 1].message;
    } else if (contactBad) {
      document.title = "⚠ Поправь электроды · NeuroLab";
      $("favicon").href = FAVICON_WARN;
      $("alertBanner").hidden = true;
    } else {
      document.title = running ? "● Запись · NeuroLab Studio" : "NeuroLab Studio · Ямир";
      $("favicon").href = FAVICON_OK;
      $("alertBanner").hidden = true;
    }

    if (dsp) {
      const eq = dsp.electrode_quality || {};
      document.querySelectorAll("#electrodesStrip .elec").forEach((el) => {
        const ch = el.dataset.ch;
        const info = eq[ch];
        el.classList.remove("ok", "bad");
        if (info) el.classList.add(info.ok ? "ok" : "bad");
      });

      const cBadge = $("contactBadge");
      cBadge.className = `badge ${dsp.contact_ok ? "ok" : "bad"}`;
      cBadge.textContent = dsp.contact_ok ? "Контакт: OK" : "Контакт: Поправь";

      const sBadge = $("stillBadge");
      sBadge.className = `badge ${dsp.stillness_ok ? "ok" : "bad"}`;
      sBadge.textContent = dsp.stillness_ok ? "Неподвижно" : "Движение / ЭМГ";

      let hasZ = false;
      document.querySelectorAll("#bandsList .band-row").forEach((row) => {
        const b = row.dataset.band;
        const val = dsp.bands?.[b] || 0;
        const z = dsp.z_scores?.[b];
        row.querySelector(".band-bar").dataset.pct = String(Math.max(0, Math.min(100, Math.round(val * 100))));
        if (typeof z === "number") {
          hasZ = true;
          row.querySelector(".band-val").textContent = `${Math.round(val * 100)}% (${z >= 0 ? "+" : ""}${z.toFixed(1)}z)`;
        } else {
          row.querySelector(".band-val").textContent = `${Math.round(val * 100)}%`;
        }
      });
      $("zScoreHint").textContent = hasZ ? "Относительно личной базы (z-score)" : "Без калибровки (сырые доли)";
      $("relaxIdx").textContent = dsp.relax_index != null ? dsp.relax_index.toFixed(2) : "—";
      $("fatigueIdx").textContent = dsp.fatigue_index != null ? dsp.fatigue_index.toFixed(2) : "—";

      const banner = $("stateBanner");
      banner.dataset.kind = dsp.state_kind || "neutral";
      $("stateLabel").textContent = dsp.state_label || "—";
      $("stateReason").textContent = dsp.state_reason || "";
      $("engagementVal").textContent = dsp.engagement_index != null ? dsp.engagement_index.toFixed(2) : "—";

      drawEeg(dsp.waveforms);
      drawFnirs(dsp.fnirs_load);
    } else if (!running) {
      $("stateBanner").dataset.kind = "buffering";
      $("stateLabel").textContent = "Ожидание запуска";
      $("stateReason").textContent = "Подключи Muse S Athena или симулятор, чтобы увидеть живую расшифровку.";
      $("engagementVal").textContent = "—";
      drawEeg(null);
      drawFnirs(null);
    }

    const cal = snap.calibration || {};
    $("btnCalSkip").hidden = !(cal.phase === "eyes_open" || cal.phase === "eyes_closed");
    const hasTodayBase = Boolean(state.catalog?.today_baseline_available);
    $("btnReuseToday").hidden = !(running && hasTodayBase && cal.phase === "idle");
    if (cal.phase === "eyes_open") {
      $("calStatusText").textContent = `Шаг 1/2: Смотри спокойно перед собой с открытыми глазами — осталось ${cal.remaining_sec} с (чистых окон: ${cal.open_samples})`;
    } else if (cal.phase === "eyes_closed") {
      $("calStatusText").textContent = `Шаг 2/2: Закрой глаза и расслабься — осталось ${cal.remaining_sec} с (чистых окон: ${cal.closed_samples})`;
    } else if (cal.phase === "done" && cal.baseline) {
      const b = cal.baseline;
      const berger = b.berger_effect_detected ? "Эффект Бергера подтверждён" : "Эффект Бергера слабо выражен";
      $("calStatusText").textContent = `Калибровка готова: ${berger} (Alpha откр. ${(b.alpha_open_mean * 100).toFixed(1)}% → закр. ${(b.alpha_closed_mean * 100).toFixed(1)}%)`;
    }

    const rp = snap.rule_progress;
    if (rp) {
      $("ruleModeBadge").textContent = rp.active_rule === "dmn_incubation" ? "DMN · Инкубация" : "Тихий офисный контроль";
      $("ruleModeBadge").className = `badge ${rp.condition_met ? "violet" : ""}`;
      $("ruleTriggersCount").textContent = `Срабатываний: ${rp.triggers_count}`;
      if (rp.active_rule === "dmn_incubation") {
        $("ruleProgressWrap").hidden = false;
        $("ruleProgressFill").dataset.pct = String(Math.max(0, Math.min(100, Math.round(Number(rp.progress_pct) || 0))));
        $("ruleProgressLabel").textContent = `${rp.dwell_elapsed_sec} / ${rp.dwell_required_sec} с (${rp.gate_reason})`;
        $("ruleDesc").textContent = `Relax index: ${rp.metric_value} · порог: ${rp.threshold} · пауза после подачи: ${rp.cooldown_remaining_sec} с`;
      } else {
        $("ruleProgressWrap").hidden = true;
        $("ruleProgressLabel").textContent = "Алерты только при обрыве связи";
        $("ruleDesc").textContent = `Средний Fatigue Index (чистые окна): ${rp.metric_value}`;
      }
    }

    const tts = snap.tts || {};
    const ttsBadge = $("ttsStatusBadge");
    const statusMap = {
      idle: "Не задан",
      rendering: "Пре-рендер голоса...",
      ready: `Готово (${tts.provider_used || ""})`,
      error: "Ошибка озвучки",
    };
    ttsBadge.textContent = statusMap[tts.status] || tts.status;
    ttsBadge.className = `badge ${tts.status === "ready" ? "ok" : tts.status === "error" ? "bad" : ""}`;

    const events = snap.events || [];
    const ul = $("eventLog");
    ul.replaceChildren();
    events.slice().reverse().forEach((ev) => {
      const li = document.createElement("li");
      const timePart = ev.ts ? ev.ts.slice(11, 19) + " · " : "";
      if (ev.kind === "tag") li.setAttribute("data-user-text", "1"); li.textContent = `${timePart}${ev.action || ev.kind || "event"} — ${ev.reason || ""}`;
      ul.appendChild(li);
    });

    if (snap.guide?.mode && $("guideModeSelect").value !== snap.guide.mode) {
      $("guideModeSelect").value = snap.guide.mode;
    }
    updateStimulusUi(snap.stimulus);
    if (snap.hub_bridge) renderBridgeStatus(snap.hub_bridge);
    updateLivingSphere(snap);
  }

  function connectSse() {
    if (state.eventSource) state.eventSource.close();
    const es = new EventSource(`/api/stream?lang=${currentLang()}`);
    es.onmessage = (evt) => {
      try {
        updateSnapshot(JSON.parse(evt.data));
      } catch (_) {}
    };
    state.eventSource = es;
  }

  async function init() {
    state.sphere = window.YamirLivingSphere
      ? window.YamirLivingSphere.mount($("livingSphereCanvas"))
      : null;
    applyTheme(localStorage.getItem("neurolab_theme") || "light");

    const data = await api("/api/state");
    state.catalog = data;

    const stimSel = $("stimSelect");
    stimSel.replaceChildren();
    const stimGroups = [
      { key: "soundscape", label: "Аудио-протоколы · Саундскейпы (Suno)" },
      { key: "morning_tuning", label: "Утренняя настройка · Якоря (Suno)" },
      { key: "builtin", label: "Базовые протоколы" },
    ];
    const allStim = data.stimulus_protocols || [];
    const placed = new Set();
    stimGroups.forEach((grp) => {
      const items = allStim.filter((p) => (p.group || "builtin") === grp.key);
      if (!items.length) return;
      const og = document.createElement("optgroup");
      og.label = grp.label;
      items.forEach((p) => {
        placed.add(p.id);
        const opt = document.createElement("option");
        opt.value = p.id;
        opt.textContent = `${p.title} · ${p.badge}`;
        og.appendChild(opt);
      });
      stimSel.appendChild(og);
    });
    allStim.forEach((p) => {
      if (placed.has(p.id)) return;
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = `${p.title} · ${p.badge}`;
      stimSel.appendChild(opt);
    });
    const savedVol = Number(localStorage.getItem("neurolab_stim_vol") || 75);
    if ($("stimTrackVol")) {
      const clamped = Math.max(5, Math.min(100, Number.isFinite(savedVol) ? savedVol : 75));
      $("stimTrackVol").value = String(clamped);
      if ($("stimTrackVolLbl")) $("stimTrackVolLbl").textContent = `${clamped}%`;
    }
    syncStimulusUi();

    if (data.guide?.mode) {
      $("guideModeSelect").value = data.guide.mode;
    }

    const tplSel = $("templateSelect");
    tplSel.replaceChildren();
    data.templates.forEach((t) => {
      const opt = document.createElement("option");
      opt.value = t.id;
      opt.textContent = t.title;
      tplSel.appendChild(opt);
    });
    syncTemplateUi();

    const hypSel = $("hypothesisSelect");
    hypSel.replaceChildren();
    data.hypotheses.forEach((h) => {
      const opt = document.createElement("option");
      opt.value = h.id;
      opt.textContent = `[${h.evidence_tier}] ${h.title}`;
      hypSel.appendChild(opt);
    });

    const voiceSel = $("voiceSelect");
    voiceSel.replaceChildren();
    data.voice_providers.forEach((v) => {
      const opt = document.createElement("option");
      opt.value = v.id;
      opt.textContent = v.label;
      voiceSel.appendChild(opt);
    });

    renderPromptChips(data.suggested_prompts);
    renderRadar(data.radar_digest);
    renderInsights(data.personal_insights);
    renderBridgeStatus(data.hub_bridge);
    renderSessions(data.recent_sessions);
    updateSnapshot(data.snapshot);
    connectSse();
  }

  $("btnReuseToday").addEventListener("click", async () => {
    try {
      await api("/api/calibration/reuse-today", { method: "POST", body: "{}" });
    } catch (e) {
      alert(e.message);
    }
  });

  $("btnTheme").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
  });

  $("btnDigestClose").addEventListener("click", () => $("digestDialog").close());
  $("btnDigestTake").addEventListener("click", () => {
    $("digestDialog").close();
    if (state.activeDigestItem) applyRadarItemToStudio(state.activeDigestItem);
  });

    document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchTab(btn.dataset.tab);
      if (btn.dataset.tab === "sessions") {
        api("/api/state").then((d) => {
          renderInsights(d.personal_insights);
          renderBridgeStatus(d.hub_bridge);
          renderSessions(d.recent_sessions);
        }).catch(() => {});
      }
    });
  });

  $("bridgeTopChip").addEventListener("click", () => {
    switchTab("sessions");
    api("/api/state").then((d) => {
      renderInsights(d.personal_insights);
      renderBridgeStatus(d.hub_bridge);
      renderSessions(d.recent_sessions);
    }).catch(() => {});
  });

  $("btnBridgeFlush").addEventListener("click", async () => {
    const btn = $("btnBridgeFlush");
    btn.setAttribute("aria-busy", "true");
    btn.textContent = "Отправляю...";
    try {
      const res = await api("/api/bridge/flush", { method: "POST", body: "{}" });
      state.lastBridgeSig = "";
      renderBridgeStatus(res);
    } catch (e) {
      $("bridgeStatusText").textContent = `Ошибка синхронизации с YAMIR Hub: ${e.message}`;
    } finally {
      btn.removeAttribute("aria-busy");
      btn.textContent = "Отправить очередь";
    }
  });

  $("btnReloadSessions").addEventListener("click", async () => {
    try {
      const d = await api("/api/state");
      renderInsights(d.personal_insights);
      renderBridgeStatus(d.hub_bridge);
      renderSessions(d.recent_sessions);
    } catch (e) {
      alert(e.message);
    }
  });

  $("templateSelect").addEventListener("change", syncTemplateUi);
  $("stimSelect").addEventListener("change", syncStimulusUi);
  $("guideModeSelect").addEventListener("change", async () => {
    try {
      await api("/api/audio/guide", {
        method: "POST",
        body: JSON.stringify({ mode: $("guideModeSelect").value }),
      });
    } catch (e) {
      alert(e.message);
    }
  });
  $("btnStimStart").addEventListener("click", async () => {
    const pid = $("stimSelect").value;
    const body = { protocol_id: pid };
    if (pid === "custom_media") {
      body.label = $("stimCustomLabel").value.trim() || "Своя проба";
      body.media_url = $("stimCustomUrl").value.trim() || null;
      body.duration_sec = Math.max(1, Number($("stimCustomMin").value || 10)) * 60;
    }
    try {
      const stim = await api("/api/stimulus/start", {
        method: "POST",
        body: JSON.stringify(body),
      });
      state.sessionNotesCount += 1;
      updateStimulusUi(stim);
    } catch (e) {
      alert(`Ошибка запуска пробы: ${e.message}`);
    }
  });
  $("btnStimStop").addEventListener("click", async () => {
    try {
      await api("/api/stimulus/stop", {
        method: "POST",
        body: JSON.stringify({ reason: "manual" }),
      });
      updateStimulusUi(null);
    } catch (e) {
      alert(e.message);
    }
  });
  $("stimAudioToggle").addEventListener("change", () => {
    if (!$("stimAudioToggle").checked) {
      stopStimTrackAudio();
      stopStimWebAudio();
    } else if (state.activeStimulus?.audio_kind === "audio_track") {
      startStimTrackAudio(state.activeStimulus);
    } else if (state.activeStimulus?.audio_kind === "pink_ambient") {
      startPinkAmbientWebAudio();
    }
  });
  if ($("stimTrackVol")) {
    $("stimTrackVol").addEventListener("input", () => {
      const val = Math.max(5, Math.min(100, Number($("stimTrackVol").value || 75)));
      if ($("stimTrackVolLbl")) $("stimTrackVolLbl").textContent = `${val}%`;
      localStorage.setItem("neurolab_stim_vol", String(val));
      if (state.stimAudio.el) state.stimAudio.el.volume = val / 100;
    });
  }
  if ($("stimTrackLoop")) {
    $("stimTrackLoop").addEventListener("change", () => {
      if (state.stimAudio.el) state.stimAudio.el.loop = Boolean($("stimTrackLoop").checked);
    });
  }
  $("connectorSelect").addEventListener("change", syncConnectorUi);
  $("voiceVol").addEventListener("input", () => {
    $("voiceVolLbl").textContent = `${$("voiceVol").value}%`;
  });
  $("voiceSpeed").addEventListener("input", () => {
    $("voiceSpeedLbl").textContent = `${(Number($("voiceSpeed").value) / 100).toFixed(2)}×`;
  });

  $("simModeSelect").addEventListener("change", async () => {
    try {
      await api("/api/synthetic/mode", {
        method: "POST",
        body: JSON.stringify({ mode: $("simModeSelect").value }),
      });
    } catch (e) {
      alert(e.message);
    }
  });

  $("btnStart").addEventListener("click", async () => {
    try {
      state.fnirsHistory = [];
      state.sessionSignalsCount = 0;
      state.sessionNotesCount = 0;
      state.sessionFocusWindows = 0;
      $("reportCard").hidden = true;
      await api("/api/session/start", {
        method: "POST",
        body: JSON.stringify({
          connector_id: $("connectorSelect").value,
          synthetic_mode: $("simModeSelect").value,
          template_id: $("templateSelect").value,
          hypothesis_id: $("hypothesisSelect").value,
          subjective_before: Number($("subjBefore").value || 4),
          rule_dwell_sec: Number($("dwellInput").value || 20),
          prompt_text: $("promptText").value,
          voice_provider: $("voiceSelect").value,
          voice_volume: Number($("voiceVol").value) / 100,
          voice_speed: Number($("voiceSpeed").value) / 100,
          chime_enabled: $("chimeToggle").checked,
        }),
      });
    } catch (e) {
      alert(`Ошибка старта: ${e.message}`);
    }
  });

  $("btnStop").addEventListener("click", () => {
    $("stopDialog").showModal();
  });

  $("btnStopCancel").addEventListener("click", () => {
    $("stopDialog").close();
  });

  $("stopForm").addEventListener("submit", async (evt) => {
    evt.preventDefault();
    $("stopDialog").close();
    try {
      const res = await api("/api/session/stop", {
        method: "POST",
        body: JSON.stringify({
          subjective_after: Number($("subjAfter").value || 4),
          reflection_note: $("reflectionInput").value,
        }),
      });
      if (res.report_markdown) {
        $("reportCard").hidden = false;
        $("reportPathText").textContent = res.report_path || "";
        $("reportPre").textContent = res.report_markdown;
      }
      api("/api/state").then((d) => renderSessions(d.recent_sessions)).catch(() => {});
    } catch (e) {
      alert(`Ошибка остановки: ${e.message}`);
    }
  });

  $("btnReconnect").addEventListener("click", async () => {
    try {
      await api("/api/reconnect", { method: "POST", body: "{}" });
    } catch (e) {
      alert(e.message);
    }
  });

  $("btnCalStart").addEventListener("click", async () => {
    try {
      await api("/api/calibration/start", { method: "POST", body: "{}" });
    } catch (e) {
      alert(e.message);
    }
  });

  $("btnCalSkip").addEventListener("click", async () => {
    try {
      await api("/api/calibration/skip", { method: "POST", body: "{}" });
    } catch (e) {
      alert(e.message);
    }
  });

  $("btnRefreshPrompts").addEventListener("click", async () => {
    try {
      const res = await api("/api/prompts/suggest", { method: "POST", body: "{}" });
      renderPromptChips(res.prompts);
    } catch (e) {
      alert(e.message);
    }
  });

  $("btnTtsPreview").addEventListener("click", async () => {
    const text = $("promptText").value.trim();
    if (!text) {
      alert("Сначала выбери вопрос из списка или впиши свой.");
      return;
    }
    $("btnTtsPreview").disabled = true;
    $("btnTtsPreview").textContent = "Синтезирую голос...";
    try {
      await api("/api/tts/preview", {
        method: "POST",
        body: JSON.stringify({
          text,
          provider: $("voiceSelect").value,
          volume: Number($("voiceVol").value) / 100,
          speed: Number($("voiceSpeed").value) / 100,
          chime_enabled: $("chimeToggle").checked,
          play_on_mac: true,
        }),
      });
    } catch (e) {
      alert(`TTS: ${e.message}`);
    } finally {
      $("btnTtsPreview").disabled = false;
      $("btnTtsPreview").textContent = "Пре-рендер и прослушать";
    }
  });

  document.querySelectorAll("#tagGrid .tag-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await api("/api/tag", {
          method: "POST",
          body: JSON.stringify({ tag: btn.dataset.tag, note: "" }),
        });
      } catch (e) {
        alert(e.message);
      }
    });
  });

  $("btnAddNote").addEventListener("click", async () => {
    const note = $("customNoteInput").value.trim();
    if (!note) return;
    try {
      await api("/api/tag", {
        method: "POST",
        body: JSON.stringify({ tag: "note", note }),
      });
      $("customNoteInput").value = "";
    } catch (e) {
      alert(e.message);
    }
  });

  let _preLang = currentLang();
  document.addEventListener("click", (e) => { if (e.target && e.target.closest && e.target.closest("#nlLangToggle")) _preLang = currentLang(); }, true);
  if ($("nlLangToggle")) $("nlLangToggle").addEventListener("click", () => setTimeout(() => { const i = window.NeuroLabI18n || window.YamirI18n; if (currentLang() === _preLang) { const n = _preLang === "en" ? "ru" : "en"; if (i && typeof i.setLocale === "function") i.setLocale(n); else { document.documentElement.lang = n; $("nlLangToggle").textContent = n === "en" ? "RU" : "EN"; } } state.lastBridgeSig = ""; api("/api/state").then((d) => { state.catalog = d; renderPromptChips(d.suggested_prompts); renderRadar(d.radar_digest); renderInsights(d.personal_insights); renderBridgeStatus(d.hub_bridge); renderSessions(d.recent_sessions); updateSnapshot(d.snapshot); connectSse(); }).catch(() => {}); }, 0));
  init().catch((err) => {
    console.error(err);
    alert(`Не удалось загрузить NeuroLab Studio: ${err.message}`);
  });
})();
