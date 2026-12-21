"""Static seed data for Snehal Birje's Phase 2 Master_Leads_Sheet_Snehal_Updated.xlsx remarks.

Used by Lambda cold-start backfill so Production Aurora DSQL receives Snehal's
historical Phase 2 approach logs and Lead Tracker items idempotently without
needing Excel/DuckDB in the Lambda package.
"""

SNEHAL_SEED_USER_NAME = "Snehal Birje"
SNEHAL_SEED_USER_EMAIL = "snehal.birje@jfll.com"
SNEHAL_SEED_CREATED_AT = "2026-12-21T05:40:00+00:00"

SNEHAL_PHASE2_ENTRIES: tuple[dict[str, str], ...] = (
    {
        "entity_id": "dm-val-00228",
        "company_name": "MARUDHAR IMPEX",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] Sunil Sir - 9099699333 | connected via whatsapp | Contact: marudharimpex2015@gmail.com",
    },
    {
        "entity_id": "dm-val-00557",
        "company_name": "WESTCOAST PHARMACEUTICAL WORKS LIMITED",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] Yogesh trivedi - 98795-66675 | connected via whatsapp | Contact: info@westcoastin.com/export@westcoastin.com/ Kartik solanki",
    },
    {
        "entity_id": "dm-val-00900",
        "company_name": "CHHAJED FOODS PRIVATE LIMITED",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] 9099916591 | connected via whatsapp | Contact: export@lagajjar.com",
    },
    {
        "entity_id": "dm-val-00967",
        "company_name": "LA RENON HEALTHCARE PRIVATE LIMITED",
        "status": "On Hold",
        "action": "Called customer",
        "note": "[Phase 2 - Ahmedabad] 79-66161000 | +91-79-2683-1000 | Ringing",
    },
    {
        "entity_id": "dm-val-01625",
        "company_name": "OCTAVIUS PHARMA PRIVATE LIMITED",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] 79 40064093 | connected via whatsapp | Contact: sales@octaviuspharma.com",
    },
    {
        "entity_id": "dm-val-01682",
        "company_name": "SANJEEVANI BIO-TECH EXIM PRIVATE LIMITED",
        "status": "On Hold",
        "action": "Called customer",
        "note": "[Phase 2 - Ahmedabad] Not connected | Contact: Montu bhargava/ Dinesh kumar jain/ Hardik soham kakde",
    },
    {
        "entity_id": "dm-val-01769",
        "company_name": "CONICAL PHARMACEUTICALS",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] 099781 33445 | connected via whatsapp | Contact: info@conicalpharmaceuticals.com",
    },
    {
        "entity_id": "dm-val-02224",
        "company_name": "DR.GOYAL MEDICAL PRIVATE LIMITED",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] 917940037474 / 917940066868 | connected via whatsapp",
    },
    {
        "entity_id": "dm-val-02554",
        "company_name": "SWITZER LIFESCIENCE PVT. LTD.,",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] 98791 60525 | connected via whatsapp | Contact: info@switzerlifescience.com",
    },
    {
        "entity_id": "dm-val-02954",
        "company_name": "MEGH OVERSEAS PRIVATE LIMITED",
        "status": "Contacted",
        "action": "Sent WhatsApp",
        "note": "[Phase 2 - Ahmedabad] 098982 55500 | connected via whatsapp | Contact: Jigar bhavsar",
    },
    {
        "entity_id": "dm-val-02055",
        "company_name": "HINDUSTAN COCA-COLA BEVERAGES PRIVATE LIMITED",
        "status": "Not Interested",
        "action": "Called customer",
        "note": "[Phase 2 - Bangalore/Chennai/Delhi] They have nomination shipment | Contract basis shipment yearly",
    },
    {
        "entity_id": "dm-val-02555",
        "company_name": "NESTLE INDIA LIMITED",
        "status": "Not Interested",
        "action": "Called customer",
        "note": "[Phase 2 - Bangalore/Chennai/Delhi] They have nomination shipment | Contract basis shipment yearly",
    },
    {
        "entity_id": "dm-val-03773",
        "company_name": "MANKIND PHARMA LIMITED",
        "status": "Not Interested",
        "action": "Called customer",
        "note": "[Phase 2 - Bangalore/Chennai/Delhi] They have nomination shipment | Contract basis shipment yearly",
    },
    {
        "entity_id": "dm-val-00409",
        "company_name": "GIVAUDAN (INDIA) PRIVATE LIMITED",
        "status": "Contacted",
        "action": "Called customer",
        "note": "[Phase 2 - Bangalore/Chennai] 022 6662 5700 | Devanand sir looks from pune ranjangaon office",
    },
    {
        "entity_id": "dm-val-00619",
        "company_name": "AAVISHKAR ORAL STRIPS PRIVATE LIMITED",
        "status": "Contacted",
        "action": "Other",
        "note": "[Phase 2 - Hyderabad] Connected via linkedin | Contact: AV naresh babu/ Pavan Thakur",
    },
    {
        "entity_id": "dm-val-01035",
        "company_name": "K.V. NATURAL INGREDIENTS PRIVATE LIMITED",
        "status": "On Hold",
        "action": "Called customer",
        "note": "[Phase 2 - Hyderabad] Ringing | Contact: info@kvnaturals.com, sales@kvnaturals.com/91 40 2988 7441",
    },
    {
        "entity_id": "dm-val-00271",
        "company_name": "MACLEODS PHARMACEUTICALS LTD",
        "status": "In Progress",
        "action": "Follow-up scheduled",
        "note": "[Phase 2 - Mumbai] They said put mail on given mail id | Contact: export.logistics@macleodspharma.com",
    },
    {
        "entity_id": "dm-val-00326",
        "company_name": "R.S. ENTERPRISES",
        "status": "Converted to Active",
        "action": "Other",
        "note": "[Phase 2 - Mumbai] Onboarded",
    },
    {
        "entity_id": "dm-val-00607",
        "company_name": "ZEON HEALTH INDUSTRIES",
        "status": "On Hold",
        "action": "Called customer",
        "note": "[Phase 2 - Mumbai] No does not exist",
    },
    {
        "entity_id": "dm-val-00667",
        "company_name": "GLOBAL MERCHANTS",
        "status": "In Progress",
        "action": "Follow-up scheduled",
        "note": "[Phase 2 - Mumbai] Moiz Sir will share doc team number/ Moiz - 9892133631 | Contact: info@global-merchants.in",
    },
    {
        "entity_id": "dm-val-00811",
        "company_name": "C.B. SHAH & CO.",
        "status": "Not Interested",
        "action": "Called customer",
        "note": "[Phase 2 - Mumbai] They have contract basis shipments",
    },
    {
        "entity_id": "dm-val-00909",
        "company_name": "VKL SEASONING PRIVATE LIMITED",
        "status": "Contacted",
        "action": "Other",
        "note": "[Phase 2 - Mumbai] Abdul sathar/ Nizam najeeb/Emmanuel peious | Connected via linkedin | Contact: YENER GIDA VE ENDUSTRIYEL KIMYA SAN",
    },
    {
        "entity_id": "dm-val-01169",
        "company_name": "K PATEL PHYTO EXTRACTIONS PRIVATE LIMITED",
        "status": "On Hold",
        "action": "Called customer",
        "note": "[Phase 2 - Mumbai] Ringing",
    },
    {
        "entity_id": "dm-val-01261",
        "company_name": "MANE KANCOR INGREDIENTS PRIVATE LIMITED",
        "status": "Not Interested",
        "action": "Called customer",
        "note": "[Phase 2 - Mumbai] They have contract basis nomination shipments",
    },
)
