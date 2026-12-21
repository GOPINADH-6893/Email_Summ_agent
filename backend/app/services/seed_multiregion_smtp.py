from __future__ import annotations

import argparse
import io
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pandas as pd


def _xlsx_bytes(sheets: dict[str, list[dict[str, Any]]]) -> bytes:
    bio = io.BytesIO()
    with pd.ExcelWriter(bio, engine="openpyxl") as writer:
        for sheet_name, rows in sheets.items():
            pd.DataFrame(rows).to_excel(writer, sheet_name=sheet_name, index=False)
    return bio.getvalue()


def _eml(
    to_addr: str,
    sender_label: str,
    subject: str,
    msg_id: str,
    body: str,
    attachment_name: str,
    xlsx_data: bytes,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender_label
    msg["To"] = to_addr
    msg["Message-ID"] = msg_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    msg.add_attachment(
        xlsx_data,
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=attachment_name,
    )
    return msg


def build_multiregion_emails(recipient_email: str, sender_email: str) -> list[tuple[str, EmailMessage]]:
    """Build 15 realistic multi-region emails (Japan, India, EMEA, North America, LATAM) each with an Excel attachment."""

    # --- JAPAN (includes v1_DRAFT -> v2_FINAL supersession + HCP Excel) ---
    jp_draft_xlsx = _xlsx_bytes(
        {
            "Japan_Monthly_Sales": [
                {"Period": "2026-09", "City": "Tokyo", "Product": "CardioMax", "Sales Value (JPY)": 142000000, "Volume (Units)": 21000},
                {"Period": "2026-10", "City": "Tokyo", "Product": "CardioMax", "Sales Value (JPY)": 148000000, "Volume (Units)": 21900},
            ]
        }
    )
    jp_final_xlsx = _xlsx_bytes(
        {
            "Japan_Monthly_Sales": [
                {"Period": "2026-09", "City": "Tokyo", "Product": "CardioMax", "Sales Value (JPY)": 142000000, "Volume (Units)": 21000},
                {"Period": "2026-09", "City": "Osaka", "Product": "NeuroCare", "Sales Value (JPY)": 88000000, "Volume (Units)": 13200},
                {"Period": "2026-10", "City": "Tokyo", "Product": "CardioMax", "Sales Value (JPY)": 151500000, "Volume (Units)": 22400},
                {"Period": "2026-10", "City": "Osaka", "Product": "NeuroCare", "Sales Value (JPY)": 93200000, "Volume (Units)": 14050},
            ],
            "Japan_Inventory_DOH": [
                {"Period": "2026-09", "Distributor": "Suzuken", "Inventory Units": 18200, "Days on Hand (DOH)": 36},
                {"Period": "2026-10", "Distributor": "Suzuken", "Inventory Units": 19500, "Days on Hand (DOH)": 38},
            ],
        }
    )
    jp_hcp_xlsx = _xlsx_bytes(
        {
            "Japan_HCP_Engagement": [
                {"Period": "2026-09", "City": "Tokyo", "HCP_Engagements": 240, "PMDA_Workshops": 4, "Formulary_Adoption_Rate": 0.84},
                {"Period": "2026-10", "City": "Tokyo", "HCP_Engagements": 268, "PMDA_Workshops": 6, "Formulary_Adoption_Rate": 0.87},
                {"Period": "2026-09", "City": "Osaka", "HCP_Engagements": 165, "PMDA_Workshops": 3, "Formulary_Adoption_Rate": 0.79},
                {"Period": "2026-10", "City": "Osaka", "HCP_Engagements": 182, "PMDA_Workshops": 4, "Formulary_Adoption_Rate": 0.82},
            ]
        }
    )

    # --- INDIA (strong growth + low-inventory stockout alert < 15 DOH + HCP tracker) ---
    in_sales_xlsx = _xlsx_bytes(
        {
            "India_Monthly_Sales": [
                {"Period": "2026-09", "City": "Mumbai", "Product": "CardioMax", "Sales Value (INR)": 48000000, "Volume (Units)": 32000},
                {"Period": "2026-09", "City": "Delhi", "Product": "CardioMax", "Sales Value (INR)": 39000000, "Volume (Units)": 26000},
                {"Period": "2026-09", "City": "Bengaluru", "Product": "NeuroCare", "Sales Value (INR)": 31000000, "Volume (Units)": 19500},
                {"Period": "2026-10", "City": "Mumbai", "Product": "CardioMax", "Sales Value (INR)": 56500000, "Volume (Units)": 36800},
                {"Period": "2026-10", "City": "Delhi", "Product": "CardioMax", "Sales Value (INR)": 46200000, "Volume (Units)": 30100},
                {"Period": "2026-10", "City": "Bengaluru", "Product": "NeuroCare", "Sales Value (INR)": 36800000, "Volume (Units)": 22900},
            ]
        }
    )
    in_inv_xlsx = _xlsx_bytes(
        {
            "India_Inventory_DOH": [
                {"Period": "2026-09", "Distributor": "Apollo Wholesale Mumbai", "Inventory Units": 21000, "Days on Hand (DOH)": 28},
                {"Period": "2026-09", "Distributor": "MedPlus South Bengaluru", "Inventory Units": 14500, "Days on Hand (DOH)": 22},
                {"Period": "2026-10", "Distributor": "Apollo Wholesale Mumbai", "Inventory Units": 19200, "Days on Hand (DOH)": 24},
                {"Period": "2026-10", "Distributor": "MedPlus South Bengaluru", "Inventory Units": 8400, "Days on Hand (DOH)": 12},
            ]
        }
    )
    in_hcp_xlsx = _xlsx_bytes(
        {
            "India_HCP_Metrics": [
                {"Period": "2026-09", "City": "Mumbai", "HCP_Engagements": 310, "CME_Sessions": 14, "Prescriber_Active_Share": 0.62},
                {"Period": "2026-10", "City": "Mumbai", "HCP_Engagements": 355, "CME_Sessions": 18, "Prescriber_Active_Share": 0.68},
                {"Period": "2026-10", "City": "Bengaluru", "HCP_Engagements": 245, "CME_Sessions": 12, "Prescriber_Active_Share": 0.65},
            ]
        }
    )

    # --- EMEA (EUR tender softness in Germany/UK/France) ---
    emea_sales_xlsx = _xlsx_bytes(
        {
            "EMEA_Monthly_Sales": [
                {"Period": "2026-09", "Country": "Germany", "Product": "CardioMax", "Sales Value (EUR)": 2850000, "Volume (Units)": 19000},
                {"Period": "2026-09", "Country": "UK", "Product": "CardioMax", "Sales Value (EUR)": 2100000, "Volume (Units)": 14200},
                {"Period": "2026-09", "Country": "France", "Product": "NeuroCare", "Sales Value (EUR)": 1750000, "Volume (Units)": 11800},
                {"Period": "2026-10", "Country": "Germany", "Product": "CardioMax", "Sales Value (EUR)": 2640000, "Volume (Units)": 18100},
                {"Period": "2026-10", "Country": "UK", "Product": "CardioMax", "Sales Value (EUR)": 2080000, "Volume (Units)": 14050},
                {"Period": "2026-10", "Country": "France", "Product": "NeuroCare", "Sales Value (EUR)": 1700000, "Volume (Units)": 11500},
            ]
        }
    )
    emea_inv_xlsx = _xlsx_bytes(
        {
            "EMEA_Inventory_DOH": [
                {"Period": "2026-09", "Distributor": "Phoenix Pharma Germany", "Inventory Units": 28000, "Days on Hand (DOH)": 48},
                {"Period": "2026-10", "Distributor": "Phoenix Pharma Germany", "Inventory Units": 31500, "Days on Hand (DOH)": 54},
                {"Period": "2026-10", "Distributor": "Alliance Healthcare UK", "Inventory Units": 18900, "Days on Hand (DOH)": 41},
            ]
        }
    )
    emea_hcp_xlsx = _xlsx_bytes(
        {
            "EMEA_HCP_Insights": [
                {"Period": "2026-09", "Country": "Germany", "HCP_Engagements": 195, "Hospital_Listings": 42},
                {"Period": "2026-10", "Country": "Germany", "HCP_Engagements": 184, "Hospital_Listings": 42},
                {"Period": "2026-10", "Country": "UK", "HCP_Engagements": 172, "Hospital_Listings": 39},
            ]
        }
    )

    # --- NORTH AMERICA (USD formulary wins + steady inventory) ---
    na_sales_xlsx = _xlsx_bytes(
        {
            "NorthAmerica_Monthly_Sales": [
                {"Period": "2026-09", "Territory": "USA Northeast", "Product": "CardioMax", "Sales Value (USD)": 6400000, "Volume (Units)": 28400},
                {"Period": "2026-09", "Territory": "Canada", "Product": "NeuroCare", "Sales Value (USD)": 2100000, "Volume (Units)": 9800},
                {"Period": "2026-10", "Territory": "USA Northeast", "Product": "CardioMax", "Sales Value (USD)": 7050000, "Volume (Units)": 31200},
                {"Period": "2026-10", "Territory": "Canada", "Product": "NeuroCare", "Sales Value (USD)": 2280000, "Volume (Units)": 10600},
            ]
        }
    )
    na_inv_xlsx = _xlsx_bytes(
        {
            "NorthAmerica_Inventory_DOH": [
                {"Period": "2026-09", "Distributor": "McKesson Specialty USA", "Inventory Units": 26500, "Days on Hand (DOH)": 33},
                {"Period": "2026-10", "Distributor": "McKesson Specialty USA", "Inventory Units": 29100, "Days on Hand (DOH)": 34},
            ]
        }
    )
    na_hcp_xlsx = _xlsx_bytes(
        {
            "NorthAmerica_HCP_Access": [
                {"Period": "2026-09", "Territory": "USA Northeast", "HCP_Engagements": 420, "Prior_Auth_Approval_Rate": 0.81},
                {"Period": "2026-10", "Territory": "USA Northeast", "HCP_Engagements": 465, "Prior_Auth_Approval_Rate": 0.86},
            ]
        }
    )

    # --- LATAM (Brazil & Mexico growth + high distributor DOH > 60 alert) ---
    latam_sales_xlsx = _xlsx_bytes(
        {
            "LATAM_Monthly_Sales": [
                {"Period": "2026-09", "Country": "Brazil", "Product": "CardioMax", "Sales Value (USD)": 1950000, "Volume (Units)": 15200},
                {"Period": "2026-09", "Country": "Mexico", "Product": "NeuroCare", "Sales Value (USD)": 1250000, "Volume (Units)": 9900},
                {"Period": "2026-10", "Country": "Brazil", "Product": "CardioMax", "Sales Value (USD)": 2180000, "Volume (Units)": 16900},
                {"Period": "2026-10", "Country": "Mexico", "Product": "NeuroCare", "Sales Value (USD)": 1385000, "Volume (Units)": 10850},
            ]
        }
    )
    latam_inv_xlsx = _xlsx_bytes(
        {
            "LATAM_Inventory_DOH": [
                {"Period": "2026-09", "Distributor": "Sao Paulo Farma Brazil", "Inventory Units": 19500, "Days on Hand (DOH)": 49},
                {"Period": "2026-10", "Distributor": "Sao Paulo Farma Brazil", "Inventory Units": 27400, "Days on Hand (DOH)": 67},
            ]
        }
    )
    latam_hcp_xlsx = _xlsx_bytes(
        {
            "LATAM_HCP_Symposium": [
                {"Period": "2026-09", "Country": "Brazil", "HCP_Engagements": 150, "Speaker_Events": 5},
                {"Period": "2026-10", "Country": "Brazil", "HCP_Engagements": 178, "Speaker_Events": 8},
                {"Period": "2026-10", "Country": "Mexico", "HCP_Engagements": 134, "Speaker_Events": 6},
            ]
        }
    )

    items = [
        ("01_japan_sales_draft.eml", f"Kenji Sato <{sender_email}>", "[Japan Commercial] Oct 2026 Japan Sales Report - Preliminary Draft", "<multi-jp-01@test.local>", None, None,
         "Hi Team,\n\nSharing the preliminary draft Excel sheet for Japan October 2026 sales (Tokyo only) while Osaka numbers are reconciled.\n\nRegards,\nKenji Sato (Japan Commercial)",
         "Japan_Sales_Oct2026_v1_DRAFT.xlsx", jp_draft_xlsx),
        ("02_japan_sales_final.eml", f"Kenji Sato <{sender_email}>", "Re: [Japan Commercial] Oct 2026 Japan Sales & Inventory - Final Revised Numbers", "<multi-jp-02@test.local>", "<multi-jp-01@test.local>", "<multi-jp-01@test.local>",
         "Team,\n\nPlease ignore the previous draft workbook and use the attached final revised Japan October 2026 Sales & Inventory Excel workbook.\nJapan grew +6.39% MoM in JPY (230M -> 244.7M JPY) led by Tokyo CardioMax hospital adoption, with Suzuken inventory healthy at 38 DOH.\n\nRegards,\nKenji Sato",
         "Japan_Sales_Oct2026_v2_FINAL.xlsx", jp_final_xlsx),
        ("03_japan_hcp.eml", f"Dr. Haruka Tanaka <{sender_email}>", "[Japan Medical] Tokyo & Osaka HCP Engagement & PMDA Workshop Summary", "<multi-jp-03@test.local>", None, None,
         "Hi All,\n\nAttached is the Japan HCP Engagement Excel tracker for October 2026. Tokyo and Osaka cardiologists showed strong formulary adoption (87% in Tokyo) following our PMDA medical workshops.\n\nBest,\nDr. Haruka Tanaka",
         "Japan_HCP_Engagement_Oct2026.xlsx", jp_hcp_xlsx),

        ("04_india_sales.eml", f"Ananya Sharma <{sender_email}>", "[India Commercial] October 2026 India Sales Performance (Mumbai, Delhi, Bengaluru)", "<multi-in-01@test.local>", None, None,
         "Hi Team,\n\nIndia delivered +18.22% MoM revenue growth in October 2026 (INR 118.0M -> 139.5M) across Mumbai, Delhi, and Bengaluru driven by strong festive-season hospital demand and tier-1 clinic expansion.\nAttached is the India Monthly Sales Excel sheet.\n\nBest,\nAnanya Sharma (India Commercial Lead)",
         "India_Monthly_Performance_Oct2026.xlsx", in_sales_xlsx),
        ("05_india_inventory_risk.eml", f"Rohan Mehta <{sender_email}>", "[India Supply Chain] URGENT: Low Inventory Stockout Risk in Bengaluru", "<multi-in-02@test.local>", None, None,
         "Flagging an urgent supply chain risk in India: rapid NeuroCare prescription pull-through pushed MedPlus South Bengaluru down to 12 Days on Hand (stockout threshold < 15 DOH). Recommending expedited replenishment from Mumbai warehouse.\n\nRegards,\nRohan Mehta",
         "India_Inventory_Stockout_Alert_Oct2026.xlsx", in_inv_xlsx),
        ("06_india_hcp.eml", f"Dr. Vikram Rao <{sender_email}>", "[India Medical] Mumbai & Bengaluru Cardiology HCP CME Report", "<multi-in-03@test.local>", None, None,
         "Sharing the October 2026 India HCP engagement workbook. CME programs across Mumbai and Bengaluru drove 600 combined HCP interactions and lifted active prescriber share to 68%.\n\nThanks,\nDr. Vikram Rao",
         "India_HCP_Field_Tracker_Oct2026.xlsx", in_hcp_xlsx),

        ("07_emea_sales.eml", f"Lukas Weber <{sender_email}>", "[EMEA Commercial] October 2026 Europe (Germany, UK, France) Sales Review", "<multi-emea-01@test.local>", None, None,
         "Hello Leadership,\n\nAttached is the EMEA October 2026 sales workbook. Total EMEA revenue dipped -4.18% MoM (EUR 6.70M -> 6.42M), primarily due to delayed hospital procurement tenders in Germany.\n\nBest,\nLukas Weber (EMEA Regional Director)",
         "EMEA_Sales_Value_Volume_Oct2026.xlsx", emea_sales_xlsx),
        ("08_emea_inventory.eml", f"Claire Dubois <{sender_email}>", "[EMEA Supply Chain] Germany & UK Distributor Inventory Position", "<multi-emea-02@test.local>", None, None,
         "Adding EMEA channel inventory update: Phoenix Pharma Germany edged up to 54 Days on Hand as German hospital tender awards slipped into November, while UK Alliance Healthcare remains balanced at 41 DOH.\n\nClaire Dubois",
         "EMEA_Channel_Inventory_Oct2026.xlsx", emea_inv_xlsx),
        ("09_emea_hcp.eml", f"Dr. Hannah Wright <{sender_email}>", "[EMEA Medical] UK & Germany HCP Engagement & Hospital Listings", "<multi-emea-03@test.local>", None, None,
         "Attached is the EMEA HCP insights workbook for October 2026. UK NHS trust cardiologists requested streamlined outpatient onboarding guides.\n\nRegards,\nDr. Hannah Wright",
         "EMEA_HCP_Insights_Oct2026.xlsx", emea_hcp_xlsx),

        ("10_na_sales.eml", f"Michael Brooks <{sender_email}>", "[North America] October 2026 USA & Canada Sales Acceleration", "<multi-na-01@test.local>", None, None,
         "Team,\n\nNorth America posted +9.76% MoM growth in October 2026 (USD 8.50M -> 9.33M) following major payer formulary wins in the USA Northeast and steady NeuroCare expansion in Canada.\n\nBest,\nMichael Brooks",
         "NorthAmerica_Sales_Oct2026.xlsx", na_sales_xlsx),
        ("11_na_inventory.eml", f"Sarah Jenkins <{sender_email}>", "[North America] McKesson USA Specialty Inventory Report", "<multi-na-02@test.local>", None, None,
         "Attached is the October 2026 North America inventory workbook. McKesson Specialty USA holds 29,100 units at a healthy 34 Days on Hand.\n\nSarah Jenkins",
         "NorthAmerica_Inventory_Oct2026.xlsx", na_inv_xlsx),
        ("12_na_hcp.eml", f"Dr. Kevin Patel <{sender_email}>", "[North America Medical] USA HCP Access & Prior Authorization Improvements", "<multi-na-03@test.local>", None, None,
         "Sharing October 2026 North America HCP engagement metrics: USA Northeast prior-authorization approval rates improved from 81% to 86% after digital hub rollout.\n\nDr. Kevin Patel",
         "NorthAmerica_HCP_Access_Oct2026.xlsx", na_hcp_xlsx),

        ("13_latam_sales.eml", f"Camila Silva <{sender_email}>", "[LATAM Commercial] Brazil & Mexico October 2026 Performance", "<multi-latam-01@test.local>", None, None,
         "Hi All,\n\nLATAM delivered +11.41% MoM USD growth in October 2026 (USD 3.20M -> 3.565M) led by Brazil private hospital demand and Mexico NeuroCare volume.\n\nBest,\nCamila Silva",
         "LATAM_Sales_Performance_Oct2026.xlsx", latam_sales_xlsx),
        ("14_latam_inventory.eml", f"Mateo Hernandez <{sender_email}>", "[LATAM Supply Chain] Brazil Distributor High Inventory Warning (67 DOH)", "<multi-latam-02@test.local>", None, None,
         "Alert for LATAM meeting: Sao Paulo Farma Brazil built pre-import buffer stock ahead of customs changes, lifting inventory to 67 Days on Hand (>60 DOH threshold). Recommend slowing November sell-in shipments.\n\nMateo Hernandez",
         "LATAM_Distributor_Inventory_Oct2026.xlsx", latam_inv_xlsx),
        ("15_latam_hcp.eml", f"Dr. Sofia Costa <{sender_email}>", "[LATAM Medical] Brazil & Mexico Cardiologist Symposium Feedback", "<multi-latam-03@test.local>", None, None,
         "Attached is the LATAM HCP symposium workbook for October 2026. 14 speaker events across Brazil and Mexico drove 312 physician engagements.\n\nDr. Sofia Costa",
         "LATAM_HCP_Symposium_Oct2026.xlsx", latam_hcp_xlsx),
    ]

    return [
        (
            fname,
            _eml(
                to_addr=recipient_email,
                sender_label=sender_lbl,
                subject=subj,
                msg_id=mid,
                body=body,
                attachment_name=att_name,
                xlsx_data=att_bytes,
                in_reply_to=irt,
                references=refs,
            ),
        )
        for fname, sender_lbl, subj, mid, irt, refs, body, att_name, att_bytes in items
    ]


def export_multiregion_pack(target_dir: Path, recipient_email: str) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    msgs = build_multiregion_emails(recipient_email=recipient_email, sender_email=recipient_email)
    out: list[Path] = []
    for fname, msg in msgs:
        p = target_dir / fname
        p.write_bytes(msg.as_bytes())
        out.append(p)
    return out


def send_multiregion_via_smtp(email_addr: str, app_password: str, delay_sec: float = 0.8) -> int:
    msgs = build_multiregion_emails(recipient_email=email_addr, sender_email=email_addr)
    context = ssl.create_default_context()
    sent = 0
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
        server.login(email_addr, app_password.replace(" ", ""))
        for fname, msg in msgs:
            server.send_message(msg)
            sent += 1
            print(f"[{sent}/{len(msgs)}] Sent {fname}: {msg['Subject']}")
            time.sleep(delay_sec)
    return sent


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export or SMTP-seed 15 multi-region emails with Excel attachments.")
    parser.add_argument("--email", default="bunnyyaga1999@gmail.com")
    parser.add_argument("--send", action="store_true", help="Send via smtp.gmail.com (requires --app-password or GMAIL_APP_PASSWORD)")
    parser.add_argument("--app-password", default=os.getenv("GMAIL_APP_PASSWORD", ""))
    args = parser.parse_args()

    out_dir = Path(__file__).resolve().parents[3] / "sample_data" / "multiregion_pack_15"
    paths = export_multiregion_pack(out_dir, args.email)
    print(f"Exported {len(paths)} multi-region .eml files to {out_dir}")

    if args.send:
        if not args.app_password:
            raise SystemExit("Provide --app-password or set GMAIL_APP_PASSWORD in backend/.env to send via Gmail SMTP.")
        count = send_multiregion_via_smtp(args.email, args.app_password)
        print(f"Successfully sent {count} multi-region emails to {args.email}.")
