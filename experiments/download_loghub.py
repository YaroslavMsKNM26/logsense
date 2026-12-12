"""Завантаження еталонних наборів Loghub (2 000 рядків кожен, з розміченими шаблонами).

Zhu J., He S., He P. et al. Loghub: A Large Collection of System Log Datasets
for AI-driven Log Analytics. ISSRE 2023. https://github.com/logpai/loghub
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

BASE = "https://raw.githubusercontent.com/logpai/loghub/master"
DATASETS = ["HDFS", "BGL", "Apache", "OpenSSH", "Zookeeper", "Hadoop", "Linux", "Proxifier"]
OUT = Path(__file__).resolve().parent.parent / "data" / "external" / "loghub"


def download(datasets=DATASETS, out: Path = OUT) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    ok = []
    for ds in datasets:
        target = out / f"{ds}_2k.log_structured.csv"
        if target.exists():
            ok.append(ds)
            continue
        url = f"{BASE}/{ds}/{ds}_2k.log_structured.csv"
        try:
            urllib.request.urlretrieve(url, target)
            ok.append(ds)
            print(f"  ✓ {ds}")
        except Exception as exc:  # noqa: BLE001
            print(f"  ✗ {ds}: {exc}", file=sys.stderr)
    return ok


if __name__ == "__main__":
    print("Завантаження Loghub у", OUT)
    print("Готово:", ", ".join(download()))
