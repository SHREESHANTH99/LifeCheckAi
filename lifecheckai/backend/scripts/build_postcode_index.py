import argparse
from collections import defaultdict
from pathlib import Path

from pyarrow import Table
from pyarrow.parquet import ParquetFile, write_table
from shapely import from_wkb
from shapely.ops import unary_union

SOURCE = "https://www.data.gov.in/catalog/all-india-pincode-boundary-geo-json"
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "india_post_pin_index.parquet"


def build(source: Path) -> None:
    grouped = defaultdict(list)
    columns = ["Pincode", "Office_Name", "Division", "geometry"]
    with ParquetFile(source) as dataset:
        for batch in dataset.iter_batches(columns=columns):
            for row in batch.to_pylist():
                code = row["Pincode"]
                if code and len(code) == 6 and code.isascii() and code.isdecimal() and row["geometry"]:
                    grouped[code].append(row)
    records = []
    for code, rows in sorted(grouped.items()):
        points = [from_wkb(row["geometry"]) for row in rows]
        shape = points[0] if len(points) == 1 else unary_union([point.buffer(0) for point in points])
        if shape.is_empty:
            continue
        point = shape.representative_point()
        if 6 <= point.y <= 38 and 68 <= point.x <= 98:
            records.append({
                "pin": code, "office": (rows[0]["Office_Name"] or "").strip(),
                "division": (rows[0]["Division"] or "").strip(), "lat": point.y, "lon": point.x,
            })
    metadata = {b"source": SOURCE.encode(), b"licence": b"GODL-India", b"publisher": b"Department of Posts, Government of India",
                b"derived": b"Interior representative points of India Post PIN boundaries, 2025 release"}
    write_table(Table.from_pylist(records).replace_schema_metadata(metadata), OUTPUT, compression="zstd")
    print(f"Wrote {len(records):,} PIN codes to {OUTPUT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the offline index from India Post's PIN boundary GeoParquet.")
    parser.add_argument("source", type=Path)
    build(parser.parse_args().source)
