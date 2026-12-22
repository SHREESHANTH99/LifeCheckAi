"""Download public JJM reports. Dependencies: requests, beautifulsoup4, pypdf, playwright and Chrome."""

import argparse
from collections import Counter
import csv
import hashlib
from io import BytesIO, StringIO
from pathlib import Path
import re
import time

from bs4 import BeautifulSoup
from playwright.sync_api import Error as BrowserError, sync_playwright
from pypdf import PdfReader
from pypdf.errors import PdfReadError
import requests


ROOT = "https://ejalshakti.gov.in/WQMIS/"
CATALOG = "https://www.ejalshakti.gov.in/WQMIS/Main/report"
UP = "https://jjm.up.gov.in/WQMIS/WQMIS_Report_Parameter_Wise"
ANNEX = "https://sansad.in/getFile/lsapps/loksabhaquestions/annex/187/AU6317_TE8dog.pdf?source=lsapps"
REMEDIAL_ANNEX = "https://sansad.in/getFile/annex/270/AU1859_1buoCE.pdf?source=pqars"
WQ6 = ROOT + "Report/Contaminantwise"
WQ4 = ROOT + "Report/Report_p"
LAB = ROOT + "Report/Labtesting_source_deleivery"
YEARS = ("2023-24", "2024-25", "2025-26")
FIELDS = (
    "dataset", "financial_year", "source_url", "download_url", "status", "filename",
    "bytes", "rows", "columns", "duplicate_rows", "missing_cells", "coverage",
    "attempts", "validation", "error", "alternative", "manual",
)
MANUAL = (
    "Open the official report catalog, select the report, set the requested financial year and "
    "parameter or source type, run Show, drill down to the required geography, and export the displayed table."
)


def fetch(session, url, attempts=3):
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(url, timeout=(8, 22))
            response.raise_for_status()
            return response, attempt, ""
        except requests.RequestException as exc:
            error = str(exc)
            if exc.response is not None and exc.response.status_code < 500:
                break
            if attempt < attempts:
                time.sleep(attempt)
    return None, attempt, error


def rows_as_csv(rows):
    data = StringIO(newline="")
    csv.writer(data).writerows(rows)
    return data.getvalue().encode("utf-8-sig")


def table_rows(table):
    result = []
    for row in table.find_all("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        if not cells:
            continue
        if any(int(cell.get("colspan", 1)) > 1 or int(cell.get("rowspan", 1)) > 1 for cell in cells):
            raise ValueError("Merged headers require the preserved source HTML")
        result.append([cell.get_text(" ", strip=True) for cell in cells])
    if len(result) < 2 or len({len(row) for row in result}) != 1:
        raise ValueError("No rectangular data table")
    return result


class Acquisition:
    def __init__(self, destination):
        self.path = destination
        self.path.mkdir(parents=True, exist_ok=True)
        self.entries = []
        self.files = {}

    def save(self, name, data):
        path = self.path / name
        digest = hashlib.sha256(data).hexdigest()
        if path.exists() and path.read_bytes() != data:
            path = path.with_stem(f"{path.stem}_{digest[:10]}")
        path.write_bytes(data)
        self.files[path.name] = (len(data), digest)
        return path.name

    def record(self, dataset, source, **fields):
        self.entries.append({"dataset": dataset, "source_url": source, **fields})

    def table(self, dataset, source, response, filename, rows, coverage, attempts, **fields):
        if len(rows) < 2 or any(len(row) != len(rows[0]) for row in rows):
            raise ValueError("Invalid CSV dimensions")
        data = rows_as_csv(rows)
        parsed = list(csv.reader(StringIO(data.decode("utf-8-sig"), newline="")))
        body = parsed[1:]
        self.record(
            dataset, source, download_url=response.url, filename=self.save(filename, data),
            bytes=len(data), rows=len(body), columns=len(parsed[0]), coverage=coverage,
            duplicate_rows=len(body) - len(set(map(tuple, body))),
            missing_cells=sum(cell == "" for row in body for cell in row), attempts=attempts,
            validation="Validated rectangular UTF-8 CSV", **fields,
        )

    def finish(self):
        counts = Counter(row["status"] for row in self.entries)
        lines = [
            "# JJM WQMIS acquisition",
            "",
            f"Requested {len(self.entries)}. " + ", ".join(f"{key} {value}" for key, value in sorted(counts.items())) + ".",
            f"{sum(row.get('rows', 0) for row in self.entries):,} exported rows, "
            f"{sum(size for size, _ in self.files.values()):,} bytes. "
            "Counts are aggregate report rows. Coverage is listed per dataset.",
            "",
            "| Dataset | Status | File | Rows | Coverage or blocker |",
            "| --- | --- | --- | ---: | --- |",
        ]
        for row in self.entries:
            fields = [row["dataset"], row["status"], row.get("filename", ""), str(row.get("rows", "")),
                      row.get("error") or row.get("coverage", "")]
            lines.append("| " + " | ".join(str(value).replace("|", "/").replace("\n", " ") for value in fields) + " |")
        lines += ["", f"Manual exports. {MANUAL}", "", "## SHA-256", ""]
        lines += [f"- `{name}` `{digest}` ({size:,} bytes)" for name, (size, digest) in self.files.items()]
        for filename, entries in (
            ("download_manifest.csv", self.entries),
            ("failed_downloads.csv", [row for row in self.entries if row["status"] != "SUCCESS"]),
        ):
            with (self.path / filename).open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, FIELDS)
                writer.writeheader()
                writer.writerows(entries)
        (self.path / "download_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines[:5 + len(self.entries) + 2]), flush=True)


def parliament(acquisition, session):
    response, attempts, error = fetch(session, ANNEX)
    try:
        if response is None:
            raise ValueError(error)
        if not response.content.startswith(b"%PDF-"):
            raise ValueError(f"Expected PDF, got {response.headers.get('Content-Type')}")
        pdf = PdfReader(BytesIO(response.content), strict=True)
        annex = pdf.pages[-1].extract_text()
        if "6317" not in annex or not all(year in annex for year in YEARS):
            raise ValueError("The PDF does not confirm the requested Parliamentary annex")
        name = acquisition.save("JJM_Water_Testing_2023_2026.pdf", response.content)
        acquisition.record("Lok Sabha Q6317", ANNEX, financial_year="2023-24 to 2025-26",
                           status="SUCCESS", filename=name, bytes=len(response.content),
                           download_url=response.url, attempts=attempts,
                           coverage="State/UT annex", validation=f"PDF parsed, {len(pdf.pages)} pages")
        pattern = r"^\s*(\d+)\s+(.+?)\s+" + r"\s+".join([r"([\d,]+)"] * 6) + r"\s*$"
        matches = re.findall(pattern, annex, re.M)
        if [int(row[0]) for row in matches] != list(range(1, 35)):
            raise ValueError("Could not validate all 34 numbered annex rows")
        for index, year in enumerate(YEARS):
            start = 2 + 2 * index
            records = [["State/UT (official label)", "Financial year", "Laboratory samples tested",
                        "FTK samples tested", "Source URL"]]
            for row in matches:
                records.append([row[1], year, *[int(v.replace(",", "")) for v in row[start:start + 2]], ANNEX])
            acquisition.table(f"Laboratory/FTK coverage {year}", ANNEX, response,
                              f"jjm_testing_coverage_{year.replace('-', '_')}.csv", records,
                              "34 listed States/UTs, aggregate volumes", attempts,
                              status="SUCCESS", financial_year=year)
    except (ValueError, IndexError, PdfReadError) as exc:
        acquisition.record("Lok Sabha Q6317 annex extraction", ANNEX, status="FAILED",
                           attempts=attempts, error=str(exc), manual="Inspect official Q6317 annex.")


def remedial_annex(acquisition, session):
    response, attempts, error = fetch(session, REMEDIAL_ANNEX)
    try:
        if response is None:
            raise ValueError(error)
        if not response.content.startswith(b"%PDF-"):
            raise ValueError(f"Expected PDF, got {response.headers.get('Content-Type')}")
        pdf = PdfReader(BytesIO(response.content), strict=True)
        annex = "\n".join(page.extract_text() for page in pdf.pages[2:])
        if "1859" not in annex or not all(year in annex for year in YEARS):
            raise ValueError("Could not confirm Q1859 and all three reporting years")
        pattern = r"^[ \t]*(\d+)\.[ \t]+(.+?)[ \t]+" + r"[ \t]+".join([r"([\d,]+|-)"] * 9) + r"[ \t]*$"
        rows = re.findall(pattern, annex, re.M)
        if [int(row[0]) for row in rows] != list(range(1, 35)):
            raise ValueError("Could not validate all 34 numbered annex rows")
        name = acquisition.save("JJM_Contamination_Remedial_Q1859.pdf", response.content)
        records = [["State/UT (official label)", "Financial year", "Laboratory samples tested",
                    "Samples found contaminated", "Remedial measures taken", "Source URL"]]
        for row in rows:
            for index, year in enumerate(YEARS):
                readings = [row[offset + index] for offset in (2, 5, 8)]
                records.append([row[1], year, *[int(v.replace(",", "")) if v != "-" else "-" for v in readings],
                                REMEDIAL_ANNEX])
        acquisition.table("Contamination and remedial counts", REMEDIAL_ANNEX, response,
                          "jjm_contamination_remedial_2023_2026.csv", records,
                          "34 listed States/UTs; FY 2025-26 as of 02.03.2026", attempts,
                          status="SUCCESS", financial_year="2023-24 to 2025-26", alternative=f"Raw PDF: {name}")
    except (ValueError, IndexError, PdfReadError) as exc:
        acquisition.record("Contamination and remedial counts", REMEDIAL_ANNEX, status="FAILED",
                           attempts=attempts, error=str(exc), manual="Inspect official Q1859 annex.")


def static_reports(acquisition, session):
    response, attempts, error = fetch(session, UP)
    try:
        if response is None:
            raise ValueError(error)
        table = BeautifulSoup(response.content, "html.parser").select_one("#tableReportTable")
        if table is None:
            raise ValueError("Parameter table missing")
        rows = table_rows(table)
        if "E. coli" not in {row[1] for row in rows[1:]} or not any(
            row[1].casefold() == "total coliform" for row in rows[1:]
        ):
            raise ValueError("Microbial parameter rows missing")
        acquisition.save("up_wqmis_parameterwise.html", response.content)
        acquisition.table("Uttar Pradesh parameter summary", UP, response, "up_wqmis_parameterwise.csv",
                          [row + [value] for row, value in zip(rows, ["Source URL"] + [UP] * (len(rows) - 1))],
                          "Uttar Pradesh aggregate, no FY asserted", attempts, status="SUCCESS")
    except ValueError as exc:
        acquisition.record("Uttar Pradesh parameter summary", UP, attempts=attempts, status="FAILED", error=str(exc))
    for label, url in (("WQMIS homepage", ROOT), ("Official report catalog", CATALOG)):
        response, attempts, error = fetch(session, url)
        acquisition.record(label, url, status="SUCCESS" if response else "FAILED",
                           download_url=response.url if response else "", attempts=attempts,
                           validation="Official discovery page" if response else "", error=error)


def set_filter(page, selector, wanted):
    options = page.locator(selector + " option").evaluate_all(
        "items => items.map(option => [option.value, option.textContent.trim()])"
    )
    for value, label in options:
        if re.search(wanted, label, re.I):
            page.locator(selector).select_option(value, timeout=4000)
            return
    raise ValueError(f"Public option {wanted} not found in {selector}")


def browser_transport(route, session):
    request = route.request
    if request.resource_type in {"image", "font", "stylesheet"} or not request.url.startswith(
        ("https://ejalshakti.gov.in/", "https://www.ejalshakti.gov.in/")
    ):
        route.abort()
        return
    try:
        response = session.request(
            request.method, request.url, data=request.post_data_buffer,
            headers={key: value for key, value in request.headers.items()
                     if key in {"content-type", "referer", "origin", "x-requested-with"}},
            timeout=(7, 20),
        )
        route.fulfill(status=response.status_code, body=response.content,
                      content_type=response.headers.get("Content-Type", "application/octet-stream"))
    except requests.RequestException:
        route.abort()


def national(acquisition, browser, only=None):
    recent = YEARS[1:]
    groups = (
        (WQ6, [(f"wq6_{kind}_{year.replace('-', '_')}", year, kind)
               for kind in ("pws", "non_pws") for year in recent]),
        (WQ4, [(f"wq4_{kind}_{year.replace('-', '_')}", year, kind)
               for kind in ("ecoli", "coliform") for year in recent]),
        (LAB, [(f"jjm_lab_testing_{year.replace('-', '_')}", year, "") for year in recent]),
        (ROOT + "Report/Report_L", [("jjm_rural_supply_testing", "", "")]),
        (ROOT + "Report/Report_remedial", [("jjm_remedial_action", "", "")]),
        (ROOT + "Report/rpt_ftk_testing_village", [("jjm_village_ftk", "", "")]),
    )
    for url, jobs in groups:
        if only and url != only:
            continue
        page = browser.new_page()
        page.set_default_timeout(6000)
        session = requests.Session()
        page.route("**/*", lambda route: browser_transport(route, session))
        response = None
        error = ""
        for attempt in range(1, 2):  # Direct probes and browser navigation are kept within the endpoint cap.
            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=22000)
                if response is None or not response.ok:
                    raise ValueError(f"HTTP {response.status if response else 'no response'}")
                break
            except (BrowserError, ValueError) as exc:
                error = str(exc).splitlines()[0]
                response = None
        for stem, year, kind in jobs:
            try:
                if response is None:
                    raise ValueError(error)
                if year:
                    if url == WQ6:
                        raise ValueError("PWS/Non-PWS and year could not be independently verified")
                    page.wait_for_function("typeof BindDataTable === 'function'", timeout=9000)
                    start, end = year.split("-")
                    set_filter(page, "#ddlYear", rf"^{start}\s*-\s*(?:20)?{end}$")
                    if url == WQ4:
                        set_filter(page, "select[name='Parameterid']", "E\\. coli" if kind == "ecoli" else "Total coliform")
                    if url == LAB:
                        page.locator("#rdoall").check()
                    with page.expect_response(
                        lambda event: event.request.method == "POST" and "/Report/" in event.url
                        and "Load_ParameterRpt" not in event.url, timeout=22000,
                    ) as requested:
                        page.evaluate("BindDataTable()")
                    result = requested.value
                    if not result.ok:
                        raise ValueError(f"Report request returned HTTP {result.status}")
                    payload = result.json()
                    if not isinstance(payload, dict) or not (payload.get("data") or payload.get("aaData")):
                        raise ValueError("Successful HTTP response contained no report rows")
                    raw = result.body()
                    filename = acquisition.save(stem + ".json", raw)
                    data = payload.get("data") or payload["aaData"]
                    columns = list(dict.fromkeys(key for row in data for key in row))
                    records = [[*columns, "Financial year", "Requested parameter", "Source URL"]]
                    records.extend([*(row.get(key, "") for key in columns), year, kind, result.url] for row in data)
                    acquisition.table(stem, url, result, stem + ".csv", records,
                                      "Default national view, aggregate rows", attempt,
                                      status="PARTIAL", financial_year=year,
                                      alternative=f"Raw response: {filename}",
                                      manual="Use the state selector to retrieve district detail.")
                    continue
                soup = BeautifulSoup(page.content(), "html.parser")
                candidates = [table for table in soup.find_all("table")
                              if len(table.select("tbody tr")) > 3]
                tables = [table for table in candidates
                          if re.search(r"samples?|test(?:ed|ing)?|contamin|remedial",
                                       table.find("thead").get_text(" ", strip=True), re.I)
                          ] if candidates and all(table.find("thead") for table in candidates) else []
                if not tables:
                    raise ValueError("No populated report data table")
                filename = acquisition.save(stem + ".html", page.content().encode("utf-8"))
                acquisition.record(stem, url, status="PARTIAL", filename=filename,
                                   download_url=response.url, bytes=acquisition.files[filename][0],
                                   attempts=attempt, coverage="Rendered table; granularity unverified",
                                   validation="Official HTML with populated testing table")
            except (BrowserError, ValueError) as exc:
                acquisition.record(stem, url, financial_year=year, status="MANUAL_REQUIRED",
                                   attempts=attempt, error=str(exc).splitlines()[0],
                                   alternative=f"{CATALOG}; {ANNEX} (state-level coverage only)",
                                   manual=MANUAL)
        page.close()
        session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).resolve().parents[1] / "data/raw/jjm_wqmis")
    parser.add_argument("--supplement-only", action="store_true",
                        help="Update the Q1859 supplement without repeating the portal requests.")
    parser.add_argument("--wq4-only", action="store_true",
                        help="Refresh WQ4 in an existing manifest.")
    args = parser.parse_args()
    acquisition = Acquisition(args.output)
    if args.supplement_only or args.wq4_only:
        refreshed = {REMEDIAL_ANNEX} if args.supplement_only else set()
        if args.wq4_only:
            refreshed.add(WQ4)
        with (acquisition.path / "download_manifest.csv").open(encoding="utf-8-sig", newline="") as stream:
            acquisition.entries = [
                {key: int(value or 0) if key == "rows" else value for key, value in row.items()}
                for row in csv.DictReader(stream) if row["source_url"] not in refreshed
            ]
        for path in acquisition.path.iterdir():
            if path.is_file() and path.name not in {
                "download_manifest.csv", "failed_downloads.csv", "download_report.md",
            }:
                data = path.read_bytes()
                acquisition.files[path.name] = (len(data), hashlib.sha256(data).hexdigest())
        if args.supplement_only:
            with requests.Session() as session:
                remedial_annex(acquisition, session)
        if args.wq4_only:
            with sync_playwright() as playwright:
                with playwright.chromium.launch(channel="chrome") as browser:
                    national(acquisition, browser, WQ4)
        acquisition.finish()
        return
    with requests.Session() as session:
        parliament(acquisition, session)
        static_reports(acquisition, session)
        remedial_annex(acquisition, session)
    acquisition.finish()
    with sync_playwright() as playwright:
        with playwright.chromium.launch(channel="chrome") as browser:
            national(acquisition, browser)
    acquisition.finish()


if __name__ == "__main__":
    main()
