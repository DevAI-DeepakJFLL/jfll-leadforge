<div align="center">

# ⚡ JFLL LeadForge

### Enterprise Lead Sourcing, Trade Intelligence & Access Management Platform

[![Build Status](https://img.shields.io/badge/Build-Passing-10b981.svg?style=for-the-badge&logo=githubactions&logoColor=white)]()
[![Frontend Tests](https://img.shields.io/badge/Vitest-675%20Tests%20(48%20Files)-3b82f6.svg?style=for-the-badge&logo=vitest&logoColor=white)]()
[![Backend Tests](https://img.shields.io/badge/Pytest-546%20Tests%20(35%20Files)-3b82f6.svg?style=for-the-badge&logo=pytest&logoColor=white)]()
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178c6.svg?style=for-the-badge&logo=typescript&logoColor=white)]()
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688.svg?style=for-the-badge&logo=fastapi&logoColor=white)]()
[![DuckDB](https://img.shields.io/badge/DuckDB-1.0%2B-fff000.svg?style=for-the-badge&logo=duckdb&logoColor=black)]()
[![Aurora DSQL](https://img.shields.io/badge/AWS-Aurora%20DSQL-232f3e.svg?style=for-the-badge&logo=amazonwebservices&logoColor=white)]()
[![AWS S3 / Parquet](https://img.shields.io/badge/AWS%20S3-ZSTD%20Parquet-ff9900.svg?style=for-the-badge&logo=amazons3&logoColor=white)]()
[![CloudFront CDN](https://img.shields.io/badge/CloudFront-Global%20Edge-8b5cf6.svg?style=for-the-badge&logo=amazonwebservices&logoColor=white)](https://d3c4bsffw7tf7s.cloudfront.net)

<p align="center">
  <b>Production CloudFront:</b> <a href="https://d3c4bsffw7tf7s.cloudfront.net">https://d3c4bsffw7tf7s.cloudfront.net</a> &nbsp;|&nbsp;
  <b>Backend Serverless API:</b> <code>https://uxfmnbd6owxk3wxemhizp4gqsa0exlge.lambda-url.ap-southeast-2.on.aws</code>
</p>

</div>

---

## 🧭 Executive Overview

**JFLL LeadForge** is an enterprise-grade commercial prospecting and customer intelligence suite engineered specifically for **Jet Freight Logistics Limited (JFLL)**.

By pairing a **vectorized columnar analytical engine** (DuckDB querying Zstandard-compressed Parquet directly over AWS S3) with a **React 18 single-page application**, LeadForge delivers sub-10ms analytical queries across millions of verified supply chain decision makers, commercial cargo shippers, customs shipments, and internal account relationships.

---

## 🏛️ System Architecture

```mermaid
flowchart TD
    subgraph Client["Browser Client (React 18 SPA)"]
        UI["JFLL Dashboard UI\n(Tailwind CSS + Lucide Icons)"]
        Views["Core Views\n(Apollo | DataMyne | JFLL Master | Hot Leads | Lead Tracker | Commodity Radar | Reports)"]
        AdminUI["Root Admin Portal Modal\n(Allowlist | Access Requests | Audit Log)"]
        State["State & Cache Layer\n(TanStack Query + Table + sessionStorage)"]
        Logger["Client Logger\n(__APP_LOGS__ Ring-Buffer)"]
        UI --> Views
        UI --> AdminUI
        Views --> State
        AdminUI --> State
        Views --> Logger
    end

    subgraph Edge["Global Edge Distribution"]
        CF["AWS CloudFront Global CDN\n(https://d3c4bsffw7tf7s.cloudfront.net)"]
    end

    subgraph Compute["Serverless Backend Services"]
        APIGW["Lambda Function URL\n(HTTPS Preflight & CORS Handlers)"]
        Lambda["AWS Lambda (Python 3.12 / x86_64)\n(FastAPI + Mangum Adapter)"]
        SecurityMW["Defense Perimeter\n(AntiBotMiddleware + SecurityHeaders)"]
        AuthModule["HMAC-SHA256 Auth\n(Single-Device Session Displacement)"]
        AccessCtrl["Access Control & CRM State\n(Aurora DSQL + Atomic JSON Fallback)"]
        DuckDB["DuckDB Analytical Engine\n(Columnar Execution + In-Memory HTTPFS)"]
        GenAI["Report Engine\n(Google GenAI + python-docx)"]
        TmpCache["Ephemeral /tmp NVMe Cache\n(Warm Latency: 2–5ms | 0 S3 GETs)"]
        
        APIGW --> SecurityMW --> Lambda
        Lambda --> AuthModule
        Lambda --> AccessCtrl
        Lambda --> DuckDB
        Lambda --> GenAI
        DuckDB <--> TmpCache
    end

    subgraph Storage["Cloud Storage, Database & Observability"]
        S3Web["AWS S3: Static Web Bundle\n(jfll-leadforge-frontend)"]
        S3Data["AWS S3: ZSTD Parquet Datasets\n(jfll-leadforge-data)"]
        DSQL["AWS Aurora DSQL\n(Sessions, Approach Logs, Lead Tracker, Hot Leads)"]
        CW["AWS CloudWatch\n(Structured JSON Telemetry)"]
    end

    Client -->|Static Assets (HTML/JS/CSS)| CF
    CF -->|Origin: Private OAC| S3Web
    Client -->|REST API Requests (Bearer Token)| CF
    CF -->|Path: /api/v1/*| APIGW
    AccessCtrl -->|IAM Auth / Psycopg| DSQL
    DuckDB -->|HTTPFS Parquet Stream (Cold Start)| S3Data
    Lambda -->|CloudWatchJSONFormatter| CW
```

---

## 💎 Core Prospecting Engines & Modules

### 1. 🛡️ Root Administration Portal & Access Pipeline
- **Public Self-Service Access Request:** Prospective users submit their work email, full name, and business reason directly from the login screen. Deduplication and authorized-user detection provide instant feedback.
- **Dock Notification Badge:** Administrators see an active amber counter on the bottom dock whenever pending requests arrive.
- **Three-Tier Administrative Modal:**
  - **Pending Requests:** Review applicant credentials with full context and assign functional roles (*Commercial*, *Operations*, *Sales*, *Tech Lead*, *Leadership*, *Admin*) upon approval.
  - **Active Allowlist:** Live directory of all authorized personnel with search, direct addition (`+ Add Personnel`), and access revocation.
  - **Audit History:** Full immutable record of all historical approvals, rejections, reviewer notes, and timestamps.
- **Root Admin Immunity & Self-Lockout Prevention:** Core administrators (`deepak@jfll.com`, `tyra.theknath@jfll.com`) are protected from accidental revocation, and admins cannot revoke their own active accounts.

### 2. 🎯 SOP Tier A / Tier B Lead Segmentation Engine
- **37,273 Scored Trade Records:** Automated scoring based on the JFLL Lead Generation SOP (Shipment frequency, freight control Incoterms, trade lane fit, commodity classification, mode suitability, volume trends, and recency).
- **Capacity Monitoring:** Real-time capacity tracker auditing Tier A lead quotas against the 150 leads/month commercial sales guideline.
- **Multi-Faceted Combinatorial Filtering:** Seamlessly combines status (`Tier A`, `Tier B`, `Parked`), score ranges, categories (e.g. *Perishables*), hub cities (e.g. *Mumbai*), and transport modes (*Air* / *Ocean*).
- **DSA Single-Pass Optimization:** Evaluates 14 filter criteria in a single $O(N)$ pass with $O(1)$ `Set` lookups, replacing 500,000+ intermediate array allocations.

### 3. 🏢 Apollo Commercial Freight Shippers (Accounts Directory)
- **690,881 Commercial Accounts:** Verified commercial cargo shippers requiring international Air, Ocean, Reefer, and Customs Clearance services.
- **50 Logistics Cargo Verticals:** Filter by Automotive, Chemicals, Pharmaceuticals, Fresh Produce, Electronics, Machinery, and Textiles.
- **Cross-Directory Pivot:** One-click **"Find Decision Makers"** button queries the People directory scoped to cargo buyers at that specific company.
- **Comprehensive Dossier Slide-Over:** Detailed firmographics, website and LinkedIn shortcuts, employee headcount tiers, annual revenue estimates, and technology stack tags.

### 4. 👥 Apollo Decision Makers (People Directory)
- **15.5M Contacts with 766k+ Dedicated Freight Specialists:** High-intent supply chain leads, import/export managers, logistics directors, VP of operations, and procurement heads across 686k companies.
- **Streamlined Role Filters:** Instant toggles for **Logistics Roles Only** (`is_logistics_role = true`) and **Decision Makers Only** (`is_decision_maker = true`).
- **Standardized Job Title Targeting:** Autocomplete multi-select across standard freight titles (*"Logistics Director"*, *"Supply Chain Manager"*, *"Head of Import & Export"*, *"Procurement Lead"*, etc.).
- **Deliverability & Outreach Readiness:** Confidence ratings with direct phone numbers and verified LinkedIn profiles.

### 5. 🌐 DataMyne International Trade Intelligence
- **Multi-Region Import/Export Accounts:** Cleaned and deduplicated trade records spanning **India**, **Brazil**, and **Turkey** (`datamyne_etl.py`, `brazil_datamyne_etl.py`, `turkey_datamyne_etl.py`).
- **Air & Ocean Segmentation:** Dedicated filters for transport mode (`Air`, `Ocean`, `Air & Ocean`).
- **Context-Aware Geographic Filtering:** Dynamic UI switches between regional trade corridors (`PER/AIR`, `GCR/Air`, `India-Brazil/Air`, `Brazil-India/Air`, `Brazil-India/Ocean`) and hubs.
- **Customs Shipment Metrics:** Track shipment frequencies, estimated cargo traded value (USD), and HS code categories.

### 6. 📊 JFLL Internal Customer Intelligence
- **Active & Inactive Enterprise Accounts:** Internal master customer directory with contact readiness scoring and relationship tracking.
- **Revenue-Based Filter Tiers:** Instant segmentation by historical 3-month business (₹1Cr+, ₹25L–₹1Cr, ₹5L–₹25L, ₹1L–₹5L, <₹1L).
- **Interactive Sorting:** Multi-column sorting across Company Name, 3-Month Revenue, Customer Group, Credit Status, Contact Person, and Sales Representative.
- **CWE-1236 Formula Injection Shielding:** Clean streaming RFC-4180 CSV export with formula injection sanitization.

### 7. 🔥 Hot Leads & Sales Approach Logging
- **Curated Regional Hot Leads (`HotLeadsView`):** Dedicated Delhi enterprise freight accounts view with Active/Inactive/All filtering, inline search, and CSV export (`hot_leads_db.py`).
- **Per-User Approach Logging (`approach_routes.py`):** Salespeople record outreach across DataMyne, JFLL Customers, and Hot Leads (`Contacted`, `Report Generated`, `Report Sent`, `In Progress`, `On Hold / No Response`, `Not Interested`), with per-user status isolation and full admin visibility across all reps.

### 8. 📋 Lead Status Tracker & External Company Logging
- **Pipeline & Table Tracking (`LeadStatusTrackerView`):** Assign leads to active sales reps (dynamically populated from app roles), filter by stage or rep, and inspect per-user activity logs (`lead_tracker_routes.py`, `lead_tracker_db.py`).
- **External Company Quick-Add (`QuickAddLeadModal`):** Salespeople can log approached companies not already in the application (`entity_type="custom"`), recording both the tracked lead and its initial approach log status in one step.

### 9. 📡 Commodity Radar & Executive Report Generator
- **Commodity Radar (`CommodityRadarView`):** Gateway hub and freight commodity intelligence view (`freightCommodities.ts`).
- **Report Generator (`ReportView`, `report_routes.py`):** Generates structured prospect intelligence reports powered by **Google GenAI** (`google-genai`) with downloadable **DOCX** export (`python-docx`).

---

## ⚡ Technical Stack & Specifications

| Layer | Component | Description |
| :--- | :--- | :--- |
| **Frontend Framework** | React 18.3 + Vite 6.1 | Modern single-page application with lightning-fast HMR and modular views |
| **Language & Typings** | TypeScript 5.7 | Strict type-safety, zero `any` slips, comprehensive interfaces |
| **UI & Styling** | Tailwind CSS 3.4 + Lucide React | Clean enterprise design tokens with dark-mode accents and responsive layout |
| **State & Virtualization** | TanStack Query 5 + Table 8 | Intelligent cache invalidation, background revalidation, and table virtualization |
| **Backend Framework** | Python 3.11+ / FastAPI 0.110+ | High-throughput asynchronous ASGI framework with automated OpenAPI docs |
| **Analytical Query Engine** | DuckDB 1.0+ + HTTPFS | Vectorized analytical queries reading S3 Parquet partitions in single passes |
| **Data Format** | Apache Parquet (Zstandard) | Columnar storage with dictionary encoding and statistics |
| **AI & Document Export** | Google GenAI + `python-docx` | Automated prospect report synthesis and Word document generation |
| **Security & Cryptography** | RFC 7519 HMAC-SHA256 | Constant-time `secrets.compare_digest` validation and single-device displacement |
| **Persistence** | AWS Aurora DSQL + Atomic JSON | Serverless PostgreSQL-compatible DSQL (`aurora-dsql-python-connector` + `psycopg`) with atomic local JSON fallback |
| **Cloud Hosting** | AWS S3 + CloudFront + Lambda | Serverless deployment with global edge CDN distribution |

---

## 📁 Repository Structure

```
Lead Sourcing Tool/
├── README.md                            # Complete system documentation (this file)
├── .gitignore                           # Git ignore specification
│
├── Frontend/                            # React 18 SPA application
│   ├── src/
│   │   ├── main.tsx                     # Application bootstrap & TanStack Query setup
│   │   ├── App.tsx                      # Root orchestrator & tab controller
│   │   ├── components/
│   │   │   ├── admin/                   # Root Administration Portal & Access Modals
│   │   │   │   ├── AdminPortalModal.tsx # 3-tab access control modal (Pending, Allowlist, History)
│   │   │   │   └── index.ts             # Barrel export
│   │   │   ├── approach/                # Approach logging & active conversion modals
│   │   │   ├── auth/                    # LoginPage component & Access Request self-service form
│   │   │   ├── commodities/             # Commodity Radar visualizations & hub views
│   │   │   ├── layout/                  # AppDock, TopHeader, AppLayout, SettingsModal
│   │   │   ├── views/                   # People, Companies, DataMyne, JFLL, Report views
│   │   │   ├── hotLeads/                # Hot Leads table, drawer, and controls
│   │   │   ├── tracker/                 # Lead Status Tracker, QuickAddLeadModal, AssignLeadModal
│   │   │   ├── tiers/                   # SOP Tier A/B breakdown cards, badges, and capacity widgets
│   │   │   ├── apollo/                  # Apollo tables, slide-over drawer, context banners
│   │   │   ├── datamyne/                # DataMyne tables, corridor filters, action bars
│   │   │   ├── jfll/                    # Customer master table, revenue filters, skeletons
│   │   │   └── ui/                      # Reusable badges, dialogs, toasts
│   │   ├── services/                    # Typed API services (admin, auth, approachLog, hotLeads, leadTracker, report, tier, etc.)
│   │   ├── types/                       # TypeScript interfaces (admin, approachLog, hotLeads, leadTracker, report, etc.)
│   │   ├── test/                        # Vitest suite (675 tests across 48 test files)
│   │   └── utils/                       # Shared formatters, parsers, and telemetry
│   └── package.json                     # Frontend dependencies and scripts
│
├── Backend/                             # FastAPI microservice, DuckDB & Aurora DSQL engine
│   ├── src/
│   │   ├── api/
│   │   │   ├── main.py                  # FastAPI bootstrap, CORS configuration, security middleware
│   │   │   ├── access_control.py        # Thread-safe access control engine with DSQL/JSON persistence
│   │   │   ├── admin_routes.py          # Administrative endpoints (allowlist, access requests, stats)
│   │   │   ├── approach_routes.py       # Sales approach logging & per-user status endpoints
│   │   │   ├── approach_models.py       # Pydantic schemas for approach logs
│   │   │   ├── auth.py                  # HMAC-SHA256 session token management & bot blocker
│   │   │   ├── dsql_client.py           # AWS Aurora DSQL IAM token & connection manager
│   │   │   ├── dsql_schema.py           # Aurora DSQL relational schema definitions
│   │   │   ├── hot_leads_db.py          # Hot Leads persistence & query helpers
│   │   │   ├── lead_tracker_routes.py   # Lead Status Tracker & custom external lead endpoints
│   │   │   ├── lead_tracker_db.py       # Lead tracker relational/JSON store
│   │   │   ├── lead_tracker_models.py   # Pydantic schemas for tracked leads
│   │   │   ├── report_routes.py         # AI report generation & DOCX export endpoints
│   │   │   ├── report_models.py         # Pydantic schemas for reports
│   │   │   ├── session_store.py         # Session persistence (DSQL / local JSON)
│   │   │   ├── tier_routes.py           # SOP Tier A/B lead query and distribution endpoints
│   │   │   ├── routes.py                # Paginated lead query endpoints & DuckDB execution
│   │   │   ├── config.py                # Typed settings (Pydantic)
│   │   │   ├── database.py              # DuckDB + S3 HTTPFS connection factory
│   │   │   ├── models.py                # Pydantic request and response schemas
│   │   │   └── logger.py                # Structured CloudWatch JSON logging middleware
│   │   ├── core/                        # Tier scoring business rules & SOP criteria
│   │   ├── etl/                         # Data ingestion pipelines (India, Brazil, Turkey, Apollo)
│   │   └── services/                    # Pure Python scoring engine
│   ├── tests/                           # Pytest suite (546 tests across 35 test modules)
│   └── requirements.txt                 # Backend Python dependencies
│
└── docs/                                # Technical governance, specs & customer domain references
    ├── architecture/
    │   ├── TECH_STACK.md                # Architectural decisions & library criteria
    │   └── parquet-duckdb-optimization-guide.md # Analytical Parquet tuning guide
    ├── reference/
    │   └── tier_segmentation_spec.md    # Official JFLL Lead Generation SOP Specification
    ├── phase_2_lead_application_specifications.md
    └── superpowers/                     # Design & implementation plans
```

---

## 🚀 Quickstart & Local Setup

### Prerequisites
- **Node.js**: `v18.0.0+` (Node 20 LTS recommended)
- **Python**: `v3.11+`
- **Package Managers**: `npm` and `pip` (or `uv`)

---

### 1. Backend Setup

```bash
# Navigate to the backend directory
cd Backend

# Create and activate Python virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Start the FastAPI server (Hot reload enabled)
PYTHONPATH=. uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload
```

- **Healthcheck:** `http://localhost:8000/health`
- **Interactive OpenAPI Documentation:** `http://localhost:8000/docs`

---

### 2. Frontend Setup

```bash
# Navigate to the frontend directory
cd Frontend

# Install dependencies
npm install

# Start the Vite development server
npm run dev
```

The application will launch at **`http://localhost:5173`**.

---

## 🔐 Authentication & Access Model

LeadForge enforces **passwordless work-email allowlist authentication**:

```mermaid
sequenceDiagram
    autonumber
    actor User as Employee / Applicant
    participant UI as React Frontend
    participant API as FastAPI Backend
    participant AC as Access Control Store
    actor Admin as Root Administrator (Deepak / Tyra)

    alt Registered Employee Login
        User->>UI: Enters work email (e.g. deepak@jfll.com)
        UI->>API: POST /api/v1/auth/login { email }
        API->>AC: Check get_email_status(email)
        AC-->>API: Active
        API-->>UI: Issues HMAC-SHA256 Bearer Token + Session ID
        UI-->>User: Instant dashboard access
    else Unregistered Applicant Access Request
        User->>UI: Selects "Request Access" tab (email + name + reason)
        UI->>API: POST /api/v1/auth/access-request
        API->>AC: Deduplicate & save pending request
        API-->>UI: Confirmation screen displayed
        AC->>Admin: Amber badge alert on Dock launcher
        Admin->>UI: Opens Admin Portal -> Reviews request
        Admin->>API: POST /api/v1/admin/access-requests/{id}/approve { role }
        API->>AC: Enrolls user in active allowlist
        API-->>Admin: Access granted notification
        User->>UI: Enters work email -> Signs in immediately
    end
```

---

## 🧪 Testing & Verification

Both test suites provide 100% regression and quality proof:

```bash
# Run Full Backend Pytest Suite (546 Tests across 35 Files)
cd Backend
.venv/bin/pytest -v

# Run Full Frontend Vitest Suite (675 Tests across 48 Files)
cd Frontend
npm test -- --run

# Run TypeScript Production Build
cd Frontend
npm run build
```

---

## 📜 License & Governance

**Proprietary and Confidential.**  
Copyright © 2026 **Jet Freight Logistics Limited (JFLL)**. All rights reserved.  
Unauthorized copying, reverse-engineering, or redistribution is strictly prohibited.
