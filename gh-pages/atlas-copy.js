(() => {
  'use strict';

  /* YAMIR Atlas v0.10 — Bilingual UI copy & Muse electrode notes.
   * Strictly { ru, en } pairs. Zero Cyrillic characters inside any `en` string.
   * Pure educational text: sensor != organ, not_a_diagnosis.
   */

  const UI = {
    title: {
      ru: 'Атлас организма и ЦНС',
      en: 'Atlas of Body & CNS'
    },
    body: {
      ru: 'Организм',
      en: 'Body'
    },
    brain: {
      ru: 'Мозг и ЦНС',
      en: 'Brain & CNS'
    },
    figure: {
      ru: 'Модель тела',
      en: 'Body model'
    },
    female: {
      ru: 'Женское',
      en: 'Female'
    },
    male: {
      ru: 'Мужское',
      en: 'Male'
    },
    view: {
      ru: 'Вид атласа',
      en: 'Atlas view'
    },
    select: {
      ru: 'Выберите систему или структуру',
      en: 'Select a system or structure'
    },
    hint: {
      ru: 'Нажмите на орган, точку или подпись · [ / ] — листать, / — поиск',
      en: 'Select an organ, point or label · [ / ] to step, / to search'
    },
    notice: {
      ru: 'Учебная схема · иллюстрации схематичны. Сигнал датчика не показывает состояние органа и не служит диагнозом.',
      en: 'Educational diagram · schematic illustrations. A sensor signal cannot determine organ health or provide a diagnosis.'
    },
    prev: {
      ru: 'Предыдущая карточка',
      en: 'Previous card'
    },
    next: {
      ru: 'Следующая карточка',
      en: 'Next card'
    },
    backToMap: {
      ru: 'К схеме',
      en: 'Back to map'
    },
    sections: {
      ru: 'Разделы карточки',
      en: 'Card sections'
    },
    overview: {
      ru: 'Обзор',
      en: 'Overview'
    },
    norms: {
      ru: 'Нормы',
      en: 'Norms'
    },
    signals: {
      ru: 'Показатели',
      en: 'Signals'
    },
    quiz: {
      ru: 'Проверка',
      en: 'Quiz'
    },
    links: {
      ru: 'Связи',
      en: 'Connections'
    },
    structure: {
      ru: 'Структура ЦНС',
      en: 'CNS structure'
    },
    regulates: {
      ru: 'Регуляция',
      en: 'Regulation'
    },
    modulates: {
      ru: 'Модуляция',
      en: 'Modulation'
    },
    correlates: {
      ru: 'Корреляция',
      en: 'Correlation'
    },
    go: {
      ru: 'Перейти',
      en: 'Explore'
    },
    closeup: {
      ru: 'Рассмотреть мозг и ЦНС',
      en: 'Explore the brain & CNS'
    },
    back: {
      ru: 'К системам организма',
      en: 'View body systems'
    },
    showAllLinks: {
      ru: 'Все связи',
      en: 'All links'
    },
    hideAllLinks: {
      ru: 'Скрыть связи',
      en: 'Hide links'
    },
    filterStripLabel: {
      ru: 'Показатель',
      en: 'Signal'
    },
    clearFilter: {
      ru: 'Сбросить',
      en: 'Clear'
    },
    filterBannerPrefix: {
      ru: 'Показатель',
      en: 'Signal'
    },
    matchedSystems: {
      ru: 'Связанные системы',
      en: 'Linked systems'
    },
    alsoInOtherView: {
      ru: 'также в другом виде',
      en: 'also in the other view'
    },
    contextFrom: {
      ru: 'Открыто из',
      en: 'Opened from'
    },
    contextReset: {
      ru: 'Сбросить контекст',
      en: 'Clear context'
    },
    contextNoLinks: {
      ru: 'Для этого показателя в атласе пока нет подтверждённых связей — новые связи не додумываются.',
      en: 'The atlas has no verified links for this marker yet — no links are inferred.'
    },
    limit: {
      ru: 'Пределы измерения',
      en: 'Measurement limits'
    },
    time: {
      ru: 'Масштаб времени',
      en: 'Time scale'
    },
    detectedMarkers: {
      ru: 'Упомянутые биомаркеры (нажмите для сравнения систем)',
      en: 'Mentioned biomarkers (click to compare systems)'
    },
    quizProgress: {
      ru: 'Разобрано',
      en: 'Reviewed'
    },
    quizOf: {
      ru: 'из',
      en: 'of'
    },
    quizReset: {
      ru: 'Свернуть все',
      en: 'Collapse all'
    },
    search: {
      ru: 'Поиск по атласу',
      en: 'Search atlas'
    },
    close: {
      ru: 'Закрыть поиск',
      en: 'Close search'
    },
    placeholder: {
      ru: 'Орган, датчик или анализ',
      en: 'Organ, sensor or lab test'
    },
    all: {
      ru: 'Все',
      en: 'All'
    },
    map: {
      ru: 'Атлас',
      en: 'Atlas'
    },
    found: {
      ru: 'Системы и структуры',
      en: 'Systems and structures'
    },
    filters: {
      ru: 'Датчики и показатели',
      en: 'Sensors and signals'
    },
    labs: {
      ru: 'Биомаркеры',
      en: 'Biomarkers'
    },
    none: {
      ru: 'Совпадений нет. Попробуйте другое название.',
      en: 'No matches. Try another name.'
    },
    empty: {
      ru: 'Для этого показателя в атласе пока нет связей.',
      en: 'The atlas has no links for this marker yet.'
    },
    results: {
      ru: 'К результатам',
      en: 'Back to results'
    },
    related: {
      ru: 'Связанные карточки',
      en: 'Related cards'
    },
    highlightOnMap: {
      ru: 'Подсветить на схеме',
      en: 'Highlight on map'
    },
    electrodes: {
      ru: 'Электроды ЭЭГ · вид сверху',
      en: 'EEG electrodes · top view'
    },
    signalNote: {
      ru: 'Метки показывают положение поверхностных контактов на голове. Нажмите AF7, AF8, TP9 или TP10, чтобы увидеть ориентир зоны и типичные артефакты. По ним нельзя локализовать активность глубоких структур.',
      en: 'Markers show surface scalp contact sites. Select AF7, AF8, TP9 or TP10 to view neighborhood context and common artifacts. They cannot isolate deep brain structure activity.'
    },
    electrodeJump: {
      ru: 'Открыть карточку',
      en: 'Open card'
    },
    badgeBody: {
      ru: 'Система тела',
      en: 'Body system'
    },
    chapterPrefix: {
      ru: 'П-',
      en: 'Ch. '
    },
    hNorms: {
      ru: 'Ориентиры, ритмы и разбор мифов',
      en: 'Reference ranges, rhythms & myths'
    },
    hSelfCheck: {
      ru: 'Вопросы для самопроверки',
      en: 'Self-check questions'
    },
    otherViewLabelBody: {
      ru: 'Организм',
      en: 'Body'
    },
    otherViewLabelBrain: {
      ru: 'Мозг и ЦНС',
      en: 'Brain & CNS'
    }
  };

  const ELECTRODES = {
    AF7: {
      title: {
        ru: 'AF7 · Лоб слева',
        en: 'AF7 · Left forehead'
      },
      zone: {
        ru: 'Левый латеральный полюс лба (между Fp1 и F7, система 10–10)',
        en: 'Left lateral frontal pole (between Fp1 and F7, 10–10 system)'
      },
      note: {
        ru: 'Ближе к левым переднелобным областям коры. Очень чувствителен к морганию, движениям глаз, мимике бровей и ЭМГ лба; поверхность скальпа не выделяет глубокие структуры и не отражает «уровень мысли».',
        en: 'Nearest to left prefrontal cortical regions. Strongly affected by blinks, eye movements, brow tension and forehead EMG; scalp voltage does not isolate deep structures or measure thought content.'
      },
      targetId: 'pfc_af7_af8'
    },
    AF8: {
      title: {
        ru: 'AF8 · Лоб справа',
        en: 'AF8 · Right forehead'
      },
      zone: {
        ru: 'Правый латеральный полюс лба (между Fp2 и F8, система 10–10)',
        en: 'Right lateral frontal pole (between Fp2 and F8, 10–10 system)'
      },
      note: {
        ru: 'Ближе к правым переднелобным областям коры. Совместно с AF7 участвует в оценке фронтального спектра и глазодвигательных помех; чувствителен к посадке обруча, поту и мышечному напряжению лица.',
        en: 'Nearest to right prefrontal cortical regions. Paired with AF7 for frontal spectrum and ocular artifact checks; sensitive to headband fit, sweat and facial muscle tension.'
      },
      targetId: 'pfc_af7_af8'
    },
    TP9: {
      title: {
        ru: 'TP9 · За левым ухом',
        en: 'TP9 · Behind left ear'
      },
      zone: {
        ru: 'Левый височно-теменной сосцевидный отросток (позади ушной раковины)',
        en: 'Left temporo-parietal mastoid (behind the ear)'
      },
      note: {
        ru: 'Периферический височно-теменной контакт; часто задаёт опору для медленных волн и альфа-ритма вместе с TP10. Уязвим к сжатию челюсти, трению волос/дужки и ухудшению контакта с кожей.',
        en: 'Posterior temporo-parietal contact; commonly informs slow-wave and alpha background alongside TP10. Prone to jaw-clench EMG, hair/arm movement and skin-contact impedance drift.'
      },
      targetId: 'thalamocortical'
    },
    TP10: {
      title: {
        ru: 'TP10 · За правым ухом',
        en: 'TP10 · Behind right ear'
      },
      zone: {
        ru: 'Правый височно-теменной сосцевидный отросток (позади ушной раковины)',
        en: 'Right temporo-parietal mastoid (behind the ear)'
      },
      note: {
        ru: 'Парный к TP9 задний контакт для оценки качества прижима и фоновых ритмов сна. Артефакты глотания, поворота шеи и давления подушки способны имитировать всплески низкой частоты.',
        en: 'Paired posterior contact with TP9 for contact-quality and sleep background rhythm checks. Swallowing, neck motion and pillow pressure can mimic low-frequency bursts.'
      },
      targetId: 'thalamocortical'
    }
  };

  const PROXY_HINTS = {
    hrv: {
      cue: { ru: 'ритм сердца', en: 'heart rhythm' },
      explain: {
        ru: 'HRV / ВСР (вариабельность сердечного ритма) — колебания интервалов между ударами сердца. Косвенный ориентир гибкости вегетативной регуляции и восстановления.',
        en: 'HRV (heart rate variability) measures beat-to-beat timing fluctuations. It is an indirect proxy for autonomic flexibility and recovery.'
      }
    },
    muse_eeg: {
      cue: { ru: 'сигналы коры', en: 'scalp brainwaves' },
      explain: {
        ru: 'ЭЭГ и fNIRS — поверхностные электрические ритмы и кровоток лба. Помогают оценивать фон бодрствования и сна, но не читают мысли и не выделяют глубокие структуры.',
        en: 'EEG and fNIRS track surface electrical rhythms and forehead blood flow. They reflect wake/sleep background patterns, not thoughts or deep brain structures.'
      }
    },
    co2: {
      cue: { ru: 'воздух и дыхание', en: 'air & breath' },
      explain: {
        ru: 'CO₂ (углекислый газ) в воздухе и ритм дыхания — влияют на вентиляцию, ощущение ясности головы и вегетативный тонус.',
        en: 'Ambient CO₂ (carbon dioxide) and breathing rhythm relate to ventilation, perceived mental clarity and autonomic tone.'
      }
    },
    light: {
      cue: { ru: 'суточные часы', en: 'body clock' },
      explain: {
        ru: 'Свет и ритм — яркий утренний и приглушённый вечерний свет служат главным внешним сигналом настройки циркадных часов сна и бодрствования.',
        en: 'Bright morning light and dim evenings act as the main external cue synchronizing circadian sleep-wake rhythms.'
      }
    },
    pvt: {
      cue: { ru: 'тесты внимания', en: 'attention tests' },
      explain: {
        ru: 'PVT (тест психомоторной бдительности) и Go/No-Go — короткие поведенческие пробы скорости реакции и тормозного контроля при недосыпе или нагрузке.',
        en: 'PVT (psychomotor vigilance task) and Go/No-Go are behavioral checks of reaction speed and response inhibition under fatigue or load.'
      }
    },
    ferritin: {
      cue: { ru: 'железо и O₂', en: 'iron & oxygen' },
      explain: {
        ru: 'Ферритин (запас железа в организме) и гемоглобин (белок-переносчик кислорода в эритроцитах) — базовые ориентиры кислородного обмена и переносимости нагрузки.',
        en: 'Ferritin reflects stored iron and hemoglobin carries oxygen in red blood cells — together they frame oxygen delivery and fatigue context.'
      }
    },
    ldl: {
      cue: { ru: 'холестерин', en: 'cholesterol' },
      explain: {
        ru: 'ЛПНП и ЛПВП (липопротеины низкой и высокой плотности) — транспортные частицы холестерина в крови, связанные с липидным обменом и сосудами.',
        en: 'LDL and HDL (low- and high-density lipoproteins) transport cholesterol in blood and inform lipid metabolism and vascular risk context.'
      }
    },
    glucose: {
      cue: { ru: 'сахар и печень', en: 'sugar & liver' },
      explain: {
        ru: 'Глюкоза крови (основной источник энергии) и АЛТ (фермент печени аланинаминотрансфераза) — ориентиры углеводного обмена и метаболической нагрузки на печень.',
        en: 'Blood glucose (primary fuel) and ALT (alanine aminotransferase, a liver enzyme) frame carbohydrate metabolism and liver load.'
      }
    },
    creatinine: {
      cue: { ru: 'почки и T°', en: 'kidneys & temp' },
      explain: {
        ru: 'Креатинин (продукт мышечного обмена, ориентир фильтрации почек) и температура тела — маркеры водно-солевого и теплового баланса.',
        en: 'Creatinine (a muscle byproduct used to gauge kidney filtration) and body temperature reflect fluid and thermal balance.'
      }
    },
    hs_crp: {
      cue: { ru: 'воспаление', en: 'inflammation' },
      explain: {
        ru: 'hs-CRP (высокочувствительный С-реактивный белок) и СОЭ (скорость оседания эритроцитов) — неспецифические маркеры воспалительной реакции.',
        en: 'hs-CRP (high-sensitivity C-reactive protein) and ESR (erythrocyte sedimentation rate) are nonspecific markers of systemic inflammation.'
      }
    }
  };

  const LAB_HINTS = {
    vitamin_d: {
      ru: 'Жирорастворимый прогормон, связанный с обменом кальция, костями, мышцами и иммунной регуляцией.',
      en: 'Fat-soluble prohormone involved in calcium balance, bone health, muscle function and immune regulation.'
    },
    ferritin: {
      ru: 'Белок-депо железа; показывает, сколько железа запасено в организме для синтеза гемоглобина.',
      en: 'Iron-storage protein indicating iron reserves available for hemoglobin synthesis.'
    },
    hba1c: {
      ru: 'Гликированный гемоглобин (HbA1c) — доля гемоглобина, связанного с глюкозой; отражает средний сахар примерно за 2–3 месяца.',
      en: 'Glycated hemoglobin (HbA1c) reflects average blood glucose over roughly the past 2–3 months.'
    },
    glucose: {
      ru: 'Уровень сахара в крови натощак — базовый показатель углеводного обмена в момент сдачи.',
      en: 'Fasting blood sugar — a snapshot of carbohydrate regulation at the time of testing.'
    },
    insulin: {
      ru: 'Гормон поджелудочной железы, который помогает клеткам усваивать глюкозу из крови.',
      en: 'Pancreatic hormone that enables cells to take up glucose from the bloodstream.'
    },
    ldl: {
      ru: 'ЛПНП (липопротеины низкой плотности) — переносят холестерин к тканям; важный ориентир сосудистого обмена.',
      en: 'LDL (low-density lipoprotein) transports cholesterol to tissues and informs vascular lipid context.'
    },
    hdl: {
      ru: 'ЛПВП (липопротеины высокой плотности) — участвуют в обратном транспорте холестерина в печень.',
      en: 'HDL (high-density lipoprotein) participates in reverse cholesterol transport back to the liver.'
    },
    triglycerides: {
      ru: 'Основная транспортная форма жиров в крови; реагируют на питание, алкоголь и обмен энергии.',
      en: 'Primary circulating fat form in blood; sensitive to diet, alcohol and energy metabolism.'
    },
    total_cholesterol: {
      ru: 'Суммарный холестерин в крови (включает ЛПНП, ЛПВП и другие фракции); сам по себе менее точен, чем профиль фракций.',
      en: 'Sum of cholesterol across LDL, HDL and other fractions; less specific than the full lipid breakdown.'
    },
    hs_crp: {
      ru: 'Высокочувствительный С-реактивный белок (hs-CRP) — белок острой фазы, чувствительный к общему воспалению.',
      en: 'High-sensitivity C-reactive protein (hs-CRP) — an acute-phase protein tracking nonspecific inflammation.'
    },
    tsh: {
      ru: 'ТТГ (тиреотропный гормон гипофиза) — управляет работой щитовидной железы и общим темпом обмена веществ.',
      en: 'TSH (thyroid-stimulating hormone from the pituitary) regulates thyroid output and overall metabolic pace.'
    },
    b12: {
      ru: 'Витамин B12 (кобаламин) — необходим для кроветворения и поддержания миелиновой оболочки нервов.',
      en: 'Vitamin B12 (cobalamin) supports red blood cell formation and nerve myelin maintenance.'
    },
    hemoglobin: {
      ru: 'Белок эритроцитов, который переносит кислород от лёгких к тканям и помогает выводить углекислый газ.',
      en: 'Red blood cell protein that transports oxygen from lungs to tissues.'
    },
    alt: {
      ru: 'АЛТ (аланинаминотрансфераза) — фермент преимущественно клеток печени; растёт при их раздражении или нагрузке.',
      en: 'ALT (alanine aminotransferase) is a liver-enriched enzyme reflecting hepatocellular stress.'
    },
    ast: {
      ru: 'АСТ (аспартатаминотрансфераза) — фермент печени, мышц и сердца; интерпретируется в паре с АЛТ.',
      en: 'AST (aspartate aminotransferase) occurs in liver, muscle and heart; usually interpreted alongside ALT.'
    },
    gamma_gt: {
      ru: 'Гамма-ГТ (GGT) — фермент печени и желчных путей, чувствительный к застою желчи и метаболической нагрузке.',
      en: 'Gamma-GT (GGT) is a liver and bile-duct enzyme sensitive to biliary and metabolic strain.'
    },
    serum_iron: {
      ru: 'Свободное железо, циркулирующее в крови прямо сейчас; заметно колеблется в течение дня и не заменяет ферритин.',
      en: 'Iron currently circulating in blood; fluctuates daily and does not replace ferritin for storage status.'
    },
    uric_acid: {
      ru: 'Конечный продукт распада пуринов; выводится преимущественно почками, связан с обменом и суставами.',
      en: 'End product of purine breakdown, cleared mainly by the kidneys and linked to joint/metabolic context.'
    },
    creatinine: {
      ru: 'Продукт распада креатина в мышцах; используется как ориентир фильтрационной функции почек.',
      en: 'Breakdown product of muscle creatine used as an indirect gauge of kidney filtration.'
    },
    wbc: {
      ru: 'Лейкоциты (WBC) — белые клетки крови, участвующие в защите от инфекций и воспалительной реакции.',
      en: 'White blood cells (WBC) are immune cells involved in infection defense and inflammatory response.'
    },
    platelets: {
      ru: 'Тромбоциты (PLT) — клетки-пластинки, отвечающие за первичную остановку кровотечений и свёртывание.',
      en: 'Platelets (PLT) support primary hemostasis and blood clotting.'
    },
    magnesium: {
      ru: 'Минерал, участвующий в работе мышц, нервной проводимости, ритме сердца и энергетическом обмене.',
      en: 'Mineral involved in muscle relaxation, nerve signaling, heart rhythm and energy metabolism.'
    },
    total_testosterone: {
      ru: 'Суммарный тестостерон в крови (связанный с белками и свободный). В текущем атласе пока без привязки к карточкам.',
      en: 'Total circulating testosterone (bound plus free). Not yet linked to atlas cards.'
    },
    free_testosterone: {
      ru: 'Биологически доступная фракция тестостерона, не связанная с белками. В текущем атласе пока без привязки к карточкам.',
      en: 'Unbound biologically active testosterone fraction. Not yet linked to atlas cards.'
    },
    shbg: {
      ru: 'ГСПГ (глобулин, связывающий половые гормоны) — транспортный белок, регулирующий долю свободных гормонов. В текущем атласе пока без привязки.',
      en: 'SHBG (sex hormone-binding globulin) regulates the free fraction of sex hormones. Not yet linked to atlas cards.'
    },
    free_t3: {
      ru: 'Т3 свободный (трийодтиронин) — активная форма гормона щитовидной железы, влияющая на расход энергии.',
      en: 'Free T3 (triiodothyronine) is the active thyroid hormone regulating cellular energy expenditure.'
    },
    free_t4: {
      ru: 'Т4 свободный (тироксин) — основной гормон щитовидной железы, из которого в тканях образуется Т3.',
      en: 'Free T4 (thyroxine) is the main thyroid hormone converted into active T3 in tissues.'
    },
    esr: {
      ru: 'СОЭ (скорость оседания эритроцитов, ESR) — неспецифический косвенный признак воспаления или изменений белкового состава крови.',
      en: 'ESR (erythrocyte sedimentation rate) is a nonspecific indirect indicator of inflammation or plasma protein shifts.'
    },
    alkaline_phosphatase: {
      ru: 'ЩФ (щелочная фосфатаза, ALP) — фермент костной ткани и желчных путей; оценивается вместе с другими печёночными пробами.',
      en: 'ALP (alkaline phosphatase) is an enzyme from bone and bile ducts, interpreted alongside other liver markers.'
    }
  };

  window.YamirAtlasCopy = { UI, ELECTRODES, PROXY_HINTS, LAB_HINTS };
})();
