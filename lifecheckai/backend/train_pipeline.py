from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lifecheckai.backend.app.services.ml_service import train_model


if __name__ == "__main__":
    metrics = train_model(force=True)
    for year, outcomes in metrics.get("breach_rates_by_year", {}).items():
        rate = outcomes["rate"]
        percentage = f"{rate:.2%}" if rate is not None else "unavailable"
        print(f"{year}: {percentage} ({outcomes['breaches']}/{outcomes['measured']} measured station-years)")
    print(json.dumps(metrics, indent=2))
    if "error" in metrics:
        raise SystemExit(1)
