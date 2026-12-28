"""Apply Phase 2 Dashboard_Final Inactive List of customer.xlsx remarks to JFLL Customer Parquets.

- Maps Remark -> Credit Status:
    * 'good paymaster' / 'active customer last billing...' -> 'approved'
    * 'bad paymaster' / 'due to payment issue' -> 'blocked'
    * 'no business...' / 'no customer...' / 'active with other name' -> skipped
- Updates matching rows in active_customers_leads_zstd.parquet,
  inactive_customers_leads_zstd.parquet, and all_customers_leads_zstd.parquet.
- Moves SKYLINE LOGISTICS SERVICES (inactive -> active) per active billing remark.
- Appends net-new valid customers to inactive & all Parquets idempotently.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

import pandas as pd

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
PROCESSED_DIR = BACKEND_DIR / "data" / "processed"

DEFAULT_XLSX = REPO_ROOT / "Phase2" / "Dashboard_Final Inactive List of customer.xlsx"
INACTIVE_PARQUET = PROCESSED_DIR / "inactive_customers_leads_zstd.parquet"
ACTIVE_PARQUET = PROCESSED_DIR / "active_customers_leads_zstd.parquet"
ALL_PARQUET = PROCESSED_DIR / "all_customers_leads_zstd.parquet"


def map_remark_to_credit_status(remark: str) -> str | None:
    """Map spreadsheet Remark text to canonical Parquet Credit Status ('approved' | 'blocked' | None)."""
    norm = (remark or "").strip().lower()
    if "good paymaster" in norm or "active customer last billing" in norm:
        return "approved"
    if "bad paymaster" in norm or "due to payment issue" in norm:
        return "blocked"
    return None


def _infer_group_and_type(company_name: str) -> tuple[str, str]:
    upper = company_name.upper()
    group = "Subagent" if any(k in upper for k in ("LOGISTICS", "CARGO", "FREIGHT", "SHIPPING")) else "Shipper / Consignee"
    if "PRIVATE LIMITED" in upper or "PVT" in upper:
        ctype = "Private Limited"
    elif "LLP" in upper:
        ctype = "LLP"
    else:
        ctype = "Company"
    return group, ctype


def _next_jfll_id_start(all_df: pd.DataFrame) -> int:
    max_id = 0
    for val in all_df["id"].dropna().astype(str):
        m = re.match(r"^jfll-(\d+)$", val.strip())
        if m:
            max_id = max(max_id, int(m.group(1)))
    return max_id + 1


def apply_updates(xlsx_path: Path, dry_run: bool = False) -> dict[str, int]:
    df_xlsx = pd.read_excel(xlsx_path)
    df_inact = pd.read_parquet(INACTIVE_PARQUET)
    df_act = pd.read_parquet(ACTIVE_PARQUET)
    df_all = pd.read_parquet(ALL_PARQUET)

    inact_cols = list(df_inact.columns)
    act_cols = list(df_act.columns)
    all_cols = list(df_all.columns)

    remark_map: dict[str, tuple[str, dict]] = {}
    skipped_remarks = 0
    for _, row in df_xlsx.iterrows():
        name = str(row["Customer Company"]).strip()
        credit = map_remark_to_credit_status(str(row["Remark"]))
        if not credit:
            skipped_remarks += 1
            continue
        remark_map[name.upper()] = (
            credit,
            {
                "name": name,
                "sales_person": str(row["Latest_Sales_Person"]).strip() or None,
                "branch": str(row["Booked_By_Branch"]).strip() or "Mumbai",
                "remark": str(row["Remark"]).strip(),
            },
        )

    # 1. Update existing Active & Inactive Credit Status
    updated_act = 0
    for idx, name in df_act["Full Name"].items():
        key = str(name).strip().upper()
        if key in remark_map:
            target_credit = remark_map[key][0]
            if df_act.at[idx, "Credit Status"] != target_credit:
                df_act.at[idx, "Credit Status"] = target_credit
                updated_act += 1

    updated_inact = 0
    for idx, name in df_inact["Full Name"].items():
        key = str(name).strip().upper()
        if key in remark_map:
            target_credit = remark_map[key][0]
            if df_inact.at[idx, "Credit Status"] != target_credit:
                df_inact.at[idx, "Credit Status"] = target_credit
                updated_inact += 1

    # 2. Promote SKYLINE LOGISTICS SERVICES from Inactive -> Active (active billing in Dec 2026)
    promoted = 0
    skyline_mask_inact = df_inact["Full Name"].astype(str).str.strip().str.upper() == "SKYLINE LOGISTICS SERVICES"
    skyline_mask_act = df_act["Full Name"].astype(str).str.strip().str.upper() == "SKYLINE LOGISTICS SERVICES"
    if skyline_mask_inact.any() and not skyline_mask_act.any():
        sky_rows = df_inact.loc[skyline_mask_inact].copy()
        df_inact = df_inact.loc[~skyline_mask_inact].reset_index(drop=True)
        for _, srow in sky_rows.iterrows():
            new_act = {col: None for col in act_cols}
            for col in act_cols:
                if col in srow.index:
                    new_act[col] = srow[col]
            new_act["Status"] = "Active"
            new_act["Credit Status"] = "approved"
            new_act["Total Business Received From Cusomer In Last 3 Month"] = 0.0
            df_act = pd.concat([df_act, pd.DataFrame([new_act])[act_cols]], ignore_index=True)
            promoted += 1

    # 3. Append net-new valid customers to Inactive
    existing_names = set(df_act["Full Name"].astype(str).str.strip().str.upper()) | set(
        df_inact["Full Name"].astype(str).str.strip().str.upper()
    )
    next_num = _next_jfll_id_start(df_all)
    added_new = 0
    new_inact_rows = []
    for key, (credit, meta) in remark_map.items():
        if key in existing_names:
            continue
        group, ctype = _infer_group_and_type(meta["name"])
        new_id = f"jfll-{next_num:04d}"
        next_num += 1
        new_inact_rows.append(
            {
                "id": new_id,
                "Full Name": meta["name"],
                "Territory": meta["branch"],
                "Contact Person Name": None,
                "Mobile Number": None,
                "Email": None,
                "Status": "Not Active",
                "Customer Group": group,
                "Type": ctype,
                "Credit Status": credit,
                "Sales Person": meta["sales_person"],
                "Total Business from 1.04.2024 till date": 0.0,
                "in_datamyne": False,
                "datamyne_match_details": "",
                "group_total_business": 0.0,
                "co_reps": None,
                "merged_count": 1,
                "merged_aliases": None,
            }
        )
        added_new += 1

    if new_inact_rows:
        df_inact = pd.concat([df_inact, pd.DataFrame(new_inact_rows)[inact_cols]], ignore_index=True)

    # 4. Rebuild all_customers_leads_zstd.parquet consistently from Active + Inactive
    df_act_aligned = df_act.copy()
    for col in all_cols:
        if col not in df_act_aligned.columns:
            if col == "in_datamyne":
                df_act_aligned[col] = False
            elif col == "datamyne_match_details":
                df_act_aligned[col] = ""
            else:
                df_act_aligned[col] = None

    df_inact_aligned = df_inact.copy()
    for col in all_cols:
        if col not in df_inact_aligned.columns:
            if col == "Total Business Received From Cusomer In Last 3 Month":
                df_inact_aligned[col] = 0.0
            else:
                df_inact_aligned[col] = None

    df_all_new = pd.concat(
        [df_inact_aligned[all_cols], df_act_aligned[all_cols]],
        ignore_index=True,
    )

    if not dry_run:
        df_act[act_cols].to_parquet(ACTIVE_PARQUET, index=False, compression="zstd")
        df_inact[inact_cols].to_parquet(INACTIVE_PARQUET, index=False, compression="zstd")
        df_all_new[all_cols].to_parquet(ALL_PARQUET, index=False, compression="zstd")

    return {
        "updated_active": updated_act,
        "updated_inactive": updated_inact,
        "promoted_to_active": promoted,
        "added_net_new": added_new,
        "skipped_non_customers": skipped_remarks,
        "total_active": len(df_act),
        "total_inactive": len(df_inact),
        "total_all": len(df_all_new),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    args = parser.parse_args()

    stats = apply_updates(args.xlsx, dry_run=args.dry_run)
    print(("DRY-RUN " if args.dry_run else "") + "Summary:", stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
