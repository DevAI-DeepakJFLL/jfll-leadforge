"""
ETL script to unify Brazil and Turkey DataMyne corridor leads into the main DataMyne Parquet datasets.
Idempotent:
- Preserves existing India + Brazil unified base (via pre_turkey snapshot when available).
- Enriches matching Indian exporters from Turkey data in-place (no duplicate rows).
- Upgrades previously 'missing' rows to 'valid' if Turkey data backfills phone/email.
- Preserves deterministic dm-tur-00001+ IDs from turkey_datamyne_etl.py for net-new rows.
- Updates:
  - Backend/data/processed/datamyne_leads_zstd.parquet
  - Backend/data/processed/datamyne_valid_leads_zstd.parquet
  - Backend/data/processed/datamyne_missing_leads_zstd.parquet
  - Backend/data/processed/datamyne_leads.csv
  - Backend/data/processed/datamyne_turkey_leads_zstd.parquet
"""

import re
import shutil
import sys
import time
from pathlib import Path

import pandas as pd

backend_root = Path(__file__).resolve().parent.parent
if str(backend_root) not in sys.path:
    sys.path.insert(0, str(backend_root))

from src.etl.common import (
    STANDARD_COLUMNS,
    clean_str,
    compute_contact_and_dataset_type,
    is_preferred_india_row,
    norm_name,
    standardize_datamyne_dataframe,
)

_TURKEY_NET_NEW_ID_RE = re.compile(r"^dm-tur-\d{5}$")
_BACKFILL_FIELDS = ("phone", "email", "city", "address", "pin_code", "website")


def _append_trade_lane(existing_lanes: str, new_lane: str) -> str:
    parts = [p.strip() for p in clean_str(existing_lanes).split(",") if p.strip()]
    if new_lane not in parts:
        parts.append(new_lane)
    return ", ".join(parts)


def _build_india_lookup(df_work: pd.DataFrame) -> dict[str, int]:
    """Index India rows by normalized name, preferring core dm-val/dm-mis and valid rows."""
    india_lookup: dict[str, int] = {}
    for idx, row in df_work.iterrows():
        if clean_str(row["country"]) != "India":
            continue
        nn = norm_name(row["company_name"])
        if not nn:
            continue
        if nn not in india_lookup:
            india_lookup[nn] = idx
            continue

        prev_idx = india_lookup[nn]
        if is_preferred_india_row(
            clean_str(row["id"]),
            clean_str(row["dataset_type"]),
            clean_str(df_work.at[prev_idx, "id"]),
            clean_str(df_work.at[prev_idx, "dataset_type"]),
        ):
            india_lookup[nn] = idx
    return india_lookup


def _enrich_existing_india_row(df_work: pd.DataFrame, target_idx: int, t_row: pd.Series) -> bool:
    """Enrich an existing Indian exporter row in-place; return True if upgraded missing->valid."""
    df_work.at[target_idx, "trade_lanes"] = _append_trade_lane(
        clean_str(df_work.at[target_idx, "trade_lanes"]),
        "India-Turkey",
    )

    for field in _BACKFILL_FIELDS:
        existing_val = clean_str(df_work.at[target_idx, field])
        new_val = clean_str(t_row[field])
        if not existing_val and new_val:
            df_work.at[target_idx, field] = new_val

    t_weight = float(pd.to_numeric(t_row["total_weight_kg"], errors="coerce") or 0.0)
    df_work.at[target_idx, "total_weight_kg"] = round(t_weight, 2)
    df_work.at[target_idx, "linked_partners"] = clean_str(t_row["linked_partners"])

    prev_dataset_type = clean_str(df_work.at[target_idx, "dataset_type"])
    phone_after = clean_str(df_work.at[target_idx, "phone"])
    email_after = clean_str(df_work.at[target_idx, "email"])
    if not (phone_after or email_after):
        return False

    contact_type, dataset_type = compute_contact_and_dataset_type(phone_after, email_after)
    df_work.at[target_idx, "contact_type"] = contact_type
    df_work.at[target_idx, "dataset_type"] = dataset_type
    return prev_dataset_type == "missing"


def _assign_net_new_ids(new_rows: list[dict], existing_ids: set[str]) -> None:
    """Preserve valid unique dm-tur-NNNNN IDs from Turkey ETL; fill any missing/colliding IDs."""
    used_ids = set(existing_ids)
    needs_id: list[dict] = []

    for row_dict in new_rows:
        candidate_id = clean_str(row_dict.get("id"))
        if _TURKEY_NET_NEW_ID_RE.match(candidate_id) and candidate_id not in used_ids:
            row_dict["id"] = candidate_id
            used_ids.add(candidate_id)
        else:
            needs_id.append(row_dict)

    seq = 1
    for row_dict in needs_id:
        while f"dm-tur-{seq:05d}" in used_ids:
            seq += 1
        assigned = f"dm-tur-{seq:05d}"
        row_dict["id"] = assigned
        used_ids.add(assigned)
        seq += 1


def merge_turkey_into_base(df_base: pd.DataFrame, df_turkey: pd.DataFrame) -> pd.DataFrame:
    """Merge Turkey corridor leads into the unified base dataset without duplicating existing India companies."""
    df_work = standardize_datamyne_dataframe(df_base, columns=STANDARD_COLUMNS)
    df_tur = standardize_datamyne_dataframe(df_turkey, columns=STANDARD_COLUMNS)
    india_lookup = _build_india_lookup(df_work)

    new_rows: list[dict] = []
    enriched_count = 0
    upgraded_count = 0

    for _, t_row in df_tur.iterrows():
        t_country = clean_str(t_row["country"])
        nn = norm_name(clean_str(t_row["company_name"]))

        if t_country == "India" and nn in india_lookup:
            enriched_count += 1
            if _enrich_existing_india_row(df_work, india_lookup[nn], t_row):
                upgraded_count += 1
        else:
            new_rows.append({col: t_row[col] for col in STANDARD_COLUMNS})

    existing_ids = {clean_str(val) for val in df_work["id"] if clean_str(val)}
    _assign_net_new_ids(new_rows, existing_ids)

    print(f"Enriched {enriched_count} existing Indian exporter rows in-place (upgraded missing->valid: {upgraded_count})")
    print(f"Appending {len(new_rows)} net-new Turkey corridor rows (dm-tur-00001..dm-tur-{len(new_rows):05d})")

    if new_rows:
        df_new = pd.DataFrame(new_rows)[STANDARD_COLUMNS]
        df_all = pd.concat([df_work, df_new], ignore_index=True)
    else:
        df_all = df_work

    return standardize_datamyne_dataframe(df_all, columns=STANDARD_COLUMNS)


def _sync_parquet_if_needed(src: Path, dst: Path) -> None:
    if src.exists() and src != dst and (not dst.exists() or dst.stat().st_size != src.stat().st_size):
        shutil.copy2(src, dst)
        print(f"✓ Synced {src.name} to {dst}")


def _load_pre_turkey_base(processed_dir: Path, backup_turkey_dir: Path) -> pd.DataFrame:
    val_out = processed_dir / "datamyne_valid_leads_zstd.parquet"
    mis_out = processed_dir / "datamyne_missing_leads_zstd.parquet"
    backup_val = backup_turkey_dir / "datamyne_valid_leads_zstd.parquet"
    backup_mis = backup_turkey_dir / "datamyne_missing_leads_zstd.parquet"

    if not backup_val.exists() or not backup_mis.exists():
        df_cur_val = pd.read_parquet(val_out)
        df_cur_mis = pd.read_parquet(mis_out)
        has_turkey_rows = (
            df_cur_val["id"].astype(str).str.startswith("dm-tur-").any()
            or df_cur_mis["id"].astype(str).str.startswith("dm-tur-").any()
        )
        if not has_turkey_rows:
            backup_turkey_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(val_out, backup_val)
            shutil.copy2(mis_out, backup_mis)
            print(f"✓ Created pre-Turkey base snapshot at {backup_turkey_dir}")

    base_val_path = backup_val if backup_val.exists() else val_out
    base_mis_path = backup_mis if backup_mis.exists() else mis_out

    df_val_base = pd.read_parquet(base_val_path)
    df_mis_base = pd.read_parquet(base_mis_path)
    df_val_base = df_val_base[~df_val_base["id"].astype(str).str.startswith("dm-tur-")]
    df_mis_base = df_mis_base[~df_mis_base["id"].astype(str).str.startswith("dm-tur-")]

    print(
        f"Base India + Brazil rows: {len(df_val_base) + len(df_mis_base):,} "
        f"(valid: {len(df_val_base):,}, missing: {len(df_mis_base):,})"
    )
    return pd.concat([df_val_base, df_mis_base], ignore_index=True)


def _export_unified_outputs(df_all_unified: pd.DataFrame, processed_dir: Path) -> None:
    val_out = processed_dir / "datamyne_valid_leads_zstd.parquet"
    mis_out = processed_dir / "datamyne_missing_leads_zstd.parquet"
    all_out = processed_dir / "datamyne_leads_zstd.parquet"
    csv_out = processed_dir / "datamyne_leads.csv"

    df_val_unified = df_all_unified[df_all_unified["dataset_type"] == "valid"].reset_index(drop=True)
    df_mis_unified = df_all_unified[df_all_unified["dataset_type"] == "missing"].reset_index(drop=True)

    print("\nExporting unified Parquet files with ZSTD compression...")
    for df_part, out_path in (
        (df_val_unified, val_out),
        (df_mis_unified, mis_out),
        (df_all_unified, all_out),
    ):
        df_part.to_parquet(out_path, engine="pyarrow", compression="zstd", index=False)
        print(f"  ✓ {out_path.name}: {len(df_part):,} rows ({out_path.stat().st_size / 1024:.1f} KB)")

    df_all_unified.to_csv(csv_out, index=False, encoding="utf-8-sig")
    print(f"  ✓ {csv_out.name}: {len(df_all_unified):,} rows ({csv_out.stat().st_size / (1024 * 1024):.2f} MB)")


def unify_datamyne_datasets() -> None:
    """Unify India, Brazil, and Turkey DataMyne leads into processed Parquet and CSV outputs."""
    start_time = time.time()
    processed_dir = backend_root / "data" / "processed"
    brazil_dir = backend_root / "data" / "brazil" / "processed"
    turkey_dir = backend_root / "data" / "turkey" / "processed"
    backup_turkey_dir = backend_root / "data" / ".backups" / "pre_turkey"

    print("=" * 70)
    print("STARTING DATAMYNE CORRIDOR UNIFICATION PIPELINE (INDIA + BRAZIL + TURKEY)")
    print("=" * 70)

    _sync_parquet_if_needed(
        brazil_dir / "datamyne_brazil_leads_zstd.parquet",
        processed_dir / "datamyne_brazil_leads_zstd.parquet",
    )

    turkey_parquet = turkey_dir / "datamyne_turkey_leads_zstd.parquet"
    processed_turkey_parquet = processed_dir / "datamyne_turkey_leads_zstd.parquet"
    if not turkey_parquet.exists() and processed_turkey_parquet.exists():
        turkey_parquet = processed_turkey_parquet
    if not turkey_parquet.exists():
        raise FileNotFoundError(f"Turkey parquet not found at {turkey_parquet}")

    _sync_parquet_if_needed(turkey_parquet, processed_turkey_parquet)

    df_turkey = pd.read_parquet(turkey_parquet)
    print(f"Loaded {len(df_turkey):,} Turkey corridor records")

    df_base = _load_pre_turkey_base(processed_dir, backup_turkey_dir)
    df_all_unified = merge_turkey_into_base(df_base, df_turkey)
    _export_unified_outputs(df_all_unified, processed_dir)

    print("=" * 70)
    print(f"UNIFICATION COMPLETED IN {time.time() - start_time:.2f}s")
    print("=" * 70)


if __name__ == "__main__":
    unify_datamyne_datasets()
