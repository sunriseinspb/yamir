/* ЯМИР · Аудио-протоколы воздействия для Лаборатории (SensorLab / Muse)
 * Инварианты:
 * - Strict CSP (`style-src 'self'`): никаких inline-стилей, только CSS-классы.
 * - Стримит локальные MP3 через `/api/v1/audio/<track_id>` (HTTP Range).
 * - Подстраивается под выбранный режим SensorLab и ставит N-of-1 маркеры старта/финиша.
 */
(function () {
  "use strict";

  const VOL_STORAGE_KEY = "yamir_sl_audio_vol";
  const MARKER_STORAGE_KEY = "yamir_sl_audio_automark";

  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    if (props) {
      Object.entries(props).forEach(([k, v]) => {
        if (v === null || v === undefined) return;
        if (k === "className") node.className = v;
        else if (k === "textContent") node.textContent = v;
        else if (k === "checked" || k === "disabled" || k === "value") node[k] = v;
        else if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else {
          node.setAttribute(k, String(v));
        }
      });
    }
    children.flat().forEach((c) => {
      if (c === null || c === undefined || c === false) return;
      node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return node;
  }

  function fmtMmSs(sec) {
    const n = Math.max(0, Math.floor(Number(sec) || 0));
    const m = Math.floor(n / 60);
    const s = n % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function loadSavedVolume() {
    try {
      const raw = Number(localStorage.getItem(VOL_STORAGE_KEY));
      if (Number.isFinite(raw) && raw >= 5 && raw <= 100) return Math.round(raw);
    } catch (_) {}
    return 75;
  }

  function loadSavedAutoMark() {
    try {
      const raw = localStorage.getItem(MARKER_STORAGE_KEY);
      if (raw === "0") return false;
    } catch (_) {}
    return true;
  }

  const audio = new Audio();
  audio.preload = "metadata";

  const modState = {
    host: null,
    callbacks: null,
    loaded: false,
    loading: false,
    tracks: [],
    templateId: "office_focus",
    selectedId: null,
    activeTrack: null,
    startedAtMs: null,
    playing: false,
    loop: true,
    volumePct: loadSavedVolume(),
    autoMark: loadSavedAutoMark(),
    breathTimer: null,
    breathStage: null,
    els: {},
  };

  function trackById(id) {
    return modState.tracks.find((t) => t.id === id) || null;
  }

  function recommendedForTemplate(templateId) {
    return getSmartRecommendation(templateId).track;
  }

  function getSmartRecommendation(templateId, nowDate) {
    const tpl = String(templateId || "office_focus");
    const dt = nowDate instanceof Date ? nowDate : new Date();
    const hour = dt.getHours();
    const pick = (...ids) => {
      for (const id of ids) {
        const found = trackById(id);
        if (found) return found;
      }
      return (
        modState.tracks.find(
          (t) => t.kind === "instrumental" && Array.isArray(t.sensorlab_templates) && t.sensorlab_templates.includes(tpl)
        ) ||
        modState.tracks.find((t) => Array.isArray(t.sensorlab_templates) && t.sensorlab_templates.includes(tpl)) ||
        modState.tracks[0] ||
        null
      );
    };

    if (tpl === "overnight_sleep") {
      return {
        track: pick("sleep_descent", "amalfi_dusk", "warm_stillness"),
        title: "На сон грядущий · режим «Ночной сон»",
        reason: "«Плавный вход в сон» (06:12) мягко затухает в тишину без повтора — остановится сам. Если перед этим ещё нужно сбавить обороты, включи «Вечерняя декомпрессия».",
      };
    }
    if (tpl === "evening_winddown") {
      if (hour >= 22 || hour < 5) {
        return {
          track: pick("sleep_descent", "amalfi_dusk"),
          title: "Поздний вечер — можно сразу на сон",
          reason: "Ближе к сну лучше «Плавный вход в сон» (06:12, без повтора). Для мягкого вечера до кровати — «Вечерняя декомпрессия» или «Изо-сброс».",
        };
      }
      return {
        track: pick("amalfi_dusk", "iso_cooldown", "sleep_descent"),
        title: "Вечернее торможение",
        reason: "«Вечерняя декомпрессия» (88 BPM) мягко снимает дневной фон. Если голова ещё «гудит» после задач — сначала «Изо-сброс», а перед сном «Плавный вход в сон».",
      };
    }
    if (tpl === "breath_reset") {
      return {
        track: pick("parasympathetic_pulse", "iso_cooldown"),
        title: "Сброс перегрева · дыхание 10 с",
        reason: "«Парасимпатический ритм» (60 BPM) ведёт цикл 6 вдохов/мин. Если сразу после напряжённого созвона — подойдёт «Изо-сброс» (108→66 BPM).",
      };
    }
    if (tpl === "dmn_incubation") {
      if (hour >= 12 && hour < 18) {
        return {
          track: pick("midday_nsdr_reset", "warm_stillness"),
          title: "Дневная перезагрузка (U-кривая)",
          reason: "«Дневной NSDR-перерыв» (4:34) даёт тишину в середине и мягко возвращает в фокус без сонливости. Для глубокой медитации — «Тёплая тишина».",
        };
      }
      return {
        track: pick("warm_stillness", "midday_nsdr_reset"),
        title: "Медитация / Альфа-Тета",
        reason: "«Тёплая тишина» (56 BPM) — ровный безбарабанный дрон для инкубации и глубокого отдыха.",
      };
    }

    // Default office_focus: adapt guidance gently to time of day so evening/night sleep is obvious
    if (hour >= 22 || hour < 5) {
      return {
        track: pick("sleep_descent", "amalfi_dusk"),
        title: "Сейчас поздний вечер — на сон грядущий",
        reason: "Рекомендую «Плавный вход в сон» (06:12, повтор выключен — мягко затухнет сам). Если ещё не ложишься — «Вечерняя декомпрессия».",
      };
    }
    if (hour >= 19 && hour < 22) {
      return {
        track: pick("amalfi_dusk", "iso_cooldown", "sleep_descent"),
        title: "Вечер — время сбавить обороты",
        reason: "Рекомендую «Вечерняя декомпрессия» (88 BPM) или «Изо-сброс» после активного дня; перед самым сном — «Плавный вход в сон».",
      };
    }
    if (hour >= 6 && hour < 11) {
      return {
        track: pick("predictable_flow", "clear_paper"),
        title: "Утро — фокус или личный якорь",
        reason: "Для входа в работу — «Ровный поток» или «Чистый лист»; для спокойной настройки — утренние якоря «Я на своём месте» / «Мой контур».",
      };
    }
    return {
      track: pick("predictable_flow", "clear_paper"),
      title: "Дневной фокус",
      reason: "«Ровный поток» (102 BPM) или «Чистый лист» (felt-пианино для чтения/текстов). Для короткой паузы — «Дневной NSDR-перерыв» или «Ритм бодрой ходьбы».",
    };
  }

  function stopBreathGuide() {
    if (modState.breathTimer) {
      clearInterval(modState.breathTimer);
      modState.breathTimer = null;
    }
    modState.breathStage = null;
    if (modState.els.breathBox) {
      modState.els.breathBox.classList.add("is-hidden");
    }
    if (modState.els.breathRing) {
      modState.els.breathRing.classList.remove("is-inhale", "is-exhale");
    }
  }

  function updateBreathGuide() {
    const track = modState.activeTrack;
    const box = modState.els.breathBox;
    const ring = modState.els.breathRing;
    const labelEl = modState.els.breathLabel;
    if (!track || !track.breath_cycle_sec || !modState.playing || !box || !ring || !labelEl) {
      if (box) box.classList.add("is-hidden");
      return;
    }
    box.classList.remove("is-hidden");
    const cycle = Number(track.breath_cycle_sec) || 10.0;
    const inhale = cycle * 0.4;
    const cur = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
    const pos = cur % cycle;
    const stage = pos < inhale ? "inhale" : "exhale";
    if (modState.breathStage !== stage) {
      modState.breathStage = stage;
      ring.classList.toggle("is-inhale", stage === "inhale");
      ring.classList.toggle("is-exhale", stage === "exhale");
      labelEl.textContent =
        stage === "inhale"
          ? `Плавный вдох (${Math.round(inhale)} с)…`
          : `Длинный мягкий выдох (${Math.round(cycle - inhale)} с)…`;
    }
  }

  function startBreathGuide() {
    stopBreathGuide();
    if (!modState.activeTrack?.breath_cycle_sec) return;
    updateBreathGuide();
    modState.breathTimer = setInterval(updateBreathGuide, 200);
  }

  function updateMediaSession(track, playing) {
    if (!("mediaSession" in navigator)) return;
    try {
      if (track && typeof MediaMetadata !== "undefined") {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: track.title_ru || track.title,
          artist: "ЯМИР · Лаборатория",
          album: track.badge || "Аудио-протокол",
        });
      }
      navigator.mediaSession.playbackState = playing ? "playing" : "paused";
      navigator.mediaSession.setActionHandler("play", () => {
        if (modState.activeTrack) resumeAudio();
        else startSelectedTrack();
      });
      navigator.mediaSession.setActionHandler("pause", () => pauseAudio());
      navigator.mediaSession.setActionHandler("stop", () => stopActiveTrack("manual"));
    } catch (_) {}
  }

  function emitMarker(role, track, elapsedSec) {
    if (!modState.autoMark || !track) return;
    const cb = modState.callbacks?.onMarker;
    if (typeof cb === "function") {
      try {
        cb(role, track, elapsedSec);
      } catch (_) {}
    }
  }

  function notify(msg) {
    const fn = modState.callbacks?.notify;
    if (typeof fn === "function") fn(msg);
  }

  function syncPlayerUi() {
    const els = modState.els;
    if (!els.root) return;
    const selected = trackById(modState.selectedId) || recommendedForTemplate(modState.templateId);
    const active = modState.activeTrack;
    const displayTrack = active || selected;

    if (els.statusPill) {
      if (active && modState.playing) {
        els.statusPill.textContent = "Играет";
        els.statusPill.className = "chip-pill is-brand";
      } else if (active) {
        els.statusPill.textContent = "Пауза";
        els.statusPill.className = "chip-pill";
      } else {
        els.statusPill.textContent = modState.tracks.length ? `${modState.tracks.length} треков` : "Нет треков";
        els.statusPill.className = "chip-pill";
      }
    }

    if (els.desc) {
      els.desc.textContent = displayTrack ? displayTrack.description_ru || "" : "";
    }

    if (els.btnPlay) {
      els.btnPlay.disabled = !selected;
      if (active && selected && active.id === selected.id && modState.playing) {
        els.btnPlay.textContent = "⏸ Пауза";
      } else if (active && selected && active.id === selected.id && !modState.playing) {
        els.btnPlay.textContent = "▶ Продолжить";
      } else {
        els.btnPlay.textContent = "▶ Запустить";
      }
    }

    if (els.btnStop) {
      els.btnStop.disabled = !active;
    }

    if (els.nowBox) {
      els.nowBox.classList.toggle("is-hidden", !active);
    }
    if (els.nowTitle && active) {
      els.nowTitle.textContent = `${active.title_ru || active.title} · ${active.badge || ""}`;
    }
    if (els.timeLabel && active) {
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : active.duration_sec;
      els.timeLabel.textContent = `${fmtMmSs(audio.currentTime)} / ${fmtMmSs(dur)}`;
    }
    if (els.scrubber && active) {
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : active.duration_sec;
      const pct = dur > 0 ? Math.min(1000, Math.max(0, Math.round((audio.currentTime / dur) * 1000))) : 0;
      els.scrubber.value = String(pct);
    }

    // Highlight active & recommended chips + update recommendation banner
    const smart = getSmartRecommendation(modState.templateId);
    const rec = smart.track;
    if (els.recTitle) els.recTitle.textContent = smart.title || "Рекомендуется сейчас";
    if (els.recText) els.recText.textContent = smart.reason || "";
    if (els.recBtn) {
      const showPick = Boolean(rec && (!selected || selected.id !== rec.id) && !modState.playing);
      els.recBtn.classList.toggle("is-hidden", !showPick);
      els.recBtn.setAttribute("data-rec-track-id", rec ? rec.id : "");
    }
    if (els.chipsHost) {
      Array.from(els.chipsHost.querySelectorAll("button[data-track-id]")).forEach((btn) => {
        const tid = btn.getAttribute("data-track-id");
        const isSel = Boolean(selected && tid === selected.id);
        const isPlayingThis = Boolean(active && tid === active.id && modState.playing);
        const isRec = Boolean(rec && tid === rec.id);
        btn.setAttribute("aria-pressed", isSel ? "true" : "false");
        btn.classList.toggle("is-selected", isSel);
        btn.classList.toggle("is-playing", isPlayingThis);
        btn.classList.toggle("is-recommended", isRec);
        const tagEl = btn.querySelector(".sl-audio-rec-tag");
        if (tagEl) tagEl.classList.toggle("is-hidden", !isRec);
      });
    }
  }

  function startTrack(track) {
    if (!track) return;
    if (modState.activeTrack && modState.activeTrack.id !== track.id) {
      stopActiveTrack("switched", { silent: true });
    }
    modState.selectedId = track.id;
    modState.activeTrack = track;
    modState.startedAtMs = Date.now();
    modState.loop = Boolean(track.loop);
    if (modState.els.loopCheck) modState.els.loopCheck.checked = modState.loop;

    audio.src = track.audio_url;
    audio.loop = modState.loop;
    audio.volume = modState.volumePct / 100;
    audio.currentTime = 0;

    const p = audio.play();
    modState.playing = true;
    emitMarker("start", track, 0);
    updateMediaSession(track, true);
    if (track.breath_cycle_sec) startBreathGuide();
    else stopBreathGuide();
    syncPlayerUi();

    if (p && typeof p.catch === "function") {
      p.catch(() => {
        modState.playing = false;
        stopBreathGuide();
        syncPlayerUi();
        notify("Нажмите «Запустить» ещё раз, чтобы разрешить аудио в браузере");
      });
    }
  }

  function startSelectedTrack() {
    const selected = trackById(modState.selectedId) || recommendedForTemplate(modState.templateId);
    if (!selected) return;
    if (modState.activeTrack && modState.activeTrack.id === selected.id) {
      if (modState.playing) pauseAudio();
      else resumeAudio();
      return;
    }
    startTrack(selected);
  }

  function pauseAudio() {
    if (!modState.activeTrack) return;
    try {
      audio.pause();
    } catch (_) {}
    modState.playing = false;
    stopBreathGuide();
    updateMediaSession(modState.activeTrack, false);
    syncPlayerUi();
  }

  function resumeAudio() {
    if (!modState.activeTrack) return;
    audio.volume = modState.volumePct / 100;
    const p = audio.play();
    modState.playing = true;
    if (modState.activeTrack.breath_cycle_sec) startBreathGuide();
    updateMediaSession(modState.activeTrack, true);
    syncPlayerUi();
    if (p && typeof p.catch === "function") {
      p.catch(() => {
        modState.playing = false;
        stopBreathGuide();
        syncPlayerUi();
      });
    }
  }

  function stopActiveTrack(reason, opts) {
    const track = modState.activeTrack;
    if (!track) return;
    const elapsedSec = modState.startedAtMs
      ? Math.max(0, Math.round((Date.now() - modState.startedAtMs) / 1000))
      : Math.round(audio.currentTime || 0);
    try {
      audio.pause();
      audio.currentTime = 0;
    } catch (_) {}
    modState.playing = false;
    modState.activeTrack = null;
    modState.startedAtMs = null;
    stopBreathGuide();
    updateMediaSession(null, false);
    emitMarker("stop", track, elapsedSec);
    if (!opts?.silent) {
      notify(`Завершён аудио-протокол: ${track.title_ru || track.title} (${fmtMmSs(elapsedSec)})`);
    }
    syncPlayerUi();
  }

  audio.addEventListener("timeupdate", () => {
    if (modState.activeTrack) {
      syncPlayerUi();
      if (modState.activeTrack.breath_cycle_sec) updateBreathGuide();
    }
  });

  audio.addEventListener("ended", () => {
    if (!audio.loop && modState.activeTrack) {
      stopActiveTrack("completed");
    }
  });

  audio.addEventListener("error", () => {
    if (modState.activeTrack) {
      const name = modState.activeTrack.title_ru || modState.activeTrack.title;
      modState.playing = false;
      stopBreathGuide();
      syncPlayerUi();
      notify(`Не удалось загрузить аудио: ${name}`);
    }
  });

  function renderPanel() {
    const host = modState.host;
    if (!host) return;
    while (host.firstChild) host.removeChild(host.firstChild);

    if (modState.loading && !modState.loaded) {
      host.appendChild(
        el("div", { className: "sl-audio-box" }, el("h3", { textContent: "Аудио-протоколы воздействия" }), el("small", { textContent: "Загрузка локальной медиатеки…" }))
      );
      return;
    }

    if (!modState.tracks.length) {
      host.appendChild(
        el(
          "div",
          { className: "sl-audio-box" },
          el("div", { className: "between" }, el("h3", { textContent: "Аудио-протоколы воздействия" }), el("span", { className: "chip-pill", textContent: "Офлайн" })),
          el(
            "small",
            {
              textContent:
                "Локальные MP3-треки не найдены на этом узле. Синхронизируйте yamir-audio/ (manifest.json + MP3) в каталог YAMIR_AUDIO_DIR.",
            }
          )
        )
      );
      return;
    }

    if (!modState.selectedId || !trackById(modState.selectedId)) {
      const rec = recommendedForTemplate(modState.templateId);
      modState.selectedId = rec ? rec.id : modState.tracks[0].id;
    }

    const statusPill = el("span", { className: "chip-pill", textContent: `${modState.tracks.length} треков` });
    const desc = el("small", { className: "sl-audio-desc", textContent: "" });

    const soundscapes = modState.tracks.filter((t) => t.category !== "morning_tuning");
    const morningTracks = modState.tracks.filter((t) => t.category === "morning_tuning");

    const chipsHost = el("div", { className: "sl-audio-groups" });
    const appendGroup = (labelText, list) => {
      if (!list.length) return;
      const row = el("div", { className: "sl-audio-chips" });
      list.forEach((t) => {
        const chip = el(
          "button",
          {
            type: "button",
            className: "sl-audio-chip",
            "data-track-id": t.id,
            "aria-pressed": "false",
            onClick: () => {
              const wasPlaying = modState.playing;
              const sameAsActive = modState.activeTrack && modState.activeTrack.id === t.id;
              modState.selectedId = t.id;
              if (sameAsActive && wasPlaying) {
                pauseAudio();
              } else if (wasPlaying && !sameAsActive) {
                startTrack(t);
              } else {
                modState.loop = Boolean(t.loop);
                if (modState.els.loopCheck) modState.els.loopCheck.checked = modState.loop;
                syncPlayerUi();
              }
            },
          },
          el(
            "span",
            { className: "sl-audio-chip-title" },
            t.title_ru || t.title,
            el("span", { className: "sl-audio-rec-tag is-hidden", textContent: "★ Сейчас" })
          ),
          el("small", { className: "sl-audio-chip-meta", textContent: t.badge || `${Math.round(t.duration_sec / 60)} мин` })
        );
        row.appendChild(chip);
      });
      chipsHost.appendChild(el("div", { className: "sl-audio-group" }, el("span", { className: "sl-audio-group-label", textContent: labelText }), row));
    };

    appendGroup("Саундскейпы · Медитация / Дыхание / Фокус", soundscapes);
    appendGroup("Утренняя настройка · Якоря", morningTracks);

    const btnPlay = el("button", {
      id: "btnSlAudioPlay",
      type: "button",
      className: "primary-btn",
      textContent: "▶ Запустить",
      onClick: startSelectedTrack,
    });
    const btnStop = el("button", {
      id: "btnSlAudioStop",
      type: "button",
      className: "choice-btn",
      textContent: "⏹ Завершить",
      disabled: true,
      onClick: () => stopActiveTrack("manual"),
    });

    const loopCheck = el("input", {
      type: "checkbox",
      id: "slAudioLoopCheck",
      checked: Boolean(trackById(modState.selectedId)?.loop),
      onChange: (e) => {
        modState.loop = Boolean(e.target.checked);
        audio.loop = modState.loop;
      },
    });
    const markCheck = el("input", {
      type: "checkbox",
      id: "slAudioMarkCheck",
      checked: modState.autoMark,
      onChange: (e) => {
        modState.autoMark = Boolean(e.target.checked);
        try {
          localStorage.setItem(MARKER_STORAGE_KEY, modState.autoMark ? "1" : "0");
        } catch (_) {}
      },
    });

    const volLbl = el("span", { className: "sl-audio-vol-val tabular", textContent: `${modState.volumePct}%` });
    const volRange = el("input", {
      type: "range",
      id: "slAudioVolRange",
      className: "sl-audio-range",
      min: "5",
      max: "100",
      value: String(modState.volumePct),
      "aria-label": "Громкость аудио-протокола",
      onInput: (e) => {
        const val = Math.max(5, Math.min(100, Math.round(Number(e.target.value) || 75)));
        modState.volumePct = val;
        audio.volume = val / 100;
        volLbl.textContent = `${val}%`;
        try {
          localStorage.setItem(VOL_STORAGE_KEY, String(val));
        } catch (_) {}
      },
    });

    const nowTitle = el("strong", { className: "sl-audio-now-title", textContent: "" });
    const timeLabel = el("small", { className: "tabular sl-audio-time", textContent: "00:00 / 00:00" });
    const scrubber = el("input", {
      type: "range",
      className: "sl-audio-scrubber",
      min: "0",
      max: "1000",
      value: "0",
      "aria-label": "Позиция воспроизведения",
      onInput: (e) => {
        const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : modState.activeTrack?.duration_sec || 0;
        if (dur > 0) {
          audio.currentTime = (Number(e.target.value) / 1000) * dur;
          syncPlayerUi();
        }
      },
    });
    const nowBox = el("div", { className: "sl-audio-now is-hidden" }, el("div", { className: "between" }, nowTitle, timeLabel), scrubber);

    const breathRing = el("div", { className: "sl-breath-ring", "aria-hidden": "true" });
    const breathLabel = el("strong", { className: "sl-breath-label", textContent: "Плавный вдох (4 с)…" });
    const breathBox = el(
      "div",
      { className: "sl-breath-guide is-hidden" },
      breathRing,
      el("div", { className: "sl-breath-copy" }, breathLabel, el("small", { textContent: "60 BPM · цикл 10 с (6 вдохов/мин)" }))
    );

    const recTitle = el("strong", { className: "sl-audio-rec-title", textContent: "" });
    const recText = el("small", { className: "sl-audio-rec-text", textContent: "" });
    const recBtn = el("button", {
      type: "button",
      className: "choice-btn sl-audio-rec-btn is-hidden",
      textContent: "Выбрать",
      onClick: () => {
        const rid = recBtn.getAttribute("data-rec-track-id");
        const target = rid ? trackById(rid) : recommendedForTemplate(modState.templateId);
        if (!target) return;
        modState.selectedId = target.id;
        modState.loop = Boolean(target.loop);
        if (modState.els.loopCheck) modState.els.loopCheck.checked = modState.loop;
        syncPlayerUi();
      },
    });
    const recBox = el(
      "div",
      { className: "sl-audio-rec" },
      el("div", { className: "sl-audio-rec-copy" }, recTitle, recText),
      recBtn
    );

    const root = el(
      "div",
      { className: "sl-audio-box" },
      el("div", { className: "between" }, el("h3", { textContent: "Аудио-протоколы воздействия" }), statusPill),
      recBox,
      chipsHost,
      desc,
      el("div", { className: "sl-audio-actions" }, btnPlay, btnStop),
      nowBox,
      breathBox,
      el(
        "div",
        { className: "sl-audio-settings" },
        el("label", { className: "sl-audio-vol" }, el("small", { textContent: "Громкость" }), volRange, volLbl),
        el(
          "div",
          { className: "sl-audio-toggles" },
          el("label", { className: "sl-audio-toggle" }, loopCheck, el("span", { textContent: "Повтор" })),
          el("label", { className: "sl-audio-toggle" }, markCheck, el("span", { textContent: "Метки в протокол" }))
        )
      )
    );

    modState.els = {
      root,
      statusPill,
      recBox,
      recTitle,
      recText,
      recBtn,
      desc,
      chipsHost,
      btnPlay,
      btnStop,
      loopCheck,
      markCheck,
      volRange,
      volLbl,
      nowBox,
      nowTitle,
      timeLabel,
      scrubber,
      breathBox,
      breathRing,
      breathLabel,
    };

    host.appendChild(root);
    syncPlayerUi();
  }

  async function fetchCatalog() {
    if (modState.loading) return;
    modState.loading = true;
    renderPanel();
    try {
      const resp = await fetch("/api/v1/lab/audio-protocols", {
        method: "GET",
        cache: "no-store",
        credentials: "same-origin",
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      modState.tracks = Array.isArray(data?.tracks) ? data.tracks : [];
      modState.loaded = true;
    } catch (_) {
      modState.tracks = [];
      modState.loaded = true;
    } finally {
      modState.loading = false;
      renderPanel();
    }
  }

  window.YamirAudioProtocols = {
    mount(host, callbacks) {
      if (!host) return;
      modState.host = host;
      modState.callbacks = callbacks || {};
      if (typeof callbacks?.getTemplateId === "function") {
        modState.templateId = String(callbacks.getTemplateId() || "office_focus");
      }
      if (!modState.loaded) {
        fetchCatalog();
      } else {
        renderPanel();
      }
    },
    setTemplate(templateId, opts) {
      modState.templateId = String(templateId || "office_focus");
      if (!modState.activeTrack) {
        const rec = recommendedForTemplate(modState.templateId);
        if (rec) {
          modState.selectedId = rec.id;
          modState.loop = Boolean(rec.loop);
          if (modState.els.loopCheck) modState.els.loopCheck.checked = modState.loop;
        }
      }
      syncPlayerUi();
      if (opts?.autoStart && !modState.activeTrack) {
        startSelectedTrack();
      }
    },
    stopIfActive(reason) {
      if (modState.activeTrack) stopActiveTrack(reason || "session_stopped");
    },
    getActiveTrack() {
      return modState.activeTrack ? { ...modState.activeTrack } : null;
    },
  };
})();
