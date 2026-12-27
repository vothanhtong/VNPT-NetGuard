"""Test khởi động: build đúng image sẽ triển khai rồi chạy thật với từng loại database.

Bổ sung cho pytest: pytest nạp code bằng Python của máy đang chạy test, còn ở đây là đúng Python,
thư viện và lệnh khởi động trong Dockerfile. Chỉ cần Docker và Python 3, không cài thêm gì.
Container thử tách khỏi hệ thống đang chạy: tên, cổng và database riêng, không gửi email hay SMS.

    make test-startup                                       # database trống + database cũ mẫu
    make test-startup DB=backups/netguard-truoc-giai-doan-2.db   # thêm bản sao một database thật
"""
import argparse
import http.cookiejar
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOPOLOGY = HERE.parents[1] / "lab" / "topology.json"
OLD_TABLES = ("events", "deliveries", "tickets", "inbox", "recipients")
PAGES = {"/": "NOC", "/login": "Đăng nhập", "/phieu": "Phiếu xử lý sự cố", "/alerts": "Alert Gateway",
         "/static/ui.css": "--card", "/static/bell.js": "mountBell"}
START_S = 40


def docker(*args: str, check: bool = True, **kw) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, **kw)
    if check and r.returncode:
        raise AssertionError(f"docker {args[0]} lỗi:\n{(r.stdout + r.stderr)[-3000:]}")
    return r.stdout + r.stderr


def rows(db: Path) -> dict[str, list]:
    c = sqlite3.connect(db)
    try:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: c.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in OLD_TABLES if t in have}
    finally:
        c.close()


def check(image: str, name: str, db: Path | None, tmp: Path) -> str:
    box = f"netguard-startup-{uuid.uuid4().hex[:8]}"
    docker("create", "--name", box, "-v", "/data", "-p", "127.0.0.1::8000", "-e", "DB_PATH=/data/netguard.db",
           "-e", "TOPOLOGY_FILE=/srv/topology.json", "-e", "GATEWAY_TOKEN=" + uuid.uuid4().hex, "-e", "SMTP_HOST=",
           "-e", "SMS_MODE=mock", "-e", "ZBX_INTERNAL_URL=http://127.0.0.1:9/api_jsonrpc.php", image)
    try:
        docker("cp", str(TOPOLOGY), f"{box}:/srv/topology.json")
        before = {}
        if db:
            before = rows(db)
            docker("cp", str(db), f"{box}:/data/netguard.db")
        docker("start", box)

        end, base = time.time() + START_S, ""
        while True:
            if docker("inspect", "-f", "{{.State.Running}}", box).strip() != "true":
                raise AssertionError("gateway tắt ngay khi khởi động:\n" + docker("logs", "--tail", "15", box))
            try:
                base = base or "http://" + docker("port", box, "8000").split()[0]
                urllib.request.urlopen(base + "/health", timeout=3).read()
                break
            except (OSError, IndexError, AssertionError):
                if time.time() > end:
                    raise AssertionError(f"không phản hồi sau {START_S} giây:\n" + docker("logs", "--tail", "15", box)) from None
                time.sleep(0.3)

        web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

        def get(path: str, body: dict | None = None) -> str:
            req = urllib.request.Request(base + path, json.dumps(body).encode() if body else None,
                                         {"Content-Type": "application/json"})
            try:
                return web.open(req, timeout=15).read().decode()
            except urllib.error.HTTPError as e:
                raise AssertionError(f"{path} trả {e.code}: {e.read().decode()[:300]}") from None

        for path, text in PAGES.items():
            assert text in get(path), f"{path} thiếu nội dung '{text}'"
        # Đăng nhập và đọc phiếu: chạm tới các bảng do migration tạo
        out = docker("exec", box, "python", "-m", "app.cli", "create-demo")
        email, pw = re.search(r"(\S+@\S+)\s+(\S+)", out).groups()
        get("/api/login", {"email": email, "password": pw})
        assert json.loads(get("/api/me"))["user"]["role"] == "manager"
        assert json.loads(get("/api/work-orders"))["total"] == 0 or db
        json.loads(get("/api/notifications"))
        json.loads(get("/api/mail"))

        logs = docker("logs", box)
        assert "Traceback" not in logs, logs[-3000:]
        note = ""
        if db:
            docker("exec", box, "python", "-c", "import sqlite3; s=sqlite3.connect('/data/netguard.db'); "
                   "d=sqlite3.connect('/tmp/sau.db'); s.backup(d); d.execute('PRAGMA journal_mode=DELETE'); d.close()")
            after_db = tmp / f"{box}.db"
            docker("cp", f"{box}:/tmp/sau.db", str(after_db))
            assert rows(after_db) == before, "dữ liệu cũ bị thay đổi sau khi nâng cấp"
            note = ", dữ liệu cũ còn nguyên: " + ", ".join(f"{len(v)} {k}" for k, v in before.items())
        return f"ĐẠT  {name}{note}"
    except AssertionError as e:
        return f"LỖI  {name}: {e}"
    finally:
        docker("rm", "-f", "-v", box, check=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--context", type=Path, default=HERE.parent, help="thư mục có Dockerfile của gateway")
    ap.add_argument("--db", type=Path, action="append", default=[], help="thử thêm với bản sao database này")
    args = ap.parse_args()
    image = f"netguard-startup-test:{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        old = tmp / "cu.db"
        c = sqlite3.connect(old)
        c.executescript((HERE / "fixtures" / "db_cu.sql").read_text(encoding="utf-8"))
        c.close()
        cases: list[tuple[str, Path | None]] = [("database trống", None), ("database cũ mẫu", old)]
        for i, p in enumerate(args.db):
            copy = tmp / f"that-{i}.db"         # chỉ đọc bản gốc
            copy.write_bytes(p.read_bytes())
            cases.append((f"bản sao {p.name}", copy))
        docker("build", "-q", "-t", image, str(args.context))
        try:
            with ThreadPoolExecutor() as pool:
                results = list(pool.map(lambda x: check(image, x[0], x[1], tmp), cases))
        finally:
            docker("image", "rm", image, check=False)
    print("\n".join(results))
    return int(any(r.startswith("LỖI") for r in results))


if __name__ == "__main__":
    sys.exit(main())
