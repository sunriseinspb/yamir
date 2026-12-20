"""Pure stdlib Evidence-Based Supplement Reference Guide for YAMIR Screen 4 («Я», Slice Y2.5).

Clinical, privacy & safety invariants:
- Strictly Python stdlib, pure read-only evaluation (zero DB writes, zero LLM, zero network).
- Strictly informational reference guide (`not_a_diagnosis: True`, evidence grades `C3–C4`).
- ZERO dosing prescriptions, ZERO treatment commands, ZERO medication cancellation advice.
- Lab-gated safety rule: Iron (`iron_ferritin`) is NEVER suggested without a confirmed lab test
  and physician review (`lab_gated: True`).
- GERD / dietary safety aware (D-022 & owner stop-list aligned): never recommends peppermint,
  inulin, or krill/crustacean-derived omega-3; flags timing & spacing conflicts (`>= 2h` for
  psyllium/sorbents, mineral competition, evening Vitamin D3 sleep nuance, PPI -> B12/Mg check).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import math
import re
from typing import Any, Mapping, Sequence

from .types import utc_now_iso
from .yamir_environment import validate_civil_date_str
from .yamir_runtime_config import get_yamir_host_profile

SUPPLEMENT_GUIDE_SCHEMA_VERSION = "yamir.supplement_guide.v1"

SUPPLEMENT_GUIDE_DISCLAIMER_RU = (
    "Справочник принципов приёма и совместимости (уровень C3–C4, не диагноз и не назначение). "
    "Конкретные дозировки, подбор форм и начало новых курсов согласуются с врачом по анализам."
)

# Northern-latitude Vitamin D seasonality (latitude >= 55°N -> Oct..Apr low UVB)
NORTHERN_LAT_THRESHOLD = 55.0
LOW_UVB_MONTHS: frozenset[int] = frozenset({10, 11, 12, 1, 2, 3, 4})


@dataclass(frozen=True)
class SupplementGuideSpec:
    slug: str
    title_ru: str
    category_ru: str
    evidence_level: str  # "C3" | "C4"
    linked_lab_keys: tuple[str, ...]
    lab_gated: bool
    seasonal_northern: bool
    preferred_slots: tuple[str, ...]  # e.g. ("morning", "midday") or ("evening",)
    match_aliases: tuple[str, ...]
    what_for_ru: str
    timing_ru: str
    preferred_forms_ru: str
    spacing_rules_ru: str
    gerd_and_safety_ru: str
    doctor_question_ru: str


SUPPLEMENT_GUIDE_CATALOG: tuple[SupplementGuideSpec, ...] = (
    SupplementGuideSpec(
        slug="vitamin_d3",
        title_ru="Витамин D3 (холекальциферол)",
        category_ru="База · сезонность и анализы",
        evidence_level="C4",
        linked_lab_keys=("vitamin_d",),
        lab_gated=False,
        seasonal_northern=True,
        preferred_slots=("morning", "with_food"),
        match_aliases=("витамин d", "витамин д", "d3", "д3", "холекальциферол", "vitamin d", "cholecalciferol"),
        what_for_ru="Костный обмен, иммунная регуляция и мышечный тонус; на широте ≥ 55° с октября по апрель кожный синтез практически отсутствует.",
        timing_ru="С завтраком или обедом, содержащим пищевые жиры. У части людей поздний вечерний приём ухудшает засыпание.",
        preferred_forms_ru="Холекальциферол (D3) в масляной или мицеллированной форме.",
        spacing_rules_ru="Хорошо сочетается с Омега-3 во время еды; разносить с псиллиумом и сорбентами минимум на 2 часа.",
        gerd_and_safety_ru="Принимать в середине еды, не натощак; контроль 25(OH)D раз в 6–12 месяцев, избегать бесконтрольных мегадоз.",
        doctor_question_ru="Нужна ли мне поддерживающая или корректирующая схема по витамину D (25-OH) на текущий сезон?",
    ),
    SupplementGuideSpec(
        slug="magnesium",
        title_ru="Магний",
        category_ru="База · нервная система и сон",
        evidence_level="C3",
        linked_lab_keys=("magnesium",),
        lab_gated=False,
        seasonal_northern=False,
        preferred_slots=("evening", "with_food"),
        match_aliases=(
            "магний",
            "магния",
            "магниев",
            "magnesium",
            "бисглицинат магн",
            "цитрат магн",
            "таурат магн",
            "малат магн",
            "хелат магн",
        ),
        what_for_ru="Участвует в нервно-мышечной передаче и качестве вечернего расслабления; сывороточный магний жёстко буферируется и не всегда отражает тканевые запасы.",
        timing_ru="Чаще вечером после ужина или за 1–2 часа до сна (или дробно днём и вечером).",
        preferred_forms_ru="Бисглицинат или таурат — мягче для ЖКТ; цитрат может послаблять; оксид усваивается хуже.",
        spacing_rules_ru="Разносить минимум на 2 часа с железом, высокими дозами цинка, левотироксином и частью антибиотиков.",
        gerd_and_safety_ru="При ГЭРБ мягче переносится бисглицинат после еды, без обильного запивания прямо перед тем, как лечь. При сниженной функции почек — только по согласованию с врачом.",
        doctor_question_ru="Подходит ли мне текущая форма и вечерний приём магния с учётом ЖКТ и почек?",
    ),
    SupplementGuideSpec(
        slug="omega_3",
        title_ru="Омега-3 (EPA + DHA)",
        category_ru="База · липиды и сосуды",
        evidence_level="C3",
        linked_lab_keys=("triglycerides", "hdl", "hs_crp"),
        lab_gated=False,
        seasonal_northern=False,
        preferred_slots=("morning", "with_food"),
        match_aliases=("омега", "omega", "epa", "dha", "рыбий жир", "fish oil"),
        what_for_ru="Поддержка липидного профиля (особенно триглицеридов) и кардиометаболического фона при редком употреблении жирной морской рыбы (< 2 раз/нед).",
        timing_ru="В середине завтрака или обеда с жиросодержащей пищей — лучше усвоение и меньше дискомфорта.",
        preferred_forms_ru="Очищенный концентрат EPA+DHA (триглицеридная форма rTG или этиловые эфиры с контролем окисления); не использовать масло криля при ограничении на ракообразных.",
        spacing_rules_ru="Совместима с витамином D3; при приёме антикоагулянтов/антиагрегантов обязательно согласовать с врачом.",
        gerd_and_safety_ru="При ГЭРБ не принимать натощак и перед сном (риск рыбной отрыжки и рефлюкса); отдавать предпочтение капсулам в середине еды и хранить в прохладе.",
        doctor_question_ru="Есть ли показания к добавке EPA+DHA по моим триглицеридам и рациону рыбы?",
    ),
    SupplementGuideSpec(
        slug="zinc",
        title_ru="Цинк",
        category_ru="Курсовой · иммунитет и слизистые",
        evidence_level="C3",
        linked_lab_keys=(),
        lab_gated=False,
        seasonal_northern=False,
        preferred_slots=("morning", "with_food"),
        match_aliases=("цинк", "zinc", "пиколинат цинка", "цинк-карнозин"),
        what_for_ru="Кофактор иммунного ответа и восстановления тканей; чаще применяется короткими курсами, а не круглогодично.",
        timing_ru="Строго во время или сразу после плотной еды (натощак часто вызывает тошноту и раздражение желудка).",
        preferred_forms_ru="Бисглицинат или пиколинат (мягче переносятся, чем сульфат).",
        spacing_rules_ru="Конкурирует за всасывание с железом и медью — разносить ≥ 2 ч; при длительном приёме высоких доз возможен дефицит меди.",
        gerd_and_safety_ru="При ГЭРБ не принимать на голодный желудок и не сочетать с кислыми напитками. Длительные курсы обсуждать с врачом.",
        doctor_question_ru="Нужен ли мне курсовой цинк и какой предел длительности безопасен без снижения меди?",
    ),
    SupplementGuideSpec(
        slug="iron_ferritin",
        title_ru="Железо (строго по ферритину)",
        category_ru="Только по анализам и врачу",
        evidence_level="C4",
        linked_lab_keys=("ferritin", "hemoglobin", "serum_iron"),
        lab_gated=True,
        seasonal_northern=False,
        preferred_slots=("morning", "with_food"),
        match_aliases=("железо", "феррум", "iron", "ferritin", "мальтофер", "сорбифер", "тардиферон", "тотема"),
        what_for_ru="Коррекция подтверждённого дефицита железа. Вслепую принимать железо небезопасно: избыток токсичен и маскирует причины анемии или перегрузки.",
        timing_ru="Если назначено врачом — обычно утром/днём отдельно от кофе, чая и молочных продуктов.",
        preferred_forms_ru="Подбирается врачом (бисглицинат часто мягче для ЖКТ, чем сульфат).",
        spacing_rules_ru="Разносить ≥ 2 ч с кофе, чаем, кальцием, магнием, цинком, антацидами и псиллиумом.",
        gerd_and_safety_ru="Раздражает слизистую ЖКТ при ГЭРБ/гастрите. Никогда не начинать без свежего ферритина + ОАК и подтверждения врача.",
        doctor_question_ru="Как оценить мой текущий ферритин и гемоглобин — есть ли вообще показания к железу или дообследованию?",
    ),
    SupplementGuideSpec(
        slug="vitamin_b12",
        title_ru="Витамин B12 (кобаламин)",
        category_ru="По анализам · энергия и нервная система",
        evidence_level="C4",
        linked_lab_keys=("b12",),
        lab_gated=True,
        seasonal_northern=False,
        preferred_slots=("morning", "with_food"),
        match_aliases=("b12", "в12", "кобаламин", "метилкобаламин", "цианокобаламин", "vitamin b12"),
        what_for_ru="Кроветворение и работа нервной системы. Особенно важно проверять при длительном приёме ИПП (препаратов от кислотности) или редком мясе в рационе.",
        timing_ru="Утром или днём с едой (у части людей вечерний приём бодрит).",
        preferred_forms_ru="Цианокобаламин или метилкобаламин (по согласованию с врачом).",
        spacing_rules_ru="Разносить с псиллиумом/сорбентами ≥ 2 ч; длительный приём ИПП и метформина снижает всасывание B12.",
        gerd_and_safety_ru="Хорошо переносится со стороны ЖКТ; целесообразно опираться на лабораторный уровень B12 раз в год.",
        doctor_question_ru="Нужен ли контроль или коррекция витамина B12 (особенно с учётом терапии ЖКТ)?",
    ),
    SupplementGuideSpec(
        slug="creatine",
        title_ru="Креатин моногидрат",
        category_ru="Сила и когнитивная выносливость при недосыпе",
        evidence_level="C3",
        linked_lab_keys=("creatinine",),
        lab_gated=False,
        seasonal_northern=False,
        preferred_slots=("morning", "with_food"),
        match_aliases=("креатин", "creatine"),
        what_for_ru="Одна из наиболее изученных добавок для мышечной силы/массы (C4) и умеренной когнитивной устойчивости при недосыпе (C3).",
        timing_ru="В любое удобное время дня во время еды с достаточным количеством воды; фаза «загрузки» не требуется.",
        preferred_forms_ru="Обычный микронизированный креатин моногидрат без лишних примесей и кофеина.",
        spacing_rules_ru="Без жёстких конфликтов с витаминами; соблюдать достаточный питьевой режим.",
        gerd_and_safety_ru="Может умеренно повышать лабораторный креатинин без повреждения почек (предупреждать врача перед анализами) и давать +0,5–1,5 кг задержки воды в мышцах на весах. При любых почечных факторах — только после врача.",
        doctor_question_ru="Безопасен ли для меня креатин моногидрат с учётом моего креатинина и функции почек?",
    ),
    SupplementGuideSpec(
        slug="soluble_fiber_psyllium",
        title_ru="Растворимая клетчатка (псиллиум)",
        category_ru="ЖКТ и метаболизм · совместимо с ГЭРБ",
        evidence_level="C3",
        linked_lab_keys=("ldl", "glucose", "hba1c"),
        lab_gated=False,
        seasonal_northern=False,
        preferred_slots=("other",),
        match_aliases=("псиллиум", "psyllium", "шелуха подорожника", "клетчатк", "фитомуцил"),
        what_for_ru="Мягкая поддержка моторики ЖКТ, умеренное снижение ЛПНП и сглаживание постпрандиальной глюкозы (C3–C4).",
        timing_ru="Днём, обязательно с полным стаканом воды; не прямо перед сном.",
        preferred_forms_ru="Чистая шелуха подорожника (псиллиум) без инулина, мяты и цитрусовых ароматизаторов.",
        spacing_rules_ru="Критично: разносить минимум на 2 часа со ВСЕМИ лекарствами, витаминами и минералами (снижает их всасывание).",
        gerd_and_safety_ru="Мягкая альтернатива инулину/мяте при ГЭРБ; вводить постепенно и запивать водой, чтобы не вызывать тяжесть.",
        doctor_question_ru="Уместна ли мягкая растворимая клетчатка (псиллиум) в моём режиме ЖКТ и липидов?",
    ),
)

_PPI_KEYWORDS: tuple[str, ...] = (
    "омепразол",
    "рабепразол",
    "эзомепразол",
    "пантопразол",
    "лансопразол",
    "нексиум",
    "париет",
    "нольпаза",
    "омез",
    "omeprazole",
    "rabeprazole",
    "esomeprazole",
    "pantoprazole",
)


def _today_local_date(tz_offset_minutes: int = 180) -> date:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    return datetime.now(timezone.utc).astimezone(tz).date()


def _normalize_str(raw: Any) -> str:
    return str(raw or "").strip().lower()


def _active_owner_interventions(interventions_model: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(interventions_model, Mapping):
        return []
    raw_items = interventions_model.get("items")
    if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
        return []
    out: list[dict[str, Any]] = []
    for it in raw_items:
        if not isinstance(it, Mapping):
            continue
        if _normalize_str(it.get("status")) != "active":
            continue
        if _normalize_str(it.get("approval_status") or "confirmed") not in ("confirmed", "edited"):
            continue
        out.append(dict(it))
    return out


def _index_labs_by_key(labs_model: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not isinstance(labs_model, Mapping):
        return {}
    indexed: dict[str, dict[str, Any]] = {}
    markers = labs_model.get("markers")
    if isinstance(markers, Sequence) and not isinstance(markers, (str, bytes)):
        for m in markers:
            if not isinstance(m, Mapping):
                continue
            key = _normalize_str(m.get("marker_key") or m.get("key"))
            if key:
                indexed[key] = dict(m)
    return indexed


def _alias_matches(haystack: str, alias: str) -> bool:
    if len(alias) <= 4:
        pat = rf"(?<![a-zа-яё0-9]){re.escape(alias)}(?![a-zа-яё0-9])"
        return re.search(pat, haystack) is not None
    return alias in haystack


def _match_interventions(active_items: Sequence[Mapping[str, Any]], aliases: tuple[str, ...]) -> list[dict[str, Any]]:
    """Match active interventions strictly by `name` and `item_id` (never free-text notes/timing_rule)."""
    matched: list[dict[str, Any]] = []
    for it in active_items:
        haystack = " ".join(
            [
                _normalize_str(it.get("name")),
                _normalize_str(it.get("item_id")),
            ]
        )
        if any(_alias_matches(haystack, alias) for alias in aliases):
            slot = str(it.get("schedule") or it.get("schedule_slot") or "")
            matched.append(
                {
                    "item_id": str(it.get("item_id") or ""),
                    "name": str(it.get("name") or ""),
                    "schedule": slot,
                    "schedule_slot": slot,
                    "kind": str(it.get("kind") or ""),
                }
            )
    return matched


def _summarize_lab_snapshot(marker_obj: Mapping[str, Any] | None, marker_key: str) -> dict[str, Any]:
    if not isinstance(marker_obj, Mapping):
        return {
            "marker_key": marker_key,
            "display_ru": marker_key,
            "present": False,
            "latest_value": None,
            "unit": None,
            "latest_date": None,
            "reference_status": "missing",
            "optimal_status": "missing",
            "is_critical": False,
            "stale_for_retest": False,
        }
    assessment = marker_obj.get("assessment") if isinstance(marker_obj.get("assessment"), Mapping) else {}
    return {
        "marker_key": marker_key,
        "display_ru": str(marker_obj.get("display_name") or marker_obj.get("display_ru") or marker_key),
        "present": True,
        "latest_value": marker_obj.get("latest_value") if "latest_value" in marker_obj else marker_obj.get("value"),
        "unit": str(marker_obj.get("unit") or ""),
        "latest_date": str(marker_obj.get("latest_date") or marker_obj.get("collected_date") or "")[:10] or None,
        "reference_status": str(assessment.get("reference_status") or assessment.get("lab_status") or "unknown"),
        "optimal_status": str(assessment.get("optimal_status") or assessment.get("optimum_status") or "unknown"),
        "is_critical": bool(assessment.get("is_critical") or marker_obj.get("is_critical")),
        "stale_for_retest": bool(marker_obj.get("stale_for_retest")),
    }


def _evaluate_spacing_alerts(
    active_items: Sequence[Mapping[str, Any]],
    matched_by_slug: Mapping[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    seen_codes: set[str] = set()

    def _add(code: str, severity: str, title_ru: str, detail_ru: str, slugs: list[str]) -> None:
        if code in seen_codes:
            return
        seen_codes.add(code)
        alerts.append(
            {
                "code": code,
                "severity": severity,
                "title_ru": title_ru,
                "detail_ru": detail_ru,
                "related_slugs": slugs,
                "not_a_diagnosis": True,
            }
        )

    # 1. Vitamin D3 scheduled in the evening
    for it in matched_by_slug.get("vitamin_d3") or []:
        if _normalize_str(it.get("schedule_slot")) in ("evening", "bedtime", "night"):
            _add(
                "vit_d3_evening_timing",
                "info",
                "Витамин D3 стоит на вечер",
                "У части людей вечерний D3 мешает засыпанию; обычно его переносят на завтрак или обед с жирами.",
                ["vitamin_d3"],
            )

    # 2. Psyllium active alongside any other supplement/medication
    if matched_by_slug.get("soluble_fiber_psyllium") and len(active_items) >= 2:
        _add(
            "psyllium_spacing_2h",
            "attention",
            "Развести псиллиум с остальными приёмами (≥ 2 ч)",
            "Растворимая клетчатка снижает всасывание витаминов, минералов и лекарств при одновременном приёме.",
            ["soluble_fiber_psyllium"],
        )

    # 3. Mineral competition: Magnesium + Zinc or Iron in same schedule slot
    mg_slots = {_normalize_str(x.get("schedule_slot")) for x in (matched_by_slug.get("magnesium") or []) if x.get("schedule_slot")}
    zn_slots = {_normalize_str(x.get("schedule_slot")) for x in (matched_by_slug.get("zinc") or []) if x.get("schedule_slot")}
    fe_slots = {_normalize_str(x.get("schedule_slot")) for x in (matched_by_slug.get("iron_ferritin") or []) if x.get("schedule_slot")}

    if mg_slots and zn_slots and (mg_slots & zn_slots):
        _add(
            "mg_zinc_same_slot",
            "info",
            "Магний и цинк в одном слоте",
            "Для лучшего усвоения и комфорта ЖКТ цинк обычно переносят на дневной приём пищи, а магний оставляют на вечер (разнос ≥ 2 ч).",
            ["magnesium", "zinc"],
        )
    if fe_slots and (mg_slots or zn_slots):
        if (fe_slots & mg_slots) or (fe_slots & zn_slots):
            _add(
                "iron_mineral_same_slot",
                "attention",
                "Железо и минералы (магний/цинк) в одном слоте",
                "Магний, цинк, кальций, чай и кофе снижают всасывание железа — обычно их разносят минимум на 2 часа.",
                ["iron_ferritin", "magnesium", "zinc"],
            )

    # 4. Active PPI medication -> B12 / Magnesium periodic lab check reminder (strictly by name/item_id)
    has_ppi = any(
        any(kw in f"{_normalize_str(it.get('name'))} {_normalize_str(it.get('item_id'))}" for kw in _PPI_KEYWORDS)
        for it in active_items
    )
    if has_ppi:
        _add(
            "ppi_b12_mg_check",
            "info",
            "Терапия ИПП и контроль B12 / магния",
            "При длительном приёме ингибиторов протонной помпы полезно обсуждать с врачом плановый контроль B12 и магния.",
            ["vitamin_b12", "magnesium"],
        )

    return alerts


def _lab_abnormality_tier(lb: Mapping[str, Any]) -> int | None:
    """Rank marker abnormality severity: 0 = critical, 1 = out-of-reference, 2 = suboptimal, None = ok/missing."""
    if not lb.get("present"):
        return None
    if lb.get("is_critical") or lb.get("reference_status") in ("critical_low", "critical_high"):
        return 0
    if lb.get("reference_status") in ("low", "high", "below_reference", "above_reference", "out_of_reference"):
        return 1
    if lb.get("optimal_status") in ("below_optimal", "above_optimal", "below_optimum", "above_optimum"):
        return 2
    return None


def _safe_latitude(raw: Any, default: float | None = None) -> float:
    fallback = get_yamir_host_profile().default_lat if default is None else default
    if isinstance(raw, bool) or raw is None or raw == "":
        return fallback
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return fallback
    if not math.isfinite(val) or not (-90.0 <= val <= 90.0):
        return fallback
    return val


def build_supplement_guide_payload(
    *,
    labs_model: Mapping[str, Any] | None,
    interventions_model: Mapping[str, Any] | None,
    target_date: str | None = None,
    latitude: float | None = None,
    tz_offset_minutes: int = 180,
    locale: str = "ru",
) -> dict[str, Any]:
    """Build deterministic evidence-based Supplement Reference Guide tied to live labs & active courses."""
    ref_day = (
        validate_civil_date_str(target_date)
        if target_date and str(target_date).strip()
        else _today_local_date(tz_offset_minutes)
    )
    eff_lat = _safe_latitude(latitude)
    is_low_uvb_season = (eff_lat >= NORTHERN_LAT_THRESHOLD) and (ref_day.month in LOW_UVB_MONTHS)
    active_items = _active_owner_interventions(interventions_model)
    labs_idx = _index_labs_by_key(labs_model)

    matched_by_slug: dict[str, list[dict[str, Any]]] = {}
    cards: list[dict[str, Any]] = []

    for spec in SUPPLEMENT_GUIDE_CATALOG:
        matched = _match_interventions(active_items, spec.match_aliases)
        matched_by_slug[spec.slug] = matched
        linked_labs = [_summarize_lab_snapshot(labs_idx.get(k), k) for k in spec.linked_lab_keys]
        first_present_lab = next((lb for lb in linked_labs if lb["present"]), None)
        abnormal_ranked = sorted(
            (
                (tier, idx, lb)
                for idx, lb in enumerate(linked_labs)
                if (tier := _lab_abnormality_tier(lb)) is not None
            ),
            key=lambda x: (x[0], x[1]),
        )
        abnormal_lab = abnormal_ranked[0][2] if abnormal_ranked else None
        primary_lab = abnormal_lab or first_present_lab or (linked_labs[0] if linked_labs else None)
        gating_lab = linked_labs[0] if (spec.lab_gated and linked_labs) else None

        in_course = len(matched) > 0
        has_any_lab = first_present_lab is not None
        has_critical_or_out_of_ref = any(tier in (0, 1) for tier, _, _ in abnormal_ranked)
        has_suboptimal = any(tier == 2 for tier, _, _ in abnormal_ranked)
        retest_suggested = any(lb["stale_for_retest"] for lb in linked_labs if lb["present"])
        gating_lab_missing_or_stale = bool(
            gating_lab is not None and ((not gating_lab["present"]) or bool(gating_lab["stale_for_retest"]))
        )

        # Determine honest, non-prescriptive card status & personalized rationale
        if in_course:
            status = "in_course"
            status_label_ru = "В активном курсе"
            if has_critical_or_out_of_ref:
                why_for_you_ru = (
                    "Позиция есть в твоих активных приёмах, но связанный анализ вне референса — "
                    "стоит показать результат врачу для сверки схемы."
                )
            elif retest_suggested:
                why_for_you_ru = "Позиция в активном курсе; связанный анализ устарел — разумно запланировать контрольную сдачу."
            else:
                why_for_you_ru = "Позиция в твоих активных приёмах — держи под рукой правила времени приёма и совместимости."
        elif has_critical_or_out_of_ref or has_suboptimal:
            status = "discuss_with_doctor"
            status_label_ru = "Обсудить с врачом по анализу"
            if primary_lab and primary_lab["present"]:
                val_txt = f"{primary_lab['latest_value']} {primary_lab['unit']}".strip()
                why_for_you_ru = (
                    f"Последний {primary_lab['display_ru']} ({val_txt} от {primary_lab['latest_date'] or '—'}) "
                    "выходит за целевой диапазон — тема для обсуждения с врачом без самоназначения."
                )
            else:
                why_for_you_ru = "Связанный маркер вне целевого коридора — обсуди с врачом."
        elif spec.lab_gated and (gating_lab_missing_or_stale or not has_any_lab or retest_suggested):
            status = "check_lab_first"
            status_label_ru = "Сначала анализ крови"
            why_for_you_ru = (
                "Без свежего подтверждённого ключевого анализа начинать приём не рекомендуется — "
                "сначала проверь лабораторный уровень и обсуди с врачом."
            )
        elif spec.seasonal_northern and is_low_uvb_season:
            status = "seasonal_context"
            status_label_ru = "Сезонный контекст (северная широта)"
            why_for_you_ru = (
                "Сезон низкого солнца (октябрь–апрель, ≥ 55° с.ш.). "
                "Если D3 сейчас не в курсе — проверь 25(OH)D и обсуди профилактику с врачом."
            )
        else:
            status = "reference_only"
            status_label_ru = "Справочно"
            if has_any_lab and primary_lab:
                why_for_you_ru = (
                    f"Связанный маркер {primary_lab['display_ru']} в норме "
                    f"(от {primary_lab['latest_date'] or '—'}); карточка остаётся как справочник совместимости."
                )
            else:
                why_for_you_ru = "Справочная карточка с доказательной базой C3–C4 и правилами совместимости."

        # Sort priority: active courses first, then lab attention, then lab-gated checks, then seasonal, then reference
        rank_map = {
            "in_course": 0,
            "discuss_with_doctor": 1,
            "check_lab_first": 2,
            "seasonal_context": 3,
            "reference_only": 4,
        }

        cards.append(
            {
                "slug": spec.slug,
                "title_ru": spec.title_ru,
                "category_ru": spec.category_ru,
                "evidence_level": spec.evidence_level,
                "status": status,
                "status_label_ru": status_label_ru,
                "in_active_course": in_course,
                "matched_interventions": matched,
                "lab_gated": spec.lab_gated,
                "retest_suggested": retest_suggested,
                "linked_labs": linked_labs,
                "preferred_slots": list(spec.preferred_slots),
                "what_for_ru": spec.what_for_ru,
                "why_for_you_ru": why_for_you_ru,
                "timing_ru": spec.timing_ru,
                "preferred_forms_ru": spec.preferred_forms_ru,
                "spacing_rules_ru": spec.spacing_rules_ru,
                "gerd_and_safety_ru": spec.gerd_and_safety_ru,
                "doctor_question_ru": spec.doctor_question_ru,
                "not_a_diagnosis": True,
                "_sort_rank": rank_map.get(status, 9),
            }
        )

    cards.sort(key=lambda c: (int(c["_sort_rank"]), c["title_ru"]))
    for c in cards:
        c.pop("_sort_rank", None)

    spacing_alerts = _evaluate_spacing_alerts(active_items, matched_by_slug)

    counts = {
        "total": len(cards),
        "in_course": sum(1 for c in cards if c["status"] == "in_course"),
        "discuss_with_doctor": sum(1 for c in cards if c["status"] == "discuss_with_doctor"),
        "check_lab_first": sum(1 for c in cards if c["status"] == "check_lab_first"),
        "seasonal_context": sum(1 for c in cards if c["status"] == "seasonal_context"),
        "reference_only": sum(1 for c in cards if c["status"] == "reference_only"),
        "spacing_alerts": len(spacing_alerts),
    }

    try:
        from .yamir_i18n import localize_api_payload
    except ImportError:  # pragma: no cover
        localize_api_payload = lambda payload, loc="ru": ({**payload, "locale": loc} if isinstance(payload, dict) else payload)  # type: ignore[assignment]

    return localize_api_payload({
        "ok": True,
        "schema_version": SUPPLEMENT_GUIDE_SCHEMA_VERSION,
        "generated_at": utc_now_iso(),
        "target_date": ref_day.isoformat(),
        "not_a_diagnosis": True,
        "disclaimer_ru": SUPPLEMENT_GUIDE_DISCLAIMER_RU,
        "seasonality": {
            "latitude": round(eff_lat, 4),
            "month": ref_day.month,
            "low_uvb_season": is_low_uvb_season,
        },
        "counts": counts,
        "spacing_alerts": spacing_alerts,
        "items": cards,
    }, locale)
