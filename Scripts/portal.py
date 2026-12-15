"""Income Tax portal automation: log in, open e-Pay Tax > Payment History, read challans."""
import os
import re
import subprocess
import time

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from store import DATA_DIR, parse_row

LOGIN_URL = "https://eportal.incometax.gov.in/iec/foservices/#/login"

STATUS_OK = "Password OK"
STATUS_WRONG = "Password Incorrect"
STATUS_2FA = "2FA / Aadhaar Enabled"
STATUS_ERROR = "Error / Unknown"

# Act -> value of the radio button on the e-Pay Tax screen, and the year column it must show
ACTS = {
    "1961": {"radio": "true", "year": "assessment"},
    "2025": {"radio": "false", "year": "tax year"},
}
LOGIN_TIMEOUT = 20
WAIT = 30


def make_driver(headless=False, download_dir=None, arguments=()):
    opts = Options()
    for argument in arguments:
        opts.add_argument(argument)
    opts.add_argument("--start-maximized")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    prefs = {"credentials_enable_service": False, "profile.password_manager_enabled": False}
    if download_dir:
        prefs.update({"download.default_directory": os.path.abspath(download_dir),
                      "download.prompt_for_download": False,
                      "profile.default_content_setting_values.automatic_downloads": 1,
                      "plugins.always_open_pdf_externally": True})
    opts.add_experimental_option("prefs", prefs)
    if headless:
        opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1600,1000")
    # CREATE_NO_WINDOW keeps chromedriver from opening a console window
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return webdriver.Chrome(service=Service(popen_kw={"creation_flags": flags}), options=opts)


def save_debug(driver, pan, what, log):
    """Keep the page that failed, so a changed selector can be fixed."""
    folder = os.path.join(DATA_DIR, "debug")
    path = os.path.join(folder, f"{pan}_{what}_{time.strftime('%Y%m%d_%H%M%S')}")
    try:
        os.makedirs(folder, exist_ok=True)
        driver.save_screenshot(path + ".png")
        with open(path + ".html", "w", encoding="utf-8") as f:
            f.write(driver.page_source)
        log(f"  Saved the failing page to {path}.html")
    except Exception:
        pass


def _click(driver, xpath, timeout=WAIT):
    """Wait for an element and click it through JavaScript (avoids overlay problems)."""
    def attempt(d):
        try:
            el = d.find_element(By.XPATH, xpath)
            if not el.is_enabled():
                return False
            d.execute_script("arguments[0].click();", el)
            return True
        except WebDriverException:
            return False
    WebDriverWait(driver, timeout).until(attempt, f"not found: {xpath}")


def login(driver, pan, password, log):
    wait = WebDriverWait(driver, 20)
    driver.get(LOGIN_URL)
    log("  Opened login page")

    pan_field = wait.until(EC.presence_of_element_located((By.ID, "panAdhaarUserId")))
    pan_field.clear()
    pan_field.send_keys(pan)
    time.sleep(1)

    _click(driver, "//button[contains(@class,'large-button-primary')]")
    time.sleep(2)

    try:
        chk = wait.until(EC.presence_of_element_located((By.ID, "passwordCheckBox-input")))
        driver.execute_script("arguments[0].click();", chk)
        time.sleep(1)
    except TimeoutException:
        log("  Checkbox not found, skipping")

    pwd_field = wait.until(EC.presence_of_element_located((By.ID, "loginPasswordField")))
    pwd_field.clear()
    pwd_field.send_keys(password)
    time.sleep(5)  # anti-bot delay
    _click(driver, "//span[contains(@class,'marR4') and contains(text(),'Continue')]")
    log("  Submitted password")

    deadline = time.time() + LOGIN_TIMEOUT
    while time.time() < deadline:
        if "#/dashboard" in driver.current_url:
            return STATUS_OK
        if (driver.find_elements(By.XPATH, "//img[contains(@src,'round-error-24px.svg')]")
                and driver.find_elements(By.XPATH, "//span[contains(text(),'Invalid Password')]")):
            return STATUS_WRONG
        # "you already have an active session" prompt
        for btn in driver.find_elements(By.XPATH, "//button[contains(normalize-space(.),'Login Here')]"):
            if btn.is_displayed():
                driver.execute_script("arguments[0].click();", btn)
                log("  Took over an existing session")
                deadline = time.time() + LOGIN_TIMEOUT
        time.sleep(0.8)
    return STATUS_2FA


def open_payment_history(driver, act, log):
    """e-File > e-Pay Tax > choose Act > Continue > Payment History."""
    radio = ACTS[act]["radio"]
    _click(driver, "//span[contains(@class,'mdc-button__label')][contains(normalize-space(.),'e-File')]")
    time.sleep(1)
    _click(driver, "//button[@role='menuitem'][.//span[normalize-space()='e-Pay Tax']]")
    time.sleep(2)
    _click(driver, f"//input[@type='radio'][@value='{radio}']")
    time.sleep(1)
    _click(driver, "//button[contains(@class,'large-button-primary') and contains(@class,'nextIcon')]"
                   "[contains(normalize-space(.),'Continue')]")
    time.sleep(3)
    _click(driver, "//span[contains(@class,'mdc-tab__text-label')][contains(normalize-space(.),'Payment History')]")
    log(f"  Opened Payment History ({act} Act)")
    time.sleep(3)


def set_page_size(driver, log):
    """Switch 'Rows per page' to 100."""
    try:
        _click(driver, "//span[contains(@class,'mat-mdc-select-min-line')]"
                       "[normalize-space()='05' or normalize-space()='5' or normalize-space()='10']", 10)
        time.sleep(1)
        _click(driver, "//span[contains(@class,'mdc-list-item__primary-text')][normalize-space()='100']", 10)
        time.sleep(3)
    except TimeoutException:
        log("  Rows-per-page box not found, reading page by page")


# Reads the challan grid on screen. Handles ag-Grid (which only draws the rows and
# columns in view, so we scroll through it) and ordinary HTML / Angular tables.
_READ_TABLE = r"""
const done = arguments[arguments.length - 1];
const pause = () => new Promise(r => setTimeout(r, 200));
const clean = s => (s || '').replace(/\s+/g, ' ').trim();
const visible = el => el && el.getClientRects().length > 0;
function cellText(el) {
  let text = clean(el.innerText || el.textContent);
  const stem = text.replace(/(\.\.\.|…)$/, '');
  for (const n of [el, ...el.querySelectorAll('*')]) {   // full value of a shortened cell
    for (const v of [n.getAttribute('title'), n.textContent]) {
      const full = clean(v);
      if (full.length > text.length && full.startsWith(stem) && stem !== text) text = full;
    }
  }
  return text;
}
(async () => {
  const headers = {}, rows = {};
  const grid = [...document.querySelectorAll('.ag-root')].find(visible);
  if (grid) {
    const grab = () => {
      grid.querySelectorAll('.ag-header-cell[col-id]').forEach(h =>
        headers[h.getAttribute('col-id')] = clean(h.textContent));
      grid.querySelectorAll('.ag-row[row-index]').forEach(r => {
        const row = rows[r.getAttribute('row-index')] ||= {};
        r.querySelectorAll('.ag-cell[col-id]').forEach(c => row[c.getAttribute('col-id')] = cellText(c));
      });
    };
    const v = grid.querySelector('.ag-body-viewport');
    const h = grid.querySelector('.ag-center-cols-viewport');
    for (let y = 0; ; y += Math.max(50, v.clientHeight * 0.7)) {
      v.scrollTop = y;
      for (let x = 0; ; x += Math.max(100, h.clientWidth * 0.7)) {
        h.scrollLeft = x; await pause(); grab();
        if (x + h.clientWidth >= h.scrollWidth) break;
      }
      if (y + v.clientHeight >= v.scrollHeight) break;
    }
    v.scrollTop = 0; h.scrollLeft = 0;
  } else {
    const table = [...document.querySelectorAll('table, mat-table, [role=table], [role=grid]')]
      .find(t => visible(t) && /CIN/.test(t.textContent));
    if (!table) return done(null);
    table.querySelectorAll('th, mat-header-cell, [role=columnheader]')
      .forEach((h, i) => headers[i] = clean(h.textContent));
    [...table.querySelectorAll('tr, mat-row, [role=row]')].forEach((r, i) => {
      const cells = r.querySelectorAll('td, mat-cell, [role=cell], [role=gridcell]');
      if (cells.length > 1) rows[i] = Object.fromEntries([...cells].map((c, j) => [j, cellText(c)]));
    });
  }
  done({headers, rows: Object.keys(rows).sort((a, b) => a - b).map(k => rows[k])});
})().catch(e => done({error: String(e)}));
"""

_COLUMNS = {
    "cin": r"^cin",
    "brn": r"bank ref",
    "year": r"assessme ?nt|tax year",
    "type": r"type of payment|minor head|nature of payment",
    "amount": r"amount",
    "paid": r"payment date",
}


def _read_page(driver, act):
    """Rows on the current page as {cin, brn, ...} dicts, or None if no grid yet."""
    table = driver.execute_async_script(_READ_TABLE)
    if not table:
        return None
    if table.get("error"):
        raise RuntimeError("Could not read the table: " + table["error"])
    keys = {}
    for col, title in table["headers"].items():
        for key, pattern in _COLUMNS.items():
            if re.search(pattern, title, re.I):
                keys[key] = col
    missing = [k for k in _COLUMNS if k not in keys]
    if missing:
        if "cin" in missing:
            return None
        raise RuntimeError("Table columns not found: " + ", ".join(missing))
    if ACTS[act]["year"] not in " ".join(table["headers"][keys["year"]].lower().split()).replace("assessme nt", "assessment"):
        raise RuntimeError(f"The portal is not showing the {act} Act screen")
    rows = [{k: r.get(c, "") for k, c in keys.items()} for r in table["rows"]]
    return [r for r in rows if r["cin"]]


def _stable_page(driver, act, timeout=WAIT):
    """Wait until two reads in a row agree, so half-loaded data is not saved."""
    deadline, last, empty_reads = time.time() + timeout, None, 0
    while time.time() < deadline:
        rows = _read_page(driver, act)
        if rows:
            if rows == last:
                return rows
            empty_reads = 0
        elif rows is not None:
            # No challans: the portal shows a blank table and "0 of 0 pages". The same text can
            # show while loading, so it has to stay that way for several reads.
            body = driver.find_element(By.TAG_NAME, "body").text
            empty = re.search(r"\b0\s+of\s+0\s+pages\b|no (rows|records|data)", body, re.I)
            empty_reads = empty_reads + 1 if empty else 0
            if empty_reads >= 4:
                return rows
        last = rows
        time.sleep(1.5)
    raise RuntimeError("Challan table did not load")


# The portal's pager is four arrow buttons (first, previous, next, last) drawn as images,
# with "1 of 3 pages" between them.
_PAGER = r"""
const which = arguments[0];
const usable = el => el && el.getClientRects().length && !el.disabled && !el.classList.contains('ag-disabled')
  && !el.classList.contains('mat-mdc-button-disabled') && el.getAttribute('aria-disabled') !== 'true';
const picture = which === 'next' ? 'nextPage' : 'firstPage';
const found = [...document.querySelectorAll(`button img[src*="${picture}" i]`)].map(i => i.closest('button'));
found.push(...document.querySelectorAll(which === 'next'
  ? '.mat-mdc-paginator-navigation-next, [ref=btNext], [data-ref=btNext], button[aria-label*="next page" i]'
  : '.mat-mdc-paginator-navigation-first, [ref=btFirst], [data-ref=btFirst], button[aria-label*="first page" i]'));
const button = found.find(usable);
if (button) button.click();
return !!button;
"""


def page_position(text):
    """(current page, number of pages) from the pager's wording; (1, 1) when there is none."""
    found = re.search(r"\b(\d+)\s+of\s+(\d+)\s+pages?\b|\bpage\s+(\d+)\s+of\s+(\d+)", text, re.I)
    if not found:
        return 1, 1
    current, total = [int(g) for g in found.groups() if g is not None]
    return current, total


def _body(driver):
    return driver.find_element(By.TAG_NAME, "body").text


def turn_page(driver, which="next"):
    """Press Next (or First) and wait until the pager shows the new page number."""
    current = page_position(_body(driver))[0]
    wanted = current + 1 if which == "next" else 1
    if not driver.execute_script(_PAGER, which):
        raise RuntimeError(f"There are more pages but the '{which} page' button was not found")
    deadline = time.time() + WAIT
    while page_position(_body(driver))[0] != wanted:
        if time.time() > deadline:
            raise RuntimeError(f"Page {wanted} did not open")
        time.sleep(1)
    time.sleep(2)


def read_challans(driver, act, log):
    """Every challan: 100 rows a page, then Next until the last page."""
    set_page_size(driver, log)
    if page_position(_body(driver))[0] > 1:
        turn_page(driver, "first")
    records, previous = [], None
    while True:
        rows = _stable_page(driver, act)
        deadline = time.time() + WAIT
        while rows and rows == previous:  # the old page can linger for a moment after Next
            if time.time() > deadline:
                raise RuntimeError("The next page of challans did not load")
            time.sleep(1.5)
            rows = _stable_page(driver, act)
        records += [parse_row(r) for r in rows]
        current, total = page_position(_body(driver))
        if total > 1:
            log(f"  Page {current} of {total}: {len(rows)} challan(s)")
        if current >= total:
            break
        previous = rows
        turn_page(driver)
    if any(r["cin"].endswith(("...", "\u2026")) for r in records):
        log("  Note: the portal only gave shortened CIN numbers")
    return records


def logout(driver):
    try:
        _click(driver, "//*[self::button or self::a][contains(normalize-space(.),'Log Out')]", 3)
        time.sleep(2)
    except WebDriverException:
        pass  # closing the browser is enough
