
from pydantic import BaseModel, Field


class LeadRecord(BaseModel):
    id: str | None = Field(None, description="Customer lead identifier")
    full_name: str = Field(..., description="Cleaned company name")
    territory: str = Field(..., description="Geographical territory")
    contact_person_name: str | None = Field(None, description="Contact person name (title case, no salutations)")
    mobile_number: str | None = Field(None, description="Cleaned phone with country code")
    email: str | None = Field(None, description="Cleaned lowercase email")
    status: str = Field(..., description="Customer status: Active or Not Active")
    customer_group: str = Field(..., description="Business category")
    type: str = Field(..., description="Legal registration type")
    credit_status: str | None = Field(None, description="Credit status")
    sales_person: str | None = Field(None, description="Assigned sales person")
    business_last_3m: float | None = Field(None, description="Business received in last 3 months")
    total_business_till_date: float | None = Field(None, description="Total Business from 1.04.2024 till date")
    group_total_business: float | None = Field(None, description="Consolidated group business across parent and branches")
    co_reps: str | None = Field(None, description="Consolidated secondary sales reps for merged entities")
    merged_count: int = Field(default=1, description="Number of duplicate accounts merged into this Golden Record")
    merged_aliases: str | None = Field(None, description="JSON metadata detailing merged accounts and raw names")


class AudienceCounts(BaseModel):
    all: int = Field(default=0)
    shippers: int = Field(default=0)
    subagents: int = Field(default=0)
    overseas: int = Field(default=0)
    with_contacts: int = Field(default=0)
    active_total: int | None = Field(default=None)
    inactive_total: int | None = Field(default=None)
    all_total: int | None = Field(default=None)


class PaginatedResponse(BaseModel):
    page: int = Field(..., ge=1, description="Current page number")
    page_size: int = Field(..., ge=1, description="Number of items returned per page")
    total_records: int = Field(..., ge=0, description="Total matching records across all pages")
    total_pages: int = Field(..., ge=0, description="Total number of pages available")
    has_next: bool = Field(..., description="Whether a subsequent page exists")
    data: list[LeadRecord] = Field(..., description="List of lead records")
    audience_counts: AudienceCounts | None = Field(default=None, description="Audience quick counts")



class HealthResponse(BaseModel):
    status: str
    backend: str
    floci_endpoint: str
    s3_target: str
    dsql_status: str | None = None


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=150, description="Enterprise work email")
    password: str | None = Field(default=None, description="Optional account password or passphrase")


class SetPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=150, description="Enterprise work email")
    new_password: str = Field(..., min_length=6, max_length=128, description="New account password (min 6 chars)")
    current_password: str | None = Field(default=None, max_length=128, description="Current password when updating an existing password")
    setup_token: str | None = Field(default=None, max_length=256, description="One-time setup token issued during onboarding")


class UserSessionResponse(BaseModel):
    email: str = Field(..., description="Authenticated user email")
    name: str = Field(..., description="User display name")
    role: str = Field(..., description="Assigned role")
    token: str = Field(..., description="Signed authentication bearer token")
    token_type: str = Field(default="Bearer", description="Token type")
    expires_at: str | None = Field(None, description="ISO timestamp of token expiration")
    requires_password_setup: bool = Field(default=False, description="Whether password setup is required")


class ApolloLeadRecord(BaseModel):
    organization_id: str = Field(..., description="Apollo organization unique identifier")
    organization_name: str = Field(..., description="Company legal/trading name")
    domain: str = Field(..., description="Corporate web domain")
    website_url: str | None = Field(None, description="Full website URL")
    phone: str = Field(..., description="Validated telephone number")
    employee_count: int | None = Field(None, description="Current employee headcount")
    revenue_usd: int | None = Field(None, description="Estimated gross annual revenue in USD")
    founded_year: int | None = Field(None, description="Year company was established")
    industry: str = Field(..., description="Logistics cargo vertical")
    specialties: str | None = Field(None, description="Manufacturing and trade specialties")
    job_functions_json: str | None = Field(None, description="Departmental headcount breakdown JSON")
    linkedin_url: str | None = Field(None, description="Company LinkedIn profile URL")
    hq_city: str | None = Field(None, description="Headquarters city")
    hq_state: str | None = Field(None, description="Headquarters state or province")
    hq_country: str | None = Field(None, description="Headquarters country")
    hq_postal_code: str | None = Field(None, description="Headquarters postal or ZIP code")


class ApolloAudienceCounts(BaseModel):
    all: int = Field(default=0)
    high_headcount: int = Field(default=0, description="Companies with 100+ employees")
    high_revenue: int = Field(default=0, description="Companies with $10M+ annual revenue")
    top_cargo_verticals: int = Field(default=0, description="Automotive, Food & Bev, Pharma, Tech, Chemicals")
    with_website_linkedin: int = Field(default=0, description="Profiles with both website and LinkedIn verified")


class ApolloPaginatedResponse(BaseModel):
    page: int = Field(..., ge=1, description="Current page number")
    page_size: int = Field(..., ge=1, description="Number of items per page")
    total_records: int = Field(..., ge=0, description="Total matching records")
    total_pages: int = Field(..., ge=0, description="Total pages available")
    has_next: bool = Field(..., description="Whether subsequent page exists")
    data: list[ApolloLeadRecord] = Field(..., description="List of Apollo lead records")
    audience_counts: ApolloAudienceCounts | None = Field(default=None, description="Audience quick counts")


class ApolloContactRecord(BaseModel):
    person_id: str = Field(..., description="Master Apollo person identifier")
    organization_id: str | None = Field(None, description="Linked employer organization ID")
    person_name: str = Field(..., description="Full contact name")
    job_title: str = Field(..., description="Exact corporate job title")
    seniority: str | None = Field(None, description="Hierarchical tier: c_suite, vp, director, manager, senior, entry")
    department: str | None = Field(None, description="Functional department")
    email: str | None = Field(None, description="Direct business email address")
    email_status: str | None = Field(None, description="Email deliverability status (Verified or Extrapolated)")
    linkedin_url: str | None = Field(None, description="Personal LinkedIn profile URL")
    contact_city: str | None = Field(None, description="Contact city")
    contact_state: str | None = Field(None, description="Contact state or province")
    contact_country: str | None = Field(None, description="Contact country")
    is_decision_maker: bool = Field(default=False, description="True for C-Suite, VP, Director, Head, or Manager")
    is_logistics_role: bool = Field(default=False, description="True for logistics, supply chain, freight, or procurement")
    has_email: bool = Field(default=False, description="True if email is present")
    employer_name: str | None = Field(None, description="Employer name for unprofiled contacts")
    employee_count: int | None = Field(None, description="Linked employer headcount")
    industry: str | None = Field(None, description="Linked employer cargo industry")


class ApolloContactsPaginatedResponse(BaseModel):
    page: int = Field(..., ge=1, description="Current page number")
    page_size: int = Field(..., ge=1, description="Number of items per page")
    total_records: int = Field(..., ge=0, description="Total matching contacts")
    total_pages: int = Field(..., ge=0, description="Total pages available")
    has_next: bool = Field(..., description="Whether subsequent page exists")
    data: list[ApolloContactRecord] = Field(..., description="List of Apollo contact records")


class AccessRequestCreate(BaseModel):
    email: str = Field(..., min_length=3, max_length=150, description="Work email address")
    name: str = Field(default="", max_length=100, description="Applicant full name")
    reason: str = Field(..., min_length=5, max_length=1000, description="Reason for requesting access")


class AccessRequestResponse(BaseModel):
    id: str
    email: str
    name: str
    reason: str
    status: str
    requested_at: str
    reviewed_at: str | None = None
    reviewed_by: str | None = None
    review_notes: str | None = None


class AccessRequestApproval(BaseModel):
    role: str = Field(default="Commercial", max_length=50, description="Role assigned to user")
    notes: str | None = Field(default=None, max_length=500, description="Approval notes")


class AccessRequestRejection(BaseModel):
    notes: str | None = Field(default=None, max_length=500, description="Rejection reason")


class AllowlistEntryCreate(BaseModel):
    email: str = Field(..., min_length=3, max_length=150, description="Work email address")
    name: str = Field(default="", max_length=100, description="Employee full name")
    role: str = Field(default="Commercial", max_length=50, description="Employee role")


class AllowlistEntryResponse(BaseModel):
    email: str
    name: str
    role: str
    status: str
    added_at: str
    added_by: str
    updated_at: str | None = None
    updated_by: str | None = None
    revoked_at: str | None = None
    revoked_by: str | None = None
    is_password_set: bool = False


class HotLeadItem(BaseModel):
    sr_no: int
    gstin: str
    customer_name: str
    taxable_turnover_inr: int
    jfll_crm_status: str
    jfll_sales_rep: str
    jfll_contact_person: str
    jfll_direct_phone: str
    jfll_direct_email: str
    datamyne_trade_activity: str
    apollo_matched_entity: str
    apollo_corporate_domain: str
    apollo_employees: str
    apollo_decision_maker: str
    decision_maker_title: str
    decision_maker_direct_email: str
    email_status: str
    linkedin_profile: str
    region: str = "Delhi NCR"
    region_id: str = "delhi"
    is_custom_contact: bool = False
    contact_updated_at: str | None = None
    contact_updated_by: str | None = None


class HotLeadContactUpdatePayload(BaseModel):
    phone: str | None = None
    contact_person: str | None = None
    email: str | None = None
    notes: str | None = None


class HotLeadContactUpdateResponse(BaseModel):
    success: bool
    sr_no: int
    phone: str | None = None
    contact_person: str | None = None
    email: str | None = None
    notes: str | None = None
    updated_at: str
    updated_by: str | None = None
    message: str


class HotLeadsMetrics(BaseModel):
    total_turnover: int = 0
    total_count: int = 0
    prospects_count: int = 0
    reactivations_count: int = 0
    active_count: int = 0
    decision_makers_count: int = 0
    fresh_count: int = 0
    fresh_with_contacts_count: int = 0
    fresh_without_contacts_count: int = 0
    inactive_count: int = 0
    inactive_with_contacts_count: int = 0
    inactive_without_contacts_count: int = 0
    active_with_contacts_count: int = 0
    active_without_contacts_count: int = 0
    with_contacts_count: int = 0
    without_contacts_count: int = 0
    region: str = "all"


class HotLeadsPaginatedResponse(BaseModel):
    page: int = 1
    page_size: int = 50
    total_records: int
    total_pages: int
    has_next: bool = False
    data: list[HotLeadItem]
    metrics: HotLeadsMetrics



