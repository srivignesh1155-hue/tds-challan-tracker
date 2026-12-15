"""Excel and PDF downloads. PDF is printed by the same Chrome used for the portal."""
import base64
import html
import io
import os
import pathlib
import tempfile
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import portal
from report import BUCKETS, LABELS, QUARTERS, period_checked

NUM = r"[>=10000000]##\,##\,##\,##0;[>=100000]##\,##\,##0;##,##0"
HEAD = PatternFill("solid", fgColor="AE1800")
SUB = PatternFill("solid", fgColor="EAE7E7")
TOTAL = PatternFill("solid", fgColor="FFE1DA")
EDGE = Side(style="thin", color="D7D3D3")
BOX = Border(left=EDGE, right=EDGE, top=EDGE, bottom=EDGE)


def rupees(n):
    """12345678 -> 1,23,45,678"""
    whole = f"{abs(round(n))}"
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    text = f"{head},{tail}" if head else tail
    return "-" + text if n < 0 else text


def when(iso):
    return datetime.fromisoformat(iso).strftime("%d-%b-%Y %H:%M") if iso else ""


# A "table" is {title, headers, amounts, rows}. amounts = positions of money columns,
# each row is (style, values) where style is "", "sub" (party total) or "total".

def challan_table(rows):
    return {
        "title": "Challans",
        "headers": ["Party", "PAN", "CIN", "Bank Ref No", "Return Year", "Financial Year",
                    "Type of Payment", "Instalment", "Payment Date", "Amount"],
        "amounts": [9],
        "rows": [("", [r["name"], r["pan"], r["cin"], r["brn"], r["year_label"], r["fy"], r["type"],
                       LABELS.get(r["instalment"], ""), when(r["paid_at"]), r["amount"]]) for r in rows],
    }


def _buckets(cells):
    """The outside-year column appears only when something is in it."""
    return [b for b in BUCKETS if b != "other_date" or any(c[b] for c in cells)]


def summary_tables(data):
    cells = [y for p in data["parties"] for y in p["years"]]
    buckets = _buckets(cells)
    keys = buckets + ["advance", "self", "other", "total"]
    money = [LABELS[b] for b in buckets] + ["Total Advance", "Self-Assessment", "Other Tax", "Total Paid"]

    party_rows = []
    for party in data["parties"]:
        for c in party["years"]:
            party_rows.append(("", [c["name"], c["pan"], c["fy"], c["returns"]] + [c[k] for k in keys]))
        party_rows.append(("sub", [party["name"] + " - Total", party["pan"], "", ""]
                           + [party["total"][k] for k in keys]))
    party_rows.append(("total", ["GRAND TOTAL", "", "", ""] + [data["grand"][k] for k in keys]))

    year_rows = [("", [y["fy"], y["parties"]] + [y[k] for k in keys]) for y in data["years"]]
    year_rows.append(("total", ["TOTAL", ""] + [data["grand"][k] for k in keys]))

    return [
        {"title": "Party Summary", "headers": ["Party", "PAN", "Financial Year", "Return Year"] + money,
         "amounts": list(range(4, 4 + len(keys))), "rows": party_rows},
        {"title": "Year-wise Total", "headers": ["Financial Year", "Parties"] + money,
         "amounts": list(range(2, 2 + len(keys))), "rows": year_rows},
    ]


def quarter_tables(data):
    """Party-wise and year-wise TDS by quarter."""
    keys = ["q1", "q2", "q3", "q4", "total"]
    money = [LABELS[k] + f" ({window})" for k, _, window in QUARTERS] + ["Total Paid"]

    party_rows = []
    for party in data["parties"]:
        for c in party["years"]:
            party_rows.append(("", [c["name"], c["pan"], c["fy"], c["returns"]] + [c[k] for k in keys]))
        party_rows.append(("sub", [party["name"] + " - Total", party["pan"], "", ""]
                           + [party["total"][k] for k in keys]))
    party_rows.append(("total", ["GRAND TOTAL", "", "", ""] + [data["grand"][k] for k in keys]))

    year_rows = [("", [y["fy"], y["parties"]] + [y[k] for k in keys]) for y in data["years"]]
    year_rows.append(("total", ["TOTAL", ""] + [data["grand"][k] for k in keys]))

    return [
        {"title": "Quarterly Summary", "headers": ["Party", "PAN", "Financial Year", "Return Year"] + money,
         "amounts": list(range(4, 4 + len(keys))), "rows": party_rows},
        {"title": "Year-wise Total", "headers": ["Financial Year", "Parties"] + money,
         "amounts": list(range(2, 2 + len(keys))), "rows": year_rows},
    ]


def register_table(lines, fy):
    buckets = _buckets(lines)
    rows = []
    for r in lines:
        remark = "Not fetched yet" if not r["checked_at"] else "" if r["total"] else "UP"
        paid = [r[b] or ("UP" if period_checked(fy, b, r["checked_at"]) else 0) for b in buckets]
        total = r["total"] or ("UP" if r["checked_at"] else 0)
        rows.append(("", [r["name"], r["pan"], "Active" if r["active"] else "Inactive"]
                     + paid + [total, when(r["fetched_at"]), remark]))
    end = 3 + len(buckets) + 1
    rows.append(("total", ["TOTAL", "", ""] + [sum(r[b] for r in lines) for b in buckets]
                 + [sum(r["total"] for r in lines), "", ""]))
    return {
        "title": f"Advance Tax {fy}",
        "headers": ["Party", "PAN", "List"] + [LABELS[b] for b in buckets]
                   + ["Total Advance", "Fetched On", "Remark"],
        "amounts": list(range(3, end)), "rows": rows,
    }


def client_table(clients):
    rows = sorted(clients.items(), key=lambda kv: kv[1]["name"].lower())
    return {
        "title": "Client List",  # passwords are never written to a download
        "headers": ["Party", "PAN", "List", "Advance Tax List", "Login Status", "Last Run"],
        "amounts": [],
        "rows": [("", [c["name"], pan, "Active" if c.get("active", True) else "Inactive",
                       "Yes" if c.get("advance") else "", c["status"] or "Not tried", when(c["last_run"])]) for pan, c in rows],
    }


def to_excel(tables):
    wb = Workbook()
    wb.remove(wb.active)
    for t in tables:
        ws = wb.create_sheet(t["title"][:31])
        width = len(t["headers"])
        head_row, first = 2, 3
        last = first + len(t["rows"]) - 1
        for col, title in enumerate(t["headers"], 1):
            c = ws.cell(head_row, col, title)
            c.fill, c.font, c.border = HEAD, Font(bold=True, color="FFFFFF"), BOX
            c.alignment = Alignment(vertical="center", wrap_text=True)

        start = first  # first row of the party being totalled
        for i, (style, values) in enumerate(t["rows"], first):
            for col, value in enumerate(values, 1):
                letter = get_column_letter(col)
                money = col - 1 in t["amounts"]
                if money and style == "sub":
                    value = f"=SUBTOTAL(9,{letter}{start}:{letter}{i - 1})"
                elif money and style == "total":
                    value = f"=SUBTOTAL(9,{letter}{first}:{letter}{i - 1})"  # skips nested subtotals
                c = ws.cell(i, col, value)
                if isinstance(value, str) and not (money and style):
                    c.data_type = "s"  # text from outside must never run as a formula
                c.border = BOX
                if money:
                    c.number_format = NUM
                if value == "UP":
                    c.font = Font(bold=True, color="9B0F1D")
                if style:
                    c.font, c.fill = Font(bold=True), SUB if style == "sub" else TOTAL
            if style == "sub":
                start = i + 1

        # Subtotal line above the headings: follows whatever is filtered in Excel
        if t["amounts"] and t["rows"]:
            ws.cell(1, 1, "SUBTOTAL (filtered rows)").font = Font(bold=True)
            for col in t["amounts"]:
                letter = get_column_letter(col + 1)
                c = ws.cell(1, col + 1, f"=SUBTOTAL(9,{letter}{first}:{letter}{last})")
                c.number_format, c.font, c.fill = NUM, Font(bold=True), TOTAL

        ws.freeze_panes = ws.cell(first, 2)
        filter_last = last - 1 if t["rows"] and t["rows"][-1][0] == "total" else last
        ws.auto_filter.ref = f"A{head_row}:{get_column_letter(width)}{max(filter_last, head_row)}"
        for col in range(1, width + 1):
            longest = max([len(str(t["headers"][col - 1]))]
                          + [len(str(v[col - 1])) for _, v in t["rows"]])
            ws.column_dimensions[get_column_letter(col)].width = min(max(longest + 2, 13), 38)
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = f"{head_row}:{head_row}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_html(tables, title, note):
    e = html.escape
    parts = [f"""<!DOCTYPE html><meta charset="utf-8"><style>
body{{font:9px "Segoe UI",Arial,sans-serif;color:#201e1d;margin:0}}
h1{{font-size:16px;margin:0;color:#ae1800}} h2{{font-size:12px;margin:14px 0 4px}} p{{margin:2px 0 6px;color:#605d5d}}
table{{border-collapse:collapse;width:100%}} th,td{{border:1px solid #d7d3d3;padding:3px 4px;text-align:left}}
thead{{display:table-header-group}} tr{{break-inside:avoid}}
th{{background:#ae1800;color:#fff}} td.n,th.n{{text-align:right;white-space:nowrap}}
tr.sub td{{background:#eae7e7;font-weight:600}} tr.total td{{background:#ffe1da;font-weight:700}} .up{{color:#9b0f1d;font-weight:700}}
</style><h1>{e(title)}</h1><p>{e(note)} &nbsp;|&nbsp; Amounts in ₹ &nbsp;|&nbsp; Prepared {datetime.now():%d-%b-%Y %H:%M}</p>"""]
    for t in tables:
        cls = [' class="n"' if i in t["amounts"] else "" for i in range(len(t["headers"]))]
        parts.append(f"<h2>{e(t['title'])}</h2><table><thead><tr>"
                     + "".join(f"<th{cls[i]}>{e(h)}</th>" for i, h in enumerate(t["headers"]))
                     + "</tr></thead><tbody>")
        for style, values in t["rows"]:
            cells = (rupees(v) if i in t["amounts"] and not isinstance(v, str) else '<span class="up">UP</span>' if v == "UP" else e(str(v))
                     for i, v in enumerate(values))
            parts.append(f'<tr class="{style}">'
                         + "".join(f"<td{cls[i]}>{c}</td>" for i, c in enumerate(cells)) + "</tr>")
        parts.append("</tbody></table>")
    return "".join(parts)


def to_pdf(tables, title, note):
    fd, path = tempfile.mkstemp(suffix=".html")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(to_html(tables, title, note))
    driver = None
    try:
        driver = portal.make_driver(headless=True)
        driver.get(pathlib.Path(path).as_uri())
        pdf = driver.execute_cdp_cmd("Page.printToPDF", {
            "landscape": True, "printBackground": True,
            "paperWidth": 8.27, "paperHeight": 11.69,  # A4
            "marginTop": 0.4, "marginBottom": 0.5, "marginLeft": 0.3, "marginRight": 0.3,
            "displayHeaderFooter": True, "headerTemplate": "<span></span>",
            "footerTemplate": '<div style="font-size:8px;width:100%;text-align:center">Page '
                              '<span class="pageNumber"></span> of <span class="totalPages"></span></div>',
        })
        return base64.b64decode(pdf["data"])
    finally:
        if driver:
            driver.quit()
        os.remove(path)  # it holds client data
