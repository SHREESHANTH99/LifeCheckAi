from __future__ import annotations

import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

BACKEND = Path(__file__).resolve().parents[1]
OUT_PATH = BACKEND / "data" / "cgwb_2025_hotspots.parquet"
AUDIT_PATH = BACKEND / "data" / "cgwb_2025_hotspots.audit.json"
DEFAULT_PDF = Path(
    r"C:\Users\PIYUSH\.gemini\antigravity\brain\7109bb31-b448-436c-92aa-b42c19761b6f\scratch\cgwb_2025_report.pdf"
)

ANNEXURE_META = {
    "I": ("ec", "µS/cm", 3000.0, (3000.0, 100_000.0)),
    "II": ("fluoride", "mg/L", 1.5, (1.5, 50.0)),
    "III": ("nitrate", "mg/L", 45.0, (45.0, 5000.0)),
    "IV": ("iron", "mg/L", 1.0, (1.0, 200.0)),
    "V": ("uranium_ug_l", "µg/L", 30.0, (30.0, 10_000.0)),
    "VI": ("arsenic_ug_l", "µg/L", 10.0, (10.0, 5000.0)),
    "VII": ("manganese", "mg/L", 0.3, (0.3, 100.0)),
    "VIII": ("lead", "mg/L", 0.01, (0.01, 50.0)),
    "IX": ("zinc", "mg/L", 15.0, (15.0, 500.0)),
}

ANNEXURE_RE = re.compile(r"Annexure\s+(IX|VIII|VII|VI|IV|V|III|II|I)\s*:", re.I)


def _clean_text(val: object) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _parse_float(val: str) -> float | None:
    cleaned = val.replace(",", "").strip()
    try:
        num = float(cleaned)
        return num if np.isfinite(num) else None
    except ValueError:
        return None


def parse_cgwb_2025_pdf(pdf_path: Path) -> pd.DataFrame:
    records: list[dict] = []
    current_annexure: str | None = None

    with pdfplumber.open(pdf_path) as pdf:
        for page_idx in range(1, len(pdf.pages)):  # skip page 0 (TOC)
            page = pdf.pages[page_idx]
            text = page.extract_text() or ""
            m = ANNEXURE_RE.search(text)
            if m:
                current_annexure = m.group(1).upper()
            if current_annexure not in ANNEXURE_META:
                continue

            param, unit, threshold, (low, high) = ANNEXURE_META[current_annexure]
            tables = page.extract_tables() or []
            for table in tables:
                for raw_row in table:
                    cells = [_clean_text(c) for c in raw_row if _clean_text(c)]
                    if len(cells) < 7:
                        continue
                    if not cells[0].isdigit():
                        continue
                    # Last 3 tokens are (lat, lon, value); first is Sl No, next are State, District, Location
                    val = _parse_float(cells[-1])
                    lon = _parse_float(cells[-2])
                    lat = _parse_float(cells[-3])
                    if lat is None or lon is None or val is None:
                        continue
                    if not (6.0 <= lat <= 38.0 and 68.0 <= lon <= 98.0):
                        continue
                    if not (low <= val <= high):
                        continue
                    state = cells[1]
                    district = cells[2]
                    location = " ".join(cells[3:-3]).strip()
                    if not state or not district:
                        continue
                    records.append({
                        "annexure": current_annexure,
                        "parameter": param,
                        "unit": unit,
                        "bis_threshold": np.float32(threshold),
                        "state": state,
                        "district": district,
                        "location": location or district,
                        "lat": np.float64(lat),
                        "lon": np.float64(lon),
                        "value": np.float32(val),
                        "sample_season": "Pre-Monsoon 2024",
                        "source_report": "CGWB Annual Ground Water Quality Report 2025 (Annexures)",
                    })

    df = pd.DataFrame(records)
    if df.empty:
        raise RuntimeError("No records extracted from CGWB 2025 Annexures PDF.")
    df = df.drop_duplicates(subset=["parameter", "lat", "lon", "location", "value"]).reset_index(drop=True)
    return df


def main() -> int:
    pdf_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PDF
    df = parse_cgwb_2025_pdf(pdf_path)
    for col in ("annexure", "parameter", "unit", "state", "district", "sample_season", "source_report"):
        df[col] = df[col].astype("category")
    df.to_parquet(OUT_PATH, index=False, compression="zstd")

    summary = {
        "source_url": "https://cgwb.gov.in/cgwbpnm/public/uploads/documents/176302296020936587file.pdf",
        "source_report": "CGWB Annual Ground Water Quality Report - 2025 (Annexures, Pre-Monsoon 2024)",
        "total_hotspot_records": int(len(df)),
        "artifact_bytes": int(OUT_PATH.stat().st_size),
        "by_parameter": {
            str(param): {
                "count": int(len(grp)),
                "states": int(grp["state"].nunique()),
                "districts": int(grp["district"].nunique()),
                "median": round(float(grp["value"].median()), 3),
                "max": round(float(grp["value"].max()), 3),
                "unit": str(grp["unit"].iloc[0]),
                "bis_threshold": float(grp["bis_threshold"].iloc[0]),
            }
            for param, grp in df.groupby("parameter", observed=True)
        },
    }
    AUDIT_PATH.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Built {OUT_PATH.name}: {len(df):,} verified CGWB 2025 hotspot records ({OUT_PATH.stat().st_size:,} bytes)")
    for param, info in summary["by_parameter"].items():
        print(f"  {param:14s}: {info['count']:5d} wells | {info['states']:2d} states | {info['districts']:3d} districts | med={info['median']} max={info['max']} {info['unit']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
