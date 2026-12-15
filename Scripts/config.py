"""Folders the suite saves into. Changed on the Settings page, kept in Data/settings.json
and read at the start of every run, so no restart is needed."""
import json
import os

from store import DATA_DIR, LOCK, read_json, write_json

SUITE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_JSON = os.path.join(DATA_DIR, "settings.json")


def _output(name):
    return lambda: os.path.join(os.path.dirname(SUITE_DIR), "Output", name)


# key -> (label, default folder)
FOLDERS = {
    "tds_payments": ("TDS challan Excel / PDF", _output("TDS challans")),
}


def path_of(key):
    return read_json(SETTINGS_JSON, {}).get(key) or FOLDERS[key][1]()


def folder(key):
    """The folder to save into, created if needed."""
    path = path_of(key)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        raise ValueError(f"Cannot use the folder '{path}': {e}. Change it on the Settings page.")
    return path


def set_path(key, path):
    """An empty path goes back to the default."""
    if key not in FOLDERS:
        raise ValueError("Unknown folder")
    path = str(path or "").strip().strip('"')
    if path:
        if not os.path.isabs(path):
            raise ValueError("Enter a full path, e.g. D:\\IT\\Reports")
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as e:
            raise ValueError(f"Cannot create that folder: {e}")
    with LOCK:
        data = read_json(SETTINGS_JSON, {})
        data.pop(key, None)
        if path:
            data[key] = path
        write_json(SETTINGS_JSON, data)


def overview():
    return [{"key": k, "label": label, "path": path_of(k), "default": default()}
            for k, (label, default) in FOLDERS.items()]
