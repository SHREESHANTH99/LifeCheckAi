from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lifecheckai.backend.app.services.ml_service import train_model


if __name__ == "__main__":
    metrics = train_model(force=True)
    print(json.dumps(metrics, indent=2))
    if "error" in metrics:
        raise SystemExit(1)
