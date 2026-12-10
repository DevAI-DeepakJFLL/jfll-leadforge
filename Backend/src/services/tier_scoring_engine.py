"""Pure scoring engine for Tier A / Tier B lead segmentation.
Implements the business logic specified in the JFLL Lead Generation SOP (Oct 9, 2026).
"""
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from typing import Any

from src.core.tier_rules_config import DEFAULT_TIER_CONFIG, TierRulesConfig


@dataclass
class TierScoringRecord:
    company_name: str
    segment_status: str  # 'Tier A' | 'Tier B' | 'Parked' | 'Excluded' | 'Unscored'
    tier_reason: str     # 'score' | 'strategic_override' | 'existing_customer' | 'competitor_forwarder' | 'manual'
    total_score: int
    base_score: int
    bonus_points: int
    score_breakdown: dict[str, int]
    missing_fields: list[str]
    scored_at: str
    rules_version: str
    notice: str | None = None


def check_required_fields(
    lead: dict[str, Any],
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> list[str]:
    """Checks if all required fields are present and non-empty.
    Section 3: A blank or None is_existing_customer counts as missing, not as false.
    """
    missing = []
    for f in config.required_fields:
        val = lead.get(f)
        is_nan = isinstance(val, float) and math.isnan(val)
        if val is None or is_nan or (isinstance(val, str) and not val.strip()):
            missing.append(f)
    return missing


def check_exclusions(
    lead: dict[str, Any],
    existing_customer_names: set | None = None,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> tuple[bool, str | None]:
    """Checks exclusions before scoring.
    1. Existing customer -> Excluded, reason: existing_customer
    2. Competitor forwarder -> Excluded, reason: competitor_forwarder
    """
    # 1. Existing customer flag
    if lead.get("is_existing_customer") is True:
        return True, "existing_customer"
    
    comp_name = (lead.get("company_name") or "").strip().lower()
    if existing_customer_names and comp_name in existing_customer_names:
        return True, "existing_customer"

    # 2. Competitor forwarder flag or lookup
    if lead.get("is_competitor_forwarder") is True:
        return True, "competitor_forwarder"

    for competitor in config.competitor_forwarders:
        if re.search(rf"\b{re.escape(competitor)}\b", comp_name):
            return True, "competitor_forwarder"

    return False, None


def calculate_shipment_frequency_score(
    shipments_12m: int,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> int:
    """5.1 Shipment frequency (max 20 points)."""
    for tier in config.frequency_tiers:
        if shipments_12m >= tier["min"]:
            return tier["points"]
    return 0


def calculate_freight_control_score(
    incoterm_raw: str | None,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> int:
    """5.2 Freight control Incoterms (max 15 points)."""
    if not incoterm_raw or not str(incoterm_raw).strip():
        return config.incoterm_points["mixed_or_unknown"]  # 8 pts for missing/unknown

    raw_clean = str(incoterm_raw).upper()
    tokens = [term.strip() for term in re.split(r"[,/ ]+", raw_clean) if term.strip()]

    has_exporter = any(t in config.exporter_controlled_incoterms for t in tokens)
    has_buyer = any(t in config.buyer_controlled_incoterms for t in tokens)

    if "MIXED" in tokens:
        return config.incoterm_points["mixed_or_unknown"]
    if has_exporter and not has_buyer:
        return config.incoterm_points["exporter"]  # 15 pts
    if has_buyer and not has_exporter:
        return config.incoterm_points["buyer_only"]  # 0 pts
    
    return config.incoterm_points["mixed_or_unknown"]  # 8 pts


def calculate_lane_score(
    lane_raw: str | None,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> int:
    """5.3 Lane fit (max 15 points)."""
    if not lane_raw:
        return 0
    clean_lane = str(lane_raw).strip().lower()

    if any(re.search(rf"\b{re.escape(k)}\b", clean_lane) for k in config.tier1_lanes):
        return 15
    if any(re.search(rf"\b{re.escape(k)}\b", clean_lane) for k in config.tier2_lanes):
        return 9
    if any(re.search(rf"\b{re.escape(k)}\b", clean_lane) for k in config.served_lanes_keywords):
        return 4
    return 0


@lru_cache(maxsize=32)
def _compile_word_boundary_pattern(terms: tuple[str, ...]) -> re.Pattern[str] | None:
    """Compile a case-insensitive whole-word regex matching any term in `terms`."""
    cleaned = sorted({t.strip() for t in terms if t and t.strip()}, key=len, reverse=True)
    if not cleaned:
        return None
    joined = "|".join(re.escape(term) for term in cleaned)
    return re.compile(rf"\b(?:{joined})\b", re.IGNORECASE)


def _is_missing_volume(val: object) -> bool:
    """Return True if a volume metric is None, non-numeric, or NaN."""
    if val is None:
        return True
    try:
        return math.isnan(float(val))
    except (TypeError, ValueError):
        return True


def calculate_commodity_score(
    commodity_raw: str | None,
    subcategory_raw: str | None = None,
    hs_codes_raw: str | None = None,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> int:
    """5.4 Commodity fit (max 15 points)."""
    text_corpus = f"{commodity_raw or ''} {subcategory_raw or ''} {hs_codes_raw or ''}".lower()

    bulk_pattern = _compile_word_boundary_pattern(tuple(sorted(config.bulk_commodities)))
    if bulk_pattern and bulk_pattern.search(text_corpus):
        return 0
    if any(k in text_corpus for k in config.tier1_commodities):
        return 15
    if any(k in text_corpus for k in config.tier2_commodities):
        return 8

    # Default assumption for unclassified cargo
    return 8 if "high-value" in text_corpus else 0


def calculate_mode_score(
    mode_raw: str | None,
    air_suitable: bool | None = False,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> int:
    """5.5 Mode score (max 15 points)."""
    if not mode_raw:
        return 0
    clean_mode = str(mode_raw).strip().lower()

    if "air" in clean_mode:
        return 15
    if "ocean" in clean_mode:
        if air_suitable is True:
            return 8
        return 0
    return 0


def calculate_volume_trend_score(
    prior_6m: float | None = None,
    recent_6m: float | None = None,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> int:
    """5.6 Volume trend (max 10 points)."""
    if _is_missing_volume(prior_6m) or _is_missing_volume(recent_6m):
        return 5  # No earlier data to compare scores 5 (Flat)

    prior_val = float(prior_6m)  # type: ignore[arg-type]
    recent_val = float(recent_6m)  # type: ignore[arg-type]

    if prior_val == 0:
        return 10 if recent_val > 0 else 5

    pct_change = (recent_val - prior_val) / prior_val
    if math.isnan(pct_change):
        return 5
    if pct_change > 0.10:
        return 10  # Up
    elif pct_change >= -0.10:
        return 5   # Flat (+/- 10%)
    else:
        return 0   # Falling


def calculate_recency_score(
    days_since_last_shipment: int,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> int:
    """5.7 Recency score (max 10 points)."""
    for tier in config.recency_tiers:
        if days_since_last_shipment <= tier["max_days"]:
            return tier["points"]
    return 0


def calculate_days_since(
    last_date_str: str,
    evaluation_date: date | None = None
) -> int:
    """Computes days from shipment date to evaluation date."""
    if evaluation_date is None:
        evaluation_date = date.today()

    clean_str = str(last_date_str).strip()
    dt = None
    # Try ISO prefix first (supports YYYY-MM-DDTHH:MM:SS / YYYY-MM-DD HH:MM:SS)
    if len(clean_str) >= 10 and clean_str[4:5] == "-" and clean_str[7:8] == "-":
        try:
            dt = date.fromisoformat(clean_str[:10])
        except ValueError:
            dt = None
    if dt is None:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                dt = datetime.strptime(clean_str, fmt).date()
                break
            except ValueError:
                continue

    if not dt:
        return 999999
    return max(0, (evaluation_date - dt).days)


def calculate_bonuses(
    lead: dict[str, Any],
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> tuple[int, dict[str, int]]:
    """5.8 Bonuses (+5 regulated plant, +5 branch cluster match)."""
    bonuses = {"regulated_plant_bonus": 0, "cluster_bonus": 0}

    # 1. Regulated plant bonus
    status = str(lead.get("regulated_plant_status") or "").lower()
    if status in ("us_fda", "who_gmp", "fda", "gmp"):
        bonuses["regulated_plant_bonus"] = config.regulated_plant_bonus

    # 2. Branch cluster match bonus
    city_str = str(lead.get("city") or "").lower()
    cluster_pattern = _compile_word_boundary_pattern(tuple(sorted(config.eligible_branch_clusters)))
    if cluster_pattern and cluster_pattern.search(city_str):
        bonuses["cluster_bonus"] = config.cluster_bonus

    total_bonus = sum(bonuses.values())
    return total_bonus, bonuses


def calculate_tier_status(
    total_score: int,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> str:
    """6. Tier mapping based on cutoffs."""
    if total_score >= config.tier_a_min:
        return "Tier A"
    elif total_score >= config.tier_b_min:
        return "Tier B"
    return "Parked"


def score_lead_record(
    lead: dict[str, Any],
    existing_customer_names: set | None = None,
    evaluation_date: date | None = None,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> TierScoringRecord:
    """Full end-to-end evaluation of a lead record according to SOP Stage 2.
    Checks:
    1. Required fields -> Unscored
    2. Exclusions -> Excluded
    3. Calculate 7 criteria + 2 bonuses -> Capped Total
    4. Map Tier Status & check Strategic Override
    """
    comp_name = str(lead.get("company_name") or "Unknown")
    now_str = datetime.now().isoformat()

    # Step 1: Check required fields
    missing = check_required_fields(lead, config=config)
    if missing:
        return TierScoringRecord(
            company_name=comp_name,
            segment_status="Unscored",
            tier_reason="missing_required_fields",
            total_score=0,
            base_score=0,
            bonus_points=0,
            score_breakdown={},
            missing_fields=missing,
            scored_at=now_str,
            rules_version=config.version,
            notice=f"Missing fields: {', '.join(missing)}",
        )

    # Step 2: Check exclusions
    is_excluded, exclude_reason = check_exclusions(
        lead,
        existing_customer_names=existing_customer_names,
        config=config,
    )
    if is_excluded:
        return TierScoringRecord(
            company_name=comp_name,
            segment_status="Excluded",
            tier_reason=exclude_reason or "manual",
            total_score=0,
            base_score=0,
            bonus_points=0,
            score_breakdown={},
            missing_fields=[],
            scored_at=now_str,
            rules_version=config.version,
        )

    # Step 3: Scoring criteria
    freq_score = calculate_shipment_frequency_score(int(lead.get("shipments_12m") or 0), config)
    incoterm_score = calculate_freight_control_score(lead.get("incoterm_set"), config)
    lane_score = calculate_lane_score(lead.get("lane"), config)
    commodity_score = calculate_commodity_score(
        lead.get("commodity"),
        lead.get("subcategory"),
        lead.get("top_hs_codes"),
        config,
    )
    mode_score = calculate_mode_score(
        lead.get("mode"),
        air_suitable=lead.get("air_suitable") is True,
        config=config,
    )

    prior_6m = lead.get("shipments_prior_6m")
    recent_6m = lead.get("shipments_recent_6m")
    volume_score = calculate_volume_trend_score(prior_6m, recent_6m, config)

    days_since = calculate_days_since(str(lead.get("last_shipment_date")), evaluation_date)
    recency_score = calculate_recency_score(days_since, config)

    base_score = (
        freq_score
        + incoterm_score
        + lane_score
        + commodity_score
        + mode_score
        + volume_score
        + recency_score
    )

    bonus_pts, bonus_dict = calculate_bonuses(lead, config)
    total_score = min(100, base_score + bonus_pts)

    breakdown = {
        "frequency_score": freq_score,
        "freight_control_score": incoterm_score,
        "lane_score": lane_score,
        "commodity_score": commodity_score,
        "mode_score": mode_score,
        "volume_trend_score": volume_score,
        "recency_score": recency_score,
        "regulated_plant_bonus": bonus_dict["regulated_plant_bonus"],
        "cluster_bonus": bonus_dict["cluster_bonus"],
    }

    # Step 4: Tier status mapping & Strategic override check
    base_tier = calculate_tier_status(total_score, config)
    tier_reason = "score"
    notice = None

    if lead.get("is_strategic_account") is True:
        if config.strategic_override_min <= total_score <= config.strategic_override_max:
            base_tier = "Tier A"
            tier_reason = "strategic_override"
        elif total_score < config.strategic_override_min:
            notice = f"Strategic account below {config.strategic_override_min} cut-off; retained normal tier"

    return TierScoringRecord(
        company_name=comp_name,
        segment_status=base_tier,
        tier_reason=tier_reason,
        total_score=total_score,
        base_score=base_score,
        bonus_points=bonus_pts,
        score_breakdown=breakdown,
        missing_fields=[],
        scored_at=now_str,
        rules_version=config.version,
        notice=notice,
    )


def evaluate_capacity_threshold(
    status_counts: dict[str, int],
    monthly_capacity: int | None = None,
    config: TierRulesConfig = DEFAULT_TIER_CONFIG
) -> dict[str, Any]:
    """6.2 Capacity check:
    Ensures Tier A represents approximately top 10% to 20% of scored list or stays within monthly capacity.
    """
    eff_capacity = config.monthly_capacity_tier_a if monthly_capacity is None else monthly_capacity
    tier_a_count = status_counts.get("Tier A", 0)
    total_scored = (
        tier_a_count
        + status_counts.get("Tier B", 0)
        + status_counts.get("Parked", 0)
    )

    if total_scored == 0:
        return {
            "tier_a_count": 0,
            "total_scored": 0,
            "tier_a_percentage": 0.0,
            "monthly_capacity": eff_capacity,
            "exceeds_guideline": False,
            "exceeds_capacity": False,
            "suggested_cutoff": config.tier_a_min,
        }

    tier_a_pct = (tier_a_count / total_scored) * 100.0
    exceeds_guideline = tier_a_pct > config.tier_a_max_percentage_guideline
    exceeds_capacity = tier_a_count > eff_capacity

    suggested_cutoff = config.tier_a_min
    if exceeds_guideline or exceeds_capacity:
        suggested_cutoff = min(90, config.tier_a_min + 5)

    return {
        "tier_a_count": tier_a_count,
        "total_scored": total_scored,
        "tier_a_percentage": round(tier_a_pct, 1),
        "monthly_capacity": eff_capacity,
        "exceeds_guideline": exceeds_guideline,
        "exceeds_capacity": exceeds_capacity,
        "suggested_cutoff": suggested_cutoff,
    }
