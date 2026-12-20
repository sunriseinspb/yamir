(() => {
  'use strict';

  /* YAMIR Atlas v0.10 — Embeddable Component Engine
   * Exposes window.YamirAtlas.mount(hostEl, options).
   * Pure DOM API, zero unsafe markup injection, zero inline CSS, zero storage/network.
   */

  const SVG_NS = 'http://www.w3.org/2000/svg';

  const ICON_PATHS = {
    body: 'M15 5a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM3 9l8 1h2l8-1M9 10l.5 5L8 22m7-12-.5 5 1.5 7m-6.5-7h5',
    female: 'M18 9a6 6 0 1 1-12 0 6 6 0 0 1 12 0ZM12 15v7m-3-3h6',
    male: 'M15.5 14.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0ZM14 10l7-7m-6 0h6v6',
    search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5',
    close: 'M6 6l12 12M6 18 18 6',
    next: 'M9 5l7 7-7 7',
    prev: 'M15 5l-7 7 7 7',
    up: 'M5 15l7-7 7 7',
    down: 'M5 9l7 7 7-7',
    arrow: 'M3 12h17m-6-6 6 6-6 6',
    association: 'M3 12h1m4 0h1m4 0h1m4 0h1',
    network: 'M5 6a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Zm14-2a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Zm0 11a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM7.4 7.7 16.5 6M7.2 9.8l9.6 6.4',
    info: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 11v5m0-9v.4',
    cursor: 'M4 3l15.5 7-6.8 2.2L10 19ZM14 14l6 6',
    clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
    heart_vessels: 'M3.3 13C-1 6 7 1 12 7c5-6 13-1 8.7 6L12 21l-5-4.5M2 13h5l2-4 3.3 7 2.1-5 1 2H19',
    lungs_gas: 'M12 2v8m-5 4 5-4 5 4M9 7C6 6 1 14 2 19q.5 3 6-.2 2-1 2-5V8ZM15 7c3-1 8 7 7 12q-.5 3-6-.2-2-1-2-5V8Z',
    immune_blood: 'M12 2C10 6 5 10 5 14a7 7 0 1 0 14 0c0-4-5-8-7-12ZM8 14q0 3 3 4',
    autonomic_stress: 'M14 2 4.5 14H11l-1 8 9.5-12H13z',
    metabolism_liver_gi: 'M10 3v4c0 3 3 3 4 1 3-5 8-2 7 4s-5 9-10 6q-5-3-6 3H2q0-9 5-8 4 0 1-3Q6 8 7 3',
    kidneys_fluid_thermo: 'M8 4C2 4 1 10 2 14c1 4 6 4 6 0 0-3 3-4 2-8Q10 4 8 4ZM16 4c6 0 7 6 6 10-1 4-6 4-6 0 0-3-3-4-2-8q0-2 2-2ZM9 11q3 1 2 10m4-10q-3 1-2 10',
    cns_brain: 'M12 6a3 3 0 0 0-6-1Q2 6 4 10q-4 3 0 6-1 4 3 4 3 3 5-1Zm0 0a3 3 0 0 1 6-1q4 1 2 5 4 3 0 6 1 4-3 4-3 3-5-1M4 10q3-1 3 2m13-2q-3-1-3 2M8 16q0-2 4-2m4 2q0-2-4-2M6 5v2m12-2v2',
    circadian_light: 'M12 3a9 9 0 1 0 9 9Q12 12 12 3ZM18 2v6m-3-3h6',
    thalamocortical: 'M3 12q4-7 9 0t9 0q1-11-9 0t-9 0ZM6 5l3-1m6 16 3-1',
    hippocampus_memory: 'M12 21C-2 17 4 2 14 4q10 3 5 11c-2 4-11 0-7-4l2-1',
    brainstem_vagus: 'M6 5a6 6 0 0 0 5 8q2 0 1 9m2-18a5 5 0 1 1 3 9q-2 1-1 9M6 5q2-4 8-1',
    salience_hpa: 'M2 12h5l3-8 5 16 3-8h4',
    lab: 'M9 3h6m-5 0v7l-6 9q-1 2 1 2h14q2 0 1-2l-6-9V3M7 15h10'
  };
  ICON_PATHS.pfc_af7_af8 = ICON_PATHS.cns_brain;
  ICON_PATHS.scn_pineal = ICON_PATHS.circadian_light;

  const normalize = s => String(s || '')
    .toLowerCase()
    .replaceAll('ё', 'е')
    .replaceAll('₂', '2')
    .replace(/[\s/_()\-]/g, '');

  const pad2 = n => String(n).padStart(2, '0');

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null && text !== '') node.textContent = text;
    return node;
  }

  function vec(tag, attrs, parent) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        node.setAttribute(k, String(v));
      }
    }
    if (parent) parent.append(node);
    return node;
  }

  function icon(name) {
    const slot = el('span', 'ym-icon-slot');
    slot.setAttribute('aria-hidden', 'true');
    const svg = vec('svg', {
      class: 'ym-ico',
      viewBox: '0 0 24 24',
      fill: 'none',
      stroke: 'currentColor',
      'stroke-width': 1.7,
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      'aria-hidden': 'true'
    });
    vec('path', { d: ICON_PATHS[name] || ICON_PATHS.info }, svg);
    slot.append(svg);
    return slot;
  }

  function makeBtn(cls, text, onClick) {
    const btn = el('button', cls, text);
    btn.type = 'button';
    if (onClick) btn.addEventListener('click', onClick);
    return btn;
  }

  function isRootDark() {
    const ds = document.documentElement.dataset;
    return ds.theme === 'dark' || ds.ink === 'polar' || ds.ink === 'amethyst' || ds.ink === 'graphite';
  }

  function mount(hostEl, rawOptions = {}) {
    if (!hostEl) throw new Error('YamirAtlas.mount: hostEl is required');

    const { ITEMS, PROXY_FILTERS } = window.YamirAtlasData;
    const { Plates, LabLabels } = window;
    const { UI, ELECTRODES, PROXY_HINTS, LAB_HINTS } = window.YamirAtlasCopy;

    const byId = Object.fromEntries(ITEMS.map(item => [item.id, item]));
    const filterById = Object.fromEntries(PROXY_FILTERS.map(f => [f.id, f]));

    // Pre-index exact biomarker keys appearing in each item's proxy notes.
    const markerRegexByKey = Object.fromEntries(
      Object.keys(LabLabels).map(key => [key, new RegExp('\\b' + key + '\\b')])
    );
    const markers = Object.entries(LabLabels).map(([id, label]) => {
      const re = markerRegexByKey[id];
      const targetIds = ITEMS
        .filter(item => item.proxies.some(p => re.test(p.note.en) || re.test(p.note.ru)))
        .map(item => item.id);
      return { id, label, targetIds };
    });
    const markerById = Object.fromEntries(markers.map(m => [m.id, m]));
    const itemMarkersById = Object.fromEntries(
      ITEMS.map(item => [
        item.id,
        markers.filter(m => {
          const re = markerRegexByKey[m.id];
          return item.proxies.some(p => re.test(p.note.en) || re.test(p.note.ru));
        })
      ])
    );

    const options = {
      lang: rawOptions.lang === 'en' ? 'en' : 'ru',
      mode: rawOptions.mode === 'brain' ? 'brain' : 'body',
      figure: rawOptions.figure === 'female' ? 'female' : 'male',
      itemId: rawOptions.itemId || '',
      section: ['overview', 'norms', 'signals', 'quiz'].includes(rawOptions.section) ? rawOptions.section : 'overview',
      assetBase: typeof rawOptions.assetBase === 'string' ? rawOptions.assetBase : '',
      platePrefix: typeof rawOptions.platePrefix === 'string' ? rawOptions.platePrefix : '',
      dark: typeof rawOptions.dark === 'boolean' ? rawOptions.dark : isRootDark(),
      onNavigate: typeof rawOptions.onNavigate === 'function' ? rawOptions.onNavigate : null,
      onQuizProgress: typeof rawOptions.onQuizProgress === 'function' ? rawOptions.onQuizProgress : null
    };

    let lang = options.lang;
    let activeFigure = options.figure;
    const t = key => (UI[key] ? UI[key][lang] : key);
    const currentPlate = () => current.mode === 'brain'
      ? Plates.brain
      : (activeFigure === 'female' && Plates.female ? Plates.female : Plates.body);
    const currentPlateFile = () => current.mode === 'brain'
      ? 'brain.png'
      : (activeFigure === 'female' && Plates.female ? 'body-female.png' : 'body.png');
    const lastByMode = { body: 'heart_vessels', brain: 'pfc_af7_af8' };
    let current = byId[options.itemId] || byId[lastByMode[options.mode]];
    let page = options.section;
    let site = '';
    let showAllLinks = false;
    let activeFilter = null; // { kind: 'proxy'|'lab'|'context', id, label: {ru,en}|string, sourceLabel: string, targetIds: string[] }
    let searchScope = 'all';
    let highlightedLink = null;
    let mapState = null; // { parts: { [id]: { point, leader, tag, padding, at } } }
    const seenQuiz = new Map(); // itemId -> Set<questionIndex>

    // Build root container DOM
    hostEl.replaceChildren();
    const root = el('div', 'ym-atlas');
    root.dataset.view = current.mode;
    root.dataset.dark = String(options.dark);

    // 1. Signal Filter Strip
    const filterStrip = el('div', 'ym-filter-strip');
    const filterLabel = el('span', 'ym-filter-label');
    const filterScroll = el('div', 'ym-filter-scroll');
    filterScroll.setAttribute('role', 'group');
    const filterButtons = new Map();
    for (const f of PROXY_FILTERS) {
      const btn = makeBtn('ym-filter-pill', '', () => {
        if (activeFilter && activeFilter.kind === 'proxy' && activeFilter.id === f.id) {
          clearContext();
        } else {
          openProxy(f.id);
        }
      });
      const nameSpan = el('span', 'ym-filter-name', f.label[lang]);
      const cueSpan = el('span', 'ym-filter-cue', PROXY_HINTS[f.id] ? PROXY_HINTS[f.id].cue[lang] : '');
      btn.append(nameSpan, cueSpan);
      btn.title = PROXY_HINTS[f.id] ? PROXY_HINTS[f.id].explain[lang] : '';
      btn.setAttribute('aria-pressed', 'false');
      filterButtons.set(f.id, { btn, nameSpan, cueSpan });
      filterScroll.append(btn);
    }
    filterStrip.append(filterLabel, filterScroll);

    // 2. Contextual Deep-Link Banner (hidden when no filter/context active)
    const contextBanner = el('div', 'ym-context-banner');
    contextBanner.hidden = true;
    contextBanner.setAttribute('role', 'status');
    contextBanner.setAttribute('aria-live', 'polite');

    // 3. Two-column workspace
    const workspace = el('div', 'ym-workspace');

    // 3a. Stage column
    const stageCol = el('section', 'ym-atlas-stage-col');

    const toolbar = el('div', 'ym-toolbar');
    const modesGroup = el('div', 'ym-modes');
    modesGroup.setAttribute('role', 'group');
    const btnModeBody = makeBtn('', '', () => setMode('body'));
    btnModeBody.dataset.mode = 'body';
    const modeBodyText = el('span', '');
    btnModeBody.append(icon('body'), modeBodyText, el('span', 'ym-count', '8'));

    const btnModeBrain = makeBtn('', '', () => setMode('brain'));
    btnModeBrain.dataset.mode = 'brain';
    const modeBrainText = el('span', '');
    btnModeBrain.append(icon('cns_brain'), modeBrainText, el('span', 'ym-count', '6'));
    modesGroup.append(btnModeBody, btnModeBrain);

    const figuresGroup = el('div', 'ym-figures');
    figuresGroup.setAttribute('role', 'group');
    const btnFigFemale = makeBtn('', '', () => setFigure('female'));
    btnFigFemale.dataset.figure = 'female';
    const figFemaleText = el('span', '');
    btnFigFemale.append(icon('female'), figFemaleText);
    const btnFigMale = makeBtn('', '', () => setFigure('male'));
    btnFigMale.dataset.figure = 'male';
    const figMaleText = el('span', '');
    btnFigMale.append(icon('male'), figMaleText);
    figuresGroup.append(btnFigFemale, btnFigMale);

    const btnAllLinks = makeBtn('ym-tool-btn', '', () => {
      showAllLinks = !showAllLinks;
      updateAllLinksBtn();
      renderPathways(highlightedLink);
    });
    const allLinksText = el('span', '');
    btnAllLinks.append(icon('network'), allLinksText);
    btnAllLinks.setAttribute('aria-pressed', 'false');

    const btnSearch = makeBtn('ym-tool-btn', '', () => openSearch(''));
    const searchBtnText = el('span', 'ym-tool-label-search');
    const searchKbd = el('kbd', 'ym-kbd', '/');
    btnSearch.append(icon('search'), searchBtnText, searchKbd);
    btnSearch.setAttribute('aria-haspopup', 'dialog');

    toolbar.append(modesGroup, figuresGroup, btnAllLinks, btnSearch);

    // Stage + SVG layers
    const stage = el('div', 'ym-stage');
    const figure = vec('svg', { class: 'ym-figure', xmlns: SVG_NS, 'aria-hidden': true, focusable: false });
    const defs = vec('defs', {}, figure);

    const fGraphite = vec('filter', {
      id: 'ym-atlas-graphite',
      x: '0',
      y: '0',
      width: '100%',
      height: '100%',
      'color-interpolation-filters': 'sRGB'
    }, defs);
    vec('feColorMatrix', {
      type: 'matrix',
      values: '0 0 0 0 .025  0 0 0 0 .12  0 0 0 0 .16  -.33 -.56 -.25 1.12 0'
    }, fGraphite);

    const fSilver = vec('filter', {
      id: 'ym-atlas-silver',
      x: '0',
      y: '0',
      width: '100%',
      height: '100%',
      'color-interpolation-filters': 'sRGB'
    }, defs);
    vec('feColorMatrix', {
      type: 'matrix',
      values: '0 0 0 0 .79  0 0 0 0 .88  0 0 0 0 .96  -.36 -.67 -.27 1.28 0'
    }, fSilver);

    const tint = vec('linearGradient', { id: 'ym-atlas-tint', x1: '0', x2: '0.76', y1: '0', y2: '1' }, defs);
    vec('stop', { offset: '0', 'stop-color': 'var(--ym-high)' }, tint);
    vec('stop', { offset: '1', 'stop-color': 'var(--ym-low)' }, tint);

    const arrowActive = vec('marker', {
      id: 'ym-atlas-arrow',
      markerWidth: '7',
      markerHeight: '7',
      refX: '5',
      refY: '3',
      orient: 'auto',
      markerUnits: 'strokeWidth'
    }, defs);
    vec('path', { d: 'M0 0 6 3 0 6Z', fill: 'var(--ym-brand)' }, arrowActive);

    const arrowSoft = vec('marker', {
      id: 'ym-atlas-arrow-soft',
      markerWidth: '6.5',
      markerHeight: '6.5',
      refX: '4.8',
      refY: '2.6',
      orient: 'auto',
      markerUnits: 'strokeWidth'
    }, defs);
    vec('path', { d: 'M0 0 5.4 2.6 0 5.2Z', fill: 'var(--ym-brand)' }, arrowSoft);

    const gGuides = vec('g', { class: 'ym-guides' }, figure);
    const gPadding = vec('g', {}, figure);
    const gDrawing = vec('g', {}, figure);
    const gLines = vec('g', {}, figure);
    const gPathwayAll = vec('g', {}, figure);
    const gPathway = vec('g', {}, figure);
    const gPoints = vec('g', {}, figure);

    const captions = el('div', 'ym-captions');
    captions.setAttribute('role', 'group');
    stage.append(figure, captions);

    // Muse Electrode Panel (Brain view)
    const sensorsPanel = el('div', 'ym-sensors');
    sensorsPanel.hidden = true;
    const montage = el('div', 'ym-montage');
    montage.setAttribute('role', 'group');
    const mSvg = vec('svg', { viewBox: '0 0 190 96', fill: 'none', stroke: 'currentColor', 'aria-hidden': true });
    vec('ellipse', { cx: '95', cy: '50', rx: '33', ry: '39' }, mSvg);
    vec('path', { d: 'M88 12L95 4 102 12 M62 43Q51 40 56 56Q58 64 63 60 M128 43Q139 40 134 56Q132 64 127 60' }, mSvg);
    vec('path', { d: 'M95 13V89 M62 50H128', 'stroke-dasharray': '2 3', opacity: '.5' }, mSvg);
    vec('path', { d: 'M73 21H47 M117 21H143 M63 68H47 M127 68H143' }, mSvg);
    const mDots = vec('g', { fill: 'currentColor' }, mSvg);
    const dotCoords = { AF7: [73, 21], AF8: [117, 21], TP9: [63, 68], TP10: [127, 68] };
    const siteDots = {};
    const siteBtns = {};
    montage.append(mSvg);
    for (const code of ['AF7', 'AF8', 'TP9', 'TP10']) {
      const [cx, cy] = dotCoords[code];
      const dot = vec('circle', { 'data-contact': code, cx, cy, r: '3.6' }, mDots);
      siteDots[code] = dot;
      const btn = makeBtn('', code, () => toggleElectrode(code));
      btn.dataset.site = code;
      btn.setAttribute('aria-pressed', 'false');
      siteBtns[code] = btn;
      montage.append(btn);
      for (const node of [dot, btn]) {
        if (node === dot) node.addEventListener('click', () => toggleElectrode(code));
        node.addEventListener('pointerenter', e => {
          if (e.pointerType !== 'touch') {
            dot.classList.add('is-over');
            btn.classList.add('is-over');
          }
        });
        node.addEventListener('pointerleave', () => {
          dot.classList.remove('is-over');
          btn.classList.remove('is-over');
        });
      }
    }

    const sensorsCopy = el('div', 'ym-sensors-copy');
    const siteTitle = el('h3', '');
    siteTitle.setAttribute('aria-live', 'polite');
    const siteZone = el('div', 'ym-sensor-zone');
    siteZone.hidden = true;
    const siteText = el('p', '');
    const siteJumpBtn = makeBtn('ym-sensor-jump', '', () => {
      if (!site || !ELECTRODES[site]) return;
      navigate(ELECTRODES[site].targetId, 'signals');
    });
    siteJumpBtn.hidden = true;
    sensorsCopy.append(siteTitle, siteZone, siteText, siteJumpBtn);
    sensorsPanel.append(montage, sensorsCopy);

    const hintRow = el('div', 'ym-hint');
    const hintText = el('span', '');
    hintRow.append(icon('cursor'), hintText);

    stageCol.append(toolbar, stage, sensorsPanel, hintRow);

    // 3b. Detail sheet column
    const detailCol = el('aside', 'ym-detail');
    const sheet = el('div', 'ym-sheet');
    const sheetTop = el('div', 'ym-sheet-top');
    const categoryEl = el('span', 'ym-category');
    const sheetActions = el('div', 'ym-sheet-actions');

    const btnBackMap = makeBtn('ym-back-to-map', '', () => {
      stageCol.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    const backMapText = el('span', '');
    btnBackMap.append(icon('up'), backMapText);

    const stepper = el('div', 'ym-stepper');
    const btnPrev = makeBtn('ym-round', '', () => stepItem(-1));
    btnPrev.append(icon('prev'));
    const btnNext = makeBtn('ym-round', '', () => stepItem(1));
    btnNext.append(icon('next'));
    stepper.append(btnPrev, btnNext);
    sheetActions.append(btnBackMap, stepper);
    sheetTop.append(categoryEl, sheetActions);

    const heading = el('div', 'ym-heading');
    heading.setAttribute('aria-live', 'polite');
    heading.setAttribute('aria-atomic', 'true');
    const heroIcon = el('div', 'ym-hero-icon');
    const itemTitle = el('h2', 'ym-item-title');
    itemTitle.tabIndex = -1;
    heading.append(heroIcon, itemTitle);

    const subtitleEl = el('p', 'ym-subtitle');

    const tabsRow = el('div', 'ym-tabs');
    tabsRow.setAttribute('role', 'group');
    const tabBtns = {};
    for (const sec of ['overview', 'norms', 'signals', 'quiz']) {
      const btn = makeBtn('', '', () => renderSection(sec));
      btn.dataset.page = sec;
      tabBtns[sec] = btn;
      tabsRow.append(btn);
    }

    const contentHost = el('div', 'ym-content');
    const noticeRow = el('div', 'ym-notice');
    const noticeText = el('span', '');
    noticeRow.append(icon('info'), noticeText);

    sheet.append(sheetTop, heading, subtitleEl, tabsRow, contentHost, noticeRow);
    detailCol.append(sheet);

    workspace.append(stageCol, detailCol);

    // 4. Scoped search dialog
    const dialog = el('dialog', 'ym-atlas-dialog');
    dialog.dataset.dark = String(options.dark);
    const dialogTop = el('div', 'ym-dialog-top');
    const searchTitle = el('h2', '');
    const btnCloseDialog = makeBtn('ym-round', '', () => dialog.close());
    btnCloseDialog.append(icon('close'));
    dialogTop.append(searchTitle, btnCloseDialog);

    const queryBox = el('div', 'ym-query');
    const queryInput = document.createElement('input');
    queryInput.type = 'search';
    queryInput.autocomplete = 'off';
    queryInput.spellcheck = false;
    queryBox.append(icon('search'), queryInput);

    const scopeRow = el('div', 'ym-scope');
    scopeRow.setAttribute('role', 'group');
    const scopeBtns = {};
    for (const sc of ['all', 'found', 'filters', 'labs']) {
      const btn = makeBtn('', '', () => {
        searchScope = sc;
        renderSearch();
      });
      btn.dataset.scope = sc;
      scopeBtns[sc] = btn;
      scopeRow.append(btn);
    }
    const resultsHost = el('div', 'ym-results');
    dialog.append(dialogTop, queryBox, scopeRow, resultsHost);

    dialog.addEventListener('click', e => {
      if (e.target !== dialog) return;
      const r = dialog.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) {
        dialog.close();
      }
    });
    queryInput.addEventListener('input', renderSearch);

    root.append(filterStrip, contextBanner, workspace, dialog);
    hostEl.append(root);

    // Helper functions
    const setPressed = (btn, val) => btn.setAttribute('aria-pressed', String(Boolean(val)));

    function markClass(id, cls, on) {
      if (!id) return;
      root.querySelectorAll('[data-id="' + id + '"]').forEach(n => n.classList.toggle(cls, Boolean(on)));
    }

    function updateAllLinksBtn() {
      setPressed(btnAllLinks, showAllLinks);
      allLinksText.textContent = showAllLinks ? t('hideAllLinks') : t('showAllLinks');
    }

    function translateUI() {
      root.lang = lang;
      filterLabel.textContent = t('filterStripLabel');
      filterScroll.setAttribute('aria-label', t('filterStripLabel'));
      for (const f of PROXY_FILTERS) {
        const entry = filterButtons.get(f.id);
        entry.nameSpan.textContent = f.label[lang];
        entry.cueSpan.textContent = PROXY_HINTS[f.id] ? PROXY_HINTS[f.id].cue[lang] : '';
        entry.btn.title = PROXY_HINTS[f.id] ? PROXY_HINTS[f.id].explain[lang] : '';
      }
      stageCol.setAttribute('aria-label', t('title'));
      modesGroup.setAttribute('aria-label', t('view'));
      modeBodyText.textContent = t('body');
      modeBrainText.textContent = t('brain');
      figuresGroup.setAttribute('aria-label', t('figure'));
      figFemaleText.textContent = t('female');
      figMaleText.textContent = t('male');
      setPressed(btnFigFemale, activeFigure === 'female');
      setPressed(btnFigMale, activeFigure === 'male');
      updateAllLinksBtn();
      searchBtnText.textContent = t('search');
      btnSearch.setAttribute('aria-label', t('search'));
      captions.setAttribute('aria-label', t('select'));
      montage.setAttribute('aria-label', t('electrodes'));
      hintText.textContent = t('hint');
      backMapText.textContent = t('backToMap');
      btnPrev.setAttribute('aria-label', t('prev'));
      btnNext.setAttribute('aria-label', t('next'));
      tabsRow.setAttribute('aria-label', t('sections'));
      for (const sec of ['overview', 'norms', 'signals', 'quiz']) {
        tabBtns[sec].textContent = t(sec);
      }
      noticeText.textContent = t('notice');
      searchTitle.textContent = t('search');
      btnCloseDialog.setAttribute('aria-label', t('close'));
      queryInput.setAttribute('aria-label', t('search'));
      queryInput.placeholder = t('placeholder');
      scopeRow.setAttribute('aria-label', t('search'));
      scopeBtns.all.textContent = t('all');
      scopeBtns.found.textContent = t('map');
      scopeBtns.filters.textContent = t('signals');
      scopeBtns.labs.textContent = t('labs');
      renderElectrodes();
      renderContextBanner();
    }

    function renderElectrodes() {
      const info = site ? ELECTRODES[site] : null;
      if (info) {
        siteTitle.textContent = info.title[lang];
        siteZone.textContent = info.zone[lang];
        siteZone.hidden = false;
        siteText.textContent = info.note[lang];
        const target = byId[info.targetId];
        siteJumpBtn.replaceChildren(
          el('span', '', t('electrodeJump') + ' · ' + target.shortTitle[lang]),
          icon('arrow')
        );
        siteJumpBtn.hidden = false;
      } else {
        siteTitle.textContent = t('electrodes');
        siteZone.hidden = true;
        siteText.textContent = t('signalNote');
        siteJumpBtn.hidden = true;
      }
      for (const code of ['AF7', 'AF8', 'TP9', 'TP10']) {
        setPressed(siteBtns[code], code === site);
        siteDots[code].classList.toggle('is-active', code === site);
        siteBtns[code].setAttribute('aria-label', ELECTRODES[code].title[lang]);
      }
    }

    function toggleElectrode(code) {
      site = site === code ? '' : code;
      renderElectrodes();
    }

    function applyFilterHighlights() {
      const hasTargets = Boolean(activeFilter && activeFilter.targetIds && activeFilter.targetIds.length);
      const targetSet = new Set(hasTargets ? activeFilter.targetIds : []);
      for (const f of PROXY_FILTERS) {
        setPressed(filterButtons.get(f.id).btn, Boolean(activeFilter && activeFilter.kind === 'proxy' && activeFilter.id === f.id));
      }
      if (!mapState) return;
      for (const id of Object.keys(mapState.parts)) {
        const matched = targetSet.has(id);
        markClass(id, 'is-filtered', hasTargets && matched);
        markClass(id, 'is-muted', hasTargets && !matched);
      }
    }

    function renderContextBanner() {
      if (!activeFilter) {
        contextBanner.hidden = true;
        contextBanner.replaceChildren();
        return;
      }
      contextBanner.hidden = false;
      const main = el('div', 'ym-context-main');
      const head = el('div', 'ym-context-head');
      const kickerText = activeFilter.sourceLabel ? t('contextFrom') : t('filterBannerPrefix');
      head.append(
        el('span', 'ym-context-kicker', kickerText),
        el('span', 'ym-context-title', typeof activeFilter.label === 'string' ? activeFilter.label : activeFilter.label[lang])
      );
      if (activeFilter.sourceLabel) {
        head.append(el('span', 'ym-context-source', '· ' + activeFilter.sourceLabel));
      }
      main.append(head);

      const explainText = activeFilter.kind === 'proxy'
        ? (PROXY_HINTS[activeFilter.id] && PROXY_HINTS[activeFilter.id].explain[lang])
        : activeFilter.kind === 'lab'
          ? (LAB_HINTS[activeFilter.id] && LAB_HINTS[activeFilter.id][lang])
          : '';
      if (explainText) {
        main.append(el('p', 'ym-context-explain', explainText));
      }

      if (!activeFilter.targetIds.length) {
        main.append(el('p', 'ym-context-note', t('contextNoLinks')));
      } else {
        const chips = el('div', 'ym-context-chips');
        for (const id of activeFilter.targetIds) {
          const item = byId[id];
          if (!item) continue;
          const isCur = item.id === current.id;
          const otherView = item.mode !== current.mode;
          const cls = 'ym-context-chip' + (isCur ? ' is-current' : '') + (otherView ? ' is-other-view' : '');
          const chip = makeBtn(cls, '', () => navigate(item.id, activeFilter.kind === 'lab' ? 'signals' : 'overview'));
          chip.append(icon(item.id), el('span', '', item.shortTitle[lang]));
          if (otherView) {
            const viewLabel = item.mode === 'brain' ? t('otherViewLabelBrain') : t('otherViewLabelBody');
            chip.title = viewLabel + ' · ' + t('alsoInOtherView');
          }
          chips.append(chip);
        }
        main.append(chips);
      }

      const clearBtn = makeBtn(
        'ym-context-clear',
        activeFilter.sourceLabel ? t('contextReset') : t('clearFilter'),
        clearContext
      );
      contextBanner.replaceChildren(main, clearBtn);
    }

    function bindRegion(node, id, accessible = false) {
      node.dataset.id = id;
      node.addEventListener('click', () => {
        choose(id);
        const top = detailCol.getBoundingClientRect().top;
        if (top < 0 || top > window.innerHeight - 172) {
          window.scrollBy(0, top < 0 ? top - 16 : top - window.innerHeight + 180);
        }
      });
      node.addEventListener('pointerenter', e => {
        if (e.pointerType !== 'touch') markClass(id, 'is-over', true);
      });
      node.addEventListener('pointerleave', () => markClass(id, 'is-over', false));
      if (accessible) {
        node.addEventListener('focus', () => markClass(id, 'is-over', true));
        node.addEventListener('blur', () => markClass(id, 'is-over', false));
      }
    }

    function buildPlate() {
      const mode = current.mode;
      const plate = currentPlate();
      root.dataset.view = mode;
      sensorsPanel.hidden = mode !== 'brain';
      captions.replaceChildren();
      gPadding.replaceChildren();
      gDrawing.replaceChildren();
      gLines.replaceChildren();
      gPoints.replaceChildren();
      gPathwayAll.replaceChildren();
      gPathway.replaceChildren();

      const imgHref = (options.assetBase ? options.assetBase.replace(/\/$/, '') + '/' : '') + options.platePrefix + currentPlateFile();
      vec('image', { href: imgHref, width: plate.width, height: plate.height, class: 'ym-plate' }, gDrawing);

      for (const [id, r] of Object.entries(plate.regions)) {
        const area = vec('g', { class: 'ym-zone' + (r.network ? ' is-network' : '') }, gDrawing);
        vec('path', { class: 'ym-area', d: r.shape }, area);
        if (r.trace) vec('path', { class: 'ym-trace', d: r.trace }, area);
        bindRegion(area, id);

        const tag = el('button', 'ym-tag is-' + r.side + ' is-r' + r.row);
        tag.type = 'button';
        const fullLabel = id === 'pfc_af7_af8' ? byId[id].title[lang].split(' (')[0] : byId[id].shortTitle[lang];
        tag.append(
          icon(id),
          el('span', 'ym-long', fullLabel),
          el('span', 'ym-short', lang === 'en' ? r.label[1] : r.label[0])
        );
        tag.setAttribute('aria-label', fullLabel);
        captions.append(tag);
        bindRegion(tag, id, true);

        const leader = vec('path', { class: 'ym-leader', 'data-id': id }, gLines);
        const padding = vec('circle', { class: 'ym-padding', fill: 'transparent' }, gPadding);
        bindRegion(padding, id);

        const point = vec('g', { class: 'ym-point' }, gPoints);
        vec('circle', { r: 8, fill: 'transparent' }, point);
        const glyph = vec('g', { class: 'ym-glyph' }, point);
        for (const [cls, radius] of [['ym-halo', 12], ['ym-ring', 7.4], ['ym-dot', 3.6]]) {
          vec('circle', { r: radius, class: cls }, glyph);
        }
        bindRegion(point, id);

        mapState.parts[id] = { point, leader, tag, padding, at: [0, 0] };
      }

      layoutPlate();
      applyFilterHighlights();
    }

    function layoutPlate() {
      if (!mapState) return;
      const rect = stage.getBoundingClientRect();
      const w = rect.width;
      const h = rect.height;
      if (w < 10 || h < 10) return;

      const brain = current.mode === 'brain';
      const plate = currentPlate();
      const scale = Math.min(
        (brain ? Math.max(h - 110, 175) : h * 0.99) / plate.height,
        w * (brain ? 0.91 : 0.74) / plate.width
      );
      const x = (w - plate.width * scale) / 2;
      const y = (h - plate.height * scale) / 2;

      gDrawing.setAttribute('transform', 'translate(' + x + ' ' + y + ') scale(' + scale + ')');
      gGuides.replaceChildren();
      const radius = Math.min(w * 0.415, h * 0.445);
      for (const z of [1, 0.815]) {
        vec('circle', { cx: w / 2, cy: h / 2, r: radius * z, 'stroke-dasharray': z === 1 ? '2 6' : 'none' }, gGuides);
      }

      for (const [id, r] of Object.entries(plate.regions)) {
        const part = mapState.parts[id];
        if (!part) continue;
        const { point, leader, tag, padding } = part;
        const px = x + r.pin[0] * scale;
        const py = y + r.pin[1] * scale;
        part.at = [px, py];

        const left = r.side === 'left';
        const dir = left ? 1 : -1;
        const bx = tag.offsetLeft + (left ? tag.offsetWidth : 0);
        const by = tag.offsetTop;
        const dx = Math.abs(px - bx);
        const dy = Math.abs(py - by);
        const knee = px - dir * Math.min(dx * 0.6, dy);

        point.setAttribute('transform', 'translate(' + px + ' ' + py + ')');
        padding.setAttribute('cx', px);
        padding.setAttribute('cy', py);
        padding.setAttribute('r', w < 510 ? (brain ? 14 : 16) : 21);

        if (brain) {
          const cRect = tag.getBoundingClientRect();
          const tx = cRect.left - rect.left + cRect.width / 2;
          const ty = by + (by < h / 2 ? 1 : -1) * cRect.height / 2;
          const ex = tx + (px - tx) * 0.74;
          leader.setAttribute('d', 'M' + tx + ' ' + ty + 'L' + ex + ' ' + (ty + (py - ty) * 0.42) + 'L' + px + ' ' + py);
        } else {
          leader.setAttribute('d', 'M' + bx + ' ' + by + 'H' + knee + 'L' + px + ' ' + py);
        }
      }

      renderPathways(highlightedLink);
    }

    function buildCurvePath(fromId, toId) {
      if (!mapState || !mapState.parts[fromId] || !mapState.parts[toId]) return null;
      const [x, y] = mapState.parts[fromId].at;
      const [u, v] = mapState.parts[toId].at;
      const angle = Math.atan2(v - y, u - x);
      const bend = Math.min(60, Math.hypot(u - x, v - y) * 0.26);
      const cx = (x + u) / 2 - bend * Math.sin(angle);
      const cy = (y + v) / 2 + bend * Math.cos(angle);
      const end = Math.atan2(v - cy, u - cx);
      return 'M' + x + ' ' + y + ' Q' + cx + ' ' + cy + ' ' + (u - 15 * Math.cos(end)) + ' ' + (v - 15 * Math.sin(end));
    }

    function renderPathways(activeLink) {
      if (highlightedLink) markClass(highlightedLink.targetId, 'is-linked', false);
      highlightedLink = activeLink || null;
      gPathwayAll.replaceChildren();
      gPathway.replaceChildren();

      if (!mapState) return;

      for (const id of Object.keys(mapState.parts)) {
        markClass(id, 'is-fan-target', false);
      }

      if (showAllLinks) {
        const dimCls = highlightedLink ? ' is-dimmed' : '';
        for (const conn of current.connections) {
          if (highlightedLink && conn.targetId === highlightedLink.targetId) continue;
          const d = buildCurvePath(current.id, conn.targetId);
          if (!d) continue;
          markClass(conn.targetId, 'is-fan-target', true);
          vec('path', { d, class: 'ym-pathway ym-pathway-all-base' + dimCls }, gPathwayAll);
          const attrs = { d, class: 'ym-pathway ym-pathway-all' + dimCls };
          if (conn.relation === 'correlates') attrs['stroke-dasharray'] = '5 5';
          else attrs['marker-end'] = 'url(#ym-atlas-arrow-soft)';
          vec('path', attrs, gPathwayAll);
        }
      }

      if (highlightedLink && mapState.parts[highlightedLink.targetId]) {
        const d = buildCurvePath(current.id, highlightedLink.targetId);
        if (d) {
          markClass(highlightedLink.targetId, 'is-linked', true);
          vec('path', { d, class: 'ym-pathway ym-pathway-base' }, gPathway);
          const attrs = { d, class: 'ym-pathway ym-pathway-active' };
          if (highlightedLink.relation === 'correlates') attrs['stroke-dasharray'] = '3 6';
          else attrs['marker-end'] = 'url(#ym-atlas-arrow)';
          vec('path', attrs, gPathway);
        }
      }
    }

    function choose(id, section = 'overview', forceRebuild = false) {
      const item = byId[id];
      if (!item) return;
      const changedPlate = !mapState || item.mode !== current.mode || forceRebuild;
      renderPathways(null);
      markClass(current.id, 'is-chosen', false);

      current = item;
      lastByMode[item.mode] = item.id;

      if (changedPlate) {
        mapState = { parts: {} };
        buildPlate();
      }

      markClass(id, 'is-chosen', true);
      for (const [key, p] of Object.entries(mapState.parts)) {
        setPressed(p.tag, key === id);
      }
      setPressed(btnModeBody, item.mode === 'body');
      setPressed(btnModeBrain, item.mode === 'brain');
      setPressed(btnFigFemale, activeFigure === 'female');
      setPressed(btnFigMale, activeFigure === 'male');

      const siblings = ITEMS.filter(x => x.mode === item.mode);
      const badge = item.mode === 'body' ? t('badgeBody') : t('structure');
      categoryEl.textContent = badge + '  ·  ' + pad2(siblings.indexOf(item) + 1) + ' / ' + pad2(siblings.length);
      heroIcon.replaceChildren(icon(id));
      itemTitle.textContent = item.mode === 'brain' && item.id !== 'salience_hpa'
        ? item.title[lang].split(' (')[0]
        : item.shortTitle[lang];
      itemTitle.title = item.title[lang];
      subtitleEl.textContent = item.subtitle[lang];

      renderSection(section);
      renderContextBanner();
      applyFilterHighlights();

      if (options.onNavigate) {
        options.onNavigate({ mode: item.mode, itemId: item.id, section: page });
      }
    }

    function navigate(id, section) {
      const item = byId[id];
      if (!item) return;
      const switchView = current.mode !== item.mode;
      choose(id, section || 'overview');
      if (switchView && section !== 'signals') {
        mapState.parts[id].tag.focus({ preventScroll: true });
        return;
      }
      itemTitle.focus({ preventScroll: true });
      const { top } = detailCol.getBoundingClientRect();
      if (top < 0 || top > window.innerHeight - 245) {
        detailCol.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }

    function stepItem(delta) {
      const list = ITEMS.filter(i => i.mode === current.mode);
      const idx = list.indexOf(current);
      choose(list[(idx + delta + list.length) % list.length].id, page);
    }

    function makeJump(id, label, cls = '') {
      const btn = makeBtn('ym-jump ' + cls, label, () => navigate(id));
      btn.append(icon('arrow'));
      return btn;
    }

    function renderRelationRow(link) {
      const target = byId[link.targetId];
      const isCorr = link.relation === 'correlates';
      const detail = el('details', 'ym-link');
      detail.dataset.to = target.id;
      const summary = el('summary');
      const verb = el('span', 'ym-verb', t(link.relation));
      verb.append(icon(isCorr ? 'association' : 'arrow'));
      summary.append(verb, el('span', '', target.shortTitle[lang]), icon('down'));
      summary.setAttribute('aria-label', current.shortTitle[lang] + ' · ' + t(link.relation) + ' · ' + target.shortTitle[lang]);

      detail.append(
        summary,
        el('p', '', link.summary[lang]),
        makeJump(target.id, t('go') + ' · ' + target.shortTitle[lang])
      );

      const reset = () => {
        const open = contentHost.querySelector('.ym-link[open]');
        renderPathways(open ? current.connections.find(c => c.targetId === open.dataset.to) : null);
      };
      detail.addEventListener('pointerenter', e => {
        if (e.pointerType !== 'touch') renderPathways(link);
      });
      detail.addEventListener('pointerleave', reset);
      summary.addEventListener('focus', () => renderPathways(link));
      summary.addEventListener('blur', reset);
      detail.addEventListener('toggle', () => {
        if (!detail.isConnected) return;
        if (detail.open) {
          contentHost.querySelectorAll('.ym-link[open]').forEach(d => {
            if (d !== detail) d.open = false;
          });
          renderPathways(link);
        } else {
          reset();
        }
      });
      return detail;
    }

    function renderSection(section) {
      page = ['overview', 'norms', 'signals', 'quiz'].includes(section) ? section : 'overview';
      renderPathways(null);
      for (const sec of ['overview', 'norms', 'signals', 'quiz']) {
        setPressed(tabBtns[sec], sec === page);
      }
      contentHost.replaceChildren();

      if (page === 'overview') {
        if (current.id === 'cns_brain') {
          contentHost.append(makeJump(lastByMode.brain, t('closeup'), 'ym-expand-view'));
        }
        contentHost.append(el('p', '', current.howItWorks[lang]));
        const relHead = el('div', 'ym-rel-title');
        relHead.append(el('h3', '', t('links')), el('span', 'ym-rel-count', String(current.connections.length)));
        contentHost.append(relHead, ...current.connections.map(renderRelationRow));
        if (current.mode === 'brain') {
          contentHost.append(makeJump(lastByMode.body, t('back')));
        }
      } else if (page === 'norms') {
        contentHost.append(el('h3', '', t('hNorms')));
        const timeRow = el('div', 'ym-pair');
        timeRow.append(icon('clock'), el('span', '', t('time') + ' · ' + current.timeScale[lang]));
        contentHost.append(timeRow, ...current.normsAndRhythms.map(n => el('p', '', n[lang])));
        contentHost.append(el('div', 'ym-pair', current.chapters.map(c => t('chapterPrefix') + c).join(' · ') + ' · ' + current.evidenceGrade));
      } else if (page === 'signals') {
        const limit = el('div', 'ym-boundary');
        limit.append(el('h3', '', t('limit')), el('p', '', current.sensorBoundary[lang]));
        contentHost.append(limit);
        for (const row of current.proxies) {
          const part = el('div', 'ym-signal');
          part.append(el('h3', '', row.name[lang]), el('p', '', row.note[lang]));
          contentHost.append(part);
        }
        const detected = itemMarkersById[current.id] || [];
        if (detected.length) {
          const mWrap = el('div', 'ym-marker-section');
          mWrap.append(el('h3', '', t('detectedMarkers')));
          const chipRow = el('div', 'ym-marker-chips');
          for (const m of detected) {
            const isAct = Boolean(activeFilter && activeFilter.kind === 'lab' && activeFilter.id === m.id);
            const chip = makeBtn('ym-marker-chip', '', () => openMarker(m.id));
            chip.append(icon('lab'), el('span', '', m.label[lang]));
            chip.title = LAB_HINTS[m.id] ? LAB_HINTS[m.id][lang] : '';
            setPressed(chip, isAct);
            chipRow.append(chip);
          }
          mWrap.append(chipRow);
          contentHost.append(mWrap);
        }
      } else {
        const seen = seenQuiz.get(current.id) || new Set();
        const total = current.selfCheck.length;
        const meta = el('div', 'ym-quiz-meta');
        const counter = el('span', 'ym-quiz-count', t('quizProgress') + ' ' + seen.size + ' ' + t('quizOf') + ' ' + total);
        const resetBtn = makeBtn('ym-quiz-reset', t('quizReset'), () => {
          contentHost.querySelectorAll('.ym-question[open]').forEach(d => { d.open = false; });
        });
        meta.append(counter, resetBtn);
        contentHost.append(el('h3', '', t('hSelfCheck')), meta);

        current.selfCheck.forEach((entry, idx) => {
          const detail = el('details', 'ym-question' + (seen.has(idx) ? ' is-seen' : ''));
          const q = el('summary', '', entry.q[lang]);
          q.append(icon('down'));
          detail.append(q, el('p', '', entry.a[lang]));
          detail.addEventListener('toggle', () => {
            if (!detail.open) return;
            const curSet = seenQuiz.get(current.id) || new Set();
            if (!curSet.has(idx)) {
              curSet.add(idx);
              seenQuiz.set(current.id, curSet);
              detail.classList.add('is-seen');
              counter.textContent = t('quizProgress') + ' ' + curSet.size + ' ' + t('quizOf') + ' ' + total;
              if (options.onQuizProgress) {
                options.onQuizProgress({ itemId: current.id, seen: curSet.size, total });
              }
            }
          });
          contentHost.append(detail);
        });
      }
    }

    // Search dialog
    function makeResultItem(item, section) {
      const row = makeBtn('', '', () => {
        dialog.close();
        navigate(item.id, section);
      });
      row.append(icon(item.id), el('span', '', item.title[lang]), icon('next'));
      return row;
    }

    function showFilterResults(kind, entry) {
      const backBtn = makeBtn('ym-return', t('results'), () => {
        renderSearch();
        queryInput.focus();
      });
      backBtn.prepend(icon('prev'));
      resultsHost.replaceChildren(backBtn, el('h3', '', entry.label[lang]));
      const detailHint = kind === 'labs'
        ? (LAB_HINTS[entry.id] && LAB_HINTS[entry.id][lang])
        : (PROXY_HINTS[entry.id] && PROXY_HINTS[entry.id].explain[lang]);
      if (detailHint) resultsHost.append(el('p', '', detailHint));
      if (!entry.targetIds.length) {
        resultsHost.append(el('p', '', t('empty')));
        const cta = makeBtn('ym-highlight-cta', t('highlightOnMap'), () => {
          dialog.close();
          if (kind === 'labs') openMarker(entry.id);
          else openProxy(entry.id);
        });
        cta.prepend(icon('info'));
        resultsHost.append(cta);
      } else {
        const cta = makeBtn('ym-highlight-cta', t('highlightOnMap'), () => {
          dialog.close();
          if (kind === 'labs') openMarker(entry.id);
          else openProxy(entry.id);
        });
        cta.prepend(icon('network'));
        resultsHost.append(
          cta,
          el('p', '', t('related')),
          ...entry.targetIds.map(id => makeResultItem(byId[id], kind === 'labs' ? 'signals' : 'overview'))
        );
      }
      resultsHost.append(el('p', '', t('notice')));
      resultsHost.scrollTop = 0;
      backBtn.focus();
    }

    function renderSearch() {
      const q = normalize(queryInput.value);
      const matches = (...strings) => !q || strings.some(s => normalize(s).includes(q));
      resultsHost.replaceChildren();
      for (const sc of ['all', 'found', 'filters', 'labs']) {
        setPressed(scopeBtns[sc], sc === searchScope);
      }

      const organs = ITEMS.filter(i =>
        matches(...Object.values(i.title), ...Object.values(i.shortTitle), ...Plates[i.mode].regions[i.id].label)
      );
      if ((searchScope === 'all' || searchScope === 'found') && organs.length) {
        resultsHost.append(el('h3', '', t('found')), ...organs.map(i => makeResultItem(i, 'overview')));
      }

      for (const [kind, rows] of [['filters', PROXY_FILTERS], ['labs', markers]]) {
        if (searchScope !== 'all' && searchScope !== kind) continue;
        const hits = rows.filter(f => {
          const hintObj = kind === 'filters' ? PROXY_HINTS[f.id] : null;
          const labHint = kind === 'labs' ? LAB_HINTS[f.id] : null;
          const extras = hintObj
            ? [hintObj.cue.ru, hintObj.cue.en, hintObj.explain.ru, hintObj.explain.en]
            : labHint
              ? [labHint.ru, labHint.en]
              : [];
          return matches(f.id, f.label.ru, f.label.en, ...extras);
        });
        if (!hits.length) continue;
        resultsHost.append(el('h3', '', t(kind) + ' · ' + hits.length));
        for (const f of hits) {
          const row = makeBtn('', '', () => showFilterResults(kind, f));
          const titleWrap = el('span', '', f.label[lang]);
          const hintText = kind === 'filters'
            ? (PROXY_HINTS[f.id] ? PROXY_HINTS[f.id].explain[lang] : '')
            : (LAB_HINTS[f.id] ? LAB_HINTS[f.id][lang] : '');
          const subParts = [];
          if (hintText) subParts.push(hintText);
          if (!f.targetIds.length) subParts.push(t('empty'));
          if (subParts.length) titleWrap.append(el('small', '', subParts.join(' · ')));
          row.append(icon(kind === 'filters' ? 'salience_hpa' : 'lab'), titleWrap, icon('next'));
          resultsHost.append(row);
        }
      }

      if (!resultsHost.childElementCount) {
        resultsHost.append(el('p', '', t('none')));
      }
      resultsHost.scrollTop = 0;
    }

    // Public controller methods
    function openSearch(initialQuery = '') {
      searchScope = 'all';
      queryInput.value = initialQuery || '';
      renderSearch();
      dialog.showModal();
      queryInput.focus();
    }

    function openProxy(proxyId, sourceLabel = '') {
      const f = filterById[proxyId];
      if (!f) return;
      activeFilter = {
        kind: 'proxy',
        id: f.id,
        label: f.label,
        sourceLabel: sourceLabel || '',
        targetIds: f.targetIds.slice()
      };
      // Jump to first target if current item is not among them.
      if (f.targetIds.length && !f.targetIds.includes(current.id)) {
        const preferredInView = f.targetIds.find(id => byId[id] && byId[id].mode === current.mode);
        choose(preferredInView || f.targetIds[0], page === 'signals' ? 'signals' : 'overview');
      } else {
        renderContextBanner();
        applyFilterHighlights();
      }
    }

    function openMarker(markerKey, sourceLabel = '') {
      const m = markerById[markerKey];
      if (!m) return;
      activeFilter = {
        kind: 'lab',
        id: m.id,
        label: m.label,
        sourceLabel: sourceLabel || '',
        targetIds: m.targetIds.slice()
      };
      if (m.targetIds.length) {
        const preferred = m.targetIds.find(id => id === current.id) ||
          m.targetIds.find(id => byId[id] && byId[id].mode === current.mode) ||
          m.targetIds[0];
        choose(preferred, 'signals');
      } else {
        renderContextBanner();
        applyFilterHighlights();
        if (page === 'signals') renderSection('signals');
      }
    }

    function openElectrode(siteCode) {
      const code = String(siteCode || '').toUpperCase();
      if (!ELECTRODES[code]) return;
      site = code;
      const targetId = ELECTRODES[code].targetId;
      choose(targetId, 'signals');
      renderElectrodes();
    }

    function clearContext() {
      activeFilter = null;
      renderContextBanner();
      applyFilterHighlights();
      if (page === 'signals') renderSection('signals');
    }

    function setLang(nextLang) {
      lang = nextLang === 'en' ? 'en' : 'ru';
      translateUI();
      choose(current.id, page, true);
    }

    function setDark(isDark) {
      const flag = String(Boolean(isDark));
      root.dataset.dark = flag;
      dialog.dataset.dark = flag;
    }

    function setMode(mode) {
      const nextMode = mode === 'brain' ? 'brain' : 'body';
      choose(lastByMode[nextMode], 'overview');
    }

    function setFigure(next) {
      const nextFigure = next === 'female' ? 'female' : 'male';
      if (nextFigure === activeFigure) return;
      activeFigure = nextFigure;
      setPressed(btnFigFemale, activeFigure === 'female');
      setPressed(btnFigMale, activeFigure === 'male');
      if (current.mode === 'body') {
        const keepLink = highlightedLink;
        choose(current.id, page, true);
        if (keepLink) renderPathways(keepLink);
      }
    }

    function openItem(itemId, section) {
      if (!byId[itemId]) return;
      choose(itemId, section || 'overview');
    }

    // Keyboard shortcuts
    const onKeyDown = e => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
      const inEditable = tag === 'input' || tag === 'textarea' || (e.target && e.target.isContentEditable);
      if (e.key === '/' && !dialog.open && !inEditable) {
        e.preventDefault();
        openSearch('');
      } else if (e.key === '[' && !dialog.open && !inEditable) {
        e.preventDefault();
        stepItem(-1);
      } else if (e.key === ']' && !dialog.open && !inEditable) {
        e.preventDefault();
        stepItem(1);
      } else if (e.key === 'Escape' && !dialog.open && activeFilter) {
        clearContext();
      }
    };
    document.addEventListener('keydown', onKeyDown);

    const resizeObserver = new ResizeObserver(layoutPlate);
    resizeObserver.observe(stage);

    translateUI();
    choose(current.id, page, true);

    return {
      setLang,
      setDark,
      setMode,
      setFigure,
      openItem,
      openProxy,
      openMarker,
      openElectrode,
      openSearch,
      clearContext,
      destroy() {
        resizeObserver.disconnect();
        document.removeEventListener('keydown', onKeyDown);
        hostEl.replaceChildren();
      }
    };
  }

  window.YamirAtlas = { mount };
})();
