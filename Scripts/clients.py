"""Client master for the whole suite: Data/clients.json, imported from Creds.xlsx.

Command line:  python clients.py [path-to-xlsx]
"""
import os
import re
import sys

import openpyxl

from store import DATA_DIR, LOCK, read_json, write_json

CLIENTS_FILE = os.path.join(DATA_DIR, "clients.json")
REMOVED_FILE = os.path.join(DATA_DIR, "removed.json")  # PANs the import must not bring back
PAN_RE = re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]")


def default_excel():
    for name in ("Creds.xlsx", "cred.xlsx"):
        path = os.path.join(DATA_DIR, name)
        if os.path.exists(path):
            return path
    raise FileNotFoundError(f"Creds.xlsx not found in {DATA_DIR}")


def load():
    """{PAN: {name, password, status, last_run, active, advance}}"""
    with LOCK:
        return read_json(CLIENTS_FILE, {})


def removed():
    with LOCK:
        return set(read_json(REMOVED_FILE, []))


def _new(name, password):
    return {"name": name, "password": password, "status": "", "last_run": "",
            "active": True, "advance": False, "excel": [name, password]}


def _change(client, name, password):
    if client["name"] == name and client["password"] == password:
        return "unchanged"
    if client["password"] != password:
        client["status"] = ""  # a new password has not been tried yet
    client.update(name=name, password=password)
    return "updated"


def upsert(pan, name, password):
    """Add or edit a client by hand. A blank password keeps the current one."""
    pan, name = pan.strip().upper(), name.strip()
    if not PAN_RE.fullmatch(pan):
        raise ValueError("PAN must look like ABCDE1234F")
    with LOCK:
        clients = load()
        old = clients.get(pan)
        if old is None:
            if not password:
                raise ValueError("Password is required for a new client")
            clients[pan] = _new(name or pan, password)
            result = "added"
        else:
            old.setdefault("excel", [old["name"], old["password"]])  # so import keeps this edit
            result = _change(old, name or old["name"], password or old["password"])
        write_json(CLIENTS_FILE, clients)
        write_json(REMOVED_FILE, sorted(removed() - {pan}))
    return result


def remove(pans):
    """Delete the login details. Saved challans stay on disk and return if re-added."""
    with LOCK:
        clients = load()
        gone = [p for p in pans if clients.pop(p, None) is not None]
        write_json(CLIENTS_FILE, clients)
        write_json(REMOVED_FILE, sorted(removed() | set(gone)))
    return len(gone)


def restore(pan, record):
    """Put back a client removed by mistake."""
    with LOCK:
        clients = load()
        clients.setdefault(pan, record)  # a client re-added meanwhile is left as it is
        write_json(CLIENTS_FILE, clients)
        write_json(REMOVED_FILE, sorted(removed() - {pan}))


def set_flag(pans, field, value):
    """field: "active", or "advance" for the standard Advance Tax list."""
    with LOCK:
        clients = load()
        for pan in pans:
            if pan in clients:
                clients[pan][field] = bool(value)
        write_json(CLIENTS_FILE, clients)


def set_status(pan, status, when):
    with LOCK:
        clients = load()
        if pan in clients:
            clients[pan].update(status=status, last_run=when)
            write_json(CLIENTS_FILE, clients)


def set_aisp(pan, aisp):
    """Password that opens the AIS / TIS PDFs."""
    with LOCK:
        clients = load()
        if pan in clients:
            clients[pan]["aisp"] = aisp
            write_json(CLIENTS_FILE, clients)


def fill_aisp(path):
    """Copy the AISP column of a workbook onto clients already in the master."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = wb.active.iter_rows(values_only=True)
        header = [str(h or "").strip().lower() for h in next(rows, [])]
        if "pan" not in header or "aisp" not in header:
            return 0
        p, a, filled = header.index("pan"), header.index("aisp"), 0
        with LOCK:
            clients = load()
            for row in rows:
                if max(p, a) >= len(row) or not row[p] or not row[a]:
                    continue
                client = clients.get(str(row[p]).strip().upper())
                if client and client.get("aisp") != str(row[a]).strip():
                    client["aisp"] = str(row[a]).strip()
                    filled += 1
            write_json(CLIENTS_FILE, clients)
        return filled
    finally:
        wb.close()


def import_excel(path=None):
    """Add new clients and apply what changed in Excel since the last import.

    Edits made in the app are kept, and removed clients stay removed.
    """
    path = path or default_excel()
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = wb.active.iter_rows(values_only=True)
        header = [str(h or "").strip().lower() for h in next(rows, [])]
        missing = [c for c in ("name", "pan", "password") if c not in header]
        if missing:
            raise ValueError("Excel is missing column(s): " + ", ".join(missing))
        cols = {c: header.index(c) for c in ("name", "pan", "password")}

        counts = {"added": 0, "updated": 0, "unchanged": 0, "skipped": 0}
        with LOCK:
            clients, gone = load(), removed()
            for row in rows:
                cell = {k: "" if i >= len(row) or row[i] is None else str(row[i])
                        for k, i in cols.items()}
                pan = cell["pan"].strip().upper()
                old = clients.get(pan)
                # a password is only needed for a new client; blank keeps the saved one
                if not PAN_RE.fullmatch(pan) or (old is None and not cell["password"]) or pan in gone:
                    if any(cell.values()):
                        counts["skipped"] += 1
                    continue
                name, password = cell["name"].strip(), cell["password"]
                if old is None:
                    clients[pan] = _new(name or pan, password)
                    counts["added"] += 1
                    continue
                seen = old.get("excel", [old["name"], old["password"]])
                name, password = name or seen[0], password or seen[1]
                old["excel"] = [name, password]
                counts[_change(old, name if name != seen[0] else old["name"],
                               password if password != seen[1] else old["password"])] += 1
            write_json(CLIENTS_FILE, clients)
    finally:
        wb.close()
    counts["aisp"] = fill_aisp(path)
    return counts


if __name__ == "__main__":
    print(import_excel(sys.argv[1] if len(sys.argv) > 1 else None))
