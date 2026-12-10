"""
Shared ETL utilities for DataMyne corridor pipelines (India, Brazil, Turkey),
unification scripts, and frontend JSON exports.
"""

import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path

import openpyxl
import pandas as pd

# Base placeholder / noise buyer tokens shared across DataMyne pipelines
NOISE_NAMES: frozenset[str] = frozenset({
    "NOTDECLARED",
    "NOTAVAILABLE",
    "TOTHEORDER",
    "TOTHEORDEROF",
    "UNKNOWN",
    "NA",
    "NONE",
    "NULL",
    "SAMEASCONSIGNEE",
    "TOORDER",
})

STANDARD_COLUMNS: list[str] = [
    "id",
    "company_name",
    "country",
    "role",
    "transport_mode",
    "category",
    "subcategory",
    "contact_type",
    "phone",
    "email",
    "tax_id",
    "city",
    "address",
    "pin_code",
    "directors",
    "trade_lanes",
    "top_hs_codes",
    "total_shipments",
    "total_value_usd",
    "latest_activity_date",
    "dataset_type",
    "website",
    "total_weight_kg",
    "linked_partners",
]

NUMERIC_INT_COLUMNS: frozenset[str] = frozenset({"total_shipments"})
NUMERIC_FLOAT_COLUMNS: frozenset[str] = frozenset({"total_value_usd", "total_weight_kg"})

_NULL_STRINGS: frozenset[str] = frozenset({"None", "nan", "NaN", "null"})

_TURKISH_CHAR_MAP = str.maketrans({
    "İ": "I",
    "ı": "i",
    "Ş": "S",
    "ş": "s",
    "Ğ": "G",
    "ğ": "g",
    "Ü": "U",
    "ü": "u",
    "Ö": "O",
    "ö": "o",
    "Ç": "C",
    "ç": "c",
})

_EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")
_URL_TOKEN_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)

# Standard 2-digit HS chapter to JFLL logistics vertical taxonomy
CHAPTER_MAP: dict[str, tuple[str, str]] = {
    # Perishables
    "02": ("Perishables", "Meat & Edible Meat Offal"),
    "03": ("Perishables", "Seafood & Marine Products"),
    "04": ("Perishables", "Dairy & Edible Animal Products"),
    "06": ("Perishables", "Floriculture & Cut Flowers"),
    "07": ("Perishables", "Fresh Vegetables & Produce"),
    "08": ("Perishables", "Fresh Fruits"),
    "09": ("Perishables", "Spices, Coffee & Tea"),
    "12": ("Perishables", "Agricultural Seeds & Sowing"),
    "13": ("Perishables", "Botanical Extracts & Resins"),
    "20": ("Perishables", "Processed Fruits & Vegetables"),
    "21": ("Perishables", "Processed Foods & Edible Preparations"),
    "22": ("Perishables", "Beverages & Liquids"),
    # Pharma & Healthcare
    "30": ("Pharma & Healthcare", "Pharmaceutical Formulations"),
    "90": ("Pharma & Healthcare", "Medical & Surgical Devices"),
    # Chemicals & Materials
    "28": ("Chemicals & Materials", "Inorganic Chemicals"),
    "29": ("Chemicals & Materials", "Organic Chemicals & APIs"),
    "38": ("Chemicals & Materials", "Specialty Chemicals & Auxiliaries"),
    # Textiles & Apparel
    "50": ("Textiles & Apparel", "Silk & Silk Textiles"),
    "51": ("Textiles & Apparel", "Wool & Animal Hair"),
    "52": ("Textiles & Apparel", "Cotton & Cotton Textiles"),
    "54": ("Textiles & Apparel", "Synthetic Filaments & Yarns"),
    "55": ("Textiles & Apparel", "Man-made Staple Fibres"),
    "56": ("Textiles & Apparel", "Wadding, Felt & Non-wovens"),
    "58": ("Textiles & Apparel", "Special Woven Fabrics"),
    "59": ("Textiles & Apparel", "Fabrics & Technical Textiles"),
    "60": ("Textiles & Apparel", "Knitted or Crocheted Fabrics"),
    "61": ("Textiles & Apparel", "Apparel & Ready-Made Garments (Knitted)"),
    "62": ("Textiles & Apparel", "Apparel & Ready-Made Garments (Woven)"),
    "63": ("Textiles & Apparel", "Made-up Textile Articles"),
    # Engineering & Machinery
    "84": ("Engineering & Machinery", "Industrial Machinery & Boilers"),
    "72": ("Engineering & Machinery", "Iron & Steel"),
    "73": ("Engineering & Machinery", "Iron, Steel & Hardware"),
    "82": ("Engineering & Machinery", "Tools & Implements"),
    # Electronics & Electrical
    "85": ("Electronics & Electrical", "Electrical Equipment & Switchgear"),
    # Automotive & EV
    "87": ("Automotive & EV", "Motor Vehicles, EV & Auto Parts"),
    # General Cargo
    "39": ("General Cargo", "Plastics & Polymers"),
    "40": ("General Cargo", "Rubber & Rubber Products"),
    "48": ("General Cargo", "Paper, Paperboard & Packaging"),
    "70": ("General Cargo", "Glass & Glassware"),
    "71": ("General Cargo", "Precious Metals & Jewellery"),
    "74": ("General Cargo", "Copper & Articles Thereof"),
    "76": ("General Cargo", "Aluminium & Articles Thereof"),
    "94": ("General Cargo", "Furniture, Bedding & Lighting"),
}


def derive_category_subcategory(
    top_hs_codes: list[str],
    default_vertical: str = "General Cargo",
) -> tuple[str, str]:
    """Map the top HS codes to a canonical JFLL category and subcategory."""
    for code in top_hs_codes:
        digits = re.sub(r"\D", "", str(code))
        if len(digits) >= 2:
            ch = digits[:2]
            if ch in CHAPTER_MAP:
                return CHAPTER_MAP[ch]
    return (default_vertical, f"{default_vertical} (Trade)")


def read_excel_sheet(path: Path, sheet_name: str) -> list[tuple] | None:
    """Read all rows from an Excel worksheet in read-only mode, returning None if missing."""
    if not path.exists():
        return None
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        if sheet_name not in wb.sheetnames:
            return None
        return list(wb[sheet_name].iter_rows(values_only=True))
    finally:
        wb.close()


def clean_str(val: object) -> str:
    """Convert scalar values to trimmed strings, mapping null sentinels to ''."""
    if val is None or (not isinstance(val, str) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s in _NULL_STRINGS else s


def clean_unicode(text: object) -> str:
    """Normalize NFKD unicode, replace non-breaking spaces/artifacts, and collapse whitespace."""
    if not isinstance(text, str):
        text = str(text) if text is not None and pd.notna(text) else ""
    text = text.replace("\xa0", " ").replace("Â", " ")
    text = unicodedata.normalize("NFKD", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_turkish_ascii(text: object) -> str:
    """Transliterate Turkish-specific characters and fold diacritics to ASCII."""
    if text is None or (not isinstance(text, str) and pd.isna(text)):
        return ""
    raw = str(text).translate(_TURKISH_CHAR_MAP)
    raw = raw.replace("\xa0", " ").replace("Â", " ")
    raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", raw).strip()


def norm_name(s: object) -> str:
    """Normalize company names for cross-dataset deduplication and exclusion matching."""
    if not s or (not isinstance(s, str) and pd.isna(s)):
        return ""
    s_clean = normalize_turkish_ascii(s).upper()
    s_clean = re.sub(r"^(M/S\.?|MESSRS\.?|M/S\s+|MS\.)\s*", "", s_clean)
    s_clean = re.sub(r"&", " AND ", s_clean)
    s_clean = re.sub(r"\bPVT\.?\s*LTD\.?\b", "PRIVATE LIMITED", s_clean)
    s_clean = re.sub(r"\bLTD\.\b", "LIMITED", s_clean)
    s_clean = re.sub(r"\bLTDA\b", "LTDA", s_clean)
    s_clean = re.sub(r"\bS\.?A\.?\b", "SA", s_clean)
    return re.sub(r"[^A-Z0-9]", "", s_clean)


def clean_phone(p: object, *, normalize_separators: bool = False) -> str:
    """Clean raw phone strings; optionally normalize numeric floats, newlines, and slash delimiters."""
    if p is None or (not isinstance(p, str) and pd.isna(p)):
        return ""
    if isinstance(p, (int, float)) and not isinstance(p, bool):
        p = str(int(p)) if isinstance(p, float) and p.is_integer() else str(p)
    if not normalize_separators:
        if not p:
            return ""
        p_str = clean_unicode(p)
        return re.sub(r"^(None|nan|null)\b", "", p_str, flags=re.IGNORECASE).strip()

    raw = str(p).replace("\r\n", "\n").replace("\n", " / ")
    p_str = clean_unicode(raw)
    p_str = re.sub(r"^(None|nan|null)\b", "", p_str, flags=re.IGNORECASE).strip()
    parts = [re.sub(r"\s+", " ", part).strip(" /") for part in p_str.split("/")]
    return " / ".join(part for part in parts if part)


def normalize_website(w: object) -> str:
    """Normalize website URLs to lowercase scheme and reject misplaced email strings."""
    if w is None or (not isinstance(w, str) and pd.isna(w)):
        return ""
    raw = clean_unicode(w).strip().rstrip(".,;")
    if not raw or raw.lower() in {"none", "nan", "null", "na", "-"}:
        return ""
    if "@" in raw and not raw.lower().startswith(("http://", "https://")):
        return ""
    if not raw.lower().startswith(("http://", "https://")):
        raw = f"https://{raw.lower()}"
    else:
        scheme, rest = raw.split("://", 1)
        raw = f"{scheme.lower()}://{rest}"
    return raw.rstrip("/")


def extract_emails_and_websites(raw: object) -> tuple[list[str], list[str]]:
    """Extract cleaned emails and embedded website URLs (e.g. www.*) from dirty email strings."""
    if raw is None or (not isinstance(raw, str) and pd.isna(raw)):
        return [], []

    text = clean_unicode(str(raw).replace("\r\n", "\n")).lower()
    if not text or text in {"none", "nan", "null"}:
        return [], []

    emails: list[str] = []
    websites: list[str] = []

    for seg in re.split(r"(?:\s+or\s+|[,;|/\n\r\t]+)", text):
        seg = seg.strip()
        if not seg:
            continue

        for url_match in _URL_TOKEN_RE.findall(seg):
            cleaned_url = normalize_website(url_match)
            if cleaned_url and cleaned_url not in websites:
                websites.append(cleaned_url)
        seg = _URL_TOKEN_RE.sub(" ", seg).strip()
        if not seg:
            continue

        # Split on whitespace only when multiple '@' appear in one segment;
        # otherwise collapse internal spaces (e.g. 'm. kerkar@ omniactives.com.').
        tokens = seg.split() if seg.count("@") > 1 else [re.sub(r"\s+", "", seg)]
        for tok in tokens:
            tok = re.sub(r"^(?:e-?posta|e-?mail|email)\s*:?\s*", "", tok)
            tok = tok.strip(".,;:'\"<>()[] ")
            if tok and _EMAIL_RE.match(tok) and tok not in emails:
                emails.append(tok)

    return emails, websites


def norm_email(e: object, *, sanitize_turkey: bool = False) -> list[str]:
    """Parse and normalize email strings; supports strict Turkey sanitization mode."""
    if sanitize_turkey:
        emails, _ = extract_emails_and_websites(e)
        return emails
    if not e or (not isinstance(e, str) and pd.isna(e)):
        return []
    e_str = clean_unicode(e).lower()
    if "@" in e_str and len(e_str) > 5:
        parts: list[str] = []
        for x in re.split(r"[,;/]", e_str):
            x = x.strip()
            if not x:
                continue
            tokens = x.split() if x.count("@") > 1 else [re.sub(r"\s+", "", x)]
            for tok in tokens:
                if "@" in tok and "." in tok.split("@")[-1]:
                    parts.append(tok)
        return parts
    return []


def get_base_dir() -> Path:
    """Resolve the repository root directory across package and CLI invocations."""
    current = Path(__file__).resolve()
    for parent in [current] + list(current.parents):
        if (parent / "Backend" / "data").exists():
            return parent
        if (parent / "data").exists() and parent.name == "Backend":
            return parent.parent
    cwd = Path.cwd()
    if (cwd / "Backend" / "data").exists():
        return cwd
    if (cwd / "data").exists() and cwd.name == "Backend":
        return cwd.parent
    return current.parent.parent.parent.parent


def resolve_backend_data_dir(base_dir: Path) -> Path:
    """Return the Backend/data directory relative to base_dir."""
    backend_data = base_dir / "Backend" / "data"
    if backend_data.exists() or (base_dir / "Backend").exists():
        return backend_data
    return base_dir / "data"


def load_active_customers(base_dir: Path, *, processed_dir: Path | None = None) -> set[str]:
    """Load normalized names of active JFLL customers from parquet or CSV."""
    if processed_dir is None:
        data_dir = resolve_backend_data_dir(base_dir)
        processed_dir = data_dir / "processed"
    active_parquet = processed_dir / "active_customers_leads_zstd.parquet"
    active_csv = processed_dir / "active_customers_leads.csv"

    active_set: set[str] = set()
    if active_parquet.exists():
        df_act = pd.read_parquet(active_parquet, columns=["Full Name"])
        series = df_act["Full Name"].dropna()
    elif active_csv.exists():
        df_act = pd.read_csv(active_csv, usecols=["Full Name"])
        series = df_act["Full Name"].dropna()
    else:
        return active_set

    for val in series:
        nn = norm_name(val)
        if nn:
            active_set.add(nn)
    return active_set


def compute_contact_and_dataset_type(phone_str: str, email_str: str) -> tuple[str, str]:
    """Derive contact_type and dataset_type ('valid' vs 'missing') from cleaned contact strings."""
    if phone_str and email_str:
        return "Both Phone & Email", "valid"
    if phone_str:
        return "Phone only", "valid"
    if email_str:
        return "Email only", "valid"
    return "Missing Phone & Email", "missing"


def is_preferred_india_row(
    candidate_id: str,
    candidate_dataset_type: str,
    prev_id: str,
    prev_dataset_type: str,
) -> bool:
    """Prefer core dm-val/dm-mis over dm-bra, and valid over missing within the same tier."""
    prev_is_bra = prev_id.startswith("dm-bra-")
    cur_is_bra = candidate_id.startswith("dm-bra-")
    prev_is_valid = prev_dataset_type == "valid"
    cur_is_valid = candidate_dataset_type == "valid"
    return (prev_is_bra and not cur_is_bra) or (not prev_is_valid and cur_is_valid and prev_is_bra == cur_is_bra)


def standardize_datamyne_dataframe(
    df: pd.DataFrame,
    *,
    columns: Sequence[str] | None = STANDARD_COLUMNS,
    include_missing_cols: bool = True,
) -> pd.DataFrame:
    """Ensure schema columns (optional) and cast DataMyne numeric/string columns consistently."""
    out = df.copy()
    target_cols = list(columns) if columns is not None else list(out.columns)

    if include_missing_cols:
        for col in target_cols:
            if col not in out.columns:
                if col in NUMERIC_FLOAT_COLUMNS:
                    out[col] = 0.0
                elif col in NUMERIC_INT_COLUMNS:
                    out[col] = 0
                else:
                    out[col] = ""
        out = out[target_cols]

    for col in out.columns:
        if col in NUMERIC_INT_COLUMNS:
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0).astype("int64")
        elif col in NUMERIC_FLOAT_COLUMNS:
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0).astype("float64")
        else:
            out[col] = out[col].apply(clean_str)

    return out
