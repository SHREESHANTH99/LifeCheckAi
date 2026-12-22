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
RAW = BACKEND / "data" / "raw"
DATA = BACKEND / "data"

INGRES_PDF_2025 = RAW / "ingres" / "1762513884655822300file.pdf"
JJM_DIR = RAW / "jjm_wqmis"

INGRES_OUT = DATA / "ingres_district_extraction.parquet"
JJM_OUT = DATA / "jjm_rural_supply_context.parquet"
AUDIT_OUT = DATA / "phase3_context_sources.audit.json"

STATE_ALIASES = {
    "andamannicobarislands": "andamanandnicobarislands",
    "andamanandnicobar": "andamanandnicobarislands",
    "anislands": "andamanandnicobarislands",
    "dadranagarhavelidamandiu": "dadraandnagarhavelianddamananddiu",
    "dnhanddd": "dadraandnagarhavelianddamananddiu",
    "delhincr": "delhi",
    "nctofdelhi": "delhi",
    "newdelhi": "delhi",
    "jammukashmir": "jammuandkashmir",
    "orissa": "odisha",
    "pondicherry": "puducherry",
    "uttaranchal": "uttarakhand",
    "chhatisgarh": "chhattisgarh",
}


def norm_key(text: object) -> str:
    if text is None or (isinstance(text, float) and np.isnan(text)):
        return ""
    return re.sub(r"[^a-z0-9]", "", str(text).casefold())


def norm_state(text: object) -> str:
    k = norm_key(text)
    return STATE_ALIASES.get(k, k)


def _clean(val: object) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _to_float(val: str) -> float | None:
    t = val.replace(",", "").replace("%", "").strip()
    if not t or t in {"-", "--", "NA", "N/A", "Nil"}:
        return None
    try:
        v = float(t)
        return v if np.isfinite(v) else None
    except ValueError:
        return None


def _extraction_category(stage_pct: float | None, saline_units: int = 0, total_units: int = 0) -> str:
    if total_units > 0 and saline_units == total_units:
        return "Saline"
    if stage_pct is None or not np.isfinite(stage_pct):
        return "Unknown"
    if stage_pct > 100.0:
        return "Over-Exploited"
    if stage_pct > 90.0:
        return "Critical"
    if stage_pct > 70.0:
        return "Semi-Critical"
    return "Safe"


def parse_ingres_2025(pdf_path: Path) -> pd.DataFrame:
    ann2_rows: list[dict] = []
    ann3b_rows: list[dict] = []
    cur_state_2 = ""
    cur_state_3b = ""

    with pdfplumber.open(pdf_path) as pdf:
        # Locate exact Annexure II and Annexure III(B) start/end pages
        ann2_start = ann3a_start = ann3b_start = ann3c_start = None
        for i in range(150, len(pdf.pages)):
            txt = (pdf.pages[i].extract_text() or "").lower()
            if ann2_start is None and "annexure - ii" in txt and "district-wise ground water resources" in txt:
                ann2_start = i
            elif ann2_start is not None and ann3a_start is None and "annexure" in txt and "iii (a)" in txt:
                ann3a_start = i
            elif ann3a_start is not None and ann3b_start is None and "annexure" in txt and "iii (b)" in txt:
                ann3b_start = i
            elif ann3b_start is not None and ann3c_start is None and "annexure" in txt and "iii (c)" in txt:
                ann3c_start = i
                break

        if ann2_start is None or ann3a_start is None:
            raise RuntimeError(f"Could not locate IN-GRES Annexure II bounds ({ann2_start}, {ann3a_start})")
        print(f"IN-GRES 2025 bounds: Ann-II p.{ann2_start+1}..{ann3a_start}, Ann-III(B) p.{(ann3b_start or 0)+1}..{ann3c_start or 0}", flush=True)

        # Parse Annexure II: District-wise GW resources & stage of extraction
        for p_idx in range(ann2_start, ann3a_start):
            page = pdf.pages[p_idx]
            tables = page.extract_tables() or []
            for tbl in tables:
                for raw_row in tbl:
                    cells = [_clean(c) for c in raw_row]
                    non_empty = [c for c in cells if c]
                    if not non_empty:
                        continue
                    # Detect state banner row (single uppercase/title text cell, not header or total)
                    first = non_empty[0]
                    if len(non_empty) == 1 and not first.isdigit():
                        low = first.lower()
                        if not any(skip in low for skip in ("dynamic ground water", "annexure", "total", "note", "unit", "ham")):
                            cur_state_2 = first
                        continue
                    if not re.fullmatch(r"\d{1,3}", first):
                        continue
                    # Expect district name in col 1 and numeric metrics across remaining cells
                    district = cells[1] if len(cells) > 1 else ""
                    if not district or district.lower().startswith("total"):
                        continue
                    nums = [_to_float(c) for c in cells[2:]]
                    # In 16-col table: cells[2:] has 14 cols:
                    # 0..3 recharge parts, 4 total_recharge, 5 natural_discharge, 6 annual_extractable,
                    # 7..9 irr/ind/dom extraction, 10 total_extraction, 11 dom_alloc, 12 net_future, 13 stage_pct
                    valid_nums = [n for n in nums if n is not None]
                    if len(nums) >= 14 and len(valid_nums) >= 4:
                        total_recharge = nums[4]
                        annual_extractable = nums[6]
                        total_extraction = nums[10]
                        stage_pct = nums[13]
                        if stage_pct is None and annual_extractable and annual_extractable > 0 and total_extraction is not None:
                            stage_pct = 100.0 * total_extraction / annual_extractable
                        if stage_pct is not None and not (0.0 <= stage_pct <= 500.0):
                            stage_pct = None
                        ann2_rows.append({
                            "state": cur_state_2.title() if cur_state_2.isupper() else cur_state_2,
                            "state_key": norm_state(cur_state_2),
                            "district": district.title() if district.isupper() else district,
                            "district_key": norm_key(district),
                            "total_annual_recharge_ham": total_recharge,
                            "annual_extractable_gw_ham": annual_extractable,
                            "total_gw_extraction_ham": total_extraction,
                            "stage_of_extraction_pct": stage_pct,
                        })

        # Parse Annexure III(B): District-wise block categorization (Safe / Semi-Critical / Critical / Over-Exploited / Saline)
        if ann3b_start is not None and ann3c_start is not None:
            for p_idx in range(ann3b_start, ann3c_start):
                page = pdf.pages[p_idx]
                tables = page.extract_tables() or []
                for tbl in tables:
                    for raw_row in tbl:
                        cells = [_clean(c) for c in raw_row]
                        non_empty = [c for c in cells if c]
                        if not non_empty:
                            continue
                        first = non_empty[0]
                        if len(non_empty) == 1 and not first.isdigit():
                            low = first.lower()
                            if not any(skip in low for skip in ("dynamic ground water", "categorization", "annexure", "total", "note")):
                                cur_state_3b = first
                            continue
                        if not re.fullmatch(r"\d{1,3}", first):
                            continue
                        district = cells[1] if len(cells) > 1 else ""
                        if not district or district.lower().startswith("total"):
                            continue
                        # Extract integer/float counts: Total Units, Safe (No, %), Semi-Critical (No, %), Critical (No, %), OE (No, %), Saline (No, %)
                        vals = [_to_float(c) for c in cells[2:]]
                        if len(vals) >= 11 and vals[0] is not None and vals[0] >= 1:
                            total_u = int(round(vals[0]))
                            safe_u = int(round(vals[1] or 0))
                            sc_u = int(round(vals[3] or 0))
                            crit_u = int(round(vals[5] or 0))
                            oe_u = int(round(vals[7] or 0))
                            sal_u = int(round(vals[9] or 0))
                            ann3b_rows.append({
                                "state_key": norm_state(cur_state_3b),
                                "district_key": norm_key(district),
                                "total_assessment_units": total_u,
                                "safe_units": safe_u,
                                "semi_critical_units": sc_u,
                                "critical_units": crit_u,
                                "over_exploited_units": oe_u,
                                "saline_units": sal_u,
                            })

    df2 = pd.DataFrame(ann2_rows).drop_duplicates(subset=["state_key", "district_key"]).reset_index(drop=True)
    if ann3b_rows:
        df3b = pd.DataFrame(ann3b_rows).drop_duplicates(subset=["state_key", "district_key"])
        merged = df2.merge(df3b, on=["state_key", "district_key"], how="left")
    else:
        merged = df2.copy()
        for c in ("total_assessment_units", "safe_units", "semi_critical_units", "critical_units", "over_exploited_units", "saline_units"):
            merged[c] = np.nan

    tot = merged["total_assessment_units"].fillna(0)
    stressed = merged["critical_units"].fillna(0) + merged["over_exploited_units"].fillna(0)
    merged["stressed_units_pct"] = np.where(tot > 0, 100.0 * stressed / tot, np.nan).astype("float32")
    merged["extraction_category"] = [
        _extraction_category(s, int(sal or 0), int(t or 0))
        for s, sal, t in zip(merged["stage_of_extraction_pct"], merged["saline_units"].fillna(0), tot)
    ]
    merged["assessment_year"] = np.int16(2025)
    return merged


def parse_jjm_wqmis(jjm_dir: Path) -> tuple[pd.DataFrame, dict]:
    contam = pd.read_csv(jjm_dir / "jjm_contamination_remedial_2023_2026.csv")
    cov24 = pd.read_csv(jjm_dir / "jjm_testing_coverage_2024_25.csv")
    cov25 = pd.read_csv(jjm_dir / "jjm_testing_coverage_2025_26.csv")
    cov = pd.concat([cov24, cov25], ignore_index=True)

    def _int_col(s: pd.Series) -> pd.Series:
        return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False).replace("-", np.nan), errors="coerce")

    contam["state_key"] = contam["State/UT (official label)"].map(norm_state)
    contam["lab_tested"] = _int_col(contam["Laboratory samples tested"])
    contam["contaminated"] = _int_col(contam["Samples found contaminated"])
    contam["remedial"] = _int_col(contam["Remedial measures taken"])

    cov["state_key"] = cov["State/UT (official label)"].map(norm_state)
    cov["cov_lab_tested"] = _int_col(cov["Laboratory samples tested"])
    cov["ftk_tested"] = _int_col(cov["FTK samples tested"])

    # Use latest complete FY 2024-25 + latest FY 2025-26 (as of 02.03.2026)
    fy_order = {"2023-24": 1, "2024-25": 2, "2025-26": 3}
    contam["fy_rank"] = contam["Financial year"].map(fy_order).fillna(0)
    # Prefer 2025-26 where lab_tested > 0, else 2024-25
    latest_rows = []
    for skey, grp in contam.groupby("state_key"):
        grp = grp.sort_values("fy_rank", ascending=False)
        chosen = grp[grp["lab_tested"].fillna(0) > 0]
        row = chosen.iloc[0] if not chosen.empty else grp.iloc[0]
        fy = str(row["Financial year"])
        cov_match = cov[(cov["state_key"] == skey) & (cov["Financial year"] == fy)]
        ftk = float(cov_match["ftk_tested"].iloc[0]) if not cov_match.empty and pd.notna(cov_match["ftk_tested"].iloc[0]) else np.nan
        lab = float(row["lab_tested"]) if pd.notna(row["lab_tested"]) else np.nan
        cnt = float(row["contaminated"]) if pd.notna(row["contaminated"]) else np.nan
        rem = float(row["remedial"]) if pd.notna(row["remedial"]) else np.nan
        contam_pct = round(100.0 * cnt / lab, 3) if (pd.notna(lab) and lab > 0 and pd.notna(cnt)) else np.nan
        remedial_pct = round(100.0 * min(rem, cnt) / cnt, 2) if (pd.notna(cnt) and cnt > 0 and pd.notna(rem)) else np.nan
        latest_rows.append({
            "state": str(row["State/UT (official label)"]).strip(),
            "state_key": skey,
            "financial_year": fy,
            "lab_samples_tested": int(lab) if pd.notna(lab) else 0,
            "ftk_samples_tested": int(ftk) if pd.notna(ftk) else 0,
            "samples_contaminated": int(cnt) if pd.notna(cnt) else 0,
            "remedial_actions_taken": int(rem) if pd.notna(rem) else 0,
            "contamination_rate_pct": contam_pct,
            "remedial_coverage_pct": remedial_pct,
            "source": "JJM WQMIS Parliamentary Annex (Q1859 & Q6317)",
        })

    # Parse UP E. coli & Total Coliform exact summary
    up_micro = {}
    up_path = jjm_dir / "up_wqmis_parameterwise.csv"
    if up_path.is_file():
        up_df = pd.read_csv(up_path)
        for pname in ("E. coli", "Total Coliform"):
            m = up_df[up_df["Test By (Parameter)"].astype(str).str.casefold() == pname.casefold()]
            if not m.empty:
                r = m.iloc[0]
                tot = int(r["Total Test"])
                bad = int(r["Contaminated Found"])
                up_micro[pname.lower().replace(". ", "_").replace(" ", "_")] = {
                    "total_tests": tot,
                    "villages_tested": int(r["Village Tested"]),
                    "contaminated_found": bad,
                    "contamination_rate_pct": round(100.0 * bad / tot, 3) if tot > 0 else 0.0,
                }

    out = pd.DataFrame(latest_rows).sort_values("state_key").reset_index(drop=True)
    return out, up_micro


def main() -> int:
    ingres_df = parse_ingres_2025(INGRES_PDF_2025)
    for col in ("total_annual_recharge_ham", "annual_extractable_gw_ham", "total_gw_extraction_ham", "stage_of_extraction_pct", "stressed_units_pct"):
        ingres_df[col] = pd.to_numeric(ingres_df[col], errors="coerce").astype("float32")
    ingres_df.to_parquet(INGRES_OUT, index=False, compression="zstd")

    jjm_df, up_micro = parse_jjm_wqmis(JJM_DIR)
    jjm_df.to_parquet(JJM_OUT, index=False, compression="zstd")

    audit = {
        "ingres_2025": {
            "source_pdf": INGRES_PDF_2025.name,
            "districts": int(len(ingres_df)),
            "states": int(ingres_df["state_key"].nunique()),
            "stage_non_null": int(ingres_df["stage_of_extraction_pct"].notna().sum()),
            "categories": ingres_df["extraction_category"].value_counts().to_dict(),
            "artifact_bytes": int(INGRES_OUT.stat().st_size),
        },
        "jjm_wqmis": {
            "states_uts": int(len(jjm_df)),
            "total_lab_samples_latest_fy": int(jjm_df["lab_samples_tested"].sum()),
            "total_contaminated_latest_fy": int(jjm_df["samples_contaminated"].sum()),
            "up_microbial_summary": up_micro,
            "artifact_bytes": int(JJM_OUT.stat().st_size),
        },
    }
    AUDIT_OUT.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(f"IN-GRES 2025: {len(ingres_df)} districts across {ingres_df['state_key'].nunique()} states ({INGRES_OUT.stat().st_size:,} B)")
    print("  Categories:", audit["ingres_2025"]["categories"])
    print(f"JJM WQMIS   : {len(jjm_df)} states/UTs, {audit['jjm_wqmis']['total_lab_samples_latest_fy']:,} lab tests ({JJM_OUT.stat().st_size:,} B)")
    print("  UP Microbial:", up_micro)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
