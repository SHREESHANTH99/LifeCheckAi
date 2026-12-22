from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

from fastapi.testclient import TestClient

from lifecheckai.backend.app.main import app


def measure(stage):
    status = Path("/proc/self/status").read_text().splitlines()
    rss = {line.split(":")[0]: int(line.split()[1]) / 1024
           for line in status if line.startswith(("VmRSS:", "VmHWM:"))}
    group = Path("/proc/self/cgroup").read_text().strip().split("::")[-1]
    peak = Path("/sys/fs/cgroup") / group.lstrip("/") / "memory.peak"
    print(stage, "MiB", rss, "cgroup peak", int(peak.read_text()) / 2**20, flush=True)
    return rss["VmHWM"]


def main():
    with TestClient(app) as client:
        assert measure("startup") < 420
        assert "sklearn" not in sys.modules and "lightgbm" not in sys.modules
        paths = [
            "/api/water/domestic-impact?lat=28.6139&lon=77.209",
            "/api/water/domestic-impact?lat=12.9716&lon=77.5946",
            "/api/water/predict?state=Delhi",
            "/api/water/trends?state=Delhi",
            "/api/water/nearby?lat=28.61&lon=77.21",
            "/api/location-suggestions?q=110001",
        ]
        client.get(paths[0]).raise_for_status()
        measure("first inference")
        with ThreadPoolExecutor(max_workers=6) as pool:
            for response in pool.map(client.get, paths * 4):
                response.raise_for_status()
                assert response.json()
        assert measure("concurrent") < 512


if __name__ == "__main__":
    main()
