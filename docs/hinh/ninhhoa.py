"""Hình 2.2 – Sơ đồ hạ tầng viễn thông Ninh Hòa: mọi lưu lượng đi qua Core MAN-E.
python3 ninhhoa.py <thư mục ra>"""
import math, subprocess, sys
from pathlib import Path

OUT = Path(sys.argv[1]).resolve(); OUT.mkdir(parents=True, exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FONT = "Arial, Helvetica, sans-serif"
NAVY, BLUE, LIGHT, TEAL, ORANGE, RED, GREY, INK, PURPLE, GREEN = (
    "#163a63", "#2f6fb3", "#dce9f7", "#0f8a83", "#d9731a", "#c0392b", "#6b7785", "#1d2733", "#7a4bb3", "#2e7d4f")
W, H = 1200, 960
NAME = "hinh2-2-ha-tang-ninh-hoa"


def esc(s): return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=15, weight="normal", fill=INK, anchor="middle", extra=""):
    return (f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}" {extra}>{esc(s)}</text>')


def head(x2, y2, a, color, size=10):
    p1 = (x2 - size * math.cos(a) + size * .55 * math.sin(a), y2 - size * math.sin(a) - size * .55 * math.cos(a))
    p2 = (x2 - size * math.cos(a) - size * .55 * math.sin(a), y2 - size * math.sin(a) + size * .55 * math.cos(a))
    return f'<polygon points="{x2},{y2} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{color}"/>'


def path(pts, color=NAVY, w=4, dash="", start=False, end=False):
    d = "M" + " L".join(f"{x},{y}" for x, y in pts)
    da = f' stroke-dasharray="{dash}"' if dash else ""
    s = f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linejoin="round" stroke-linecap="round"{da}/>'
    if end:
        (x1, y1), (x2, y2) = pts[-2], pts[-1]; s += head(x2, y2, math.atan2(y2 - y1, x2 - x1), color)
    if start:
        (x1, y1), (x2, y2) = pts[1], pts[0]; s += head(x2, y2, math.atan2(y2 - y1, x2 - x1), color)
    return s


def tag(x, y, s, color, size=12):
    w = len(s) * size * .56 + 12
    return (f'<rect x="{x - w / 2:.1f}" y="{y - size - 2}" width="{w:.1f}" height="{size + 9}" rx="4" fill="#fff" '
            f'stroke="{color}" stroke-width="1"/>' + text(x, y + 1, s, size=size, fill=color, weight="bold"))


def flow(x, y, up=True):
    """Dấu chỉ hướng lưu lượng (mũi tên trong vòng tròn xanh ngọc)."""
    d = "M-5,3 L0,-3 L5,3" if up else "M-5,-3 L0,3 L5,-3"
    return (f'<g transform="translate({x},{y})"><circle r="10" fill="{TEAL}" stroke="#fff" stroke-width="2"/>'
            f'<path d="{d}" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></g>')


def card(x, y, w, h, title, sub, icon, color, fill="#fff", dark=False, tsize=17):
    tc, sc = ("#fff", "#cfe0f3") if dark else (INK, GREY)
    return (f'<rect x="{x + 3}" y="{y + 4}" width="{w}" height="{h}" rx="12" fill="#000" opacity=".07"/>'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{color}" stroke-width="2"/>'
            f'<rect x="{x}" y="{y}" width="8" height="{h}" rx="4" fill="{color}"/>'
            f'<g transform="translate({x + 42},{y + h / 2})">{icon}</g>'
            + text(x + 76, y + h / 2 - 4, title, size=tsize, weight="bold", fill=tc, anchor="start")
            + text(x + 76, y + h / 2 + 16, sub, size=13, fill=sc, anchor="start"))


def mini(cx, y, w, name, sub, icon, color=BLUE):
    return (f'<rect x="{cx - w / 2}" y="{y}" width="{w}" height="96" rx="10" fill="#fff" stroke="{color}" stroke-width="1.8"/>'
            f'<g transform="translate({cx},{y + 30})">{icon}</g>'
            + text(cx, y + 66, name, size=13.5, weight="bold") + text(cx, y + 84, sub, size=11.5, fill=GREY))


# ---------- biểu tượng ----------
def disc(color, inner, ring="#fff"):
    return (f'<circle r="23" fill="{color}"/><g stroke="{ring}" fill="none" stroke-width="2.3" '
            f'stroke-linecap="round" stroke-linejoin="round">{inner}</g>')

I_ROUTER = disc("#fff", f'<circle r="13" stroke="{NAVY}"/><path d="M-8,0 h16 M0,-8 v16 M4,-4 l4,4 l-4,4 M-4,-4 l-4,4 l4,4" stroke="{NAVY}"/>', ring=NAVY)
I_SWITCH = disc(BLUE, '<rect x="-14" y="-7" width="28" height="14" rx="2"/><path d="M-9,0 h2 M-3,0 h2 M3,0 h2 M9,0 h0"/>')
I_OLT = disc(BLUE, '<rect x="-11" y="-13" width="22" height="26" rx="2"/><path d="M-6,-6 h12 M-6,0 h12 M-6,6 h12"/>')
I_BTS = disc(PURPLE, '<path d="M0,-12 L-8,13 M0,-12 L8,13 M-4,3 h8"/><path d="M-9,-14 q-4,5 0,10 M9,-14 q4,5 0,10"/>')
I_SPLIT = disc(ORANGE, '<path d="M-13,0 h8 M-5,0 L10,-10 M-5,0 L10,-3 M-5,0 L10,4 M-5,0 L10,10"/>')
I_NMS = disc(RED, '<rect x="-14" y="-11" width="28" height="18" rx="2"/><path d="M-6,13 h12 M0,7 v6"/><path d="M-9,1 l5,-5 l4,3 l6,-6"/>')

def ic(inner, c=NAVY):
    return f'<g stroke="{c}" fill="none" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">{inner}</g>'

M_BUILD = ic('<rect x="-11" y="-14" width="22" height="28" rx="1"/><path d="M-5,-8 h3 M3,-8 h3 M-5,-2 h3 M3,-2 h3 M-5,4 h3 M3,4 h3 M-2,14 v-5 h4 v5"/>')
M_CAM = ic('<rect x="-13" y="-7" width="18" height="12" rx="2"/><path d="M5,-3 l8,-4 v12 l-8,-4 M-6,5 v7 M-11,12 h10"/>')
M_OFFICE = ic('<rect x="-14" y="-10" width="28" height="18" rx="2"/><path d="M-6,14 h12 M0,8 v6"/>')
M_HOUSE = ic('<path d="M-15,0 L0,-13 L15,0 M-11,-3 v15 h22 v-15"/><rect x="-5" y="2" width="10" height="7" rx="1"/>')
M_PHONE = ic('<rect x="-8" y="-14" width="16" height="28" rx="3"/><path d="M-2,9 h4"/>')
M_TOWER = ic(f'<path d="M0,-12 L-8,13 M0,-12 L8,13 M-4,3 h8"/><path d="M-9,-14 q-4,5 0,10 M9,-14 q4,5 0,10"/>', PURPLE)
M_SWITCH = ic('<rect x="-15" y="-7" width="30" height="14" rx="2"/><path d="M-9,0 h2 M-3,0 h2 M3,0 h2 M9,0 h1"/>')


def cloud(cx, cy):
    d = (f"M{cx - 120},{cy + 34} q-36,0 -36,-30 q0,-30 36,-30 q8,-36 52,-36 q30,-26 70,-6 q40,-22 74,8 "
         f"q44,-4 48,34 q32,4 32,30 q0,30 -36,30 Z")
    return (f'<path d="{d}" fill="#eef4fb" stroke="{NAVY}" stroke-width="2"/>'
            + text(cx, cy - 2, "Mạng ngoài", size=18, weight="bold", fill=NAVY)
            + text(cx, cy + 20, "IP Core VNPT · Internet", size=13.5, fill=GREY))


b = []
# ---------- các tầng ----------
bands = [(16, 150, "MẠNG NGOÀI"), (166, 330, "TẦNG LÕI"), (346, 512, "TẦNG TRUY NHẬP"),
         (528, 718, "TẦNG PHÂN PHỐI"), (734, 904, "NGƯỜI DÙNG CUỐI")]
for i, (y1, y2, name) in enumerate(bands):
    b.append(f'<rect x="20" y="{y1}" width="{W - 40}" height="{y2 - y1}" rx="14" fill="{"#f6f9fc" if i % 2 == 0 else "#fff"}" stroke="#e3e9f1"/>')
    b.append(text(38, (y2 - 12) if name == "NGƯỜI DÙNG CUỐI" else (y1 + 24), name, size=12.5, weight="bold", fill="#8a96a5", anchor="start", extra='letter-spacing="1"'))

# ---------- mạng ngoài + NMS ----------
b.append(cloud(600, 84))
b.append(card(890, 46, 270, 80, "NetGuard / Zabbix", "Giám sát thiết bị (NMS)", I_NMS, RED, "#fdf0ee"))

# ---------- Core MAN-E ----------
CX1, CX2, CY1, CY2 = 400, 800, 196, 300
b.append(f'<rect x="{CX1 - 8}" y="{CY1 - 8}" width="{CX2 - CX1 + 16}" height="{CY2 - CY1 + 16}" rx="18" fill="none" stroke="{TEAL}" stroke-width="3" stroke-dasharray="2 6" opacity=".8"/>')
b.append(card(CX1, CY1, CX2 - CX1, CY2 - CY1, "Core MAN-E Ninh Hòa", "Router tập trung – “bộ não” của khu vực", I_ROUTER, NAVY, NAVY, dark=True, tsize=20))
# các cổng
ports = [(500, "P1"), (600, "P2"), (700, "P3")]
for x, p in ports:
    b.append(f'<rect x="{x - 9}" y="{CY2 - 6}" width="18" height="12" rx="2" fill="#9cc3ea" stroke="#fff" stroke-width="1.5"/>')
b.append(f'<rect x="591" y="{CY1 - 6}" width="18" height="12" rx="2" fill="#f2b880" stroke="#fff" stroke-width="1.5"/>')

# Uplink
b.append(path([(600, CY1 - 8), (600, 122)], NAVY, w=6, start=False, end=False))
b.append(tag(670, 165, "Uplink 2×10G", NAVY))
b.append(flow(600, 150))
# NMS -> Core (giám sát)
b.append(path([(1025, 126), (1025, 248), (CX2 + 12, 248)], RED, w=2.5, dash="6 6", end=True))
b.append(tag(1025, 190, "SNMP / ICMP", RED))

# Ô nhấn mạnh
b.append(f'<rect x="40" y="200" width="330" height="112" rx="12" fill="#e8f6f5" stroke="{TEAL}" stroke-width="1.8"/>')
b.append(text(56, 228, "MỌI LƯU LƯỢNG ĐI QUA CORE MAN-E", size=14, weight="bold", fill=TEAL, anchor="start"))
for i, s in enumerate(["Internet, MyTV, thoại, di động, kênh", "thuê riêng đều gom về Core rồi mới ra", "mạng ngoài → Core hoặc uplink hỏng thì", "cả khu vực mất dịch vụ."]):
    b.append(text(56, 252 + i * 18, s, size=12.5, fill=INK, anchor="start"))

# ---------- tầng truy nhập ----------
AY, AH, AW = 400, 88, 290
LSW, OLT, BTS = 230, 600, 975
b.append(card(LSW - AW / 2, AY, AW, AH, "LSW Ninh Hòa", "Switch truy nhập L2", I_SWITCH, BLUE))
b.append(card(OLT - AW / 2, AY, AW, AH, "OLT Ninh Hòa", "GPON · nhiều cổng PON", I_OLT, BLUE))
b.append(card(BTS - AW / 2, AY, AW, AH, "Trạm BTS Ninh Hòa", "Vô tuyến 2G/3G/4G/5G", I_BTS, PURPLE, "#f5f0fb"))
HY = 368
b.append(path([(500, CY2 + 6), (500, HY), (LSW, HY), (LSW, AY - 2)], NAVY, w=4))
b.append(path([(600, CY2 + 6), (600, AY - 2)], NAVY, w=4))
b.append(path([(700, CY2 + 6), (700, HY), (BTS, HY), (BTS, AY - 2)], NAVY, w=4))
b.append(tag(360, HY + 5, "Cáp quang 10G", NAVY)); b.append(tag(845, HY + 5, "Cáp quang 10G", NAVY)); b.append(tag(636, 352, "10G", NAVY))
b.append(flow(LSW, 386)); b.append(flow(600, 380)); b.append(flow(BTS, 386))

# ---------- tầng phân phối ----------
DY, DH, DW = 556, 64, 250
b.append(card(LSW - DW / 2, DY, DW, DH, "Switch xã", "Điểm truy nhập", I_SWITCH, BLUE, tsize=16))
b.append(card(OLT - DW / 2, DY, DW, DH, "Splitter cấp 1", "Chia 1:8 tại tủ cáp", I_SPLIT, ORANGE, "#fff7ef", tsize=16))
b.append(card(OLT - DW / 2, DY + 82, DW, DH, "Splitter cấp 2", "Chia 1:8 tại hộp cáp", I_SPLIT, ORANGE, "#fff7ef", tsize=16))
b.append(card(BTS - DW / 2, DY, DW, DH, "BTS xã", "Trạm nhỏ, tăng vùng phủ", I_BTS, PURPLE, "#f5f0fb", tsize=16))
b.append(path([(LSW, AY + AH), (LSW, DY - 2)], NAVY, w=3)); b.append(tag(LSW + 52, 532, "Quang 1G", NAVY))
b.append(path([(OLT, AY + AH), (OLT, DY - 2)], ORANGE, w=3)); b.append(tag(OLT + 74, 532, "Cáp trục (feeder)", ORANGE))
b.append(path([(OLT, DY + DH), (OLT, DY + 80)], ORANGE, w=3)); b.append(tag(OLT + 50, DY + 76, "Cáp phối", ORANGE, 11))
b.append(path([(BTS, AY + AH), (BTS, DY - 2)], NAVY, w=3)); b.append(tag(BTS + 52, 532, "Quang 1G", NAVY))
b.append(flow(LSW - 24, 522)); b.append(flow(OLT - 24, 522)); b.append(flow(BTS - 24, 522))

# ---------- người dùng ----------
UY = 772
for x, n, s, i in [(LSW - 110, "Doanh nghiệp", "kênh thuê riêng", M_BUILD), (LSW, "Camera, UBND", "dịch vụ công", M_CAM),
                   (LSW + 110, "Văn phòng", "Internet", M_OFFICE)]:
    b.append(mini(x, UY, 102, n, s, i))
    b.append(path([(LSW, DY + DH), (LSW, 700), (x, 700), (x, UY - 2)], NAVY, w=2.2))
b.append(f'<rect x="{OLT - 150}" y="{UY}" width="300" height="96" rx="10" fill="#fff" stroke="{ORANGE}" stroke-width="1.8"/>')
b.append(f'<g transform="translate({OLT},{UY + 30})">{M_HOUSE}</g>')
b.append(text(OLT, UY + 66, "ONT tại nhà khách hàng", size=14, weight="bold"))
b.append(text(OLT, UY + 84, "Internet cáp quang · MyTV · điện thoại cố định", size=11.5, fill=GREY))
b.append(path([(OLT, DY + 82 + DH), (OLT, UY - 2)], ORANGE, w=2.2)); b.append(tag(OLT + 36, 748, "drop", ORANGE, 11))
b.append(f'<rect x="{BTS - 150}" y="{UY}" width="300" height="96" rx="10" fill="#fff" stroke="{PURPLE}" stroke-width="1.8"/>')
b.append(f'<g transform="translate({BTS - 22},{UY + 30})">{M_PHONE}</g><g transform="translate({BTS + 22},{UY + 30})">{M_PHONE}</g>')
b.append(text(BTS, UY + 66, "Thuê bao di động", size=14, weight="bold"))
b.append(text(BTS, UY + 84, "điện thoại, USB 4G, IoT", size=11.5, fill=GREY))
b.append(path([(BTS, DY + DH), (BTS, UY - 2)], PURPLE, w=2.5, dash="3 7"))
b.append(path([(BTS + AW / 2 - 6, AY + AH), (BTS + AW / 2 - 6, UY - 2)], PURPLE, w=2.5, dash="3 7"))
b.append(tag(BTS + 66, 740, "Sóng 4G/5G", PURPLE, 11.5))
for x in (LSW, OLT, BTS):
    b.append(flow(x - 24 if x != LSW else x + 24, 730 if x != LSW else 686))

# ---------- chú giải ----------
ly = 934
items = [(NAVY, "", "Cáp quang"), (ORANGE, "", "Cáp quang FTTH (GPON)"), (PURPLE, "3 7", "Sóng vô tuyến"),
         (RED, "6 6", "Giám sát SNMP")]
x = 40
for c, dash, s in items:
    da = f' stroke-dasharray="{dash}"' if dash else ""
    b.append(f'<line x1="{x}" y1="{ly - 5}" x2="{x + 30}" y2="{ly - 5}" stroke="{c}" stroke-width="4" stroke-linecap="round"{da}/>')
    b.append(text(x + 38, ly, s, size=13, fill=GREY, anchor="start")); x += 52 + len(s) * 7.4
b.append(flow(x + 10, ly - 5)); b.append(text(x + 28, ly, "Hướng lưu lượng về Core MAN-E", size=13, fill=GREY, anchor="start"))

svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><rect width="{W}" height="{H}" fill="#fff"/>{"".join(b)}</svg>'
(OUT / f"{NAME}.svg").write_text(svg, encoding="utf-8")
html = OUT / f"{NAME}.html"
html.write_text(f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;overflow:hidden}}</style>{svg}', encoding="utf-8")
subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={W},{H}",
                "--force-device-scale-factor=2", f"--screenshot={OUT / (NAME + '.png')}", html.as_uri()],
               check=True, capture_output=True)
print("đã vẽ", OUT / f"{NAME}.png")
