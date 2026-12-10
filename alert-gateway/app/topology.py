"""Sơ đồ đấu nối + vị trí địa lý, đọc một lần từ lab/topology.json.

Là nguồn dữ liệu tĩnh dùng chung cho noc.py (dashboard) và ports.py (mô tả cổng,
phạm vi ảnh hưởng). Trước đây ports.py phải import ngược từ noc.py để lấy dữ liệu này.
"""

import json
import os
from pathlib import Path

_PATH = Path(os.environ.get("TOPOLOGY_FILE", Path(__file__).resolve().parents[2] / "lab" / "topology.json"))

TOPOLOGY: dict = json.loads(_PATH.read_text(encoding="utf-8"))
DEVICES: list[dict] = TOPOLOGY["devices"]
LINKS: list[dict] = TOPOLOGY["links"]
REGION: dict = TOPOLOGY.get("region", {})

DEVICE_BY_HOST: dict[str, dict] = {d["host"]: d for d in DEVICES}
