from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

BACKEND = Path(__file__).resolve().parents[1]
DATA = BACKEND / "data"
PANEL_PATH = DATA / "borewell_panel.parquet"
OUT_PATH = DATA / "borewell_mineral_trends.parquet"
MINERALS = ["tds", "hardness", "chloride", "sulphate", "alkalinity", "iron", "ph"]


def _aggregate(frame: pd.DataFrame, group_cols: list[str], scope: str) -> pd.DataFrame:
    grouped = frame.groupby(group_cols, observed=True, sort=True)
    agg = grouped[MINERALS].median().reset_index()
    counts = grouped.size().rename("sample_count").reset_index()
    merged = agg.merge(counts, on=group_cols, how="left")
    merged["scope"] = scope
    if "district_key" not in merged.columns:
        merged["district_key"] = ""
    return merged[["scope", "state_key", "district_key", "year", "sample_count", *MINERALS]]


def build_mineral_trends() -> pd.DataFrame:
    cols = ["state_key", "district_key", "year", *MINERALS]
    panel = pq.read_table(PANEL_PATH, columns=cols, use_threads=False).to_pandas(use_threads=False)
    panel["year"] = pd.to_numeric(panel["year"], errors="coerce")
    panel = panel.dropna(subset=["year", "state_key"]).copy()
    panel["year"] = panel["year"].astype("int16")
    panel["state_key"] = panel["state_key"].astype(str).str.strip()
    panel["district_key"] = panel["district_key"].fillna("").astype(str).str.strip()
    for col in MINERALS:
        panel[col] = pd.to_numeric(panel[col], errors="coerce").astype("float32")
        panel.loc[~np.isfinite(panel[col]), col] = np.nan

    district_df = _aggregate(panel.loc[panel["district_key"] != ""], ["state_key", "district_key", "year"], "district")
    state_df = _aggregate(panel, ["state_key", "year"], "state")
    combined = pd.concat([district_df, state_df], ignore_index=True)
    combined["year"] = combined["year"].astype("int16")
    combined["sample_count"] = combined["sample_count"].astype("int32")
    for col in MINERALS:
        combined[col] = combined[col].round(3).astype("float32")

    tmp = OUT_PATH.with_suffix(".parquet.tmp")
    pq.write_table(pa.Table.from_pandas(combined, preserve_index=False), tmp, compression="zstd")
    tmp.replace(OUT_PATH)
    return combined


if __name__ == "__main__":
    df = build_mineral_trends()
    size_kb = OUT_PATH.stat().st_size / 1024
    print(
        f"Wrote {OUT_PATH.name}: {len(df):,} rows ({size_kb:.1f} KB) | "
        f"districts={df.loc[df['scope']=='district', ['state_key','district_key']].drop_duplicates().shape[0]}, "
        f"states={df.loc[df['scope']=='state', 'state_key'].nunique()}, "
        f"years={int(df['year'].min())}-{int(df['year'].max())}"
    )
