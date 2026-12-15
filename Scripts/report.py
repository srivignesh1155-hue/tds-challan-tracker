"""Advance tax instalments, party-wise summaries and the lists behind the downloads.

The screen and the Excel / PDF files all take their numbers from here.
"""
from datetime import date

# key, short label, payment window
INSTALMENTS = [
    ("i1", "1st Instalment", "1 Apr - 15 Jun"),
    ("i2", "2nd Instalment", "16 Jun - 15 Sep"),
    ("i3", "3rd Instalment", "16 Sep - 15 Dec"),
    ("i4", "4th Instalment", "16 Dec - 15 Mar"),
    ("final", "Final Payment", "16 Mar - 31 Mar"),
]
OUTSIDE = ("other_date", "Advance (outside year)", "")
QUARTERS = [("q1", "Q1", "Apr - Jun"), ("q2", "Q2", "Jul - Sep"), ("q3", "Q3", "Oct - Dec"), ("q4", "Q4", "Jan - Mar")]
LABELS = {key: label for key, label, _ in INSTALMENTS + [OUTSIDE] + QUARTERS}
BUCKETS = [key for key, _, _ in INSTALMENTS] + ["other_date"]


def category(payment_type):
    text = payment_type.lower()
    if "advance" in text:
        return "advance"
    if "self" in text:
        return "self"
    return "other"


def instalment(paid, fy_start):
    """Which advance tax window a payment date falls in, for the year starting 1 April."""
    ends = [("i1", date(fy_start, 6, 15)), ("i2", date(fy_start, 9, 15)),
            ("i3", date(fy_start, 12, 15)), ("i4", date(fy_start + 1, 3, 15)),
            ("final", date(fy_start + 1, 3, 31))]
    if paid is None or paid < date(fy_start, 4, 1):
        return "other_date"
    return next((key for key, end in ends if paid <= end), "other_date")


def period_checked(fy, key, fetched_at):
    """True when the data was fetched after this window opened, so a blank means nothing was paid."""
    y = int(fy[:4])
    opens = {"i1": date(y, 4, 1), "i2": date(y, 6, 16), "i3": date(y, 9, 16),
             "i4": date(y, 12, 16), "final": date(y + 1, 3, 16)}
    return bool(fetched_at) and key in opens and date.fromisoformat(fetched_at[:10]) >= opens[key]


def quarter(paid_at, fy):
    """TDS quarter of a payment, by its date. March TDS paid after the year ends stays in Q4."""
    if not paid_at or not fy:
        return ""
    paid, start = date.fromisoformat(paid_at[:10]), int(fy[:4])
    if paid > date(start + 1, 3, 31):
        return "q4"
    if paid < date(start, 4, 1):
        return "q1"
    return f"q{(paid.month - 4) % 12 // 3 + 1}"


def fy_label(start):
    return f"{start}-{(start + 1) % 100:02d}"


def current_fy(today=None):
    today = today or date.today()
    return fy_label(today.year if today.month >= 4 else today.year - 1)


def act_for_fy(fy):
    """Financial year 2026-27 onwards is paid under the 2025 Act."""
    return "2025" if int(fy[:4]) >= 2026 else "1961"


def enrich(row, pan, name, act):
    """Add financial year, category and instalment to a saved challan."""
    paid = date.fromisoformat(row["paid_at"][:10]) if row["paid_at"] else None
    head = row["year"][:4]
    if head.isdigit():
        # 1961 Act shows the Assessment Year, which is one year after the money year
        start = int(head) - (1 if act == "1961" else 0)
    elif paid:
        start = paid.year if paid.month >= 4 else paid.year - 1
    else:
        start = 0
    kind = category(row["type"])
    return {
        **row, "pan": pan, "name": name, "act": act,
        "key": f"{act}|{pan}|{row['cin']}",
        "fy": fy_label(start) if start else "",
        "year_label": f"{'AY' if act == '1961' else 'TY'} {row['year']}",
        "category": kind,
        "instalment": instalment(paid, start) if kind == "advance" and start else "",
    }


def all_rows(clients, challans):
    rows = []
    for pan, acts in challans.items():
        if pan not in clients:  # removed client: data kept on disk, not shown
            continue
        name = clients[pan]["name"]
        for act, block in acts.items():
            rows += [enrich(r, pan, name, act) for r in block["rows"]]
    return sorted(rows, key=lambda r: r["paid_at"], reverse=True)


def summary(rows, pan="", fy="", buckets=BUCKETS):
    """Party-wise, year-wise totals with party, year and grand totals.
    buckets are the periods a row's "instalment" can name: instalments, or quarters for TDS."""
    amounts = list(buckets) + ["advance", "self", "other", "total"]

    def _add(target, source):
        for k in amounts:
            target[k] += source[k]

    def _blank(**extra):
        return {**extra, **{k: 0 for k in amounts}}

    cells = {}
    for r in rows:
        if (pan and r["pan"] != pan) or (fy and r["fy"] != fy):
            continue
        cell = cells.setdefault((r["name"].lower(), r["pan"], r["fy"]),
                                _blank(pan=r["pan"], name=r["name"], fy=r["fy"], returns=set()))
        cell["returns"].add(r["year_label"])
        cell[r["category"]] += r["amount"]
        cell["total"] += r["amount"]
        if r["instalment"]:
            cell[r["instalment"]] += r["amount"]

    parties, years, grand = {}, {}, _blank()
    for (_, p, year), cell in sorted(cells.items()):
        cell["returns"] = ", ".join(sorted(cell["returns"]))
        party = parties.setdefault(p, {"pan": p, "name": cell["name"], "years": [], "total": _blank()})
        party["years"].append(cell)
        _add(party["total"], cell)
        _add(years.setdefault(year, _blank(fy=year, parties=0)), cell)
        years[year]["parties"] += 1
        _add(grand, cell)
    return {"parties": list(parties.values()), "years": [years[y] for y in sorted(years)], "grand": grand}


def advance_register(clients, challans, rows, fy, pans):
    """One line per client for one year, including those who have paid nothing."""
    act = act_for_fy(fy)
    paid = {}
    for r in rows:
        if r["fy"] == fy and r["category"] == "advance":
            entry = paid.setdefault(r["pan"], {k: 0 for k in BUCKETS})
            entry[r["instalment"]] += r["amount"]
    out = []
    for pan in pans:
        c = clients[pan]
        amounts = paid.get(pan, {k: 0 for k in BUCKETS})
        block = challans.get(pan, {}).get(act)
        fetched_at = block["fetched_at"] if block else ""
        checked_at = fetched_at
        # a good login this year that saved no challans counts as checked (same rule as the screen)
        if not challans.get(pan) and c["status"] == "Password OK" and fy == current_fy():
            checked_at = c.get("last_run", "")
        out.append({
            "pan": pan, "name": c["name"], "active": c.get("active", True),
            "status": c["status"], "fetched_at": fetched_at, "checked_at": checked_at,
            **amounts, "total": sum(amounts.values()),
        })
    return sorted(out, key=lambda r: r["name"].lower())
