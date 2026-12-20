(() => {
  "use strict";

  /* YAMIR 3D Body & CNS Atlas — Bilingual Educational Dataset (v0.10 preview)
   * Pure author synthesis for Apache-2.0 / MIT distribution.
   * Strict epistemic guardrails: not_a_diagnosis, sensor != organ.
   * Zero Cyrillic characters inside any `en` field.
   */

  const UI = {
    ru: {
      brandTitle: "Атлас организма и ЦНС",
      brandSub: "Обучающая 3D-модель для раздела «Я» · v0.10 превью",
      modeBody: "Весь организм (8)",
      modeBrain: "Мозг и ЦНС (6)",
      proxyBarLabel: "Перейти по показателю или датчику:",
      stageHint: "Тяните для поворота · Нажмите на орган или зону мозга",
      camFront: "Спереди",
      camSide: "Профиль",
      camReset: "Сброс",
      legendBoundary: "Обучающая схема C4–C5 · Сенсор ≠ диагноз органа",
      triangles: "треуг.",
      badgeBody: "Система тела",
      badgeBrain: "Зона мозга и ЦНС",
      chapterPrefix: "П-",
      openBrainCloseUp: "Открыть крупный план «Мозг и ЦНС» →",
      backToBody: "← Вернуться к модели всего организма",
      tabMechanism: "Устройство и связи",
      tabNorms: "Нормы и наука",
      tabProxies: "Датчики и анализы",
      hHowItWorks: "Как это устроено",
      hConnections: "Что на что влияет (нажмите для перехода)",
      hNorms: "Ориентиры, ритмы и разбор мифов",
      hProxies: "Косвенные прокси в системе",
      hBoundary: "Где останавливается датчик (сенсор ≠ орган)",
      hSelfCheck: "Вопросы для самопроверки",
      rel_regulates: "регулирует",
      rel_modulates: "модулирует",
      rel_correlates: "коррелирует",
      footerNote: "100% локально и офлайн · Без внешних загрузок и нейросетей · Только образовательная модель",
      footerLicense: "Apache-2.0 / MIT preview",
    },
    en: {
      brandTitle: "Atlas of Body & CNS",
      brandSub: "Educational 3D model for the Me screen · v0.10 preview",
      modeBody: "Whole body (8)",
      modeBrain: "Brain & CNS (6)",
      proxyBarLabel: "Jump by biomarker or sensor:",
      stageHint: "Drag to rotate · Click an organ or brain structure",
      camFront: "Front",
      camSide: "Side",
      camReset: "Reset",
      legendBoundary: "Educational map C4–C5 · Sensor != organ diagnosis",
      triangles: "tris",
      badgeBody: "Body system",
      badgeBrain: "Brain & CNS zone",
      chapterPrefix: "Ch. ",
      openBrainCloseUp: "Open Brain & CNS close-up →",
      backToBody: "← Back to whole-body view",
      tabMechanism: "Mechanism & links",
      tabNorms: "Norms & science",
      tabProxies: "Sensors & labs",
      hHowItWorks: "How it works",
      hConnections: "Directed influences (click to jump)",
      hNorms: "Reference ranges, rhythms & myths",
      hProxies: "Indirect proxies in the hub",
      hBoundary: "Where the sensor stops (sensor != organ)",
      hSelfCheck: "Self-check questions",
      rel_regulates: "regulates",
      rel_modulates: "modulates",
      rel_correlates: "correlates",
      footerNote: "100% local & offline · Zero external requests or LLM calls · Educational model only",
      footerLicense: "Apache-2.0 / MIT preview",
    },
  };

  const PROXY_FILTERS = [
    { id: "hrv", label: { ru: "HRV / ВСР", en: "HRV" }, targetIds: ["brainstem_vagus", "autonomic_stress", "heart_vessels"] },
    { id: "muse_eeg", label: { ru: "ЭЭГ / fNIRS", en: "EEG / fNIRS" }, targetIds: ["pfc_af7_af8", "thalamocortical", "cns_brain"] },
    { id: "co2", label: { ru: "CO₂ и дыхание", en: "CO₂ & breathing" }, targetIds: ["lungs_gas", "cns_brain"] },
    { id: "light", label: { ru: "Свет и ритм", en: "Light & rhythm" }, targetIds: ["circadian_light", "scn_pineal"] },
    { id: "pvt", label: { ru: "PVT / Go-No-Go", en: "PVT / Go-No-Go" }, targetIds: ["pfc_af7_af8", "cns_brain", "salience_hpa"] },
    { id: "ferritin", label: { ru: "Ферритин / Hb", en: "Ferritin / Hb" }, targetIds: ["immune_blood", "lungs_gas", "cns_brain"] },
    { id: "ldl", label: { ru: "ЛПНП / ЛПВП", en: "LDL / HDL" }, targetIds: ["heart_vessels", "metabolism_liver_gi"] },
    { id: "glucose", label: { ru: "Глюкоза / АЛТ", en: "Glucose / ALT" }, targetIds: ["metabolism_liver_gi"] },
    { id: "creatinine", label: { ru: "Креатинин / T°", en: "Creatinine / Temp" }, targetIds: ["kidneys_fluid_thermo"] },
    { id: "hs_crp", label: { ru: "hs-CRP / СОЭ", en: "hs-CRP / ESR" }, targetIds: ["immune_blood", "autonomic_stress"] },
  ];

  const ITEMS = [
    /* ==================== 8 WHOLE-BODY SYSTEMS ==================== */
    {
      id: "cns_brain",
      mode: "body",
      colorKey: "violet",
      chapters: ["05", "07", "12"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Мозг и ЦНС", en: "Brain & CNS" },
      title: { ru: "Центральная нервная система и мозг", en: "Central Nervous System & Brain" },
      subtitle: {
        ru: "Интеграция сигналов тела, циклы сна и перестройка связей при обучении",
        en: "Integration of bodily signals, sleep cycles and learning plasticity",
      },
      timeScale: { ru: "мс–мин → часы–недели", en: "ms–min → hours–weeks" },
      howItWorks: {
        ru: "ЦНС объединяет внешние сенсорные входы и внутренние висцеральные сигналы (интероцепцию), организует смену сна и бодрствования через давление сна (процесс S) и циркадный драйв (процесс C), а также перестраивает синаптические веса при обучении (LTP/LTD и системная консолидация). Мозг — активный участник общего обмена веществ через гематоэнцефалический барьер, а не изолированный диспетчер.",
        en: "The CNS integrates external sensory inputs and internal visceral signals (interoception), coordinates sleep-wake states through homeostatic sleep pressure (Process S) and circadian drive (Process C), and updates synaptic weights during learning (LTP/LTD and systems consolidation). The brain participates in whole-body metabolism across the blood-brain barrier rather than acting as an isolated top-down controller.",
      },
      connections: [
        {
          targetId: "autonomic_stress",
          relation: "regulates",
          summary: {
            ru: "Сети ствола, гипоталамуса и коры задают нисходящую модуляцию симпатики и блуждающего нерва.",
            en: "Brainstem, hypothalamic, and cortical networks provide descending modulation of sympathetic and vagal circuits.",
          },
        },
        {
          targetId: "circadian_light",
          relation: "regulates",
          summary: {
            ru: "Супрахиазмальное ядро синхронизирует суточные ритмы бодрствования, температуры и гормонов.",
            en: "The suprachiasmatic nucleus synchronizes daily rhythms of arousal, temperature, and endocrine timing.",
          },
        },
        {
          targetId: "lungs_gas",
          relation: "modulates",
          summary: {
            ru: "Хеморецепторы ствола и корковый контроль подстраивают вентиляцию по CO₂ и pH.",
            en: "Central brainstem chemoreceptors and voluntary cortical drive modulate ventilation according to CO₂ and pH.",
          },
        },
        {
          targetId: "metabolism_liver_gi",
          relation: "correlates",
          summary: {
            ru: "Перенос глюкозы через ГЭБ и инсулиновая сигнализация нейронов сопряжены с периферическим обменом.",
            en: "Blood-brain barrier glucose transport and neuro-glial insulin signaling co-vary with peripheral energy flux.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Ориентир сна для взрослых — обычно 7–9 ч; гомеостатическое давление сна растёт при бодрствовании, но вечером субъективную усталость может маскировать циркадный подъём бодрствования (процесс C).",
          en: "Adult sleep need typically spans 7–9 h; homeostatic sleep pressure accumulates during waking, yet evening alertness is temporarily masked by circadian wake drive (Process C).",
        },
        {
          ru: "Разбор мифов: узнавание текста при повторном чтении не доказывает усвоения (работает активное извлечение), а кофеин не заменяет сон — он лишь блокирует аденозиновые рецепторы, не устраняя долг сна.",
          en: "Myths vs facts: fluent recognition during rereading does not prove mastery (active retrieval does), and caffeine does not replace sleep—it blocks adenosine receptors without clearing sleep debt.",
        },
      ],
      proxies: [
        {
          name: { ru: "Носимые устройства и ЭЭГ", en: "Wearables & headband EEG" },
          note: {
            ru: "4-канальная ЭЭГ/оптика (AF7/AF8/TP9/TP10: delta_raw_pct, aperiodic_chi_mean, engagement_mean), длительность, эффективность и оценки стадий сна.",
            en: "4-channel EEG/optics (AF7/AF8/TP9/TP10: delta_raw_pct, aperiodic_chi_mean, engagement_mean), sleep duration, efficiency, and stage estimates.",
          },
        },
        {
          name: { ru: "Когнитивные пробы (60 с)", en: "Cognitive checks (60 s)" },
          note: {
            ru: "PVT-Lite (медиана реакции и срывы), Go/No-Go (тормозной контроль), DSST-Lite (скорость переработки).",
            en: "PVT-Lite (median RT and lapses), Go/No-Go (inhibitory control), DSST-Lite (processing speed).",
          },
        },
        {
          name: { ru: "Среда спальни и лаборатория", en: "Bedroom environment & lab panels" },
          note: {
            ru: "CO₂, освещённость, температура; в анализах крови — b12, vitamin_d, ferritin, tsh, glucose, magnesium.",
            en: "CO₂, illuminance, temperature; blood markers: b12, vitamin_d, ferritin, tsh, glucose, magnesium.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Бытовая 4-канальная ЭЭГ и алгоритмические стадии сна часов не заменяют клиническую полисомнографию и не измеряют «процент нейропластичности» или локальные синаптические изменения. Когнитивные пробы фиксируют срез поведения, а не структуру мозга.",
        en: "Consumer 4-channel EEG and watch-estimated sleep stages are not clinical polysomnography and cannot measure synaptic plasticity directly. 60 s cognitive tasks capture behavioral snapshots, not organ pathology.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему вечером иногда наступает временный прилив бодрости после тяжёлого дня?",
            en: "Why can alertness temporarily rise in the evening despite a tiring day?",
          },
          a: {
            ru: "Накопленное давление сна (процесс S) временно маскируется циркадным сигналом бодрствования (процесс C), но потребность во сне никуда не исчезла.",
            en: "Accumulated homeostatic sleep pressure (Process S) is transiently masked by circadian wake maintenance (Process C); sleep need has not vanished.",
          },
        },
        {
          q: {
            ru: "Почему надпись «мало глубокого сна» на часах не доказывает сбой нейропластичности?",
            en: "Why does a watch reporting low deep sleep not prove impaired neuroplasticity?",
          },
          a: {
            ru: "Часы выдают алгоритмическую оценку по движению и PPG, а не прямую ЭЭГ-архитектуру ПСГ или синаптические показатели.",
            en: "Wearables produce algorithmic estimates from motion and PPG rather than PSG EEG architecture or synaptic measurements.",
          },
        },
      ],
    },
    {
      id: "autonomic_stress",
      mode: "body",
      colorKey: "amber",
      chapters: ["02", "06"],
      evidenceGrade: "C4",
      shortTitle: { ru: "Вегетатика и стресс", en: "Autonomic & stress" },
      title: { ru: "Автономная нервная система и стресс-ответ", en: "Autonomic Nervous System, Vagus & Stress Response" },
      subtitle: {
        ru: "Баланс обратных связей, барорефлекс, блуждающий нерв и ось HPA",
        en: "Feedback loops, baroreflex, vagus nerve and HPA axis",
      },
      timeScale: { ru: "сек–мин → мин–часы", en: "sec–min → min–hours" },
      howItWorks: {
        ru: "Гомеостаз опирается на замкнутые петли обратной связи и опережающую регуляцию, где регулируемая переменная (например, АД) отделена от исполнительной (ЧСС). Симпатический и парасимпатический отделы не работают как один «ползунок»: эффект задаётся типом рецепторов ткани. Стресс разделяют на внешний стимул, субъективную оценку угрозы и физиологический ответ (вегетативный и гормональный — ось HPA).",
        en: "Homeostasis operates via closed feedback loops and feedforward anticipation, separating regulated variables (e.g., blood pressure) from effectors (e.g., heart rate). Sympathetic and parasympathetic branches do not act as a single reciprocal slider; tissue responses depend on receptor subtypes. Stress spans external stressor, subjective appraisal, and multi-system physiological response (autonomic and HPA axis).",
      },
      connections: [
        {
          targetId: "heart_vessels",
          relation: "regulates",
          summary: {
            ru: "Барорефлекторная дуга через ствол мозга подстраивает ЧСС и тонус артериол ради стабильного давления.",
            en: "Brainstem baroreflex loops adjust heart rate, contractility, and arteriolar tone to stabilize blood pressure.",
          },
        },
        {
          targetId: "metabolism_liver_gi",
          relation: "modulates",
          summary: {
            ru: "Катехоламины и кортизол мобилизуют топливо, а вагальные пути модулируют моторику и секрецию ЖКТ.",
            en: "Catecholamines and cortisol shift glucose mobilization and lipolysis, while vagal efferents modulate GI motility.",
          },
        },
        {
          targetId: "immune_blood",
          relation: "modulates",
          summary: {
            ru: "Нейроэндокринные сигналы и холинергический рефлекс регулируют цитокиновый ответ и миграцию лейкоцитов.",
            en: "Neuroendocrine mediators and vagal cholinergic pathways modulate cytokine signaling and leukocyte trafficking.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Вариабельность ритма (HRV) сильно индивидуальна и зависит от дыхания, позы, времени суток и возраста — сравнивать её корректно только с личной нормой при одинаковом протоколе.",
          en: "Heart rate variability (HRV) is highly individual and shaped by respiration, posture, time of day, and age; comparisons require within-person baselines under matched protocols.",
        },
        {
          ru: "Разбор мифов: отношение LF/HF не измеряет напрямую «баланс симпатики и парасимпатики», а снижение HRV не всегда равно психологическому стрессу (влияют ортостаз, жара, инфекция, нагрузка, кофеин).",
          en: "Myths vs facts: LF/HF does not directly quantify sympathovagal balance, and low HRV does not equal psychological stress (orthostasis, heat, infection, exertion, and caffeine all shift HRV).",
        },
      ],
      proxies: [
        {
          name: { ru: "Ночной и дневной ритм", en: "Overnight & daytime rhythm" },
          note: {
            ru: "hrv_avg_ms / hrv_rmssd_ms, resting_heart_rate_bpm, поминутный пульс, standing_hr_bpm, skin_temperature_delta_c.",
            en: "hrv_avg_ms / hrv_rmssd_ms, resting_heart_rate_bpm, minute HR, standing_hr_bpm, skin_temperature_delta_c.",
          },
        },
        {
          name: { ru: "Контекст среды и когнитивные пробы", en: "Environment & cognitive tasks" },
          note: {
            ru: "CO₂, температура, освещённость; Go/No-Go (ложные нажатия) и PVT-Lite при перегрузке.",
            en: "CO₂, temperature, illuminance; Go/No-Go false alarms and PVT-Lite during overload.",
          },
        },
        {
          name: { ru: "Лабораторный контекст", en: "Lab biomarker context" },
          note: {
            ru: "tsh, free_t3, free_t4, magnesium, hs_crp (помогают отделить воспалительную и тиреоидную нагрузку).",
            en: "tsh, free_t3, free_t4, magnesium, hs_crp (contextualize inflammatory and thyroid load).",
          },
        },
      ],
      sensorBoundary: {
        ru: "Оптический пульс (PRV) не тождественен R-R интервалам ЭКГ, особенно при движении. HRV не считывает эмоции, мысли или концентрацию кортизола.",
        en: "Peripheral PPG pulse intervals (PRV) are not identical to ECG RR intervals, especially with motion. HRV never reads emotions, thoughts, or cortisol levels.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему рост ЧСС сам по себе не означает «поломку регуляции»?",
            en: "Why does a rise in heart rate not by itself prove regulatory failure?",
          },
          a: {
            ru: "ЧСС — исполнительная переменная, которая меняется именно для удержания стабильного давления и кровотока при смене позы или нагрузки.",
            en: "Heart rate is an effector variable that shifts to keep regulated variables like blood pressure and perfusion stable across posture or load.",
          },
        },
        {
          q: {
            ru: "Какие три слоя нельзя сливать в одно слово «стресс»?",
            en: "Which three layers must not be collapsed into the word stress?",
          },
          a: {
            ru: "Стрессор (событие), субъективную оценку ситуации и многокомпонентный физиологический ответ (вегетативный и гормональный).",
            en: "The external stressor, subjective appraisal, and multi-system physiological response.",
          },
        },
      ],
    },
    {
      id: "heart_vessels",
      mode: "body",
      colorKey: "coral",
      chapters: ["03"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Сердце и сосуды", en: "Heart & vessels" },
      title: { ru: "Сердце, сосуды и гемодинамика", en: "Heart, Blood Vessels & Hemodynamics" },
      subtitle: {
        ru: "Сердечный выброс, эластичность артерий и параллельные сосудистые бассейны",
        en: "Cardiac output, arterial recoil and parallel vascular beds",
      },
      timeScale: { ru: "удары–мин → дни–недели", en: "beats–min → days–weeks" },
      howItWorks: {
        ru: "Сердце создаёт поток крови (выброс = ЧСС × ударный объём), эластичные крупные артерии сглаживают пульсацию между сокращениями, а артериолы регулируют локальное сопротивление в параллельных руслах органов. Среднее АД связано с выбросом и общим сопротивлением, но кровоснабжение конкретной ткани задаётся ещё и местным тонусом сосудов.",
        en: "The heart generates flow (cardiac output = HR × stroke volume), elastic conduit arteries dampen pulsatility between contractions, and arterioles tune local resistance across parallel organ beds. Mean arterial pressure reflects cardiac output times vascular resistance, whereas local perfusion depends on regional arteriolar tone.",
      },
      connections: [
        {
          targetId: "lungs_gas",
          relation: "regulates",
          summary: {
            ru: "Сердечный выброс и перфузия лёгких определяют согласование вентиляции/перфузии и доставку O₂.",
            en: "Cardiac output and pulmonary perfusion govern ventilation-perfusion matching and systemic O₂ delivery.",
          },
        },
        {
          targetId: "kidneys_fluid_thermo",
          relation: "modulates",
          summary: {
            ru: "Почечное перфузионное давление и кожный кровоток определяют фильтрацию и теплоотдачу.",
            en: "Renal perfusion pressure and cutaneous blood flow modulate filtration and heat transfer to skin.",
          },
        },
        {
          targetId: "cns_brain",
          relation: "modulates",
          summary: {
            ru: "Стабильное мозговое кровоснабжение поддерживает энергетику нейронов и ясность внимания.",
            en: "Stable cerebral perfusion supports neuronal energy supply and cognitive alertness.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Ночной пульс в покое обычно на 10–20% ниже дневного, а артериальное давление в норме снижается во сне (диппинг) и резко зависит от позы, покоя и размера манжеты.",
          en: "Nocturnal resting heart rate is typically lower than waking HR, and blood pressure normally dips during sleep while varying steeply with posture, cuff fit, and pre-reading rest.",
        },
        {
          ru: "Разбор мифов: верхнее давление — не «только сердце», а нижнее — не «только почки» (оба описывают волну в артериях); по одному пульсу на часах нельзя точно вычислить АД или ударный объём.",
          en: "Myths vs facts: systolic pressure is not purely cardiac and diastolic is not purely renal (both describe arterial wave mechanics); watch HR alone cannot infer blood pressure or stroke volume.",
        },
      ],
      proxies: [
        {
          name: { ru: "Гемодинамические прокси", en: "Hemodynamic proxies" },
          note: {
            ru: "resting_heart_rate_bpm, поминутный пульс, standing_hr_bpm, blood_pressure_systolic / diastolic (манжета).",
            en: "resting_heart_rate_bpm, minute HR, standing_hr_bpm, cuff blood_pressure_systolic / diastolic.",
          },
        },
        {
          name: { ru: "Среда и анализы крови", en: "Environment & blood panel" },
          note: {
            ru: "Температура помещения; маркеры: ldl, hdl, triglycerides, total_cholesterol, hs_crp, hemoglobin.",
            en: "Room temperature; markers: ldl, hdl, triglycerides, total_cholesterol, hs_crp, hemoglobin.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Оптический PPG на запястье фиксирует периферическую пульсовую волну, а не электрическую ЭКГ, ударный объём или АД. Домашний тонометр чувствителен к манжете и движению; разовый замер не является диагнозом.",
        en: "Wrist optical PPG tracks peripheral pulse wave light absorption, not cardiac ECG depolarization, stroke volume, or arterial pressure; home cuff readings depend on fit, posture, and rest.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему одинаковое АД не гарантирует одинакового кровоснабжения каждого органа?",
            en: "Why does identical arterial pressure not guarantee equal perfusion across organs?",
          },
          a: {
            ru: "Сосудистые бассейны органов включены параллельно, и местное сопротивление артериол перераспределяет поток независимо.",
            en: "Organ vascular beds sit in parallel, so regional arteriolar resistance redistributes flow independently.",
          },
        },
        {
          q: {
            ru: "Что поддерживает непрерывный кровоток между ударами сердца?",
            en: "What keeps blood flowing between ventricular contractions?",
          },
          a: {
            ru: "Эластическая отдача растянутых крупных артерий, сохраняющая градиент давления в диастолу.",
            en: "Elastic recoil of distended conduit arteries maintaining the pressure gradient during diastole.",
          },
        },
      ],
    },
    {
      id: "lungs_gas",
      mode: "body",
      colorKey: "cyan",
      chapters: ["04"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Дыхание и газы", en: "Lungs & gases" },
      title: { ru: "Дыхание, кислород и обмен CO₂", en: "Respiration, Oxygen Transport & CO₂ Balance" },
      subtitle: {
        ru: "Вентиляция, перенос O₂ гемоглобином и роль CO₂ в буферной системе крови",
        en: "Ventilation, hemoglobin O₂ transport and CO₂ bicarbonate buffering",
      },
      timeScale: { ru: "сек–мин → часы–дни", en: "sec–min → hours–days" },
      howItWorks: {
        ru: "Газообмен включает четыре этапа: альвеолярную вентиляцию (за вычетом мёртвого пространства), диффузию через мембрану, перенос кровью (>98% O₂ связано с гемоглобином) и доставку к митохондриям. CO₂ — не просто отход, а ядро бикарбонатного буфера и главный стимул центральных хеморецепторов ствола, согласующий лёгкие и почки.",
        en: "Gas exchange spans four stages: alveolar ventilation (excluding dead space), diffusion across the alveolar-capillary barrier, blood transport (>98% of O₂ bound cooperatively to hemoglobin), and delivery to mitochondria. CO₂ is not mere waste: via carbonic anhydrase and bicarbonate buffering, CO₂ and pH drive brainstem chemoreceptors and link lungs with renal acid-base control.",
      },
      connections: [
        {
          targetId: "cns_brain",
          relation: "modulates",
          summary: {
            ru: "CO₂ и кислород влияют на мозговой кровоток, возбудимость сетей и ясность внимания.",
            en: "Arterial CO₂ and oxygenation modulate cerebral blood flow, network excitability, and daytime alertness.",
          },
        },
        {
          targetId: "heart_vessels",
          relation: "modulates",
          summary: {
            ru: "Дыхательный цикл меняет венозный возврат и модулирует ЧСС (дыхательная синусовая аритмия).",
            en: "Respiratory mechanics shift venous return while driving respiratory sinus arrhythmia.",
          },
        },
        {
          targetId: "kidneys_fluid_thermo",
          relation: "correlates",
          summary: {
            ru: "Лёгкие быстро регулируют CO₂, а почки на масштабе часов-дней — бикарбонат и протоны.",
            en: "Lungs rapidly adjust volatile CO₂ while kidneys regulate bicarbonate and acid excretion over hours to days.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Частота дыхания взрослого в покое — обычно 12–20/мин (ночью стабильнее), периферическая SpO₂ на уровне моря обычно ≥95%. Показатель CO₂ в спальне желательно держать <800 ppm.",
          en: "Adult resting respiratory rate is typically 12–20 breaths/min (steadier overnight), sea-level SpO₂ is usually ≥95%, and optimal bedroom CO₂ is generally <800 ppm.",
        },
        {
          ru: "Разбор мифов: более частое поверхностное дыхание не увеличивает доставку O₂ из-за мёртвого пространства, а «защелачивание крови едой» невозможно — pH жёстко удерживают буферы, лёгкие и почки.",
          en: "Myths vs facts: rapid shallow breathing wastes effort in dead space without guaranteeing extra O₂, and diet hacks do not alkalize arterial blood—buffers, lungs, and kidneys tightly hold pH.",
        },
      ],
      proxies: [
        {
          name: { ru: "Носимые каналы", en: "Wearable streams" },
          note: {
            ru: "respiratory_rate (вдохи/мин), blood_oxygen_pct (SpO₂ %).",
            en: "respiratory_rate (breaths/min), blood_oxygen_pct (SpO₂ %).",
          },
        },
        {
          name: { ru: "Воздух спальни и кровь", en: "Indoor air & blood markers" },
          note: {
            ru: "CO₂ (ppm), PM2.5, влажность; в анализах — hemoglobin (кислородная ёмкость!), ferritin, serum_iron, b12.",
            en: "Bedroom CO₂ (ppm), PM2.5, humidity; blood markers: hemoglobin, ferritin, serum_iron, b12.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Наручный пульсоксиметр оценивает периферическую сатурацию оптически и не измеряет PaCO₂, pH крови, гемоглобин или потребление O₂ клетками. Датчик CO₂ измеряет воздух комнаты, а не газы крови.",
        en: "Wrist pulse oximetry estimates peripheral SpO₂ optically; it does not measure blood CO₂, pH, hemoglobin concentration, or cellular O₂ consumption. Room CO₂ sensors reflect indoor air, not blood gases.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему одинаковая SpO₂ у двух людей не означает одинакового содержания O₂ в крови?",
            en: "Why can two people with identical SpO₂ carry different amounts of oxygen in blood?",
          },
          a: {
            ru: "SpO₂ показывает процент насыщения гемоглобина, а общий перенос кислорода зависит ещё и от концентрации самого гемоглобина.",
            en: "SpO₂ tracks saturation percentage, whereas total blood O₂ content also depends on hemoglobin concentration.",
          },
        },
        {
          q: {
            ru: "Почему частое поверхностное дыхание не равно лучшему газообмену?",
            en: "Why does rapid shallow breathing fail to improve gas exchange automatically?",
          },
          a: {
            ru: "Часть воздуха остаётся в мёртвом пространстве дыхательных путей; важны альвеолярная вентиляция и совпадение с перфузией.",
            en: "Part of each breath stays in anatomical dead space; alveolar ventilation must match capillary perfusion.",
          },
        },
      ],
    },
    {
      id: "circadian_light",
      mode: "body",
      colorKey: "indigo",
      chapters: ["05"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Циркадный ритм", en: "Circadian rhythm" },
      title: { ru: "Циркадные часы и световая регуляция", en: "Circadian Clocks & Light Regulation" },
      subtitle: {
        ru: "Сетчатка, свет, периферические часы органов и сигнал биологической ночи",
        en: "Retinal light cues, peripheral organ clocks and biological night signaling",
      },
      timeScale: { ru: "мин–часы → дни–недели", en: "min–hours → days–weeks" },
      howItWorks: {
        ru: "Внутренний период циркадных часов немного отличается от 24 часов и ежедневно выравнивается циклом света и темноты. Сигналы освещённости (через меланопсиновые клетки сетчатки) поступают в СХЯ гипоталамуса, которое согласует периферические часы органов. Мелатонин отмечает «биологическую ночь», а не просто выключает сознание.",
        en: "Endogenous circadian period deviates slightly from 24 h and requires daily entrainment by light-dark cues. Spectral light reaches the hypothalamic SCN via melanopsin ipRGCs, synchronizing peripheral clock loops across organs. Melatonin marks biological night rather than serving as a direct hypnotic switch.",
      },
      connections: [
        {
          targetId: "cns_brain",
          relation: "modulates",
          summary: {
            ru: "Циркадная фаза задаёт суточные окна пиковой бдительности и склонности ко сну.",
            en: "Circadian phase (Process C) gates daily windows of peak vigilance and sleep propensity.",
          },
        },
        {
          targetId: "metabolism_liver_gi",
          relation: "modulates",
          summary: {
            ru: "Время еды взаимодействует с периферическими часами печени и ЖКТ, влияя на гликемический ответ.",
            en: "Meal timing interacts with hepatic and GI peripheral clocks, modulating postprandial glycemic trajectories.",
          },
        },
        {
          targetId: "kidneys_fluid_thermo",
          relation: "correlates",
          summary: {
            ru: "Внутренние часы сопряжены с ночным снижением температуры тела и антидиуретическим контролем.",
            en: "Circadian timing aligns with nocturnal core temperature decline and nighttime antidiuretic control.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Регулярность времени засыпания и пробуждения — самостоятельный параметр, не сводимый к длительности сна; утренний свет обычно сдвигает фазу раньше, поздний вечерний — позже.",
          en: "Day-to-day sleep regularity is a construct distinct from sleep duration; morning light generally advances phase while late-evening light delays it.",
        },
        {
          ru: "Разбор мифов: единого «идеального часа продуктивности» на настенных часах для всех не существует — биологическая фаза индивидуальна, а мелатонин не является снотворным прямого действия.",
          en: "Myths vs facts: clock hour does not equal biological phase across individuals, and endogenous melatonin is a circadian timing signal rather than a direct sedative.",
        },
      ],
      proxies: [
        {
          name: { ru: "Свет и астрономический контекст", en: "Light & solar context" },
          note: {
            ru: "illuminance (lux), color_temp_kelvin в спальне, астрономические окна рассвета/заката и временные границы сна.",
            en: "Room illuminance (lux), color_temp_kelvin, solar dawn/dusk windows, and sleep onset/offset timing.",
          },
        },
        {
          name: { ru: "Сопутствующие маркеры", en: "Contextual markers" },
          note: {
            ru: "skin_temperature_delta_c ночью; в крови — vitamin_d, tsh (имеет суточный ритм), glucose / insulin.",
            en: "Nocturnal skin_temperature_delta_c; blood markers: vitamin_d, tsh (diurnal curve), glucose / insulin.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Комнатный датчик освещённости (lux) не равен меланопической облучённости на сетчатке (mEDI). Расчёт циркадного окна по времени сна — поведенческое приближение C2, а не лабораторная фаза мелатонина (DLMO).",
        en: "Ambient room lux does not measure ocular melanopic EDI (gaze geometry differs), and sleep-timing circadian windows are behavioral C2 proxies rather than laboratory DLMO phase.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему одинаковый час на циферблате не равен одной биологической фазе?",
            en: "Why does the same wall-clock hour fail to represent the same circadian phase?",
          },
          a: {
            ru: "Фаза зависит от индивидуального периода часов и истории световых сдвигов, а не от социального расписания.",
            en: "Internal phase depends on intrinsic period and recent light entrainment history rather than social clock hour.",
          },
        },
        {
          q: {
            ru: "Почему регулярность сна измеряют отдельно от его длительности?",
            en: "Why is sleep regularity tracked separately from sleep duration?",
          },
          a: {
            ru: "Длительность считает объём сна за эпизод, а регулярность — стабильность расписания между днями.",
            en: "Duration captures quantity within an episode, while regularity captures day-to-day timing consistency.",
          },
        },
      ],
    },
    {
      id: "metabolism_liver_gi",
      mode: "body",
      colorKey: "emerald",
      chapters: ["01", "08", "09"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Метаболизм и ЖКТ", en: "Metabolism & GI" },
      title: { ru: "Энергетика органов, печень, ЖКТ и питание", en: "Inter-Organ Energy, Liver, GI Tract & Nutrition" },
      subtitle: {
        ru: "Перенос субстратов, гормоны сытости, гликоген и работа мышц",
        en: "Substrate routing, satiety hormones, glycogen and muscle uptake",
      },
      timeScale: { ru: "мин–часы → дни–недели", en: "min–hours → days–weeks" },
      howItWorks: {
        ru: "Водорастворимые вещества из ЖКТ идут преимущественно в портальную кровь к печени, а длинноцепочечные жиры — в хиломикронах через лимфу. Инсулин и глюкагон координируют запасание и мобилизацию топлива между печенью, мышцами и жировой тканью. Кишечник выделяет сигналы насыщения (CCK, GIP, GLP-1), различая завершение еды (satiation) и удержание сытости (satiety), а при сокращении мышцы подключают GLUT4 и без инсулина.",
        en: "Water-soluble nutrients travel mainly via portal blood to the liver, while long-chain fats enter lymph as chylomicrons. Insulin and glucagon coordinate storage and fasting fuel flux across liver, muscle, and adipose tissue. Enteric hormones (CCK, GIP, GLP-1) govern satiation vs satiety, while contracting muscle recruits GLUT4 independently of insulin to sustain ATP turnover.",
      },
      connections: [
        {
          targetId: "cns_brain",
          relation: "modulates",
          summary: {
            ru: "Печень поддерживает глюкозу между приёмами пищи, а сигналы ЖКТ модулируют аппетит и бодрость.",
            en: "Hepatic glucose output sustains fuel between meals while gut-brain signals modulate appetite and alertness.",
          },
        },
        {
          targetId: "heart_vessels",
          relation: "correlates",
          summary: {
            ru: "Долгосрочный липидный и углеводный профиль (ЛПНП, триглицериды, HbA1c) связан с состоянием сосудов.",
            en: "Long-term lipid and glycemic profiles (LDL, triglycerides, HbA1c) correlate with vascular health.",
          },
        },
        {
          targetId: "immune_blood",
          relation: "modulates",
          summary: {
            ru: "Печень синтезирует белки острой фазы (CRP), а барьер ЖКТ взаимодействует с иммунитетом слизистых.",
            en: "The liver synthesizes acute-phase proteins (CRP), while the gut barrier interacts with mucosal immunity.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Натощаковые ориентиры: глюкоза 70–99 mg/dL, HbA1c <5.7%, инсулин 2.6–24.9 uIU/mL, АЛТ ≤41 U/L, АСТ ≤37 U/L, ГГТ ≤49 U/L.",
          en: "Typical fasting reference ranges: glucose 70–99 mg/dL, HbA1c <5.7%, insulin 2.6–24.9 uIU/mL, ALT ≤41 U/L, AST ≤37 U/L, GGT ≤49 U/L.",
        },
        {
          ru: "Разбор мифов: не все нутриенты попадают сразу в печень (жиры идут через лимфу), мышцы при сокращении усваивают глюкозу без инсулина, а лактат не вызывает отсроченную боль через 2 дня.",
          en: "Myths vs facts: long-chain lipids enter lymph rather than going straight to the liver, contracting muscle takes up glucose independently of insulin, and lactate does not cause delayed muscle soreness days later.",
        },
      ],
      proxies: [
        {
          name: { ru: "Активность и состав тела", en: "Activity & body composition" },
          note: {
            ru: "steps, active_energy_kcal, weight_kg, body_fat_pct, muscle_mass_kg, visceral_fat_index, bmr_kcal.",
            en: "steps, active_energy_kcal, weight_kg, body_fat_pct, muscle_mass_kg, visceral_fat_index, bmr_kcal.",
          },
        },
        {
          name: { ru: "Лабораторные маркеры", en: "Blood biomarkers" },
          note: {
            ru: "glucose, hba1c, insulin, alt, ast, gamma_gt, alkaline_phosphatase, ldl, hdl, triglycerides, total_cholesterol, uric_acid.",
            en: "glucose, hba1c, insulin, alt, ast, gamma_gt, alkaline_phosphatase, ldl, hdl, triglycerides, total_cholesterol, uric_acid.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Сенсор CGM измеряет глюкозу в интерстициальной жидкости с запаздыванием относительно крови. «Сожжённые калории» браслета и BMR весов — формульные оценки, а не прямая калориметрия или скорость окисления жира.",
        en: "CGM tracks interstitial glucose with compartment lag rather than instant blood glucose. Tracker calories and scale BMR are formula estimates rather than direct calorimetry or fat oxidation.",
      },
      selfCheck: [
        {
          q: {
            ru: "Чем satiation отличается от satiety?",
            en: "How do satiation and satiety differ?",
          },
          a: {
            ru: "Satiation завершает текущий приём пищи, а satiety удерживает отсутствие голода между приёмами; оба зависят не только от глюкозы.",
            en: "Satiation terminates an ongoing meal, whereas satiety suppresses subsequent hunger; both integrate signals beyond glucose alone.",
          },
        },
        {
          q: {
            ru: "Почему выход жирных кислот из депо (липолиз) не равен их суточному сжиганию?",
            en: "Why does lipolysis not automatically equal net 24-hour fat loss?",
          },
          a: {
            ru: "Мобилизованные жирные кислоты могут либо окислиться в митохондриях, либо снова вернуться в триглицериды при низком спросе.",
            en: "Mobilized fatty acids can either be oxidized in mitochondria or re-esterified depending on systemic energy demand.",
          },
        },
      ],
    },
    {
      id: "kidneys_fluid_thermo",
      mode: "body",
      colorKey: "teal",
      chapters: ["11", "03"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Почки и терморегуляция", en: "Kidneys & thermo" },
      title: { ru: "Почки, водно-солевой баланс и терморегуляция", en: "Kidneys, Fluid-Electrolyte Balance & Thermoregulation" },
      subtitle: {
        ru: "Объём жидкости vs осмоляльность, вазопрессин, РААС и теплоотдача кожи",
        en: "Fluid volume vs osmolality, vasopressin, RAAS and cutaneous heat loss",
      },
      timeScale: { ru: "мин–часы → часы–дни", en: "min–hours → hours–days" },
      howItWorks: {
        ru: "Почки фильтруют плазму и избирательно реабсорбируют воду и электролиты, разделяя объём жидкости и осмоляльность. Вазопрессин (ADH) через V2-рецепторы встраивает аквапорин-2 в собирательные трубки для пассивного движения воды по осмотическому градиенту, а система РААС согласует натрий и объём кровотока. Терморегуляция зависит от кожного кровотока и испарения пота.",
        en: "Kidneys filter plasma and selectively reabsorb solutes and water along osmotic gradients, separating fluid volume from osmolality. Hypothalamic vasopressin (ADH) inserts aquaporin-2 channels via V2 receptors, while RAAS coordinates sodium retention and vascular volume. Thermoregulation balances heat production with skin blood flow and sweat evaporation.",
      },
      connections: [
        {
          targetId: "heart_vessels",
          relation: "regulates",
          summary: {
            ru: "Почечная регуляция натрия и объёма задаёт долгосрочную основу венозного возврата и АД.",
            en: "Renal sodium and fluid handling sets the long-term baseline for venous return and arterial pressure.",
          },
        },
        {
          targetId: "circadian_light",
          relation: "modulates",
          summary: {
            ru: "Ночное охлаждение тела сопряжено с засыпанием; перегрев спальни мешает теплоотдаче.",
            en: "Nocturnal core cooling aligns with circadian phase and sleep onset; warm bedrooms impair heat dissipation.",
          },
        },
        {
          targetId: "lungs_gas",
          relation: "correlates",
          summary: {
            ru: "Почки регулируют бикарбонат и выведение протонов, дополняя быстрый дыхательный контроль CO₂.",
            en: "Kidneys adjust bicarbonate reabsorption and acid excretion to complement rapid pulmonary CO₂ control.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Температура ядра обычно минимальна примерно за 2 ч до привычного подъёма; ориентиры крови: creatinine 64–104 umol/L, magnesium 0.66–1.07 mmol/L, uric_acid 210–420 umol/L.",
          en: "Core temperature reaches a pre-dawn nadir ~2 h before habitual wake; lab references: creatinine 64–104 umol/L, magnesium 0.66–1.07 mmol/L, uric_acid 210–420 umol/L.",
        },
        {
          ru: "Разбор мифов: охлаждает не появление пота на коже, а его испарение (высокая влажность блокирует охлаждение); низкий натрий крови отражает отношение воды к соли, а не всегда дефицит соли в еде.",
          en: "Myths vs facts: evaporation (not sweat appearance) removes heat, so humidity blocks cooling; low blood sodium reflects the water-to-solute ratio rather than simply low dietary salt.",
        },
      ],
      proxies: [
        {
          name: { ru: "Температура, вес и среда", en: "Temperature, weight & room air" },
          note: {
            ru: "skin_temperature_delta_c, water_mass_kg, суточные колебания weight_kg; температура и влажность спальни.",
            en: "skin_temperature_delta_c, water_mass_kg, daily weight_kg shifts; bedroom temperature and humidity.",
          },
        },
        {
          name: { ru: "Лабораторные маркеры", en: "Blood biomarkers" },
          note: {
            ru: "creatinine, uric_acid, magnesium.",
            en: "creatinine, uric_acid, magnesium.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Наручный skin_temperature_delta_c отражает микроклимат кожи (воздух, одеяло), а не температуру ядра или СКФ почек. Быстрые скачки веса отражают воду и содержимое ЖКТ, а не жировую массу.",
        en: "Wrist skin_temperature_delta_c reflects peripheral skin microclimate rather than core temperature or renal GFR; short-term weight shifts reflect water and GI contents rather than fat mass.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему обильный пот во влажной жаре может не охладить тело?",
            en: "Why can heavy sweating fail to cool the body in humid heat?",
          },
          a: {
            ru: "Тепло уносит фазовый переход испарения; при высокой влажности и застое воздуха пот стекает без теплоотдачи.",
            en: "Evaporation removes heat; high humidity and stagnant air prevent evaporation so sweat drips without cooling.",
          },
        },
        {
          q: {
            ru: "Что именно делает ADH в собирательной трубке почки?",
            en: "What does ADH change in the renal collecting duct?",
          },
          a: {
            ru: "Встраивает аквапорин-2, повышая проницаемость для воды; сама вода идёт пассивно по осмотическому градиенту.",
            en: "It inserts aquaporin-2 to raise water permeability so water moves passively down the osmotic gradient.",
          },
        },
      ],
    },
    {
      id: "immune_blood",
      mode: "body",
      colorKey: "cobalt",
      chapters: ["10", "04"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Иммунитет и кровь", en: "Immunity & blood" },
      title: { ru: "Иммунитет, воспаление и кроветворение", en: "Immunity, Inflammation & Hematopoiesis" },
      subtitle: {
        ru: "Барьеры, распознавание PAMP/DAMP, активное разрешение и кислородная ёмкость крови",
        en: "Barriers, PAMP/DAMP sensing, active resolution and blood oxygen capacity",
      },
      timeScale: { ru: "мин–часы → дни–недели", en: "min–hours → days–weeks" },
      howItWorks: {
        ru: "Иммунная система сочетает барьеры, врождённое распознавание микробных (PAMP) и тканевых (DAMP) сигналов и адаптивный ответ B- и T-клеток с памятью. Завершение воспаления — активный этап смены медиаторов и очистки очага (эффероцитоз), а не пассивное затухание. Кроветворение и обмен железа одновременно поддерживают пул клеток защиты и кислородную ёмкость гемоглобина.",
        en: "Immunity combines barriers, innate recognition of microbial PAMPs and tissue-damage DAMPs, and adaptive B/T-cell memory responses. Inflammation resolution is an active switch toward pro-resolving mediators and efferocytosis rather than passive fade-out. Hematopoiesis and iron handling support both immune cell pools and hemoglobin oxygen-carrying capacity.",
      },
      connections: [
        {
          targetId: "lungs_gas",
          relation: "regulates",
          summary: {
            ru: "Гемоглобин определяет общую кислородную ёмкость крови при одинаковой сатурации SpO₂.",
            en: "Hemoglobin mass governs blood oxygen-carrying capacity even when SpO₂ appears normal.",
          },
        },
        {
          targetId: "autonomic_stress",
          relation: "modulates",
          summary: {
            ru: "Системное воспаление сдвигает терморегуляцию, повышает ночной пульс в покое и снижает HRV.",
            en: "Systemic inflammation shifts thermoregulatory set-points, raises nocturnal RHR, and depresses HRV.",
          },
        },
        {
          targetId: "cns_brain",
          relation: "modulates",
          summary: {
            ru: "Цитокины и дефицит железа или B12 влияют на утомляемость и скорость обработки информации.",
            en: "Inflammatory cytokines and iron/B12 deficits modulate fatigue, processing speed, and sickness behavior.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Ориентиры: wbc 4.5–11.0 ×10⁹/L, platelets 150–400 ×10⁹/L, esr ≤15 mm/h, hs_crp <3.0 mg/L (оптимум ≤1.0), hemoglobin 13.5–17.5 g/dL, ferritin 30–400 ng/mL.",
          en: "References: WBC 4.5–11.0 ×10⁹/L, platelets 150–400 ×10⁹/L, ESR ≤15 mm/h, hs-CRP <3.0 mg/L (optimum ≤1.0), hemoglobin 13.5–17.5 g/dL, ferritin 30–400 ng/mL.",
        },
        {
          ru: "Разбор мифов: иммунитет не нужно постоянно «разгонять» (избыточный ответ повреждает ткани), воспаление возникает и без инфекции (сигналы DAMP), а низкая HRV не ставит диагноз воспаления.",
          en: "Myths vs facts: stronger immunity does not mean endless activation (unresolved responses damage tissue), inflammation can be sterile (DAMP signals), and low HRV never diagnoses inflammation.",
        },
      ],
      proxies: [
        {
          name: { ru: "Неспецифические сигналы и среда", en: "Nonspecific signals & air" },
          note: {
            ru: "skin_temperature_delta_c, resting_heart_rate_bpm, hrv_avg_ms, respiratory_rate; аэрозоль PM2.5 дома.",
            en: "skin_temperature_delta_c, resting_heart_rate_bpm, hrv_avg_ms, respiratory_rate; indoor PM2.5.",
          },
        },
        {
          name: { ru: "Лабораторные маркеры", en: "Blood biomarkers" },
          note: {
            ru: "hs_crp, esr, wbc, platelets, hemoglobin, ferritin, serum_iron, b12, vitamin_d.",
            en: "hs_crp, esr, wbc, platelets, hemoglobin, ferritin, serum_iron, b12, vitamin_d.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Носимые датчики не измеряют цитокины, лейкоциты или наличие инфекции. Даже одиночный hs-CRP или ферритин не указывает причину или очаг без оценки врача.",
        en: "Wearable skin temperature, RHR, and HRV never measure cytokines, white blood cells, or infection; isolated hs-CRP or ferritin cannot pinpoint cause without clinical context.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему воспаление бывает при стерильной травме без микробов?",
            en: "Why can sterile tissue injury trigger inflammation without microbes?",
          },
          a: {
            ru: "Рецепторы врождённого иммунитета реагируют не только на микробные PAMP, но и на сигналы повреждения собственных клеток (DAMP).",
            en: "Innate PRRs detect endogenous DAMPs released by damaged host cells as well as microbial PAMPs.",
          },
        },
        {
          q: {
            ru: "Почему разрешение воспаления считают активным этапом?",
            en: "Why is inflammation resolution considered an active phase?",
          },
          a: {
            ru: "Ткань активно останавливает приток лейкоцитов, переключает медиаторы на восстановление и очищает очаг через эффероцитоз.",
            en: "Tissue programs actively halt leukocyte recruitment, switch signaling toward repair, and clear dying cells via efferocytosis.",
          },
        },
      ],
    },

    /* ==================== 6 BRAIN & CNS CLOSE-UP STRUCTURES ==================== */
    {
      id: "pfc_af7_af8",
      mode: "brain",
      colorKey: "violet",
      chapters: ["05", "07", "12"],
      evidenceGrade: "C4",
      shortTitle: { ru: "ПФК (AF7 / AF8)", en: "PFC (AF7 / AF8)" },
      title: { ru: "Префронтальная кора (AF7 / AF8)", en: "Prefrontal Cortex (AF7 / AF8)" },
      subtitle: {
        ru: "Тормозной контроль, рабочая память и лобная гемодинамика",
        en: "Inhibitory control, working memory and frontal hemodynamics",
      },
      timeScale: { ru: "мс–мин → часы–дни", en: "ms–min → hours–days" },
      howItWorks: {
        ru: "Префронтальная кора (ПФК) удерживает цели в рабочей памяти, подавляет импульсивные реакции и переключает правила через корково-стриатные и корково-лимбические петли. При недосыпе лобные сети наиболее уязвимы к микропровалам внимания. Налобные электроды AF7/AF8 регистрируют суммарную поверхностную ЭЭГ и локальную оптику кровотока (fNIRS), но не отдельные мысли.",
        en: "The prefrontal cortex (PFC) supports goal maintenance, response inhibition, and cognitive flexibility via recurrent cortico-striatal and cortico-limbic circuits. As sleep pressure rises, frontal networks become vulnerable to attentional lapses and inhibition failures. Forehead AF7/AF8 channels capture coarse scalp EEG and frontal optical shifts (fNIRS), tracking gross arousal rather than discrete thoughts.",
      },
      connections: [
        {
          targetId: "salience_hpa",
          relation: "modulates",
          summary: {
            ru: "ПФК участвует в переоценке угрозы и торможении импульсивной реактивности миндалины.",
            en: "PFC circuits support top-down threat reappraisal and inhibition of impulsive amygdala reactivity.",
          },
        },
        {
          targetId: "brainstem_vagus",
          relation: "modulates",
          summary: {
            ru: "Префронтально-субкортикальные пути модулируют ядро одиночного пути и вагальные ядра ствола.",
            en: "Prefrontal-subcortical pathways modulate nucleus tractus solitarius and brainstem vagal tone.",
          },
        },
        {
          targetId: "thalamocortical",
          relation: "modulates",
          summary: {
            ru: "Лобно-таламические петли поддерживают внимание днём и синхронизируются в медленные волны N3 ночью.",
            en: "Fronto-thalamic loops support selective waking attention and synchronize into N3 slow waves.",
          },
        },
        {
          targetId: "hippocampus_memory",
          relation: "correlates",
          summary: {
            ru: "Связь ПФК и гиппокампа обеспечивает стратегическое извлечение памяти и интеграцию опыта.",
            en: "Prefrontal-hippocampal coupling supports strategic memory retrieval and schema integration.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "В бодрствовании на лобной ЭЭГ выше вовлечённость (~0.85–1.3) и ниже доля дельты (~22–28%), тогда как в глубоком N3 дельта растёт (~50–73%), а вовлечённость снижается (~0.27–0.38).",
          en: "Frontal EEG shows higher engagement (~0.85–1.3) and lower delta share (~22–28%) during waking vs high delta (~50–73%) and low engagement (~0.27–0.38) in deep N3 sleep.",
        },
        {
          ru: "Разбор мифов: 60-секундные разминки (Строп, 2-Back) не поднимают общий IQ — они лишь кратко разогревают переключение внимания; бытовая лобная ЭЭГ не читает конкретные мысли.",
          en: "Myths vs facts: 60 s brain-training warmups do not raise general IQ (they transiently prime task switching), and consumer frontal EEG cannot read specific thoughts.",
        },
      ],
      proxies: [
        {
          name: { ru: "Налобные каналы и тесты", en: "Forehead channels & tasks" },
          note: {
            ru: "AF7/AF8 EEG 256 Hz + fNIRS optics 64 Hz; Go/No-Go (false_alarms), PVT-Lite (lapses_count), DSST-Lite.",
            en: "AF7/AF8 EEG 256 Hz + fNIRS optics 64 Hz; Go/No-Go false alarms, PVT-Lite lapses, DSST-Lite.",
          },
        },
        {
          name: { ru: "Среда и кровь", en: "Environment & blood panel" },
          note: {
            ru: "CO₂, свет, температура; маркеры: tsh, free_t4, b12, ferritin, glucose.",
            en: "CO₂, light, temperature; markers: tsh, free_t4, b12, ferritin, glucose.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Сухие электроды AF7/AF8 и лобная оптика чувствительны к мимике, морганию, контакту и движению. Они не измеряют плотность нейронов ПФК, АТФ или диагноз СДВГ/депрессии.",
        en: "Dry AF7/AF8 EEG and forehead optics are confounded by frontalis EMG, blinks, motion, and skin contact; they never measure PFC neuron integrity, ATP, or clinical disorders.",
      },
      selfCheck: [
        {
          q: {
            ru: "Чем PVT-Lite, Go/No-Go и DSST-Lite отличаются от разминки (Строп, 2-Back)?",
            en: "How do PVT-Lite, Go/No-Go, and DSST-Lite differ from Stroop / 2-Back warmups?",
          },
          a: {
            ru: "Первые измеряют бдительность, торможение и скорость относительно личной нормы без заучивания; вторые лишь разогревают переключение.",
            en: "State checks benchmark vigilance, inhibition, and processing speed against a 30-day baseline without practice bias; warmups only prime task switching.",
          },
        },
        {
          q: {
            ru: "Почему по записи AF7/AF8 нельзя определить содержание мысли?",
            en: "Why can't AF7/AF8 reveal thought content?",
          },
          a: {
            ru: "Два налобных электрода улавливают грубые суммарные потенциалы с примесью мышечных и глазодвигательных артефактов.",
            en: "Two forehead electrodes capture coarse summed surface potentials mixed with ocular and muscle artifacts.",
          },
        },
      ],
    },
    {
      id: "scn_pineal",
      mode: "brain",
      colorKey: "indigo",
      chapters: ["05", "11"],
      evidenceGrade: "C5",
      shortTitle: { ru: "СХЯ и эпифиз", en: "SCN & pineal" },
      title: { ru: "Супрахиазмальное ядро и эпифиз", en: "Hypothalamic SCN & Pineal Gland" },
      subtitle: {
        ru: "Главный водитель ~24-часового ритма и ворота ночного мелатонина",
        en: "Master ~24 h circadian pacemaker and nocturnal melatonin gate",
      },
      timeScale: { ru: "мин–часы → дни–недели", en: "min–hours → days–weeks" },
      howItWorks: {
        ru: "Супрахиазмальное ядро (СХЯ) гипоталамуса получает прямые световые сигналы от меланопсиновых клеток сетчатки (ipRGC). Молекулярные петли генерируют околосуточный ритм (~24.2 ч) и через симпатический путь управляют ночной выработкой мелатонина эпифизом, согласуя охлаждение ядра и суточный ритм вазопрессина (ADH).",
        en: "The hypothalamic suprachiasmatic nucleus (SCN) receives direct light cues from melanopsin ipRGCs. Intracellular clock-gene loops generate an endogenous ~24.2 h rhythm and drive nocturnal pineal melatonin via a sympathetic relay, while coordinating nocturnal core cooling and vasopressin (ADH) timing.",
      },
      connections: [
        {
          targetId: "thalamocortical",
          relation: "modulates",
          summary: {
            ru: "СХЯ через орексиновые и диэнцефальные пути меняет вероятность перехода сна и бодрствования.",
            en: "Via diencephalic and orexinergic relays, the SCN shifts thalamocortical sleep-wake transition odds.",
          },
        },
        {
          targetId: "salience_hpa",
          relation: "modulates",
          summary: {
            ru: "СХЯ задаёт базовый суточный профиль кортизола независимо от острого стресса.",
            en: "The SCN drives the basal diurnal cortisol rhythm (morning peak, nocturnal trough) independent of acute stress.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Эндогенный мелатонин обычно начинает расти примерно за 2 ч до привычного сна в тусклом свете (DLMO); утренний свет сдвигает фазу раньше, поздний вечерний — позже.",
          en: "Endogenous melatonin typically rises ~2 h before habitual sleep in dim light (DLMO); morning light advances while late-evening light delays circadian phase.",
        },
        {
          ru: "Разбор мифов: мелатонин — сигнал биологической ночи, а не прямое снотворное; одно измерение lux экрана не предсказывает личный сдвиг фазы без учёта спектра и дневной истории света.",
          en: "Myths vs facts: melatonin is a timing cue rather than a direct sedative, and a single screen lux reading cannot predict personal phase shift without prior light history.",
        },
      ],
      proxies: [
        {
          name: { ru: "Свет и поведенческие окна", en: "Light & behavioral windows" },
          note: {
            ru: "Освещённость спальни (lux, K), время начала/окончания сна, ночная кривая skin_temperature_delta_c.",
            en: "Bedroom illuminance (lux, K), sleep start/end timing, nocturnal skin_temperature_delta_c.",
          },
        },
        {
          name: { ru: "Лабораторный контекст", en: "Lab context" },
          note: {
            ru: "Прямого DLMO/мелатонина в базовой панели нет; суточный фон отражают tsh, glucose, insulin.",
            en: "No direct DLMO/melatonin assay in base panel; diurnal context via tsh, glucose, insulin.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Ни часы, ни датчик освещённости в комнате не измеряют активность СХЯ или уровень мелатонина (DLMO требует серийного лабораторного анализа). Оценка фазы по времени сна — строго C2-прокси.",
        en: "Wearables and bedroom lux sensors never measure SCN firing or melatonin (DLMO requires serial lab assays); sleep-timing windows are strictly behavioral C2 proxies.",
      },
      selfCheck: [
        {
          q: {
            ru: "Что именно сигнализирует подъём эндогенного мелатонина?",
            en: "What does rising endogenous melatonin signal?",
          },
          a: {
            ru: "Наступление биологической ночи (темновой фазы СХЯ), а не прямое принудительное выключение сознания.",
            en: "Biological night (SCN dark phase), rather than directly forcing cortical unconsciousness.",
          },
        },
        {
          q: {
            ru: "Почему люксметр на тумбочке не равен световой дозе сетчатки?",
            en: "Why does a bedside lux meter not equal retinal light input?",
          },
          a: {
            ru: "Он не учитывает угол взгляда, состояние век, дистанцию и точный меланопический спектр у глаза.",
            en: "It misses gaze angle, eyelid state, distance geometry, and ocular melanopic spectrum.",
          },
        },
      ],
    },
    {
      id: "thalamocortical",
      mode: "brain",
      colorKey: "cyan",
      chapters: ["05", "12"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Таламус и петли сна", en: "Thalamocortical" },
      title: { ru: "Таламо-кортикальные петли", en: "Thalamocortical Loops" },
      subtitle: {
        ru: "Сенсорный гейтинг, сонные веретёна N2 и медленные волны N3",
        en: "Sensory gating, N2 sleep spindles and N3 slow waves",
      },
      timeScale: { ru: "мс–сек → часы ночи", en: "ms–sec → overnight hours" },
      howItWorks: {
        ru: "Таламус фильтрует поток сигналов к коре через реципрокные петли с ретикулярным ядром. В бодрствовании нейроны передают информацию в тоническом режиме, а при засыпании переходят в пачечный режим, формируя сонные веретёна (11–16 Hz в N2) и медленные дельта-волны (<4 Hz в N3), ослабляющие фоновые шумы.",
        en: "The thalamus gates sensory traffic to neocortex via reciprocal loops with the thalamic reticular nucleus. Waking relay neurons fire in tonic mode, then shift to burst firing during NREM sleep, producing N2 sleep spindles (~11–16 Hz) and N3 slow delta waves (<4 Hz) that attenuate external noise.",
      },
      connections: [
        {
          targetId: "hippocampus_memory",
          relation: "modulates",
          summary: {
            ru: "Согласование медленных волн и веретён N2 задаёт окна реактивации гиппокампальных следов.",
            en: "Coupling of slow oscillations and N2 spindles times hippocampal memory replay.",
          },
        },
        {
          targetId: "pfc_af7_af8",
          relation: "modulates",
          summary: {
            ru: "Медленноволновая активность N3 связана со снижением гомеостатического давления сна в лобной коре.",
            en: "N3 slow-wave activity supports overnight dissipation of prefrontal sleep pressure.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Ночной сон состоит из ~90-минутных циклов (4–6 за ночь): N3 преобладает в первой трети, а REM удлиняется к утру; плотность веретён меняется с возрастом.",
          en: "Sleep progresses in ~90 min cycles (4–6/night), with N3 front-loaded early and REM lengthening toward morning; spindle density and slow waves shift naturally with age.",
        },
        {
          ru: "Разбор мифов: цель не в том, чтобы максимизировать процент N3 в ущерб остальным стадиям; наручные браслеты не регистрируют напрямую сонные веретёна N2.",
          en: "Myths vs facts: maximizing N3 % unconditionally does not beat balanced cycles, and wrist optical bands cannot detect N2 spindles directly.",
        },
      ],
      proxies: [
        {
          name: { ru: "ЭЭГ и браслеты сна", en: "EEG & sleep trackers" },
          note: {
            ru: "delta_raw_pct, aperiodic_chi_mean, эпохи deep_n3/light_rem/wake; deep_minutes, light_minutes, efficiency_pct.",
            en: "delta_raw_pct, aperiodic_chi_mean, deep_n3/light_rem/wake epochs; deep_minutes, light_minutes, efficiency_pct.",
          },
        },
        {
          name: { ru: "Условия и утренняя проверка", en: "Bedroom & morning check" },
          note: {
            ru: "CO₂ и температура; PVT-Lite и DSST-Lite утром; косвенно в крови — magnesium, ferritin.",
            en: "CO₂ and temperature; morning PVT-Lite and DSST-Lite; indirect lab context: magnesium, ferritin.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Наручные часы не имеют ЭЭГ и оценивают стадии косвенно. Даже 4-канальная ЭЭГ без EOG и подбородочной ЭМГ не заменяет клиническую полисомнографию.",
        en: "Wrist wearables lack EEG and output algorithmic estimates; even 4-channel consumer EEG without EOG and chin EMG is not equivalent to clinical PSG.",
      },
      selfCheck: [
        {
          q: {
            ru: "Как сон защищает от фонового шума, сохраняя реакцию на значимый сигнал?",
            en: "How does sleep filter ambient noise without total sensory disconnection?",
          },
          a: {
            ru: "Пачечный режим таламуса и веретёна N2 повышают порог гейтинга, пропуская более сильные или значимые стимулы.",
            en: "Thalamic burst mode and N2 spindles raise the sensory gating threshold while preserving arousal to salient stimuli.",
          },
        },
        {
          q: {
            ru: "Почему проценты стадий сна с разных марок часов нельзя сравнивать напрямую?",
            en: "Why can't stage percentages from different watch brands be compared directly?",
          },
          a: {
            ru: "У каждого производителя своя закрытая модель разметки, не равная стандарту ПСГ.",
            en: "Each vendor relies on proprietary classification algorithms rather than standardized PSG scoring.",
          },
        },
      ],
    },
    {
      id: "hippocampus_memory",
      mode: "brain",
      colorKey: "emerald",
      chapters: ["12", "05"],
      evidenceGrade: "C4",
      shortTitle: { ru: "Гиппокамп и память", en: "Hippocampus" },
      title: { ru: "Гиппокамп и консолидация памяти", en: "Hippocampus & Memory Consolidation" },
      subtitle: {
        ru: "Взаимодействие N3 ↔ REM, баланс LTP/LTD и системная консолидация",
        en: "N3 ↔ REM cycling, LTP/LTD balance and systems consolidation",
      },
      timeScale: { ru: "мс–мин → ночи–недели", en: "ms–min → nights–weeks" },
      howItWorks: {
        ru: "Гиппокамп и медиальная височная доля быстро связывают эпизоды, но со временем следы перестраиваются вместе с неокортексом (системная консолидация). Пластичность объединяет усиление (LTP: NMDA, Ca²⁺, CaMKII, AMPA) и ослабление (LTD), сохраняя точность сети. Активное извлечение и распределённые повторения укрепляют память сильнее пассивного перечитывания.",
        en: "The hippocampus and medial temporal lobe rapidly bind episodic traces, then interact with neocortex over nights and weeks for systems consolidation. Synaptic plasticity combines LTP (NMDA-dependent Ca²⁺, CaMKII, AMPA trafficking) and LTD, preserving network selectivity. Active retrieval practice and spaced review robustly outperform passive rereading.",
      },
      connections: [
        {
          targetId: "pfc_af7_af8",
          relation: "correlates",
          summary: {
            ru: "Взаимодействие гиппокампа и ПФК связывает новые эпизоды с существующими схемами знаний.",
            en: "Hippocampal-prefrontal interplay integrates new episodes with existing schemas and retrieval goals.",
          },
        },
        {
          targetId: "salience_hpa",
          relation: "modulates",
          summary: {
            ru: "Сигналы миндалины модулируют кодирование, а выраженный стресс или недосып мешают консолидации.",
            en: "Amygdala salience modulates encoding strength, whereas severe stress or sleep loss impairs consolidation.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Консолидация сопряжена с полнотой циклов N3 и REM после обучения; оптимальные интервалы повторения зависят от целевого срока удержания, а не от жёсткой схемы «1–3–7–30».",
          en: "Consolidation tracks intact post-learning N3/REM cycling, and optimal spacing scales with target retention horizon rather than a rigid 1–3–7–30 rule.",
        },
        {
          ru: "Разбор мифов: память не «переезжает как файл» из гиппокампа в кору, LTP не единственный механизм памяти, а разовые добавки не доказанно усиливают пластичность без дефицита.",
          en: "Myths vs facts: memories do not move like intact files from hippocampus to cortex, LTP is not the sole memory mechanism, and untargeted supplements do not boost healthy plasticity.",
        },
      ],
      proxies: [
        {
          name: { ru: "Сон и когнитивные тесты", en: "Sleep & cognitive checks" },
          note: {
            ru: "rem_minutes, deep_minutes, sleep_duration_minutes; DSST-Lite (скорость ассоциации), PVT-Lite.",
            en: "rem_minutes, deep_minutes, sleep_duration_minutes; DSST-Lite (associative speed), PVT-Lite.",
          },
        },
        {
          name: { ru: "Лабораторный фон", en: "Lab context" },
          note: {
            ru: "b12, tsh, vitamin_d, ferritin, magnesium.",
            en: "b12, tsh, vitamin_d, ferritin, magnesium.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Глубокий гиппокамп недоступен поверхностной ЭЭГ (AF7/AF8/TP9/TP10). Ни часы, ни ЭЭГ, ни анализ крови не измеряют LTP, число синапсов или долю усвоенного материала.",
        en: "Deep medial-temporal hippocampal circuits are inaccessible to scalp EEG (AF7/AF8/TP9/TP10); no wearable, EEG index, or lab test measures LTP, synapse count, or retention directly.",
      },
      selfCheck: [
        {
          q: {
            ru: "Зачем пластичности кроме усиления (LTP) нужно ослабление связей (LTD)?",
            en: "Why does neural plasticity require LTD alongside LTP?",
          },
          a: {
            ru: "Чтобы сохранять точность и избирательность сети, иначе все синапсы быстро достигли бы насыщения.",
            en: "To preserve selectivity and prevent network saturation.",
          },
        },
        {
          q: {
            ru: "Почему лёгкое узнавание при перечитывании не доказывает усвоения?",
            en: "Why doesn't fluent recognition while rereading prove mastery?",
          },
          a: {
            ru: "Узнавание опирается на чувство знакомости, но не проверяет активное извлечение без подсказки.",
            en: "Familiarity masks gaps in unprompted retrieval and transfer to new problems.",
          },
        },
      ],
    },
    {
      id: "brainstem_vagus",
      mode: "brain",
      colorKey: "teal",
      chapters: ["02", "03", "04", "06"],
      evidenceGrade: "C5",
      shortTitle: { ru: "Ствол и вагус", en: "Brainstem & vagus" },
      title: { ru: "Ствол мозга, ядра блуждающего нерва и HRV", en: "Brainstem, Vagal Nuclei & Nature of HRV" },
      subtitle: {
        ru: "Дыхательная синусовая аритмия, барорефлекс и интегральная природа ВСР",
        en: "Respiratory sinus arrhythmia, baroreflex and emergent nature of HRV",
      },
      timeScale: { ru: "мс–сек → мин–часы", en: "ms–sec → min–hours" },
      howItWorks: {
        ru: "Ствол мозга объединяет дыхательные центры, хеморецепторы CO₂/pH, ядро одиночного пути (NTS) и эфферентные ядра блуждающего нерва. Быстрая холинергическая передача вагуса к синоатриальному узлу от удара к удару модулирует интервалы R-R (включая дыхательную синусовую аритмию — RSA). Поэтому HRV — это общий выход стволово-кардиореспираторной петли, а не «датчик одного нерва».",
        en: "The brainstem integrates respiratory rhythm generators, central CO₂/pH chemoreceptors, the nucleus tractus solitarius (NTS), and vagal efferent nuclei. Rapid beat-to-beat cholinergic vagal signaling at the SA node generates fast HRV oscillations (including respiratory sinus arrhythmia, RSA) alongside slower sympathetic modulation. HRV is thus an emergent cardiorespiratory output rather than a single-nerve readout.",
      },
      connections: [
        {
          targetId: "salience_hpa",
          relation: "modulates",
          summary: {
            ru: "Висцеральные афференты через NTS восходят к островку, миндалине и гипоталамусу.",
            en: "Visceral afferents relay through the NTS to modulate insular, amygdalar, and hypothalamic networks.",
          },
        },
        {
          targetId: "pfc_af7_af8",
          relation: "correlates",
          summary: {
            ru: "Стабильная вагальная регуляция сопряжена с устойчивым вниманием и тормозным контролем.",
            en: "Flexible vagal regulation correlates with sustained attention and inhibitory control.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Ночная HRV/RMSSD зависит от возраста, дыхания, позы и длины окна; сравнивать корректно только одинаковые индексы (RMSSD ≠ SDNN) в сопоставимом протоколе.",
          en: "Nocturnal HRV/RMSSD varies with age, breathing, posture, and window length; only identical indices (RMSSD != SDNN) under matched protocols are comparable.",
        },
        {
          ru: "Разбор мифов: одна цифра HRV не измеряет «силу вагуса», а отношение LF/HF не разделяет чисто симпатику и парасимпатику.",
          en: "Myths vs facts: one HRV score does not equal vagal nerve strength, and LF/HF does not cleanly separate sympathetic from parasympathetic tone.",
        },
      ],
      proxies: [
        {
          name: { ru: "Сердечно-дыхательные прокси", en: "Cardiorespiratory proxies" },
          note: {
            ru: "hrv_avg_ms / hrv_rmssd_ms, resting_heart_rate_bpm, respiratory_rate, standing_hr_bpm.",
            en: "hrv_avg_ms / hrv_rmssd_ms, resting_heart_rate_bpm, respiratory_rate, standing_hr_bpm.",
          },
        },
        {
          name: { ru: "Среда и кровь", en: "Environment & blood panel" },
          note: {
            ru: "CO₂ и температура спальни; маркеры: hs_crp, tsh, hemoglobin, ferritin.",
            en: "Bedroom CO₂ and temperature; markers: hs_crp, tsh, hemoglobin, ferritin.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Наручный PPG улавливает периферическую пульсовую волну (PRV), отличающуюся от электрических R-пиков ЭКГ из-за сосудистого тонуса и движения. HRV не записывает сигналы ствола и не диагностирует аритмии.",
        en: "Wrist PPG tracks peripheral pulse intervals (PRV) rather than ECG R-peaks, adding vascular and motion artifacts. HRV neither records brainstem firing directly nor diagnoses arrhythmias.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему при оценке HRV важно учитывать дыхание и положение тела?",
            en: "Why are posture and breathing critical when interpreting HRV?",
          },
          a: {
            ru: "Они напрямую меняют дыхательную синусовую аритмию (RSA) и венозный возврат без изменения базового статуса здоровья.",
            en: "They directly shift RSA and venous return, altering interval variability without chronic health changes.",
          },
        },
        {
          q: {
            ru: "Чем PRV (PPG) отличается от HRV по ЭКГ?",
            en: "How does PPG-derived PRV differ from ECG HRV?",
          },
          a: {
            ru: "ЭКГ фиксирует электрическую деполяризацию сердца, а PPG — приход механической волны на периферию.",
            en: "ECG detects cardiac electrical R-peaks, whereas PPG detects peripheral mechanical pulse arrival.",
          },
        },
      ],
    },
    {
      id: "salience_hpa",
      mode: "brain",
      colorKey: "coral",
      chapters: ["06", "07"],
      evidenceGrade: "C4",
      shortTitle: { ru: "Миндалина и HPA", en: "Amygdala & HPA" },
      title: { ru: "Миндалина, островок (интероцепция) и ось HPA", en: "Amygdala, Insula (Interoception) & HPA Axis" },
      subtitle: {
        ru: "Оценка значимости, телесные сигналы, аллостаз и кортизоловый каскад",
        en: "Salience appraisal, interoception, allostasis and cortisol cascade",
      },
      timeScale: { ru: "мс–мин → мин–часы", en: "ms–min → min–hours" },
      howItWorks: {
        ru: "Островок (insula), миндалина, гиппокамп и кора связывают внешний контекст, память и внутренние телесные сигналы. Тело не присылает готовую эмоцию: одинаковое сердцебиение интерпретируется по ситуации. При ожидании нагрузки запускаются быстрые вегетативные сдвиги и медленная ось HPA (CRH → ACTH → кортизол с отрицательной обратной связью).",
        en: "Insula, amygdala, hippocampus, and cortex integrate external context, memory, and visceral afferents. The body sends raw signals rather than labeled emotions: identical heartbeats carry different meanings by context. Anticipated demand recruits rapid autonomic responses plus the slower HPA axis (CRH → ACTH → cortisol with negative feedback).",
      },
      connections: [
        {
          targetId: "brainstem_vagus",
          relation: "modulates",
          summary: {
            ru: "Сигналы миндалины и островка меняют пороги барорефлекса и дыхательного паттерна при настороженности.",
            en: "Amygdalar and insular projections tune baroreflex sensitivity and breathing patterns during vigilance.",
          },
        },
        {
          targetId: "pfc_af7_af8",
          relation: "modulates",
          summary: {
            ru: "Высокое возбуждение и сдвиг HPA меняют доступность префронтального тормозного контроля.",
            en: "Heightened arousal and HPA activation shift prefrontal inhibitory control.",
          },
        },
        {
          targetId: "scn_pineal",
          relation: "correlates",
          summary: {
            ru: "Базовый суточный ритм кортизола синхронизирован с циркадным водителем СХЯ.",
            en: "Basal diurnal cortisol timing is synchronized with the hypothalamic SCN pacemaker.",
          },
        },
      ],
      normsAndRhythms: [
        {
          ru: "Кортизол имеет выраженный суточный профиль (утренний пик и ночной минимум), поэтому разовый анализ без времени суток не измеряет «накопленный стресс». В интероцепции внимание, точность и уверенность независимы.",
          en: "Cortisol follows a strong circadian curve (morning peak, nocturnal nadir), so untimed sampling never quantifies stress. Interoceptive attention, accuracy, and confidence are independent dimensions.",
        },
        {
          ru: "Разбор мифов: миндалина — не «кнопка страха» (она оценивает разную значимость), а слово «аллостаз» не даёт числовой оценки износа организма.",
          en: "Myths vs facts: the amygdala is not solely a fear center (it tracks broad salience), and allostasis does not provide a numeric organ-wear score.",
        },
      ],
      proxies: [
        {
          name: { ru: "Периферические следы мобилизации", en: "Peripheral mobilization proxies" },
          note: {
            ru: "hrv_avg_ms, resting_heart_rate_bpm, АД, фрагментация сна (minutes_awake); Go/No-Go false_alarms.",
            en: "hrv_avg_ms, resting_heart_rate_bpm, BP cuff, sleep fragmentation (minutes_awake); Go/No-Go false alarms.",
          },
        },
        {
          name: { ru: "Лабораторный контекст", en: "Lab context" },
          note: {
            ru: "Прямого кортизола/АКТГ в базовой панели нет; сопряжённые маркеры: glucose, insulin, hs_crp, wbc, tsh.",
            en: "No direct cortisol/ACTH in base panel; related markers: glucose, insulin, hs_crp, wbc, tsh.",
          },
        },
      ],
      sensorBoundary: {
        ru: "Островок и миндалина не видны ни часам, ни лобной ЭЭГ AF7/AF8. Ни HRV, ни пульс, ни самоотчёт не измеряют CRH, ACTH, кортизол или конкретную эмоцию.",
        en: "Deep insular and amygdalar circuits are invisible to wearables and forehead AF7/AF8 EEG; HRV, HR, and self-reports never measure CRH, ACTH, cortisol, or specific emotions.",
      },
      selfCheck: [
        {
          q: {
            ru: "Почему часто замечать сердцебиение не равно точно ощущать тело?",
            en: "Why doesn't frequent heartbeat awareness guarantee accurate interoception?",
          },
          a: {
            ru: "Интероцептивное внимание, точность распознавания и уверенность в оценке — три независимых параметра.",
            en: "Interoceptive attention, accuracy, and confidence are separate, often uncorrelated dimensions.",
          },
        },
        {
          q: {
            ru: "Почему сдвиг HRV нельзя напрямую перевести в ярлык «тревога»?",
            en: "Why can't an HRV drop be labeled directly as anxiety?",
          },
          a: {
            ru: "Он отражает широкую мобилизацию в физических, когнитивных и эмоциональных ситуациях без однозначного кода эмоции.",
            en: "It responds across physical, cognitive, and emotional salience contexts without a one-to-one emotion code.",
          },
        },
      ],
    },
  ];

  const api = { UI, PROXY_FILTERS, ITEMS };
  if (typeof window !== "undefined") {
    window.YamirAtlasData = api;
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})();
