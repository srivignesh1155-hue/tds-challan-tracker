"""TDS deductors: the second half of the Client Master.

One record per TAN in Data/tds_clients.json:
  {TAN: {name, pan, traces_user, traces_password, it_user, it_password, active}}
A PAN may hold several TANs, so TAN is the key and PAN links to the Income Tax client list.
Passwords are stored here only: never sent to the page or written into a download.
"""
import io
import os
import re

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

import clients
from store import DATA_DIR, LOCK, read_json, write_json

FILE = os.path.join(DATA_DIR, "tds_clients.json")
TAN_RE = re.compile(r"[A-Z]{4}\d{5}[A-Z]")
FIELDS = ("name", "pan", "traces_user", "traces_password", "it_user", "it_password")
SECRETS = ("traces_password", "it_password")
REMOVED = []  # (tan, record), newest last; kept while the suite runs, for Undo


def load():
    with LOCK:
        return read_json(FILE, {})


def _check(tan, pan):
    if not TAN_RE.fullmatch(tan):
        raise ValueError("TAN must look like ABCD12345E")
    if pan and not clients.PAN_RE.fullmatch(pan):
        raise ValueError("PAN must look like ABCDE1234F")


def _merge(old, new):
    """Blank values keep what is saved."""
    merged = dict(old or {**{f: "" for f in FIELDS}, "active": True})
    merged.update({f: v for f, v in new.items() if v != ""})
    if old and merged["it_password"] != old["it_password"]:
        merged["status"] = ""  # a new password has not been tried yet
    return merged


def logins():
    """Deductors in the shape the challan screens use. The portal user id is the TAN itself,
    the password is the Income Tax TDS one."""
    return {tan: {"name": r["name"], "password": r["it_password"], "holder": r["pan"],
                  "status": r.get("status", ""), "last_run": r.get("last_run", ""),
                  "active": r["active"], "advance": r.get("advance", False)}
            for tan, r in load().items()}


def set_fields(tans, **fields):
    with LOCK:
        data = load()
        for tan in tans:
            if tan in data:
                data[tan].update(fields)
        write_json(FILE, data)


# ---- page actions -------------------------------------------------------------
def listing(_):
    linked = clients.load()
    rows = []
    for tan, r in load().items():
        rows.append({"tan": tan, "name": r["name"], "pan": r["pan"], "active": r["active"],
                     "traces_user": r["traces_user"], "it_user": r["it_user"],
                     "has_traces": bool(r["traces_password"]), "has_it": bool(r["it_password"]),
                     "linked": linked.get(r["pan"], {}).get("name", "")})
    rows.sort(key=lambda r: r["name"].lower())
    return {"rows": rows, "removed": REMOVED[-1][1]["name"] if REMOVED else "", "removed_count": len(REMOVED)}


def save(body):
    value = {f: str(body.get(f) or "") for f in FIELDS}
    for f in FIELDS:
        if f not in SECRETS:
            value[f] = value[f].strip()
    tan = str(body.get("tan") or "").strip().upper()
    value["pan"] = value["pan"].upper()
    _check(tan, value["pan"])
    with LOCK:
        data = load()
        if body.get("new"):
            if tan in data:
                raise ValueError(f"{tan} is already in the list")
            if not value["name"]:
                raise ValueError("Name is required")
        record = _merge(data.get(tan), value)
        if not body.get("new"):
            record["pan"] = value["pan"]  # on the edit form an emptied PAN is meant
        record["active"] = bool(body.get("active", True))
        data[tan] = record
        write_json(FILE, data)


def set_active(body):
    with LOCK:
        data = load()
        for tan in body.get("tans") or []:
            if tan in data:
                data[tan]["active"] = bool(body.get("active"))
        write_json(FILE, data)


def remove(body):
    with LOCK:
        data = load()
        record = data.pop(body.get("tan"), None)
        if record is None:
            raise ValueError("Unknown TAN")
        write_json(FILE, data)
        REMOVED.append((body["tan"], record))


def undo(_):
    with LOCK:
        if not REMOVED:
            raise ValueError("Nothing to undo")
        tan, record = REMOVED.pop()
        data = load()
        data.setdefault(tan, record)
        write_json(FILE, data)


# ---- Excel --------------------------------------------------------------------
def _key(value):
    return re.sub(r"[^a-z]", "", str(value or "").lower())


def _columns(rows):
    """Find the heading row and which column is which.

    The layout has two heading rows: "TRACES" and "Income Tax TDS Login" over a
    User Id / Password pair each, above S.No, Name, PAN, TAN NO, User Id, Password, ...
    """
    for h, row in enumerate(rows[:10]):
        keys = [_key(v) for v in row]
        tan = next((i for i, k in enumerate(keys) if k in ("tan", "tanno", "tannumber")), None)
        if tan is None:
            continue
        cols = {"tan": tan}
        for name, wanted in (("name", ("name",)), ("pan", ("pan", "panno", "pannumber"))):
            found = next((i for i, k in enumerate(keys) if k in wanted), None)
            if found is not None:
                cols[name] = found
        users = [i for i, k in enumerate(keys) if k in ("userid", "user", "username")]
        passwords = [i for i, k in enumerate(keys) if k == "password"]
        above = [_key(v) for v in rows[h - 1]] if h else []
        starts = {group: i for i, k in enumerate(above) for group in ("traces", "incometax") if k.startswith(group)}
        for slot, found in (("user", users), ("password", passwords)):
            if len(starts) == 2:
                for i in found:  # belongs to the closest group heading at or before it
                    before = [(start, group) for group, start in starts.items() if start <= i]
                    if before:
                        cols[("traces_" if max(before)[1] == "traces" else "it_") + slot] = i
            else:  # no group headings: TRACES comes first, as in the sample
                for prefix, i in zip(("traces_", "it_"), found):
                    cols[prefix + slot] = i
        if "name" not in cols:
            raise ValueError("The heading row needs a Name column.")
        return h, cols
    raise ValueError("No heading row with a TAN column was found. Use the TDS sample Excel.")


def import_excel(body):
    path = str(body.get("path") or "").strip().strip('"')
    if not os.path.isfile(path):
        raise ValueError("Excel file not found.")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(wb.active.iter_rows(values_only=True))
    finally:
        wb.close()
    head, cols = _columns(rows)
    counts = {"added": 0, "updated": 0, "unchanged": 0}
    problems = []
    with LOCK:
        data = load()
        for number, row in enumerate(rows[head + 1:], head + 2):
            cell = {f: "" if i >= len(row) or row[i] is None else str(row[i]) for f, i in cols.items()}
            value = {f: cell.get(f, "") if f in SECRETS else cell.get(f, "").strip() for f in FIELDS}
            tan = cell.get("tan", "").strip().upper()
            value["pan"] = value["pan"].upper()
            if not tan and not any(value.values()):
                continue  # empty row
            if not TAN_RE.fullmatch(tan):
                problems.append(f"Row {number}: TAN is missing or not like ABCD12345E - skipped")
                continue
            if value["pan"] and not clients.PAN_RE.fullmatch(value["pan"]):
                problems.append(f"Row {number}: PAN is not like ABCDE1234F - imported without it")
                value["pan"] = ""
            old = data.get(tan)
            if old is None and not value["name"]:
                problems.append(f"Row {number}: no name - skipped")
                continue
            record = _merge(old, value)
            counts["added" if old is None else "unchanged" if record == old else "updated"] += 1
            data[tan] = record
        write_json(FILE, data)
    return {**counts, "problems": problems}


def workbook(records):
    """Workbook in the two-heading layout; password columns are always left blank."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TDS Clients"
    thin = Side(style="thin", color="000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    heads = ["S.No", "Name", "PAN", "TAN NO", "User Id", "Password", "User Id", "Password"]
    for col, (title, width) in enumerate(zip(heads, (8, 38, 15, 15, 18, 20, 18, 20)), 1):
        c = ws.cell(2, col, title)
        c.fill, c.font, c.border = PatternFill("solid", fgColor="1F4E78"), Font(bold=True, color="FFFFFF"), box
        c.alignment = Alignment(horizontal="center")
        ws.column_dimensions[c.column_letter].width = width
    for first, last, title in ((5, 6, "TRACES"), (7, 8, "Income Tax TDS Login")):
        ws.merge_cells(start_row=1, start_column=first, end_row=1, end_column=last)
        c = ws.cell(1, first, title)
        c.fill, c.font = PatternFill("solid", fgColor="548235"), Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center")
    for r, (tan, rec) in enumerate(records, 3):
        for col, value in enumerate([r - 2, rec["name"], rec["pan"], tan, rec["traces_user"], "", rec["it_user"], ""], 1):
            c = ws.cell(r, col, value)
            if isinstance(value, str):
                c.data_type = "s"  # text must never run as a formula
    for r in range(3, max(len(records), 300) + 3):
        for col in (6, 8):  # keep passwords such as 0012 exactly as typed
            ws.cell(r, col).number_format = "@"
    ws.freeze_panes = "C3"
    ws.auto_filter.ref = f"A2:H{max(len(records) + 2, 2)}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def current():
    return workbook(sorted(load().items(), key=lambda kv: kv[1]["name"].lower()))


FILES = {"/download/tds-sample.xlsx": ("TDS_client_sample.xlsx", lambda: workbook([])),
         "/download/tds-list.xlsx": ("TDS_client_list_for_update.xlsx", current)}

GETS = {"/api/tds": listing}
POSTS = {"/api/tds/save": save, "/api/tds/active": set_active, "/api/tds/remove": remove,
         "/api/tds/undo": undo, "/api/tds/import": import_excel}
