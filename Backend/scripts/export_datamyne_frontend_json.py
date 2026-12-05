"""
Export unified DataMyne Parquet dataset and Tier Segmentation Parquet to Frontend JSON files:
- Frontend/public/data/datamyne_leads.json
- Frontend/public/data/datamyne_tier_segments.json
- Frontend/dist/data/datamyne_leads.json & datamyne_tier_segments.json (if dist exists)
"""

import json
import sys
import time
from pathlib import Path

import pandas as pd

backend_root = Path(__file__).resolve().parent.parent
if str(backend_root) not in sys.path:
    sys.path.insert(0, str(backend_root))

from src.etl.common import clean_str, standardize_datamyne_dataframe

BREAKDOWN_FIELDS = (
    "frequency_score",
    "freight_control_score",
    "lane_score",
    "commodity_score",
    "mode_score",
    "volume_trend_score",
    "recency_score",
    "regulated_plant_bonus",
    "cluster_bonus",
)


def _safe_int(val: object) -> int:
    num = pd.to_numeric(val, errors="coerce")
    return int(num) if pd.notna(num) else 0


def _build_tier_segment_record(rec: dict, lead_columns: list[str]) -> dict:
    item = {col: rec[col] for col in lead_columns}
    item["segment_status"] = clean_str(rec.get("segment_status")) or "Unscored"
    item["tier_reason"] = clean_str(rec.get("tier_reason")) or "score"
    item["total_score"] = _safe_int(rec.get("total_score"))
    item["base_score"] = _safe_int(rec.get("base_score"))
    item["bonus_points"] = _safe_int(rec.get("bonus_points"))
    item["score_breakdown"] = {field: _safe_int(rec.get(field)) for field in BREAKDOWN_FIELDS}
    item["missing_fields"] = clean_str(rec.get("missing_fields"))
    item["scored_at"] = clean_str(rec.get("scored_at"))
    item["rules_version"] = clean_str(rec.get("rules_version")) or "1.0.0"
    return item


def _write_json_destinations(records: list[dict], filename: str, project_root: Path) -> None:
    pub_dir = project_root / "Frontend" / "public" / "data"
    pub_dir.mkdir(parents=True, exist_ok=True)

    destinations = [pub_dir / filename]
    dist_dir = project_root / "Frontend" / "dist" / "data"
    if dist_dir.exists():
        destinations.append(dist_dir / filename)

    for out_file in destinations:
        print(f"Writing to {out_file}...")
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False)
        print(f"✓ Wrote {len(records):,} records to {out_file} ({out_file.stat().st_size / (1024 * 1024):.2f} MB)")


def export_datamyne_json() -> None:
    """Export unified DataMyne leads and tier segments parquets to Frontend JSON files."""
    start_time = time.time()
    project_root = backend_root.parent
    parquet_path = backend_root / "data" / "processed" / "datamyne_leads_zstd.parquet"
    tiers_path = backend_root / "data" / "processed" / "datamyne_tier_segments_zstd.parquet"

    if not parquet_path.exists():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")

    print(f"Reading {parquet_path}...")
    df_leads = standardize_datamyne_dataframe(
        pd.read_parquet(parquet_path),
        columns=None,
        include_missing_cols=False,
    )
    print(f"Loaded {len(df_leads):,} records with columns: {list(df_leads.columns)}")

    _write_json_destinations(df_leads.to_dict(orient="records"), "datamyne_leads.json", project_root)

    if not tiers_path.exists():
        raise FileNotFoundError(f"Tier segments Parquet file not found: {tiers_path}")

    print(f"Reading {tiers_path}...")
    df_tiers = pd.read_parquet(tiers_path)
    print(f"Loaded {len(df_tiers):,} tier segment records")

    # Join leads with tier segments on id (drop duplicate company_name from tier side)
    tier_cols = [c for c in df_tiers.columns if c != "company_name"]
    df_joined = df_leads.merge(df_tiers[tier_cols], on="id", how="left")

    lead_columns = list(df_leads.columns)
    tier_records = [_build_tier_segment_record(rec, lead_columns) for rec in df_joined.to_dict(orient="records")]

    _write_json_destinations(tier_records, "datamyne_tier_segments.json", project_root)
    print(f"Export completed in {time.time() - start_time:.2f}s")


if __name__ == "__main__":
    export_datamyne_json()
