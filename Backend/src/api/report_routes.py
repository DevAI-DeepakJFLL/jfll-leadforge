"""API routes for automated Client Report generation and Word (.docx) streaming.
"""
import re
import unicodedata
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import StreamingResponse

from src.api.access_control import Permission
from src.api.helpers import require_permission
from src.api.logger import logger
from src.api.report_models import (
    ClientReportData,
    GenerateReportRequest,
    ReportCompanySuggestion,
)
from src.services.gemini_report_enricher import enrich_report_with_gemini_search
from src.services.report_docx_generator import generate_docx_stream
from src.services.report_service import (
    _build_unlisted_sme_report,
    generate_client_report_data,
    search_report_companies,
)

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])

def _sanitize_ascii_filename_token(value: str, fallback: str) -> str:
    translit = (value or "").replace("İ", "I").replace("ı", "i").replace("Ş", "S").replace("ş", "s").replace("Ğ", "G").replace("ğ", "g").replace("Ç", "C").replace("ç", "c").replace("Ö", "O").replace("ö", "o").replace("Ü", "U").replace("ü", "u")
    ascii_str = unicodedata.normalize("NFKD", translit).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9_-]", "_", ascii_str).strip("_") or fallback


@router.get(
    "/companies",
    response_model=list[ReportCompanySuggestion],
    summary="Search companies in DataMyne for client report autocomplete",
)
def get_report_companies(
    q: str = Query(..., min_length=1, max_length=200, description="Company name or ID prefix"),
    limit: int = Query(10, ge=1, le=50),
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """Search DataMyne for company suggestions to auto-complete report generation."""
    require_permission(Permission.GENERATE_REPORT)(authorization, x_device_fingerprint=x_device_fingerprint)
    try:
        return search_report_companies(query=q, limit=limit)
    except Exception as exc:
        logger.warning("Error in get_report_companies autocomplete for '%s': %s", q, exc)
        return []

@router.post(
    "/generate",
    response_model=ClientReportData,
    summary="Synthesize 4-section client briefing report data",
)
def post_generate_report(
    payload: GenerateReportRequest,
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """Generate structured 4-section prospect briefing data for a company."""
    require_permission(Permission.GENERATE_REPORT)(authorization, x_device_fingerprint=x_device_fingerprint)
    if not payload.company_name_or_id or not payload.company_name_or_id.strip():
        raise HTTPException(status_code=400, detail="Company name or ID is required")
    
    prep_for = payload.prepared_for or "Commercial Sales Division"
    prep_by = payload.prepared_by or "Jet Freight Sales Team"

    try:
        return generate_client_report_data(
            company_query=payload.company_name_or_id,
            lead_id=payload.lead_id,
            source=payload.source,
            prepared_for=prep_for,
            prepared_by=prep_by,
        )
    except Exception as exc:
        logger.error("Error generating report for '%s': %s", payload.company_name_or_id, exc, exc_info=True)
        today_str = datetime.now().strftime("%d-%m-%Y")
        try:
            return _build_unlisted_sme_report(
                company_name=payload.company_name_or_id,
                prepared_for=prep_for,
                prepared_by=prep_by,
                date_str=today_str,
                today_str=today_str,
            )
        except Exception as fallback_exc:
            logger.error(
                "Fallback report generation failed for '%s': %s",
                payload.company_name_or_id,
                fallback_exc,
                exc_info=True,
            )
            return _build_unlisted_sme_report(
                company_name=payload.company_name_or_id,
                prepared_for=prep_for,
                prepared_by=prep_by,
                date_str=today_str,
                today_str=today_str,
                include_lookups=False,
            )

@router.post(
    "/enrich-web",
    response_model=ClientReportData,
    summary="Enrich report background, facilities, export markets, and contacts using Gemini 3.8 Flash web search grounding",
)
def post_enrich_web_report(
    report: ClientReportData,
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """Enrich client report with live web research via Gemini 3.8 Flash Google Search grounding."""
    require_permission(Permission.ENRICH_WEB)(authorization, x_device_fingerprint=x_device_fingerprint)
    try:
        return enrich_report_with_gemini_search(
            draft=report,
            company_query=report.header.company_name,
        )
    except Exception as exc:
        logger.warning("Gemini web search enrichment failed: %s", exc)
        return report

@router.post(
    "/export-docx",
    summary="Export client report data as formatted Word (.docx) document stream",
)
def post_export_docx(
    report: ClientReportData,
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """Stream an in-memory formatted Word (.docx) document without disk I/O."""
    require_permission(Permission.EXPORT_DOCX)(authorization, x_device_fingerprint=x_device_fingerprint)
    try:
        docx_buffer = generate_docx_stream(report)
        # Strict ASCII filename sanitization preventing UnicodeEncodeError (latin-1) and CRLF (CWE-113)
        clean_company = _sanitize_ascii_filename_token(report.header.company_name, "Client")
        clean_date = _sanitize_ascii_filename_token(report.header.date, "Report")
        filename = f"{clean_company}_Client_Report_{clean_date}.docx"

        return StreamingResponse(
            docx_buffer,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )
    except Exception as exc:
        logger.error("Failed to generate Word document: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to generate Word document. Please try again or contact support.",
        )
