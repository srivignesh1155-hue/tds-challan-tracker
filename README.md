# TDS Challan Tracker

Track **TDS challans** for many deductors (TANs) in one place. It reads each deductor's challans from the Income Tax e-Filing portal and shows them as a dashboard by **quarter**.

## What it does

- **Fetches TDS challans** (e-Pay Tax > Payment History) for each TAN, logging in with the **TAN** and the **Income Tax TDS password**, under both the Income-tax Act 1961 and 2025 screens.
- **Quarter-wise dashboard**: Q1 (Apr-Jun), Q2 (Jul-Sep), Q3 (Oct-Dec), Q4 (Jan-Mar), by payment date. A payment made after 31 March for that year counts in Q4.
- **Party-wise and year-wise quarterly summaries** of TDS paid, by deductor and financial year.
- **Login status** for each deductor: password OK, wrong password, or 2FA / Aadhaar enabled.
- **Excel and PDF downloads** of the challan register, summaries and the deductor list.
- **TDS client master**: one row per TAN, with PAN and the TRACES and Income Tax TDS logins. Import from Excel (a sample sheet is built in).

## Screens

| Screen | Use |
|---|---|
| Dashboard | TDS paid by quarter and deductors needing attention |
| 1961 Act / 2025 Act | Every challan under each Act, filterable, with Excel / PDF download |
| Party-wise Summary | Party-wise and year-wise totals by quarter |
| Clients & Fetch | Tick TANs and fetch from the portal |
| Client master | TAN, PAN and logins; import / export |

## Setup

1. Install **Python 3.10+** and **Google Chrome**.
2. Double-click `Support/Install Requirements.bat` (once). It installs `selenium` and `openpyxl`.
3. Double-click `IT Suite.vbs`. The tool opens in your browser at `http://127.0.0.1:8780/`.
4. Use **Close the suite** on the Home page to stop it.

It runs only on your own computer and listens only on `127.0.0.1`.

## Starting fresh

Open **Client master**, use **Sample Excel** for the layout (it has the TRACES and Income Tax TDS login columns), fill it in and **Import from Excel**, or add deductors one by one. Then open **TDS challans**, tick deductors and **Fetch from portal**.

## Files

```
IT Suite.vbs   double-click to start
Scripts/       the program (Python and web screens)
Data/          client master and results (created on first run; holds passwords)
Output/        Excel and PDF files
Support/       requirements and the installer
```

## Disclaimer

This tool drives a browser to log in to the Income Tax portal with **your own** credentials, the same way you would by hand. It is not affiliated with or endorsed by the Income Tax Department. Portal screens change, so a fetch can fail until the tool is updated. Check results against the portal before relying on them. Use it only for taxpayers and deductors whose logins you are authorised to use.

**Passwords are stored in plain text in the `Data` folder on your computer. Keep that folder private and never upload it.** The included `.gitignore` keeps `Data/` and `Output/` out of Git.

## License

[MIT](LICENSE)
