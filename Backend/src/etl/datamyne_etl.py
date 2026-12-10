"""
ETL Pipeline for DataMyne Leads Dataset (Valid & Missing Contacts).
Aggregates, standardizes, enriches, and exports DataMyne leads into ZSTD-compressed Parquet.
Produces:
- Backend/data/processed/datamyne_valid_leads_zstd.parquet (16,899 records)
- Backend/data/processed/datamyne_missing_leads_zstd.parquet (17,791 records)
- Backend/data/processed/datamyne_leads_zstd.parquet (34,690 unified records)
- Backend/data/processed/datamyne_leads.csv
"""

import sys
import time
from pathlib import Path

import pandas as pd

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from src.etl.common import (
    STANDARD_COLUMNS,
    clean_str,
    get_base_dir,
    read_excel_sheet,
    resolve_backend_data_dir,
    standardize_datamyne_dataframe,
)

_COL_MAPPING = {
    "Company Name": "company_name",
    "Role": "role",
    "Transport Mode": "transport_mode",
    "Category": "category",
    "Subcategory": "subcategory",
    "Contact Type": "contact_type",
    "Phone": "phone",
    "Email": "email",
    "Tax ID (IEC/PAN)": "tax_id",
    "City": "city",
    "Address": "address",
    "PIN Code": "pin_code",
    "Directors / Contact": "directors",
    "Trade Lanes / Sectors": "trade_lanes",
    "Top HS Codes": "top_hs_codes",
    "Total Shipments": "total_shipments",
    "Total FOB/CIF (USD)": "total_value_usd",
    "Latest Activity Date": "latest_activity_date",
}


def _load_datamyne_sheet(
    file_path: Path,
    sheet_name: str,
    dataset_type: str,
    id_prefix: str,
) -> pd.DataFrame:
    """Load and standardize a Valid or Missing DataMyne contacts sheet."""
    rows = read_excel_sheet(file_path, sheet_name)
    if rows is None:
        raise FileNotFoundError(f"Expected sheet '{sheet_name}' in {file_path}")

    df = pd.DataFrame(rows[1:], columns=rows[0]) if rows else pd.DataFrame()
    if "Name Variations Merged" in df.columns:
        df = df.drop(columns=["Name Variations Merged"])

    df = df.rename(columns=_COL_MAPPING)
    df["dataset_type"] = dataset_type
    df["id"] = [f"{id_prefix}-{i + 1:05d}" for i in range(len(df))]
    df["country"] = "India"
    if "transport_mode" in df.columns:
        df["transport_mode"] = df["transport_mode"].apply(lambda x: clean_str(x) or "Air")
    return standardize_datamyne_dataframe(df, columns=STANDARD_COLUMNS)


def run_datamyne_etl(
    *,
    base_dir: Path | None = None,
    write_outputs: bool = True,
) -> pd.DataFrame:
    start_time = time.time()
    print("=" * 70)
    print("STARTING DATAMYNE PARQUET (.ZSTD) ETL PIPELINE")
    print("=" * 70)

    resolved_base = base_dir if base_dir is not None else get_base_dir()
    data_dir = resolve_backend_data_dir(resolved_base)
    datamyne_dir = data_dir / "Datamyne"
    output_dir = data_dir / "processed"

    valid_file = datamyne_dir / "Valid Contacts" / "Master_Cleaned_Contacts_Directory.xlsx"
    missing_file = datamyne_dir / "Missing Contacts" / "Master_Cleaned_Missing_Contacts_Directory.xlsx"

    print(f"Reading Valid Contacts from: {valid_file.name}...")
    df_val = _load_datamyne_sheet(valid_file, "All Cleaned Contacts", "valid", "dm-val")
    print(f"Loaded {len(df_val)} valid contact records.")

    print(f"Reading Missing Contacts from: {missing_file.name}...")
    df_mis = _load_datamyne_sheet(missing_file, "All Cleaned Missing Contacts", "missing", "dm-mis")
    print(f"Loaded {len(df_mis)} missing contact records.")

    unified_df = standardize_datamyne_dataframe(
        pd.concat([df_val, df_mis], ignore_index=True),
        columns=STANDARD_COLUMNS,
    )

    if write_outputs:
        output_dir.mkdir(parents=True, exist_ok=True)
        val_parquet_path = output_dir / "datamyne_valid_leads_zstd.parquet"
        mis_parquet_path = output_dir / "datamyne_missing_leads_zstd.parquet"
        unified_parquet_path = output_dir / "datamyne_leads_zstd.parquet"
        unified_csv_path = output_dir / "datamyne_leads.csv"

        print("\nWriting ZSTD compressed Parquet files...")
        for df_part, out_path in (
            (df_val, val_parquet_path),
            (df_mis, mis_parquet_path),
            (unified_df, unified_parquet_path),
        ):
            df_part.to_parquet(out_path, engine="pyarrow", compression="zstd", index=False)
            print(f"  ✓ {out_path.name}: {len(df_part):,} rows ({out_path.stat().st_size / 1024:.1f} KB)")

        unified_df.to_csv(unified_csv_path, index=False, encoding="utf-8-sig")
        print(f"  ✓ {unified_csv_path.name}: {len(unified_df):,} rows ({unified_csv_path.stat().st_size / (1024*1024):.2f} MB)")

    print("\n" + "=" * 70)
    print(f"DATAMYNE ETL COMPLETED IN {time.time()-start_time:.2f}s")
    print("=" * 70)
    return unified_df

if __name__ == "__main__":
    run_datamyne_etl()
