#!/usr/bin/env python3
"""
JSON to Excel Converter

Converts a JSON file containing customer data into a structured Excel (.xlsx)
file with two sheets:
  - Companies: company information
  - Contacts: contact details extracted from CustContacts

Usage:
    python json_to_excel.py <input.json> [output.xlsx]
"""

import argparse
import json
import logging
import sys

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

COMPANY_HEADERS = [
    "Nom d'Entreprise/Company Name",
    "Statut/Status",
    "Epicor ID Client/Epicor Customer ID (Integrated with Epicor)",
    "Type d'entreprise/Company Type",
    "Secteur D'activité/Activity Sector",
    "Adresse/Adress (Rue / Street)",
    "Ville/City",
    "Postal / Zip Code",
    "Province / State",
    "Localisation/Location (Pays / Country)",
    "Site Web/Website",
    "Profile LinkedIn/LinkedIn Profile (Should be page)",
    "Téléphone/Phone Number",
    "Loyauté Norbec/Norbec's Loyalty",
    "Utilisation PMI/IMP usage (Only for architects and consultants)",
    "Opportunité de croissance/Growth Potential",
    "Directeur de Vente / Sales Director",
    "Representant/Rep",
    "Agents/Agent",
]

CONTACT_HEADERS = [
    "Full name",
    "email",
    "job title",
    "cellphone number",
    "linkedin Profile",
    "Company",
    "Jira Account",
]

# Maps JSON keys to their target Company header index (0-based)
COMPANY_FIELD_MAP = {
    "Name": 0,            # Nom d'Entreprise/Company Name
    "CustID": 2,          # Epicor ID Client
    "DescBil_c": 3,       # Type d'entreprise/Company Type
    "Adresse": 5,         # Adresse/Adress
    "City": 6,            # Ville/City
    "Localisation": 9,    # Localisation/Location
    "CustURL": 10,        # Site Web/Website
    "Telephone": 12,      # Téléphone/Phone Number
    "Rep": 17,            # Representant/Rep
}

# Fields that get merged (unique values joined) when duplicate CustIDs exist
MERGE_FIELDS = {"DescBil_c", "Rep"}

# Maps CustContacts JSON keys to their target Contact header index (0-based)
CONTACT_FIELD_MAP = {
    "Name": 0,            # Full name
    "EMailAddress": 1,    # email
    "PhoneNum": 3,        # cellphone number
}


def style_header_row(ws, headers):
    """Apply styling to the header row of a worksheet."""
    header_font = Font(bold=True, size=11)
    header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    header_alignment = Alignment(horizontal="center", wrap_text=True)

    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment


def build_company_row(record):
    """Build a row list for the Companies sheet from a JSON record."""
    row = [""] * len(COMPANY_HEADERS)
    for json_key, col_idx in COMPANY_FIELD_MAP.items():
        value = record.get(json_key, "")
        row[col_idx] = str(value) if value is not None else ""
    return row


def parse_contacts(record):
    """Parse CustContacts from a record and return a list of contact rows."""
    contacts_raw = record.get("CustContacts", "")
    company_name = record.get("Name", "")

    if not contacts_raw:
        return []

    # CustContacts is a JSON string that needs to be parsed
    if isinstance(contacts_raw, str):
        try:
            contacts = json.loads(contacts_raw)
        except json.JSONDecodeError:
            logger.warning(
                "Failed to parse CustContacts for company '%s', skipping contacts.",
                company_name,
            )
            return []
    elif isinstance(contacts_raw, list):
        contacts = contacts_raw
    else:
        return []

    rows = []
    for contact in contacts:
        row = [""] * len(CONTACT_HEADERS)
        for json_key, col_idx in CONTACT_FIELD_MAP.items():
            value = contact.get(json_key, "")
            row[col_idx] = str(value) if value is not None else ""
        # Link contact to its parent company
        row[5] = str(company_name)
        rows.append(row)

    return rows


def merge_records(records):
    """Merge multiple JSON records that share the same CustID.

    - For MERGE_FIELDS (DescBil_c, Rep): collect unique values, joined with ' | '
    - For CustContacts: combine all contacts, deduplicated by email
    - For all other fields: keep the first non-empty value
    """
    if len(records) == 1:
        return records[0]

    merged = {}
    merge_collectors = {field: [] for field in MERGE_FIELDS}
    all_contacts = []
    seen_contact_emails = set()

    for record in records:
        # Collect merge-field values
        for field in MERGE_FIELDS:
            val = str(record.get(field, "")).strip()
            if val:
                merge_collectors[field].append(val)

        # Collect contacts, deduplicate by email
        for contact_row in parse_contacts(record):
            email = contact_row[1]  # email is at index 1
            key = email.lower().strip() if email else None
            if key and key in seen_contact_emails:
                continue
            if key:
                seen_contact_emails.add(key)
            all_contacts.append(contact_row)

        # For every other key, keep first non-empty value
        for key, value in record.items():
            if key in MERGE_FIELDS or key == "CustContacts":
                continue
            if key not in merged or not str(merged[key]).strip():
                merged[key] = value

    # Write back merged values
    for field in MERGE_FIELDS:
        unique = list(dict.fromkeys(merge_collectors[field]))  # preserve order
        merged[field] = " | ".join(unique)

    return merged, all_contacts


def convert(input_path, output_path):
    """Read the JSON file and produce the Excel workbook."""
    logger.info("Reading JSON file: %s", input_path)
    with open(input_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        data = [data]

    if not isinstance(data, list):
        logger.error("Expected a JSON array or object, got %s", type(data).__name__)
        sys.exit(1)

    logger.info("Loaded %d records from JSON.", len(data))

    # --- Group records by CustID (primary key) ---
    groups = {}
    for record in data:
        cust_id = str(record.get("CustID", "")).strip()
        groups.setdefault(cust_id, []).append(record)

    duplicates = sum(1 for recs in groups.values() if len(recs) > 1)
    logger.info(
        "Found %d unique CustIDs (%d with duplicates that will be merged).",
        len(groups),
        duplicates,
    )

    wb = Workbook()

    # --- Companies sheet ---
    ws_companies = wb.active
    ws_companies.title = "Companies"
    style_header_row(ws_companies, COMPANY_HEADERS)

    # --- Contacts sheet ---
    ws_contacts = wb.create_sheet(title="Contacts")
    style_header_row(ws_contacts, CONTACT_HEADERS)

    company_count = 0
    contact_count = 0

    for cust_id, records in groups.items():
        if len(records) == 1:
            record = records[0]
            company_row = build_company_row(record)
            contact_rows = parse_contacts(record)
        else:
            record, contact_rows = merge_records(records)
            company_row = build_company_row(record)

        ws_companies.append(company_row)
        company_count += 1

        for crow in contact_rows:
            ws_contacts.append(crow)
            contact_count += 1

    # Auto-adjust column widths for readability
    for ws in [ws_companies, ws_contacts]:
        for col in ws.columns:
            max_length = 0
            col_letter = col[0].column_letter
            for cell in col:
                if cell.value:
                    max_length = max(max_length, len(str(cell.value)))
            ws.column_dimensions[col_letter].width = min(max_length + 4, 50)

    wb.save(output_path)
    logger.info(
        "Excel file saved: %s (%d companies, %d contacts)",
        output_path,
        company_count,
        contact_count,
    )


def main():
    parser = argparse.ArgumentParser(
        description="Convert customer JSON data to a structured Excel file."
    )
    parser.add_argument("input", help="Path to the input JSON file")
    parser.add_argument(
        "output",
        nargs="?",
        default="customers.xlsx",
        help="Path to the output Excel file (default: customers.xlsx)",
    )
    args = parser.parse_args()

    convert(args.input, args.output)


if __name__ == "__main__":
    main()
