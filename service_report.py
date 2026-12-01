"""WIPOTEC Service Report (SR): form config, report numbers, PDF template and routes.

A WIPOTEC version of the customer service acknowledgment the team used to receive from
Mettler-Toledo (CSA): customer, the work done today (picked from a list), devices and the
service performed on each, parts used (looked up in Spare Part On Hand), photos, remarks
and both signatures. All fixed wording lives here; the form loads it via /sr-config.

Report numbers are automatic for now (SR-YYYYMMDD-NNN, counted per PC and day); the
format can be changed in next_report_no() once the company numbering is decided.
"""
import json
import logging
import re
import threading
import traceback
from datetime import datetime
from pathlib import Path
from typing import List

import weasyprint
from fastapi import APIRouter, Response
from fastapi.responses import FileResponse, JSONResponse
from jinja2 import Template
from pydantic import BaseModel

from assets import LOGO_TOP_URI, LOGO_HEADER_URI, safe_filename_part, content_disposition

router = APIRouter()
logger = logging.getLogger("sr")
BASE_DIR = Path(__file__).resolve().parent
SR_HTML_PATH = BASE_DIR / "service_report.html"
COUNTER_FILE = BASE_DIR / "service_report_counter.json"   # git-ignored, per PC
_lock = threading.Lock()

# ------------------------------------------------------------
# Form configuration (single source of truth)
# ------------------------------------------------------------
COMPANY = {
    "name": "Wipotec Singapore Pte Ltd.",
    "lines": ["German Centre for Industry & Trade", "25 International Business Park",
              "#03-29 German Centre", "609916 Singapore"],
    "phone": "+65 690 803 58",
    "email": "info.sg@wipotec.com",
    "web": "www.wipotec.com",
}
WORK_TYPES = [
    "Preventive Maintenance", "Repair / Breakdown", "Installation", "Commissioning",
    "Performance Verification", "Calibration", "Radiation Safety Check", "Inspection / Check-up",
    "Software Update", "Relocation", "Training", "Other",
]
JOB_STATUS = ["Job Completed", "Job Incomplete", "Follow-up Required"]
DEVICE_STATUS = ["Service Completed", "Work In Progress", "Not Completed", "Work Not Started"]
CUSTOMER_FIELDS = [
    ("customer_no", "Customer No."), ("company", "Company"), ("address", "Address"),
    ("city", "City"), ("zip", "Zip / Postal"), ("province", "State / Province"),
    ("country", "Country"), ("contact", "Contact"), ("phone", "Phone"), ("email", "Email"),
    ("language", "Language"),
]


class Photo(BaseModel):
    image: str = ""
    comment: str = ""


class Device(BaseModel):
    serial: str = ""
    model: str = ""
    asset_no: str = ""
    location: str = ""
    service: str = ""
    status: str = ""
    remark: str = ""


class Part(BaseModel):
    part_no: str = ""
    description: str = ""
    qty: str = ""
    device_sn: str = ""
    cust_owned: bool = False


class SRData(BaseModel):
    report_no: str = ""
    order_no: str = ""
    po_no: str = ""
    customer: dict = {}
    service_date: str = ""
    start_time: str = ""
    end_time: str = ""
    job_status: str = ""
    work_types: List[str] = []
    work_other: str = ""
    description: str = ""
    tech_remarks: str = ""
    devices: List[Device] = []
    parts: List[Part] = []
    photos: List[Photo] = []
    additional_notes: str = ""
    tech_name: str = ""
    tech_signature: str = ""
    tech_datetime: str = ""
    cust_name: str = ""
    cust_signature: str = ""
    cust_datetime: str = ""


# ------------------------------------------------------------
# Report numbers
# ------------------------------------------------------------
NO_RE = re.compile(r"^SR-(\d{8})-(\d{3,})$")


def _read_counter():
    try:
        return json.loads(COUNTER_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def next_report_no(day: str = None) -> str:
    """Next free automatic number for today on this PC: SR-YYYYMMDD-NNN."""
    day = day or datetime.now().strftime("%Y%m%d")
    c = _read_counter()
    n = int(c.get(day, 0)) + 1
    return f"SR-{day}-{n:03d}"


def _mark_used(report_no: str):
    m = NO_RE.match((report_no or "").strip())
    if not m:
        return
    day, n = m.group(1), int(m.group(2))
    with _lock:
        c = _read_counter()
        if n > int(c.get(day, 0)):
            c = {k: v for k, v in c.items() if k >= day}   # keep only today onwards
            c[day] = n
            COUNTER_FILE.write_text(json.dumps(c), encoding="utf-8")


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------
def _dt(v: str) -> str:
    """'2026-12-01T09:00' -> '01/12/2026 09:00' (dates as the team writes them)."""
    v = (v or "").strip()
    for fmt, out in (("%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M"), ("%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"), ("%Y-%m-%d", "%d/%m/%Y")):
        try:
            return datetime.strptime(v, fmt).strftime(out)
        except ValueError:
            pass
    return v


def _hours(start: str, end: str) -> str:
    try:
        a = datetime.strptime(start, "%Y-%m-%dT%H:%M")
        b = datetime.strptime(end, "%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return ""
    mins = int((b - a).total_seconds() // 60)
    if mins <= 0:
        return ""
    return f"{mins // 60} h {mins % 60:02d} min"


def _status_cls(s: str) -> str:
    s = (s or "").lower()
    if "completed" in s and "not" not in s:
        return "ok"
    if "not" in s or "incomplete" in s:
        return "bad"
    return "warn"


def parts_lookup():
    """[{p, d}] from Spare Part On Hand (reference + parts added there)."""
    try:
        import spare_part
        with spare_part._lock:
            st = spare_part._load()
        return [{"p": r["p"], "d": r.get("d", "")} for r in spare_part._ref_map(st).values()]
    except Exception as e:
        logger.warning(f"Spare part lookup unavailable: {e}")
        return []


# ------------------------------------------------------------
# PDF template
# ------------------------------------------------------------
SR_TEMPLATE = """
<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<style>
  @page {
    size: A4; margin: 20mm 12mm 16mm 12mm;
    @top-left { content: "Service Report No.: {{ no_css }}"; font-family: Arial, sans-serif; font-size: 8pt; color: #333; vertical-align: bottom; padding-bottom: 5px; }
    @top-right { content: url('{{ logo_top }}'); vertical-align: bottom; padding-bottom: 5px; }
    @bottom-left { content: "WIPOTEC Service Report  ·  {{ company_css }}"; font-family: Arial, sans-serif; font-size: 7pt; color: #777; }
    @bottom-right { content: "Page " counter(page) " of " counter(pages); font-family: Arial, sans-serif; font-size: 8pt; color: #555; }
  }
  @page:first { margin-top: 12mm; @top-left { content: ""; } @top-right { content: ""; } }
  * { box-sizing: border-box; }
  body { font-family: Arial, 'Sarabun', sans-serif; color: #1a1a1a; font-size: 8.5pt; line-height: 1.3; margin: 0; }
  .head { width: 100%; border-collapse: collapse; }
  .head td { vertical-align: top; }
  .co { font-size: 7.5pt; color: #333; line-height: 1.35; }
  .co b { font-size: 8.5pt; color: #1a1a1a; }
  .logo { text-align: right; }
  .logo img { width: 165px; }
  .title { margin: 8mm 0 1mm; font-size: 21pt; font-weight: normal; color: #4d4d4d; }
  .title .sl, .title b { color: #009aa3; }
  .title b { font-weight: bold; }
  .meta { width: 100%; border-collapse: collapse; margin: 0 0 4mm; border-top: 3px solid #009aa3; }
  .meta td { padding: 4px 6px; font-size: 8.5pt; border-bottom: 1px solid #d6e6e6; }
  .meta td.k { font-weight: bold; width: 16%; color: #333; }
  .sec { margin: 5mm 0 2mm; font-size: 11pt; color: #4d4d4d; border-bottom: 1.5px solid #1a1a1a; padding-bottom: 1.5mm; page-break-after: avoid; break-after: avoid; }
  .sec b { color: #009aa3; }
  .kv { width: 100%; border-collapse: collapse; }
  .kv td { padding: 3px 6px; vertical-align: top; }
  .kv td.k { width: 17%; font-weight: bold; color: #333; }
  .kv td.v { width: 33%; border-bottom: 1px solid #d0d0d0; }
  .chips span { display: inline-block; border: 1px solid #009aa3; color: #006b70; background: #e6f5f6; border-radius: 9px; padding: 1px 8px; margin: 0 4px 3px 0; font-size: 8pt; }
  .pill { display: inline-block; border-radius: 9px; padding: 1px 9px; font-weight: bold; font-size: 8pt; }
  .pill.ok { background: #dff3e6; color: #1b6b38; } .pill.bad { background: #fbe3e6; color: #a02334; } .pill.warn { background: #fff1d6; color: #8a5a00; }
  .text { white-space: pre-wrap; padding: 3px 6px; min-height: 8mm; }
  table.grid { width: 100%; border-collapse: collapse; page-break-inside: auto; }
  table.grid th { background: #009aa3; color: #fff; text-align: left; padding: 4px 5px; font-size: 8pt; }
  table.grid td { border-bottom: 1px solid #d6e6e6; padding: 4px 5px; vertical-align: top; font-size: 8pt; }
  table.grid tr { page-break-inside: avoid; break-inside: avoid; }
  .none { color: #888; font-style: italic; padding: 3px 6px; }
  .photos { width: 100%; border-collapse: collapse; }
  .photos td { width: 50%; vertical-align: top; padding: 3px; page-break-inside: avoid; break-inside: avoid; }
  .photos img { width: 100%; max-height: 72mm; object-fit: contain; border: 1px solid #ddd; }
  .photos .c { font-size: 7.5pt; color: #444; margin-top: 2px; }
  .sig { width: 100%; border-collapse: collapse; margin-top: 2mm; page-break-inside: avoid; break-inside: avoid; }
  .sig td { width: 50%; vertical-align: bottom; padding: 4px 8px; }
  .sig .box { height: 24mm; border-bottom: 1px solid #1a1a1a; text-align: center; }
  .sig .box img { max-height: 23mm; max-width: 100%; }
  .sig .who { font-weight: bold; margin-top: 3px; }
  .sig .lbl { font-size: 7.5pt; color: #666; }
</style></head><body>

<table class="head"><tr>
  <td class="co"><b>{{ company.name }}</b><br>{% for l in company.lines %}{{ l }}<br>{% endfor %}T {{ company.phone }} · {{ company.email }}</td>
  <td class="logo"><img src="{{ logo_header }}"></td>
</tr></table>

<div class="title"><span class="sl">/</span><b>Service</b> Report</div>
<table class="meta"><tr>
  <td class="k">Report No.</td><td>{{ d.report_no }}</td>
  <td class="k">Order No.</td><td>{{ d.order_no }}</td>
  <td class="k">PO No.</td><td>{{ d.po_no }}</td>
</tr></table>

<div class="sec"><b>Customer</b></div>
<table class="kv">
  <tr><td class="k">Customer No.</td><td class="v">{{ c.customer_no }}</td><td class="k">Contact</td><td class="v">{{ c.contact }}</td></tr>
  <tr><td class="k">Company</td><td class="v">{{ c.company }}</td><td class="k">Phone</td><td class="v">{{ c.phone }}</td></tr>
  <tr><td class="k">Address</td><td class="v">{{ c.address }}</td><td class="k">Email</td><td class="v">{{ c.email }}</td></tr>
  <tr><td class="k">City</td><td class="v">{{ c.city }}</td><td class="k">Language</td><td class="v">{{ c.language }}</td></tr>
  <tr><td class="k">Zip / Postal</td><td class="v">{{ c.zip }}</td><td class="k">State / Province</td><td class="v">{{ c.province }}</td></tr>
  <tr><td class="k">Country</td><td class="v">{{ c.country }}</td><td class="k"></td><td></td></tr>
</table>

<div class="sec"><b>Service</b> Details {% if d.job_status %}<span class="pill {{ job_cls }}" style="float:right">{{ d.job_status }}</span>{% endif %}</div>
<table class="kv">
  <tr><td class="k">Service Date</td><td class="v">{{ service_date }}</td><td class="k">Working Time</td><td class="v">{{ hours }}</td></tr>
  <tr><td class="k">Start</td><td class="v">{{ start }}</td><td class="k">End</td><td class="v">{{ end }}</td></tr>
  <tr><td class="k">Work Today</td><td colspan="3" class="chips">{% for w in work %}<span>{{ w }}</span>{% else %}–{% endfor %}</td></tr>
</table>
<div class="sec" style="font-size:9.5pt"><b>Description</b> of Work</div>
<div class="text">{{ d.description or '–' }}</div>
{% if d.tech_remarks %}<div class="sec" style="font-size:9.5pt"><b>Technician</b> Remarks</div>
<div class="text">{{ d.tech_remarks }}</div>{% endif %}

<div class="sec"><b>Devices</b> and Services</div>
{% if devices %}
<table class="grid"><thead><tr><th style="width:13%">Serial No.</th><th style="width:20%">Model</th><th style="width:12%">Asset No.</th><th style="width:14%">Location</th><th style="width:15%">Service</th><th style="width:12%">Status</th><th>Remarks</th></tr></thead><tbody>
{% for x in devices %}<tr><td><b>{{ x.serial }}</b></td><td>{{ x.model }}</td><td>{{ x.asset_no }}</td><td>{{ x.location }}</td><td>{{ x.service }}</td><td>{% if x.status %}<span class="pill {{ x.cls }}">{{ x.status }}</span>{% endif %}</td><td>{{ x.remark }}</td></tr>{% endfor %}
</tbody></table>
{% else %}<div class="none">No devices listed.</div>{% endif %}

<div class="sec"><b>Parts</b> Used</div>
{% if parts %}
<table class="grid"><thead><tr><th style="width:15%">Part No.</th><th>Description</th><th style="width:7%">Qty</th><th style="width:17%">Serial No. of Device</th><th style="width:11%">Cust. Owned</th></tr></thead><tbody>
{% for p in parts %}<tr><td><b>{{ p.part_no }}</b></td><td>{{ p.description }}</td><td>{{ p.qty }}</td><td>{{ p.device_sn }}</td><td>{{ 'Yes' if p.cust_owned else 'No' }}</td></tr>{% endfor %}
</tbody></table>
{% else %}<div class="none">No parts used.</div>{% endif %}

{% if photos %}<div class="sec"><b>Photos</b></div>
<table class="photos">{% for row in photos %}<tr>{% for ph in row %}<td><img src="{{ ph.image }}">{% if ph.comment %}<div class="c">{{ ph.comment }}</div>{% endif %}</td>{% endfor %}{% if row|length == 1 %}<td></td>{% endif %}</tr>{% endfor %}</table>{% endif %}

{% if d.additional_notes %}<div class="sec"><b>Additional</b> Notes</div>
<div class="text">{{ d.additional_notes }}</div>{% endif %}

<div class="sec"><b>Acknowledgment</b></div>
<table class="sig"><tr>
  <td><div class="box">{% if d.tech_signature %}<img src="{{ d.tech_signature }}">{% endif %}</div>
      <div class="who">{{ d.tech_name }}</div><div class="lbl">Service Technician · {{ tech_dt }}</div></td>
  <td><div class="box">{% if d.cust_signature %}<img src="{{ d.cust_signature }}">{% endif %}</div>
      <div class="who">{{ d.cust_name }}</div><div class="lbl">Customer Contact · {{ cust_dt }}</div></td>
</tr></table>
</body></html>
"""


def _css_str(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace('"', '\\"')


def _build_sr_pdf(data: SRData) -> bytes:
    work = [w for w in data.work_types if w and w != "Other"]
    if "Other" in data.work_types:
        work.append(f"Other: {data.work_other}".rstrip(": ") if data.work_other.strip() else "Other")
    devices = [dict(x.dict(), cls=_status_cls(x.status)) for x in data.devices
               if any((x.serial, x.model, x.asset_no, x.service, x.remark))]
    parts = [p for p in data.parts if (p.part_no or p.description).strip()]
    photos = [p for p in data.photos if p.image.startswith("data:image/")]
    html = Template(SR_TEMPLATE).render(
        d=data, c={k: (data.customer or {}).get(k, "") for k, _ in CUSTOMER_FIELDS},
        company=COMPANY, company_css=_css_str(COMPANY["name"]), no_css=_css_str(data.report_no),
        logo_top=LOGO_TOP_URI, logo_header=LOGO_HEADER_URI,
        service_date=_dt(data.service_date), start=_dt(data.start_time), end=_dt(data.end_time),
        hours=_hours(data.start_time, data.end_time), job_cls=_status_cls(data.job_status),
        work=work, devices=devices, parts=parts,
        photos=[photos[i:i + 2] for i in range(0, len(photos), 2)],
        tech_dt=_dt(data.tech_datetime), cust_dt=_dt(data.cust_datetime),
    )
    return weasyprint.HTML(string=html, base_url=str(BASE_DIR)).write_pdf()


def sr_filename(data: SRData) -> str:
    """Company_DD_MM_YYYY_SR_<report no>.pdf - the same pattern the old CSA files used."""
    company = safe_filename_part((data.customer or {}).get("company"), "Customer")
    try:
        day = datetime.strptime(data.service_date, "%Y-%m-%d").strftime("%d_%m_%Y")
    except ValueError:
        day = datetime.now().strftime("%d_%m_%Y")
    no = safe_filename_part(data.report_no, "report")
    return f"{company}_{day}_{no}.pdf" if no.upper().startswith("SR") else f"{company}_{day}_SR_{no}.pdf"


# ------------------------------------------------------------
# Routes
# ------------------------------------------------------------
@router.get("/service-report.html")
def serve_sr_html():
    return FileResponse(SR_HTML_PATH)


@router.get("/sr-config")
def sr_config():
    return {
        "company": COMPANY,
        "work_types": WORK_TYPES,
        "job_status": JOB_STATUS,
        "device_status": DEVICE_STATUS,
        "customer_fields": [{"key": k, "label": l} for k, l in CUSTOMER_FIELDS],
        "next_no": next_report_no(),
    }


@router.get("/sr-parts")
def sr_parts():
    return parts_lookup()


@router.post("/generate-sr-pdf")
def generate_sr_pdf(data: SRData):
    try:
        logger.info(f"Generate SR PDF requested for report_no={data.report_no!r}")
        pdf = _build_sr_pdf(data)
        _mark_used(data.report_no)
        logger.info(f"SR PDF generated for report_no={data.report_no!r} ({len(pdf)} bytes)")
    except Exception as e:
        logger.error(f"SR PDF generation failed: {e}\n{traceback.format_exc()}")
        return JSONResponse(status_code=500, content={"detail": f"PDF generation failed: {type(e).__name__}: {e}"})
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": content_disposition(sr_filename(data))})
