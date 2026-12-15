"""JSON storage for the suite (everything lives in the Data folder)."""
import json
import os
import re
import threading
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("IT_DATA_DIR") or os.path.join(os.path.dirname(BASE_DIR), "Data")
CHALLANS_FILE = os.path.join(DATA_DIR, "challans.json")
TDS_CHALLANS_FILE = os.path.join(DATA_DIR, "tds_challans.json")

LOCK = threading.RLock()


def read_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    """Write via a temp file so a crash never leaves half a file behind."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def parse_row(raw):
    """Turn the portal's text cells into a challan record."""
    stamp = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})\D*(\d{2}:\d{2}:\d{2})?", raw.get("paid", ""))
    paid_at = ""
    if stamp:
        paid_at = datetime.strptime(
            f"{stamp[1]} {stamp[2] or '00:00:00'}", "%d-%b-%Y %H:%M:%S"
        ).isoformat()
    amount = re.sub(r"[^\d.]", "", raw.get("amount", ""))
    return {
        "cin": raw.get("cin", ""),
        "brn": raw.get("brn", ""),
        "year": raw.get("year", ""),
        "type": " ".join(raw.get("type", "").split()),
        "amount": float(amount) if amount else 0,
        "paid_at": paid_at,
    }


def load_challans(path=CHALLANS_FILE):
    with LOCK:
        return read_json(path, {})


def save_challans(pan, act, rows, path=CHALLANS_FILE):
    """Replace one client's rows for one Act. Call only after a successful read."""
    with LOCK:
        data = load_challans(path)
        data.setdefault(pan, {})[act] = {
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "rows": rows,
        }
        write_json(path, data)
