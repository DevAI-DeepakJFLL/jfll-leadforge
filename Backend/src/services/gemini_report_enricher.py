"""Gemini 3.8 Flash web search grounding enricher for client reports.

Sources hard customs shipment metrics from the local DuckDB database first,
then fills background, facility, export market, and contact gaps using
live Google Search grounding via Google's Gemini API.
"""

import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any

from src.api.report_models import (
    ClientReportData,
    ContactItem,
)

logger = logging.getLogger("gemini_enricher")

# In-memory TTL cache for web search grounding: normalized_name -> (timestamp, ClientReportData)
_ENRICHMENT_CACHE: dict[str, tuple[float, ClientReportData]] = {}
_ENRICHMENT_CACHE_LOCK = threading.Lock()
CACHE_DEFAULT_TTL_SECONDS = 3600  # 1 hour
MAX_ENRICHMENT_CACHE_SIZE: int = 250
GEMINI_TIMEOUT_SECONDS = 10.0


def _normalize_company_key(company_name: str) -> str:
    """Normalize company name to lowercase alphanumeric key (with fallback hash for non-ASCII scripts)."""
    raw = (company_name or "").strip()
    translit = (
        raw.replace("İ", "I")
        .replace("ı", "i")
        .replace("Ş", "S")
        .replace("ş", "s")
        .replace("Ğ", "G")
        .replace("ğ", "g")
    )
    ascii_norm = unicodedata.normalize("NFKD", translit).encode("ascii", "ignore").decode("ascii")
    alnum = re.sub(r"[^a-zA-Z0-9]", "", ascii_norm.lower())
    if alnum:
        return alnum
    return hashlib.sha256(raw.lower().encode("utf-8")).hexdigest()[:16] if raw else ""


def clear_enrichment_cache() -> None:
    """Clear in-memory enrichment cache."""
    with _ENRICHMENT_CACHE_LOCK:
        _ENRICHMENT_CACHE.clear()


def get_cached_enrichment(company_name: str) -> ClientReportData | None:
    """Retrieve cached enrichment if within TTL."""
    key = _normalize_company_key(company_name)
    with _ENRICHMENT_CACHE_LOCK:
        if key in _ENRICHMENT_CACHE:
            timestamp, report = _ENRICHMENT_CACHE[key]
            if time.time() - timestamp < CACHE_DEFAULT_TTL_SECONDS:
                return report.model_copy(deep=True)
            # Remove expired entry
            _ENRICHMENT_CACHE.pop(key, None)
    return None


def set_cached_enrichment(
    company_name: str,
    report: ClientReportData,
    ttl_seconds: float = CACHE_DEFAULT_TTL_SECONDS,
) -> None:
    """Save enriched report to in-memory TTL cache."""
    key = _normalize_company_key(company_name)
    now = time.time()

    with _ENRICHMENT_CACHE_LOCK:
        if len(_ENRICHMENT_CACHE) >= MAX_ENRICHMENT_CACHE_SIZE:
            # Prune any expired entries if cache is at capacity
            expired_keys = [
                k for k, (ts, _) in _ENRICHMENT_CACHE.items()
                if now - ts >= CACHE_DEFAULT_TTL_SECONDS
            ]
            for k in expired_keys:
                _ENRICHMENT_CACHE.pop(k, None)

            # If still at capacity and adding a new key, evict the oldest entry (earliest timestamp)
            while key not in _ENRICHMENT_CACHE and len(_ENRICHMENT_CACHE) >= MAX_ENRICHMENT_CACHE_SIZE:
                if not _ENRICHMENT_CACHE:
                    break
                oldest_key = min(_ENRICHMENT_CACHE, key=lambda k: _ENRICHMENT_CACHE[k][0])
                _ENRICHMENT_CACHE.pop(oldest_key, None)

        # Store timestamp adjusted for requested TTL
        stored_timestamp = now - (CACHE_DEFAULT_TTL_SECONDS - ttl_seconds)
        _ENRICHMENT_CACHE[key] = (stored_timestamp, report.model_copy(deep=True))


def get_gemini_config() -> dict[str, Any]:
    """Read Gemini API configuration from environment variables."""
    api_key = os.getenv("GEMINI_API_KEY")
    clean_key = api_key.strip() if api_key and api_key.strip() else None
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
    return {
        "api_key": clean_key,
        "model": model_name,
        "is_available": clean_key is not None,
    }


def _get_genai_client(api_key: str):
    """Instantiate Google GenAI client."""
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=int(GEMINI_TIMEOUT_SECONDS * 1000)),
    )


def _sanitize_target_name(name: str) -> str:
    """Sanitize company name to prevent prompt injection and remove malformed characters."""
    clean = re.sub(r"[^a-zA-Z0-9\s\.,\-\(\)&]", " ", name)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean[:80]


def _build_grounding_prompt(
    company_name: str,
    db_lead: dict[str, Any] | None,
) -> str:
    """Construct search grounding prompt with strict XML delimiters."""
    sanitized = _sanitize_target_name(company_name)
    category = db_lead.get("category", "General Commercial Cargo") if db_lead else "General Commercial Cargo"
    mode = db_lead.get("transport_mode", "Air / Ocean") if db_lead else "Air / Ocean"
    shipments = db_lead.get("total_shipments", 0) if db_lead else 0
    usd = f"${db_lead.get('total_value_usd', 0.0):,.0f} USD" if db_lead else "$0 USD"
    city = db_lead.get("city", "India") if db_lead else "India"

    return f"""You are a Senior Logistics and Freight Forwarding Industry Research Analyst working for Jet Freight Logistics Ltd (JFLL), an Indian publicly-listed multimodal logistics company, IATA cargo agent, and licensed customs broker (CHA).

Conduct an up-to-date Google Search web grounding research on the following target commercial enterprise in India:
<target_company>{sanitized}</target_company>

Authoritative context from Indian customs manifest database:
- Registered Location / Gateway: {city}
- Declared Cargo Category: {category}
- Transport Mode: {mode}
- Customs Track Record: {shipments} verified shipments ({usd})

Research Instructions:
1. Search Google for official website, manufacturing plant locations, product catalogs, export destinations, and leadership.
2. Fill the briefing sections with concrete, verified details.
3. Formulate a high-impact freight pitch connecting their specific cargo to Jet Freight's strengths:
   - Licensed customs broker (CHA) at BOM (Mumbai Air) and JNPT (Nhava Sheva Sea)
   - Temperature-controlled cold chain for perishables & pharmaceuticals (IATA CEIV / GDP)
   - Hazardous goods & chemicals (IATA DG accredited)
   - Multimodal sea-air & global freight consolidation covering 150+ countries

Output Requirement:
Return ONLY a valid JSON object matching this exact schema without any markdown formatting or commentary:
{{
  "company_name": {json.dumps(company_name)},
  "subtitle": "Concise industry positioning (e.g. API & advanced-intermediate manufacturer–exporter)",
  "what_they_do": "Detailed summary of manufactured or traded product lines and commercial offerings",
  "address": "Corporate registered office address in India",
  "hq_facilities": "Corporate headquarters address, plus specific factory, processing unit, or R&D plant locations in India",
  "export_markets": "Key global export destination countries and trade corridors",
  "scale_credibility": "Accreditations, certifications (e.g. Star Export House, USFDA, ISO, FSSAI), and operational scale",
  "cargo_strength": "Specific cargo fit and handling synergies with Jet Freight Logistics",
  "pitch_angle": "Persuasive 1-2 sentence sales pitch highlighting Jet Freight's competitive edge for their specific cargo",
  "contacts": [
    {{
      "name": "Full name of real senior logistics decision maker (Supply Chain Head, Logistics Manager, MD)",
      "designation": "Executive designation",
      "contact_info": "Corporate email or direct contact if publicly available",
      "notes": "Decision-making responsibility context"
    }}
  ]
}}"""


def _decode_first_json_object(candidate: str) -> dict[str, Any] | None:
    """Decode the first valid JSON object from candidate text using JSONDecoder.raw_decode."""
    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(candidate):
        brace_idx = candidate.find("{", idx)
        if brace_idx == -1:
            return None
        try:
            obj, _ = decoder.raw_decode(candidate, brace_idx)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        idx = brace_idx + 1
    return None


def _extract_json_block(text: str) -> dict[str, Any] | None:
    """Robust extraction of the first JSON object from Gemini response text."""
    if not text:
        return None
    # 1. Prefer fenced ```json ... ``` blocks first, then any ``` ... ``` block
    for pattern in (r"```json\s*([\s\S]*?)```", r"```\s*([\s\S]*?)```"):
        for match in re.finditer(pattern, text, re.IGNORECASE):
            decoded = _decode_first_json_object(match.group(1))
            if decoded is not None:
                return decoded

    # 2. Fallback: scan text directly from '{' using raw_decode
    return _decode_first_json_object(text)


def enrich_report_with_gemini_search(
    draft: ClientReportData,
    company_query: str,
    db_lead: dict[str, Any] | None = None,
) -> ClientReportData:
    """Enrich client report draft with live web search grounding using Gemini 3.8 Flash.

    Preserves authoritative DuckDB numbers (shipments, trade value, mode, lading port)
    and fills gaps in background, facilities, contacts, and pitch angle.
    """
    # 1. Check TTL cache
    cached = get_cached_enrichment(company_query)
    if cached is not None:
        merged = draft.model_copy(deep=True)
        # Merge only enriched text sections and subtitle, preserving caller's lead_id, metrics, contacts, date, and feedback
        merged.header.web_grounded = cached.header.web_grounded
        if cached.header.subtitle:
            merged.header.subtitle = cached.header.subtitle
        if cached.section_1_background is not None:
            merged.section_1_background = cached.section_1_background.model_copy(deep=True)
        if cached.section_3_jfll_fit is not None:
            merged.section_3_jfll_fit = cached.section_3_jfll_fit.model_copy(deep=True)
        has_manual_contacts = any(getattr(c, "is_manually_edited", False) for c in (draft.section_4_contacts or []))
        if not has_manual_contacts and cached.section_4_contacts:
            merged.section_4_contacts = [c.model_copy(deep=True) for c in cached.section_4_contacts]
        return merged

    # 2. Check configuration
    config = get_gemini_config()
    if not config["is_available"]:
        logger.debug("GEMINI_API_KEY not configured. Returning ungrounded draft.")
        return draft

    from google.genai import types

    # 3. Build grounded prompt
    prompt = _build_grounding_prompt(company_query, db_lead)
    model_name = config["model"]
    api_key = config["api_key"]

    def _call_gemini_api():
        client = _get_genai_client(api_key=api_key)
        tool = types.Tool(google_search=types.GoogleSearch())
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[tool],
                temperature=0.2,
            ),
        )
        return response

    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(_call_gemini_api)
        response = future.result(timeout=GEMINI_TIMEOUT_SECONDS)

        response_text = getattr(response, "text", "") or ""
        parsed_json = _extract_json_block(response_text)

        if not parsed_json:
            logger.warning("Gemini web search did not return parsable JSON. Retaining local draft.")
            return draft

        # 4. Merge enriched data into report while strictly preserving database metrics
        enriched = draft.model_copy(deep=True)
        enriched.header.web_grounded = True

        if parsed_json.get("subtitle"):
            enriched.header.subtitle = str(parsed_json["subtitle"])[:300]

        # Background section
        if enriched.section_1_background is not None:
            if parsed_json.get("what_they_do"):
                enriched.section_1_background.what_they_do = str(parsed_json["what_they_do"])[:2000]
            if parsed_json.get("address"):
                enriched.section_1_background.address = str(parsed_json["address"])[:1000]
            if parsed_json.get("hq_facilities"):
                enriched.section_1_background.hq_facilities = str(parsed_json["hq_facilities"])[:1000]
            if parsed_json.get("export_markets"):
                enriched.section_1_background.export_markets = str(parsed_json["export_markets"])[:1000]
            if parsed_json.get("scale_credibility"):
                enriched.section_1_background.scale_credibility = str(parsed_json["scale_credibility"])[:1000]

        # Pitch & JFLL fit
        if enriched.section_3_jfll_fit is not None:
            if parsed_json.get("cargo_strength"):
                enriched.section_3_jfll_fit.cargo_strength = str(parsed_json["cargo_strength"])[:2000]
            if parsed_json.get("pitch_angle"):
                enriched.section_3_jfll_fit.pitch_angle = str(parsed_json["pitch_angle"])[:2000]

        # Contacts enrichment (preserve manually edited contacts; replace placeholders otherwise)
        raw_contacts = parsed_json.get("contacts", [])
        new_contacts: list[ContactItem] = []
        if isinstance(raw_contacts, list) and len(raw_contacts) > 0:
            for c in raw_contacts[:20]:
                if isinstance(c, dict) and str(c.get("name") or "").strip():
                    new_contacts.append(
                        ContactItem(
                            name=str(c.get("name") or "Decision Maker").strip()[:150],
                            designation=str(c.get("designation") or "Supply Chain / Logistics")[:200],
                            contact_info=str(c.get("contact_info") or "Corporate Directory")[:300],
                            notes=str(c.get("notes") or "Web Grounded via Gemini 3.8 Flash")[:500],
                        )
                    )

        has_manual_contacts = any(
            getattr(c, "is_manually_edited", False) for c in (draft.section_4_contacts or [])
        )
        cache_report = enriched.model_copy(deep=True)
        if new_contacts:
            cache_report.section_4_contacts = [c.model_copy(deep=True) for c in new_contacts]
            if not has_manual_contacts:
                enriched.section_4_contacts = new_contacts
        elif has_manual_contacts:
            cache_report.section_4_contacts = [
                c.model_copy(deep=True)
                for c in (cache_report.section_4_contacts or [])
                if not getattr(c, "is_manually_edited", False)
            ]

        # 5. Save to TTL cache
        set_cached_enrichment(company_query, cache_report)
        return enriched

    except FuturesTimeoutError:
        logger.warning("Gemini web search grounding timed out after %s seconds. Falling back to local draft.", GEMINI_TIMEOUT_SECONDS)
        return draft
    except Exception as exc:
        logger.warning("Gemini web search grounding encountered exception: %s. Falling back to local draft.", exc)
        return draft
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
