"""TDS challans: the routes behind web/payments.html (deductors by TAN, from the TDS Client Master)."""
import os
import threading
from datetime import datetime

import clients
import config
import export
import portal
import report
import store
import tds_clients

class Book:
    """Tax payments: the Income Tax client list."""
    api, folder, id_label, title = "/api/", "payments", "PAN", ""
    periods, period_label = report.INSTALMENTS, "Instalment"
    summary_title = "Party-wise Tax Payment Summary"

    def __init__(self):
        self.challans_file = store.CHALLANS_FILE
        self.job = {"running": False, "stop": False, "done": 0, "total": 0, "log": [], "version": 0}

    def log(self, msg):
        self.job["log"].append(f"[{datetime.now():%H:%M:%S}] {msg}")
        del self.job["log"][:-500]

    def bump(self):
        """Tell an open page that the data changed."""
        self.job["version"] += 1

    def clients(self):
        return clients.load()

    def challans(self):
        return store.load_challans(self.challans_file)

    def rows(self, known, challans):
        return report.all_rows(known, challans)

    def summary(self, rows, pan, fy):
        return report.summary(rows, pan, fy)

    def summary_tables(self, data):
        return export.summary_tables(data)

    def client_table(self, chosen):
        return export.client_table(chosen)

    def set_status(self, key, status, when):
        clients.set_status(key, status, when)

    def set_flag(self, keys, field, value):
        clients.set_flag(keys, field, value)

    def upsert(self, key, body):
        return clients.upsert(key, body.get("name", ""), body.get("password", ""))

    def remove(self, keys):
        return clients.remove(keys)


class TdsBook(Book):
    """TDS challans: the TDS deductors, logging in with TAN and the Income Tax TDS password."""
    api, folder, id_label, title = "/api/tdsc/", "tds_payments", "TAN", "TDS "
    periods, period_label = report.QUARTERS, "Quarter"
    summary_title = "Party-wise Quarterly Summary"

    def rows(self, known, challans):
        """Every TDS challan belongs to a quarter; there are no advance tax instalments."""
        return [{**r, "instalment": report.quarter(r["paid_at"], r["fy"])} for r in report.all_rows(known, challans)]

    def summary(self, rows, pan, fy):
        return report.summary(rows, pan, fy, [k for k, _, _ in report.QUARTERS])

    def summary_tables(self, data):
        return export.quarter_tables(data)

    def client_table(self, chosen):
        table = export.client_table(chosen)
        drop = table["headers"].index("Advance Tax List")
        table["headers"].pop(drop)
        for _, values in table["rows"]:
            values.pop(drop)
        return table

    def __init__(self):
        super().__init__()
        self.challans_file = store.TDS_CHALLANS_FILE

    def clients(self):
        return tds_clients.logins()

    def set_status(self, key, status, when):
        tds_clients.set_fields([key], status=status, last_run=when)

    def set_flag(self, keys, field, value):
        tds_clients.set_fields(keys, **{field: bool(value)})

    def upsert(self, key, body):
        old = tds_clients.load().get(key)
        if old is None and not body.get("password"):
            raise ValueError("Income Tax TDS password is required for a new deductor")
        tds_clients.save({"new": old is None, "tan": key, "name": body.get("name", ""),
                          "pan": old["pan"] if old else "", "it_user": "" if old else key,
                          "it_password": body.get("password", ""),
                          "active": body.get("active", old["active"] if old else True)})
        return "updated" if old else "added"

    def remove(self, keys):
        for key in keys:
            tds_clients.remove({"tan": key})
        return len(keys)


def fetch_client(book, pan, client, acts):
    log = book.log
    driver = portal.make_driver()
    status = portal.STATUS_ERROR
    try:
        status = portal.login(driver, pan, client["password"], log)
        log(f"  Login: {status}")
        if status != portal.STATUS_OK:
            return
        for act in acts:
            try:
                portal.open_payment_history(driver, act, log)
                rows = portal.read_challans(driver, act, log)
                store.save_challans(pan, act, rows, book.challans_file)
                log(f"  {act} Act: saved {len(rows)} challan(s)")
            except Exception as e:
                log(f"  {act} Act FAILED (old data kept): {str(e).splitlines()[0]}")
                portal.save_debug(driver, pan, act, log)
        portal.logout(driver)
    except Exception as e:
        log(f"  FAILED: {str(e).splitlines()[0]}")
        portal.save_debug(driver, pan, "login", log)
    finally:
        book.set_status(pan, status, datetime.now().isoformat(timespec="seconds"))
        try:
            driver.quit()
        except Exception:
            pass


def run_job(book, pans, acts):
    log, JOB = book.log, book.job
    try:
        everyone = book.clients()
        for i, pan in enumerate(pans, 1):
            if JOB["stop"]:
                log("Stopped")
                break
            log(f"[{i}/{len(pans)}] {everyone[pan]['name']} ({pan})")
            try:
                fetch_client(book, pan, everyone[pan], acts)
            except Exception as e:
                log(f"  FAILED: {str(e).splitlines()[0]}")
            JOB["done"] = i
            book.bump()
        log("Finished")
    finally:
        JOB["running"] = False
        book.bump()


def data(book, _):
    known, challans = book.clients(), book.challans()
    public = [{"pan": pan, "name": c["name"], "status": c["status"], "last_run": c["last_run"],
               "active": c.get("active", True), "advance": c.get("advance", False),
               "holder": c.get("holder", pan), "has_password": bool(c["password"]),
               "fetched": {act: block["fetched_at"] for act, block in challans.get(pan, {}).items()}}
              for pan, c in known.items()]  # passwords never leave this program
    return {"clients": public, "rows": book.rows(known, challans),
            "instalments": book.periods, "current_fy": report.current_fy()}


def _tables(book, body):
    known, challans = book.clients(), book.challans()
    rows = book.rows(known, challans)
    kind = body.get("kind")
    pans = [p for p in body.get("pans", []) if p in known]
    if kind == "challans":
        by_key = {r["key"]: r for r in rows}
        chosen = [by_key[k] for k in body.get("keys", []) if k in by_key]
        return [export.challan_table(chosen)], "Challan Register", f"{len(chosen)} challan(s)"
    if kind == "summary":
        fy, pan = body.get("fy", ""), body.get("pan", "")
        note = f"Party: {known.get(pan, {}).get('name', 'All')}  |  Financial year: {fy or 'All'}"
        return book.summary_tables(book.summary(rows, pan, fy)), book.summary_title, note
    if kind == "advance":
        fy = body.get("fy") or report.current_fy()
        lines = report.advance_register(known, challans, rows, fy, pans)
        return [export.register_table(lines, fy)], f"Advance Tax Register {fy}", f"{len(lines)} client(s)"
    if kind == "clients":
        chosen = {p: known[p] for p in pans}
        return [book.client_table(chosen)], "Client List", f"{len(chosen)} client(s)"
    raise ValueError("Unknown download")


def save_export(book, body):
    """Write the Excel / PDF into the book's folder."""
    tables, title, note = _tables(book, body)
    title = book.title + title
    for t in tables:
        names = {"PAN": book.id_label, "Instalment": book.period_label}
        t["headers"] = [names.get(h, h) for h in t["headers"]]
    ext = "pdf" if body.get("format") == "pdf" else "xlsx"
    payload = export.to_pdf(tables, title, note) if ext == "pdf" else export.to_excel(tables)
    path = os.path.join(config.folder(book.folder),
                        f"{title.replace(' ', '_')}_{datetime.now():%Y%m%d_%H%M%S}.{ext}")
    with open(path, "wb") as f:
        f.write(payload)
    return {"path": path}


def start_fetch(book, body):
    known, JOB = book.clients(), book.job
    if body.get("all") or body.get("list") == "advance":
        pans = [p for p, c in known.items()
                if c.get("active", True) and c["status"] != portal.STATUS_WRONG
                and (body.get("all") or c.get("advance"))]
    else:
        pans = [p for p in body.get("pans", []) if p in known]
    if body.get("fy"):  # advance tax run: only the Act that holds that year
        acts = [report.act_for_fy(body["fy"])]
    else:
        acts = [a for a in body.get("acts", []) if a in portal.ACTS]
    if not pans or not acts:
        raise ValueError("Select at least one client and one Act")
    missing = [known[p]["name"] for p in pans if not known[p]["password"]]
    pans = [p for p in pans if known[p]["password"]]
    if not pans:
        raise ValueError("No password saved for the selected client(s). Add it in Client master.")
    pans.sort(key=lambda p: known[p]["name"].lower())
    with store.LOCK:
        if JOB["running"]:
            raise ValueError("A fetch is already running")
        JOB.update(running=True, stop=False, done=0, total=len(pans))
    if missing:
        book.log(f"Skipped, no password saved: {', '.join(missing)}")
    threading.Thread(target=run_job, args=(book, pans, acts), daemon=True).start()
    return {"total": len(pans)}


def stop(book, _):
    book.job["stop"] = True
    book.log("Will stop after the current client")


def upsert(book, body):
    pan = body.get("pan", "").strip().upper()
    if body.get("new") and pan in book.clients():
        raise ValueError(f"That {book.id_label} is already in the list. Use Edit on its row.")
    result = book.upsert(pan, body)
    for field in ("active", "advance"):
        if field in body:
            book.set_flag([pan], field, body[field])
    book.bump()
    return {"result": result}


def import_excel(book, body):
    result = clients.import_excel(str(body.get("path") or "").strip().strip('"') or None)
    book.bump()
    return result


def set_active(book, body):
    book.set_flag(body.get("pans", []), "active", body.get("active", True))
    book.bump()


def set_advance(book, body):
    book.set_flag(body.get("pans", []), "advance", body.get("on", True))
    book.bump()


def remove(book, body):
    count = book.remove(body.get("pans", []))
    book.bump()
    return {"removed": count}


def summarise(book, body):
    return book.summary(book.rows(book.clients(), book.challans()), body.get("pan", ""), body.get("fy", ""))


TDS = TdsBook()
JOB = TDS.job


def bump():
    TDS.bump()


_GET = {"data": data, "job": lambda book, _: book.job}
_POST = {"fetch": start_fetch, "stop": stop, "client": upsert, "active": set_active, "remove": remove,
         "advlist": set_advance, "summary": summarise, "export": save_export}
_bind = lambda fn, book: (lambda arg: fn(book, arg))
GETS = {book.api + name: _bind(fn, book) for book in (TDS,) for name, fn in _GET.items()}
POSTS = {book.api + name: _bind(fn, book) for book in (TDS,) for name, fn in _POST.items()}
