"""Pydantic models and enums for sales approach logs and client active conversion."""

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

ApproachEntityType = Literal["datamyne", "jfll_customer", "hot_leads", "custom"]


class SalesAction(str, Enum):
    CALLED_CUSTOMER = "Called customer"
    LEFT_VOICEMAIL = "Left voicemail"
    SENT_EMAIL = "Sent email"
    SENT_WHATSAPP = "Sent WhatsApp"
    SENT_REPORT = "Sent report"
    SENT_QUOTE = "Sent quote"
    HELD_MEETING = "Held meeting"
    FOLLOW_UP_SCHEDULED = "Follow-up scheduled"
    INTERNAL_WORK = "Internal work (no customer contact)"
    OTHER = "Other"


class SalesStatus(str, Enum):
    NOT_CONTACTED = "Not Contacted"
    CONTACTED = "Contacted"
    REPORT_GENERATED = "Report Generated"
    REPORT_SENT = "Report Sent"
    WORKING_ON_IT = "Working on It"
    IN_PROGRESS = "In Progress"
    ON_HOLD = "On Hold"
    NO_RESPONSE = "No Response"
    NOT_INTERESTED = "Not Interested"
    CONVERTED_TO_ACTIVE = "Converted to Active"


FUNNEL_RANKS: dict[SalesStatus, int] = {
    SalesStatus.NOT_CONTACTED: 0,
    SalesStatus.CONTACTED: 1,
    SalesStatus.REPORT_GENERATED: 2,
    SalesStatus.REPORT_SENT: 3,
    SalesStatus.WORKING_ON_IT: 4,
    SalesStatus.IN_PROGRESS: 5,
    SalesStatus.ON_HOLD: 6,
    SalesStatus.NO_RESPONSE: 7,
    SalesStatus.NOT_INTERESTED: 8,
    SalesStatus.CONVERTED_TO_ACTIVE: 9,
}

MANDATORY_NOTE_STATUSES = {
    SalesStatus.ON_HOLD,
    SalesStatus.NO_RESPONSE,
    SalesStatus.NOT_INTERESTED,
}


class ApproachLogEntry(BaseModel):
    id: str = Field(..., description="Unique log UUID")
    action: SalesAction = Field(..., description="Sales activity action taken")
    previous_status: SalesStatus = Field(..., description="Status before this log entry")
    status: SalesStatus = Field(..., description="Status resulting from this log entry")
    note: str | None = Field(default=None, max_length=2000, description="Explanatory notes or context")
    report_sent_to: str | None = Field(default=None, max_length=255, description="Recipient name or email when report was sent")
    report_sent_branch: str | None = Field(default=None, max_length=100, description="Branch to which the report was sent")
    salesperson_name: str = Field(..., description="Name of the sales coordinator")
    salesperson_email: str = Field(..., description="Email of the sales coordinator")
    created_at: str = Field(..., description="ISO 8601 UTC timestamp")


class ApproachLogCreate(BaseModel):
    action: SalesAction = Field(..., description="Sales activity action taken")
    status: SalesStatus = Field(..., description="Target status")
    note: str | None = Field(default=None, max_length=2000, description="Context note (mandatory for backward or hold/no-response/uninterested)")
    company_name: str | None = Field(default=None, description="Optional company name for cross-entity tracking")
    report_sent_to: str | None = Field(default=None, max_length=255, description="Recipient name or email when report was sent")
    report_sent_branch: str | None = Field(default=None, max_length=100, description="Branch to which the report was sent")

    @field_validator("note")
    @classmethod
    def clean_note(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            return v if v else None
        return None


class ConvertToActiveRequest(BaseModel):
    start_date: str = Field(..., min_length=10, max_length=10, description="Effective active start date (YYYY-MM-DD)")
    note: str | None = Field(default=None, max_length=2000, description="Optional activation handover notes")

    @field_validator("start_date")
    @classmethod
    def validate_date_format(cls, v: str) -> str:
        clean = v.strip()
        try:
            datetime.strptime(clean, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("start_date must be in YYYY-MM-DD format") from exc
        return clean

    @field_validator("note")
    @classmethod
    def clean_note(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            return v if v else None
        return None


class EntityApproachHistory(BaseModel):
    entity_type: ApproachEntityType
    entity_id: str
    current_status: SalesStatus = Field(default=SalesStatus.NOT_CONTACTED)
    is_active_converted: bool = Field(default=False)
    converted_at: str | None = Field(default=None)
    conversion_start_date: str | None = Field(default=None)
    logs: list[ApproachLogEntry] = Field(default_factory=list)


class UserStatusSummary(BaseModel):
    user_name: str
    user_email: str
    status: SalesStatus
    note: str | None = None


class BulkStatusesResponse(BaseModel):
    entity_type: ApproachEntityType
    total_tracked: int
    statuses: dict[str, SalesStatus]
    notes: dict[str, str] = {}
    company_statuses: dict[str, SalesStatus] = {}
    company_notes: dict[str, str] = {}
    user_statuses: dict[str, list[UserStatusSummary]] = {}
    company_user_statuses: dict[str, list[UserStatusSummary]] = {}
