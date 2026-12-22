import argparse
import json
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from lifecheckai.backend.app.services.water_service import CPCB_INDEX_PATH, rebuild_cpcb_records

AUDIT_PATH = CPCB_INDEX_PATH.with_suffix(".audit.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    verify = parser.parse_args().verify
    frame, audit = rebuild_cpcb_records()
    if frame.empty:
        raise RuntimeError("No CPCB source records were available.")
    audit_json = json.dumps(audit, indent=2, sort_keys=True) + "\n"
    if verify:
        pd.testing.assert_frame_equal(pd.read_parquet(CPCB_INDEX_PATH), frame, check_dtype=False)
        if AUDIT_PATH.read_text(encoding="utf-8") != audit_json:
            raise RuntimeError("CPCB quarantine totals differ from the rebuild.")
    else:
        frame.to_parquet(CPCB_INDEX_PATH, index=False, compression="zstd")
        AUDIT_PATH.write_text(audit_json, encoding="utf-8")
    print(f"{'Verified' if verify else 'Built'} {len(frame):,} rows across {len(audit)} CPCB inputs.")


if __name__ == "__main__":
    main()
