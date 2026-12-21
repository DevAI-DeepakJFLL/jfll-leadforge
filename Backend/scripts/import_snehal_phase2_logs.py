"""Import Snehal Birje's Phase 2 Master_Leads_Sheet_Snehal_Updated.xlsx remarks into approach logs.

Idempotent: skips any entity that already has a log entry recorded by snehal.birje@jfll.com.
Supports both Aurora DSQL (when DSQL_CLUSTER_ENDPOINT is set) and local JSON/SQLite storage.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path
import sys
import uuid

import duckdb
import openpyxl

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from src.api.approach_models import SalesAction, SalesStatus  # noqa: E402
from src.api.approach_routes import (  # noqa: E402
    _FILE_LOCK,
    _get_or_create_entity,
    _load_entity_history_from_dsql,
    _sync_to_lead_tracker,
    _write_approach_log_to_dsql,
    load_approach_data,
    save_approach_data,
)
from src.api.dsql_client import is_dsql_enabled  # noqa: E402

SNEHAL_NAME = "Snehal Birje"
SNEHAL_EMAIL = "snehal.birje@jfll.com"
DEFAULT_XLSX = REPO_ROOT / "Phase2" / "Master_Leads_Sheet_Snehal_Updated.xlsx"
DATAMYNE_PARQUET = BACKEND_DIR / "data" / "processed" / "datamyne_leads_zstd.parquet"


def classify_snehal_remark(remarks_text: str) -> tuple[SalesStatus, SalesAction] | None:
    """Map Snehal's spreadsheet remark text to (SalesStatus, SalesAction)."""
    norm = remarks_text.strip().lower()
    if not norm:
        return None
    if "onboarded" in norm:
        return (SalesStatus.CONVERTED_TO_ACTIVE, SalesAction.OTHER)
    if "nomination" in norm or "contract basis" in norm:
        return (SalesStatus.NOT_INTERESTED, SalesAction.CALLED_CUSTOMER)
    if "ringing" in norm or "not connected" in norm or "does not exist" in norm:
        return (SalesStatus.ON_HOLD, SalesAction.CALLED_CUSTOMER)
    if "put mail" in norm or "will share" in norm:
        return (SalesStatus.IN_PROGRESS, SalesAction.FOLLOW_UP_SCHEDULED)
    if "whatsapp" in norm:
        return (SalesStatus.CONTACTED, SalesAction.SENT_WHATSAPP)
    if "linkedin" in norm:
        return (SalesStatus.CONTACTED, SalesAction.OTHER)
    if "looks from" in norm or "office" in norm:
        return (SalesStatus.CONTACTED, SalesAction.CALLED_CUSTOMER)
    return (SalesStatus.CONTACTED, SalesAction.CALLED_CUSTOMER)


def extract_snehal_records(xlsx_path: Path) -> list[dict]:
    """Read and deduplicate companies with Snehal remarks across all regional sheets."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    grouped: dict[str, dict] = {}

    for sheet_name in wb.sheetnames:
        if sheet_name.strip().lower() == "summary":
            continue
        ws = wb[sheet_name]
        headers = [
            str(v).strip() if v is not None else f"Col{i}"
            for i, v in enumerate(next(ws.iter_rows(min_row=1, max_row=1, values_only=True)))
        ]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            company = str(row[0]).strip()
            iec = str(row[9]).strip() if len(row) > 9 and row[9] is not None else ""
            # Columns 22+ hold Status / Remarks and any overflow remark column; Col 21 is Linked Trade Partners
            remark_parts: list[str] = []
            for idx in range(22, len(row)):
                val = row[idx]
                if val is not None and str(val).strip():
                    remark_parts.append(str(val).strip())

            # Col 21 (Linked Trade Partners) sometimes contains contact emails/names added by Snehal
            col21 = str(row[21]).strip() if len(row) > 21 and row[21] is not None else ""
            extra_contact = col21 if (col21 and remark_parts) else ""

            if not remark_parts:
                continue

            combined_remark = " | ".join(remark_parts)
            classified = classify_snehal_remark(combined_remark)
            if not classified:
                continue
            target_status, target_action = classified

            entry = grouped.setdefault(
                company,
                {
                    "company_name": company,
                    "iec": iec,
                    "sheets": [],
                    "remark": combined_remark,
                    "extra_contact": extra_contact,
                    "status": target_status,
                    "action": target_action,
                },
            )
            if sheet_name not in entry["sheets"]:
                entry["sheets"].append(sheet_name)
            if extra_contact and not entry["extra_contact"]:
                entry["extra_contact"] = extra_contact

    return list(grouped.values())


def resolve_datamyne_ids(records: list[dict], parquet_path: Path) -> None:
    """Resolve DataMyne dm-* entity_id for each company using exact name or IEC."""
    con = duckdb.connect()
    try:
        for rec in records:
            comp = rec["company_name"]
            row = con.execute(
                f"SELECT id, company_name FROM '{parquet_path}' WHERE UPPER(TRIM(company_name)) = UPPER(?) LIMIT 1",
                [comp],
            ).fetchone()
            if not row and rec["iec"]:
                row = con.execute(
                    f"SELECT id, company_name FROM '{parquet_path}' WHERE TRIM(CAST(tax_id AS VARCHAR)) = ? LIMIT 1",
                    [rec["iec"]],
                ).fetchone()
            rec["entity_id"] = row[0] if row else None
            rec["resolved_company_name"] = row[1] if row else comp
    finally:
        con.close()


def format_note(rec: dict) -> str:
    """Build a clear audit note preserving regional sheet, contact detail, and remark."""
    regions = "/".join(rec["sheets"])
    parts = [f"[Phase 2 - {regions}] {rec['remark']}"]
    if rec["extra_contact"]:
        parts.append(f"Contact: {rec['extra_contact']}")
    return " | ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Preview mapped logs without writing")
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    args = parser.parse_args()

    records = extract_snehal_records(args.xlsx)
    resolve_datamyne_ids(records, DATAMYNE_PARQUET)

    missing = [r["company_name"] for r in records if not r["entity_id"]]
    if missing:
        print(f"ERROR: Could not resolve DataMyne IDs for: {missing}")
        return 1

    print(f"Mapped {len(records)} companies with Snehal remarks:")
    for rec in records:
        print(f"  - {rec['entity_id']} | {rec['company_name']} -> {rec['status'].value} ({rec['action'].value}) | {format_note(rec)}")

    if args.dry_run:
        return 0

    now_iso = datetime.now(UTC).isoformat()
    dsql_mode = is_dsql_enabled()
    written_count = 0
    skipped_count = 0

    if dsql_mode:
        for rec in records:
            eid = rec["entity_id"]
            cname = rec["resolved_company_name"]
            existing = _load_entity_history_from_dsql("datamyne", eid, company_name=cname)
            existing_hist = existing[0] if existing else None
            already_logged = any(
                l.salesperson_email.strip().lower() == SNEHAL_EMAIL
                for l in (existing_hist.logs if existing_hist else [])
            )
            if already_logged:
                skipped_count += 1
                continue

            log_id = str(uuid.uuid4())
            note = format_note(rec)
            ok = _write_approach_log_to_dsql(
                log_id=log_id,
                entity_type="datamyne",
                entity_id=eid,
                company_name=cname,
                action=rec["action"].value,
                status=rec["status"].value,
                note=note,
                user_name=SNEHAL_NAME,
                user_email=SNEHAL_EMAIL,
                created_at=now_iso,
                strict=True,
            )
            if not ok:
                raise RuntimeError(f"Failed writing DSQL log for {eid}")
            _sync_to_lead_tracker(
                entity_type="datamyne",
                entity_id=eid,
                company_name=cname,
                action=rec["action"].value,
                status=rec["status"],
                note=note,
                user_name=SNEHAL_NAME,
                user_email=SNEHAL_EMAIL,
            )
            written_count += 1
    else:
        with _FILE_LOCK:
            data = load_approach_data()
            for rec in records:
                eid = rec["entity_id"]
                cname = rec["resolved_company_name"]
                entity = _get_or_create_entity(data, "datamyne", eid)
                logs = entity.get("logs", [])
                already_logged = any(
                    str(l.get("salesperson_email") or "").strip().lower() == SNEHAL_EMAIL
                    for l in logs
                )
                if already_logged:
                    skipped_count += 1
                    continue

                note = format_note(rec)
                prev_status = entity.get("current_status", SalesStatus.NOT_CONTACTED.value)
                log_entry = {
                    "id": str(uuid.uuid4()),
                    "action": rec["action"].value,
                    "previous_status": prev_status,
                    "status": rec["status"].value,
                    "note": note,
                    "salesperson_name": SNEHAL_NAME,
                    "salesperson_email": SNEHAL_EMAIL,
                    "created_at": now_iso,
                }
                entity["company_name"] = cname
                entity["current_status"] = rec["status"].value
                if rec["status"] == SalesStatus.CONVERTED_TO_ACTIVE:
                    entity["is_active_converted"] = True
                    entity["converted_at"] = now_iso
                    entity["conversion_start_date"] = now_iso[:10]
                logs.insert(0, log_entry)
                entity["logs"] = logs
                written_count += 1

            save_approach_data(data)

        for rec in records:
            _sync_to_lead_tracker(
                entity_type="datamyne",
                entity_id=rec["entity_id"],
                company_name=rec["resolved_company_name"],
                action=rec["action"].value,
                status=rec["status"],
                note=format_note(rec),
                user_name=SNEHAL_NAME,
                user_email=SNEHAL_EMAIL,
            )

    print(f"Done ({'DSQL' if dsql_mode else 'local JSON'}): written={written_count}, skipped={skipped_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
