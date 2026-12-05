"""Vẽ hình cho báo cáo VNPT-NetGuard (SVG -> PNG bằng Chrome headless)."""
import json, math, subprocess, sys
from pathlib import Path

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
TOPO = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

FONT = "Arial, Helvetica, sans-serif"
NAVY, BLUE, LIGHT, TEAL, ORANGE, RED, GREY, INK = "#163a63", "#2f6fb3", "#dce9f7", "#13807f", "#d9731a", "#c0392b", "#6b7785", "#1d2733"


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=14, weight="normal", fill=INK, anchor="middle", style=""):
    return f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" {style}>{esc(s)}</text>'


def lines(x, y, rows, size=14, gap=None, **kw):
    gap = gap or size * 1.3
    return "".join(text(x, y + i * gap, r, size=size, **kw) for i, r in enumerate(rows))


def arrow(x1, y1, x2, y2, color="#fff", w=2.2, head=6):
    a = math.atan2(y2 - y1, x2 - x1)
    hx, hy = x2 - head * math.cos(a), y2 - head * math.sin(a)
    p1 = (hx + head * 0.6 * math.sin(a), hy - head * 0.6 * math.cos(a))
    p2 = (hx - head * 0.6 * math.sin(a), hy + head * 0.6 * math.cos(a))
    return (f'<line x1="{x1}" y1="{y1}" x2="{hx}" y2="{hy}" stroke="{color}" stroke-width="{w}" stroke-linecap="round"/>'
            f'<polygon points="{x2},{y2} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{color}"/>')


# ---------- biểu tượng thiết bị (tâm tại 0,0) ----------
def router(x, y, s=1.0):
    g = (f'<g transform="translate({x},{y}) scale({s})">'
         f'<path d="M-44 -10 V14 A44 13 0 0 0 44 14 V-10" fill="{NAVY}"/>'
         f'<ellipse cx="0" cy="-10" rx="44" ry="13" fill="{BLUE}" stroke="{NAVY}" stroke-width="1.5"/>')
    g += arrow(-30, -10, -10, -10) + arrow(30, -10, 10, -10) + arrow(-6, -5, -22, -3) + arrow(6, -15, 22, -17)
    return g + "</g>"


def switch(x, y, color=BLUE, dark=NAVY, s=1.0):
    g = (f'<g transform="translate({x},{y}) scale({s})">'
         f'<polygon points="-44,-12 -30,-24 50,-24 36,-12" fill="{color}" stroke="{dark}" stroke-width="1.2"/>'
         f'<rect x="-44" y="-12" width="80" height="30" fill="{dark}"/>'
         f'<polygon points="36,-12 50,-24 50,6 36,18" fill="{dark}" opacity=".8"/>')
    g += arrow(-28, -15, 4, -15) + arrow(30, -21, -2, -21)
    g += "".join(f'<rect x="{-38 + i * 9}" y="2" width="6" height="5" fill="#9fc3ea"/>' for i in range(8))
    return g + "</g>"


def olt(x, y, s=1.0):
    g = (f'<g transform="translate({x},{y}) scale({s})">'
         f'<rect x="-44" y="-26" width="88" height="52" rx="4" fill="#2b3a4a" stroke="#141d27" stroke-width="1.5"/>'
         f'<rect x="-38" y="-20" width="20" height="7" fill="#58d68d"/>')
    for r in range(3):
        for c in range(8):
            g += f'<circle cx="{-30 + c * 9}" cy="{-2 + r * 9}" r="2.6" fill="{ORANGE if r == 0 else "#7f8c9a"}"/>'
    g += text(22, -13, "OLT", size=10, weight="bold", fill="#fff")
    return g + "</g>"


def splitter(x, y, ratio="1:8"):
    return (f'<g transform="translate({x},{y})"><polygon points="0,-14 -17,13 17,13" fill="#fff" stroke="{ORANGE}" stroke-width="2.2"/>'
            + text(0, 9, ratio, size=9, weight="bold", fill=ORANGE) + "</g>")


def house(x, y):
    return (f'<g transform="translate({x},{y})"><polygon points="-15,-3 0,-17 15,-3" fill="{RED}"/>'
            f'<rect x="-12" y="-3" width="24" height="18" fill="#f4f1ea" stroke="#8a7f6a" stroke-width="1.2"/>'
            f'<rect x="-4" y="5" width="8" height="10" fill="#8a7f6a"/></g>')


def tower(x, y, s=1.0):
    g = (f'<g transform="translate({x},{y}) scale({s})" stroke="#3c4a5a" stroke-width="2" fill="none">'
         '<path d="M0 -40 L-18 34 M0 -40 L18 34 M-13 14 L13 14 M-8 -6 L8 -6 M-13 14 L8 -6 M13 14 L-8 -6 M-18 34 L13 14 M18 34 L-13 14"/>'
         '<rect x="-9" y="-46" width="5" height="14" fill="#3c4a5a"/><rect x="4" y="-46" width="5" height="14" fill="#3c4a5a"/>')
    g += (f'<path d="M-16 -50 a22 22 0 0 0 0 26 M-24 -56 a32 32 0 0 0 0 38 M16 -50 a22 22 0 0 1 0 26 M24 -56 a32 32 0 0 1 0 38" stroke="{RED}" stroke-width="2"/>')
    return g + "</g>"


def phone(x, y):
    return (f'<g transform="translate({x},{y})"><rect x="-8" y="-14" width="16" height="28" rx="3" fill="#3c4a5a"/>'
            f'<rect x="-6" y="-10" width="12" height="18" fill="#bcd7f0"/></g>')


def cloud(x, y, w=1.0):
    return (f'<g transform="translate({x},{y}) scale({w})"><path d="M-78 28 C-112 28 -112 -12 -80 -14 C-80 -50 -26 -56 -8 -30 '
            f'C8 -62 66 -52 66 -18 C104 -18 104 28 70 28 Z" fill="#eef4fb" stroke="{BLUE}" stroke-width="2"/></g>')


def server(x, y, color=NAVY, s=1.0):
    g = (f'<g transform="translate({x},{y}) scale({s})"><rect x="-24" y="-34" width="48" height="68" rx="4" fill="{color}"/>')
    for i in range(4):
        g += f'<rect x="-17" y="{-27 + i * 12}" width="34" height="7" rx="1.5" fill="#ffffff" opacity=".85"/><circle cx="12" cy="{-23.5 + i * 12}" r="1.8" fill="#58d68d"/>'
    return g + "</g>"


def database(x, y):
    return (f'<g transform="translate({x},{y})"><path d="M-26 -22 V22 A26 8 0 0 0 26 22 V-22" fill="{TEAL}"/>'
            f'<ellipse cx="0" cy="-22" rx="26" ry="8" fill="#3fb0ae" stroke="{TEAL}"/>'
            f'<path d="M-26 -6 A26 8 0 0 0 26 -6 M-26 8 A26 8 0 0 0 26 8" fill="none" stroke="#fff" stroke-width="1.5"/></g>')


def monitor(x, y):
    return (f'<g transform="translate({x},{y})"><rect x="-38" y="-28" width="76" height="48" rx="3" fill="#2b3a4a"/>'
            f'<rect x="-33" y="-23" width="66" height="38" fill="#e8f3ec"/>'
            f'<polyline points="-28,8 -16,-2 -6,4 6,-12 16,-6 28,-16" fill="none" stroke="{TEAL}" stroke-width="2.2"/>'
            f'<circle cx="18" cy="8" r="4" fill="{RED}"/><rect x="-6" y="20" width="12" height="8" fill="#2b3a4a"/><rect x="-18" y="28" width="36" height="4" fill="#2b3a4a"/></g>')


def person(x, y, color=NAVY):
    return (f'<g transform="translate({x},{y})"><circle cx="0" cy="-16" r="11" fill="{color}"/>'
            f'<path d="M-22 22 C-22 -2 22 -2 22 22 Z" fill="{color}"/></g>')


def envelope(x, y):
    return (f'<g transform="translate({x},{y})"><rect x="-22" y="-15" width="44" height="30" rx="3" fill="#fff" stroke="{NAVY}" stroke-width="2"/>'
            f'<polyline points="-22,-15 0,4 22,-15" fill="none" stroke="{NAVY}" stroke-width="2"/></g>')


def plane(x, y):
    return (f'<g transform="translate({x},{y})"><circle r="21" fill="#2a9fd8"/>'
            f'<path d="M-11 0 L12 -9 L7 11 L1 4 Z" fill="#fff"/><path d="M1 4 L-2 10 L-1 3 Z" fill="#cfe9f7"/></g>')


def sms(x, y):
    return (f'<g transform="translate({x},{y})"><rect x="-13" y="-22" width="26" height="44" rx="4" fill="#3c4a5a"/>'
            f'<rect x="-10" y="-17" width="20" height="30" fill="#fff"/>'
            f'<rect x="-7" y="-13" width="14" height="9" rx="3" fill="#58b368"/><rect x="-7" y="-1" width="11" height="7" rx="3" fill="#bbb"/></g>')


def svg(w, h, body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><rect width="{w}" height="{h}" fill="#fff"/>{body}</svg>'


def render(name, w, h, body):
    s = svg(w, h, body)
    (OUT / f"{name}.svg").write_text(s, encoding="utf-8")
    html = OUT / f"{name}.html"
    html.write_text(f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;overflow:hidden}}</style>{s}', encoding="utf-8")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={w},{h}",
                    "--force-device-scale-factor=2", f"--screenshot={OUT / (name + '.png')}", html.as_uri()],
                   check=True, capture_output=True)
    print("đã vẽ", name)


def link(x1, y1, x2, y2, color=NAVY, w=3, dash=""):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{w}"{d} stroke-linecap="round"/>'


def tag(x, y, s, color=GREY, size=11.5, anchor="middle"):
    """Nhãn nhỏ có nền trắng để không bị đường kẻ đè lên."""
    wdt = len(s) * size * 0.56 + 8
    x0 = x - wdt / 2 if anchor == "middle" else (x if anchor == "start" else x - wdt)
    return (f'<rect x="{x0:.1f}" y="{y - size}" width="{wdt:.1f}" height="{size + 5}" rx="3" fill="#fff" opacity=".92"/>'
            + text(x0 + wdt / 2, y, s, size=size, fill=color))


# ================= HÌNH 1: SƠ ĐỒ MẠNG =================
def fig_topology():
    W, H = 1640, 1010
    D = {d["host"]: d for d in TOPO["devices"]}
    P = {"core-nt01": (820, 215),
         "agg-nt01": (300, 400), "olt-nt01": (180, 590), "asw-vl01": (420, 590),
         "agg-nh01": (850, 400), "olt-nh01": (650, 590), "asw-nd01": (850, 590), "bts-nh01": (1050, 590),
         "agg-vg01": (1390, 400), "olt-vg01": (1280, 590), "asw-dl01": (1500, 590)}
    nets = {ln["id"]: f"10.20.{i + 1}.0/29" for i, ln in enumerate(TOPO["links"])}
    b = text(28, 42, "Sơ đồ mạng mô phỏng: Core – MAN-E – truy nhập (OLT, LSW, BTS)", size=22, weight="bold", anchor="start")
    b += text(28, 68, "Mỗi đường truyền là một mạng /29 riêng; nhãn ethX ở hai đầu là cổng của thiết bị tương ứng", size=14, fill=GREY, anchor="start")
    # vùng khu vực
    for x0, x1, name in ((30, 560, "Khu vực Nha Trang"), (580, 1130, "Khu vực Ninh Hòa"), (1150, 1610, "Khu vực Vạn Giã")):
        b += f'<rect x="{x0}" y="320" width="{x1 - x0}" height="600" rx="14" fill="#f6f9fc" stroke="#9fb3c8" stroke-width="1.5" stroke-dasharray="7 5"/>'
        b += text(x0 + 16, 346, name, size=15, weight="bold", fill="#46607d", anchor="start")
    # Internet + core
    b += cloud(820, 100, 1.0) + lines(820, 96, ["Internet / mạng lõi", "IP/MPLS VNPT"], size=13, fill=NAVY, weight="bold")
    b += link(820, 128, 820, 190, NAVY, 4)
    # mạng quản lý
    b += f'<rect x="30" y="120" width="330" height="150" rx="10" fill="#fff8ef" stroke="{ORANGE}" stroke-width="1.5"/>'
    b += server(80, 195, NAVY, 0.9)
    b += text(120, 155, "Máy chủ giám sát (NMS)", size=14, weight="bold", anchor="start")
    b += lines(120, 178, ["Zabbix 7.0 · Alert Gateway", "Mạng quản lý 172.30.0.0/24", "poll SNMP/ICMP qua cổng eth0", "của từng thiết bị"], size=12.5, fill=GREY, anchor="start")
    # đường truyền
    def ends(ln):
        (x1, y1), (x2, y2) = P[ln["a"]], P[ln["b"]]
        if ln["b"].startswith("bts"):
            y2 -= 44
        return x1, y1, x2, y2
    for ln in TOPO["links"]:
        x1, y1, x2, y2 = ends(ln)
        b += link(x1, y1, x2, y2, NAVY, 3.2)
    for ln in TOPO["links"]:
        x1, y1, x2, y2 = ends(ln)
        horiz = abs(y2 - y1) < 5
        t1, t2 = (0.3, 0.8) if not horiz else (0.12, 0.88)
        if ln["a"] == "core-nt01":
            t1, t2 = 0.2, 0.86
        b += tag(x1 + (x2 - x1) * t1, y1 + (y2 - y1) * t1 + 4, ln["a_if"], NAVY, 12)
        b += tag(x1 + (x2 - x1) * t2, y1 + (y2 - y1) * t2 + 4, ln["b_if"], NAVY, 12)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        b += tag(mx, my - 8 if horiz else my + 4, nets[ln["id"]], GREY, 11)
    # thiết bị
    def label(h, y_off=46, side=None):
        x, y = P[h]
        d = D[h]
        role = {"core": "Core Router", "agg": "MAN-E (switch tập trung)"}.get(d["layer"], d["role"].split(" (")[0].replace("Access Switch", "LSW (switch truy nhập)"))
        if h.startswith("bts"):
            role = "Trạm BTS 4G/5G"
        if h.startswith("olt"):
            role = f"OLT GPON · {d['onu_total']} ONU"
        if side == "left":
            return text(x - 62, y - 14, h, size=13.5, weight="bold", anchor="end") + lines(x - 62, y + 3, [role, d["ip"]], size=13, gap=17, anchor="end")
        if side == "right":
            return text(x + 66, y - 14, h, size=13.5, weight="bold", anchor="start") + lines(x + 66, y + 3, [role, d["ip"]], size=13, gap=17, anchor="start")
        return text(x, y + y_off, h, size=13.5, weight="bold") + lines(x, y + y_off + 17, [role, d["ip"]], size=13, gap=17)
    b += router(*P["core-nt01"]) + label("core-nt01", side="right")
    for h, sd in (("agg-nt01", "left"), ("agg-nh01", "left"), ("agg-vg01", "right")):
        b += switch(*P[h]) + label(h, side=sd)
    for h in ("asw-vl01", "asw-nd01", "asw-dl01"):
        b += switch(*P[h], color="#3fb0ae", dark=TEAL, s=0.85) + label(h, 42)
    for h in ("olt-nt01", "olt-nh01", "olt-vg01"):
        b += olt(*P[h]) + label(h, 46)
        x, y = P[h]
        b += link(x, y + 98, x, 745, ORANGE, 2.5)
        b += splitter(x, 760, "1:8")
        b += link(x, 773, x, 800, ORANGE, 2) + link(x - 45, 800, x + 45, 800, ORANGE, 2)
        for dx in (-45, 0, 45):
            b += link(x + dx, 800, x + dx, 830, ORANGE, 2) + house(x + dx, 848)
        b += text(x, 892, "ONT tại nhà khách hàng", size=12.5, fill=GREY)
        b += text(x + 30, 735, "cáp quang", size=11.5, fill=ORANGE, anchor="start")
    x, y = P["bts-nh01"]
    b += tower(x, y + 2, 0.95) + label("bts-nh01", 50)
    for dx in (-50, 0, 50):
        b += link(x, 708, x + dx, 790, RED, 1.6, "5 5") + phone(x + dx, 808)
    b += text(x, 846, "Thuê bao di động", size=12.5, fill=GREY)
    # chú giải
    lg = 950
    b += link(40, lg, 90, lg, NAVY, 3.2) + text(100, lg + 5, "Đường truyền Ethernet giữa các trạm (giám sát bằng SNMP IF-MIB)", size=13, anchor="start")
    b += link(640, lg, 690, lg, ORANGE, 2.5) + text(700, lg + 5, "Cáp quang GPON (theo dõi gián tiếp qua số ONU online)", size=13, anchor="start")
    b += link(1180, lg, 1230, lg, RED, 1.6, "5 5") + text(1240, lg + 5, "Sóng vô tuyến", size=13, anchor="start")
    b += text(40, 990, "Vị trí và đấu nối chỉ mang tính minh họa cho mô hình thử nghiệm, không phải sơ đồ mạng thực tế.", size=12, fill=GREY, anchor="start")
    render("hinh1-so-do-mang", W, H, b)


# ================= HÌNH 2: KIẾN TRÚC =================
def fig_arch():
    W, H = 1640, 800
    b = text(28, 42, "Kiến trúc hệ thống giám sát và cảnh báo VNPT-NetGuard", size=22, weight="bold", anchor="start")
    b += text(28, 68, "Toàn bộ chạy bằng Docker trên một máy tính (17 container); phần màu cam là phần tự xây dựng của đề tài", size=14, fill=GREY, anchor="start")
    # khung docker host
    b += f'<rect x="24" y="96" width="1160" height="500" rx="16" fill="none" stroke="#9fb3c8" stroke-width="1.5" stroke-dasharray="8 6"/>'
    b += text(44, 124, "Máy chủ Docker (mô hình thử nghiệm)", size=14, weight="bold", fill="#46607d", anchor="start")

    def panel(x, y, w, h, title, sub, fill="#f3f7fb", stroke="#9fb3c8", accent=False):
        st = ORANGE if accent else stroke
        f = "#fff5eb" if accent else fill
        return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{f}" stroke="{st}" stroke-width="{2.4 if accent else 1.5}"/>'
                + text(x + w / 2, y + 30, title, size=17, weight="bold", fill=ORANGE if accent else NAVY)
                + text(x + w / 2, y + 52, sub, size=12.5, fill=GREY))
    # cột 1: thiết bị
    b += panel(50, 150, 300, 420, "Thiết bị mạng mô phỏng", "11 container Alpine + net-snmp")
    b += router(130, 250, 0.8) + text(130, 292, "Core", size=12.5) + switch(270, 250, s=0.8) + text(270, 292, "MAN-E", size=12.5)
    b += olt(130, 365, 0.8) + text(130, 405, "OLT GPON", size=12.5) + switch(270, 365, "#3fb0ae", TEAL, 0.75) + text(270, 405, "LSW", size=12.5)
    b += tower(130, 480, 0.75) + text(130, 528, "BTS", size=12.5)
    b += lines(270, 470, ["Trả lời SNMPv2-MIB,", "IF-MIB, CPU/RAM,", "số ONU online"], size=12.5, fill=GREY)
    b += text(200, 552, "lab/topology.json: nguồn duy nhất", size=12, fill=GREY)
    # cột 2: zabbix
    b += panel(420, 150, 330, 420, "Hệ thống NMS", "Zabbix 7.0 + PostgreSQL 16")
    b += server(520, 260) + text(520, 320, "Zabbix server", size=13, weight="bold") + database(650, 260) + text(650, 320, "PostgreSQL", size=13, weight="bold")
    b += lines(440, 372, ["• Poll SNMP 10–30 s, ping ICMP 20 s", "• Tự dò cổng (LLD) mỗi 2 phút", "• Trigger so ngưỡng, có phụ thuộc", "• Action: gửi ngay, leo thang", "   sau 3 phút nếu chưa ACK", "• Media type webhook"], size=13.5, gap=24, anchor="start")
    # cột 3: gateway
    b += panel(820, 150, 340, 420, "Alert Gateway", "FastAPI + SQLite (tự xây dựng)", accent=True)
    b += server(990, 260, ORANGE)
    b += lines(842, 340, ["• Xác thực webhook bằng token", "• Tra cổng → thiết bị đầu xa,", "   số thuê bao bị ảnh hưởng", "• Chống trùng, chập chờn, bão", "• Mở / đóng phiếu sự cố, MTTR", "• Phân kênh theo mức độ", "• NOC Dashboard, nút ACK"], size=13.5, gap=24, anchor="start")
    # kênh + người
    b += panel(1250, 150, 360, 330, "Kênh cảnh báo", "theo ma trận routing.yaml", fill="#fff")
    b += sms(1310, 240) + text(1350, 236, "SMS", size=14, weight="bold", anchor="start") + text(1350, 256, "CRITICAL, đứt tuyến, leo thang", size=12.5, fill=GREY, anchor="start")
    b += plane(1310, 320) + text(1350, 316, "Telegram", size=14, weight="bold", anchor="start") + text(1350, 336, "từ mức MINOR trở lên", size=12.5, fill=GREY, anchor="start")
    b += envelope(1310, 400) + text(1350, 396, "Email", size=14, weight="bold", anchor="start") + text(1350, 416, "từ mức WARNING trở lên", size=12.5, fill=GREY, anchor="start")
    b += person(1330, 580) + lines(1370, 570, ["Người quản lý,", "trực ca, trưởng ca"], size=14, weight="bold", anchor="start")
    # giao diện
    b += f'<rect x="420" y="640" width="740" height="130" rx="12" fill="#f3f7fb" stroke="#9fb3c8" stroke-width="1.5"/>'
    b += monitor(500, 702) + lines(560, 692, ["NOC Dashboard (cổng 8000)", "bản đồ, trạng thái từng cổng, sự cố, ACK"], size=13, anchor="start")
    b += monitor(880, 702) + lines(940, 692, ["Grafana (3000) · Zabbix web (8080)", "Mailpit (8025): hộp thư email demo"], size=13, anchor="start")
    # mũi tên
    def harrow(x1, x2, y, lab, color=NAVY):
        return (f'<line x1="{x1}" y1="{y}" x2="{x2 - 12}" y2="{y}" stroke="{color}" stroke-width="2.5"/>'
                f'<polygon points="{x2},{y} {x2 - 13},{y - 7} {x2 - 13},{y + 7}" fill="{color}"/>' + text((x1 + x2) / 2, y - 10, lab, size=12.5, fill=color))
    b += (f'<line x1="362" y1="440" x2="418" y2="440" stroke="{NAVY}" stroke-width="2.5"/><polygon points="350,440 363,433 363,447" fill="{NAVY}"/>'
          + text(385, 428, "poll", size=12.5, fill=NAVY))
    b += harrow(752, 818, 440, "webhook")
    b += harrow(1162, 1248, 315, "gửi", ORANGE)
    b += f'<line x1="1430" y1="482" x2="1430" y2="538" stroke="{ORANGE}" stroke-width="2.5"/><polygon points="1430,550 1423,537 1437,537" fill="{ORANGE}"/>'
    b += text(1440, 516, "tin sự cố / đã khắc phục", size=12.5, fill=ORANGE, anchor="start")
    b += f'<path d="M990 572 V620" stroke="{NAVY}" stroke-width="2" fill="none" stroke-dasharray="6 4"/><polygon points="990,638 983,624 997,624" fill="{NAVY}"/>'
    b += f'<path d="M585 572 V620" stroke="{NAVY}" stroke-width="2" fill="none" stroke-dasharray="6 4"/><polygon points="585,638 578,624 592,624" fill="{NAVY}"/>'
    b += f'<path d="M1290 610 V705 H1162" stroke="{NAVY}" stroke-width="2" fill="none" stroke-dasharray="6 4"/><polygon points="1162,705 1175,698 1175,712" fill="{NAVY}"/>'
    b += text(1298, 662, "xem, bấm ACK", size=12.5, fill=NAVY, anchor="start")
    render("hinh2-kien-truc", W, H, b)


# ================= HÌNH 3: LUỒNG XỬ LÝ (SWIMLANE) =================
def fig_flow(detect, recover):
    W, H = 1780, 760
    lanes = [("Thiết bị mạng", "#eef1f4"), ("Zabbix (NMS)", "#e7f0fa"), ("Alert Gateway", "#fff3e6"), ("Người quản lý", "#eaf5ee")]
    y0, lh, hw = 90, 140, 140
    b = text(28, 42, "Luồng xử lý một sự cố: từ lúc đứt cổng đến tin “đã khắc phục”", size=22, weight="bold", anchor="start")
    b += text(28, 68, "Ví dụ kịch bản KB2b: đứt cổng eth5 của MAN-E Ninh Hòa (agg-nh01) nối xuống trạm BTS", size=14, fill=GREY, anchor="start")
    for i, (name, col) in enumerate(lanes):
        y = y0 + i * lh
        b += f'<rect x="20" y="{y}" width="{W - 40}" height="{lh}" fill="{col}" stroke="#c4cfdb"/>'
        b += f'<rect x="20" y="{y}" width="{hw}" height="{lh}" fill="#fff" stroke="#c4cfdb"/>'
        b += text(20 + hw / 2, y + lh / 2 + 5, name, size=15, weight="bold", fill=NAVY)
    cols = [245 + 178 * i for i in range(9)]
    cy = [y0 + lh / 2 + i * lh for i in range(4)]
    BW, BH = 156, 74

    def box(c, l, rows, color=NAVY, dashed=False, strong=False):
        x, y = cols[c], cy[l]
        d = ' stroke-dasharray="6 4"' if dashed else ""
        fill = "#fff"
        s = (f'<rect x="{x - BW / 2}" y="{y - BH / 2}" width="{BW}" height="{BH}" rx="9" fill="{fill}" stroke="{color}" stroke-width="{2.6 if strong else 1.6}"{d}/>')
        n = len(rows)
        return s + lines(x, y - (n - 1) * 8.5 + 5, rows, size=13, gap=17)

    def path(d, color=NAVY, dashed=False):
        da = ' stroke-dasharray="6 4"' if dashed else ""
        return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2"{da}/>'

    def head(x, y, direction, color=NAVY):
        pts = {"down": f"{x},{y} {x - 6},{y - 11} {x + 6},{y - 11}", "up": f"{x},{y} {x - 6},{y + 11} {x + 6},{y + 11}",
               "right": f"{x},{y} {x - 11},{y - 6} {x - 11},{y + 6}"}[direction]
        return f'<polygon points="{pts}" fill="{color}"/>'
    L, R = lambda c: cols[c] - BW / 2, lambda c: cols[c] + BW / 2
    T, B = lambda l: cy[l] - BH / 2, lambda l: cy[l] + BH / 2
    b += box(0, 0, ["Cổng eth5 DOWN", "(đứt cáp xuống BTS)"], RED, strong=True)
    b += box(1, 1, ["Poll SNMP thấy", "ifOperStatus = 2"])
    b += box(2, 1, ["Trigger → sự kiện", "PROBLEM; action", "gọi webhook"])
    b += box(3, 2, ["Tra cổng: eth5 →", "bts-nh01; ảnh hưởng", "1 trạm BTS"], ORANGE)
    b += box(4, 2, ["Chống nhiễu, mở", "phiếu; gửi SMS,", "Telegram, Email"], ORANGE)
    b += box(4, 3, ["Nhận tin SỰ CỐ", "kèm cổng, ảnh hưởng"], TEAL)
    b += box(5, 3, ["Bấm ACK trên NOC", "Dashboard, cử", "người xử lý"], TEAL)
    b += box(5, 1, ["Chưa ACK sau", "3 phút: leo thang", "SMS trưởng ca"], NAVY, dashed=True)
    b += box(6, 0, ["Cổng eth5 UP lại", "(đã hàn, thay cáp)"], "#2e8b57", strong=True)
    b += box(7, 1, ["Trigger hết điều", "kiện → sự kiện", "RESOLVED"])
    b += box(8, 2, ["Đóng phiếu,", "tính thời gian", "kéo dài, MTTR"], ORANGE)
    b += box(8, 3, ["Nhận tin", "ĐÃ KHẮC PHỤC"], TEAL, strong=True)
    # nối
    b += path(f"M{R(0)} {cy[0]} H{cols[1]} V{T(1)}") + head(cols[1], T(1), "down")
    b += path(f"M{R(1)} {cy[1]} H{L(2)}") + head(L(2), cy[1], "right")
    b += path(f"M{cols[2]} {B(1)} V{cy[2]} H{L(3)}") + head(L(3), cy[2], "right")
    b += path(f"M{R(3)} {cy[2]} H{L(4)}") + head(L(4), cy[2], "right")
    b += path(f"M{cols[4]} {B(2)} V{T(3)}") + head(cols[4], T(3), "down")
    b += path(f"M{R(4)} {cy[3]} H{L(5)}") + head(L(5), cy[3], "right")
    b += path(f"M{R(2)} {cy[1] - 20} H{L(5)}", dashed=True) + head(L(5), cy[1] - 20, "right")
    b += text((R(2) + L(5)) / 2, cy[1] - 28, "đếm 3 phút từ khi mở sự cố", size=12, fill=GREY)
    b += path(f"M{cols[5]} {B(1)} V{T(3)}", dashed=True) + head(cols[5], T(3), "down")
    b += path(f"M{R(5)} {cy[3]} H{cols[6]} V{B(0)}", "#2e8b57") + head(cols[6], B(0), "up", "#2e8b57")
    b += text(cols[6] + 8, cy[2] + 4, "kỹ thuật viên", size=12, fill="#2e8b57", anchor="start") + text(cols[6] + 8, cy[2] + 20, "khắc phục", size=12, fill="#2e8b57", anchor="start")
    b += path(f"M{R(6)} {cy[0]} H{cols[7]} V{T(1)}") + head(cols[7], T(1), "down")
    b += path(f"M{R(7)} {cy[1]} H{cols[8]} V{T(2)}") + head(cols[8], T(2), "down")
    b += path(f"M{cols[8]} {B(2)} V{T(3)}") + head(cols[8], T(3), "down")
    # trục thời gian đo được
    ya = y0 + 4 * lh + 40
    b += f'<line x1="{cols[0]}" y1="{ya}" x2="{W - 40}" y2="{ya}" stroke="{GREY}" stroke-width="1.5"/>' + head(W - 30, ya, "right", GREY)
    b += text(W - 40, ya + 24, "thời gian", size=12.5, fill=GREY, anchor="end")
    for x1, x2, lab in ((cols[0], cols[4], detect), (cols[6], cols[8], recover)):
        b += f'<path d="M{x1} {ya - 8} V{ya + 8} M{x2} {ya - 8} V{ya + 8}" stroke="{NAVY}" stroke-width="2"/>'
        b += f'<line x1="{x1}" y1="{ya}" x2="{x2}" y2="{ya}" stroke="{NAVY}" stroke-width="3"/>'
        b += text((x1 + x2) / 2, ya + 28, lab, size=14, weight="bold", fill=NAVY)
    render("hinh3-luong-xu-ly", W, H, b)


if __name__ == "__main__":
    fig_topology()
    fig_arch()
    fig_flow(sys.argv[3] if len(sys.argv) > 3 else "phát hiện và gửi tin: 8–57 s",
             sys.argv[4] if len(sys.argv) > 4 else "báo đã khắc phục: 15–26 s")
