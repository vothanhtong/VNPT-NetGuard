"""Hình 2.6 – Sơ đồ hệ thống nguồn DC tại nhà trạm (SVG -> PNG bằng Chrome headless).
python3 nguon.py <thư mục ra>"""
import math, subprocess, sys
from pathlib import Path

OUT = Path(sys.argv[1]).resolve(); OUT.mkdir(parents=True, exist_ok=True)
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FONT = "Arial, Helvetica, sans-serif"
NAVY, BLUE, LIGHT, GREEN, ORANGE, RED, GREY, INK = "#163a63", "#2f6fb3", "#dce9f7", "#2e7d4f", "#d9731a", "#c0392b", "#6b7785", "#1d2733"
W, H = 1100, 760


def esc(s): return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=15, weight="normal", fill=INK, anchor="middle"):
    return (f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}">{esc(s)}</text>')


def head(x2, y2, a, color, size=11):
    p1 = (x2 - size * math.cos(a) + size * .55 * math.sin(a), y2 - size * math.sin(a) - size * .55 * math.cos(a))
    p2 = (x2 - size * math.cos(a) - size * .55 * math.sin(a), y2 - size * math.sin(a) + size * .55 * math.cos(a))
    return f'<polygon points="{x2},{y2} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{color}"/>'


def path(pts, color, w=4, dash="", start=False, end=True):
    d = "M" + " L".join(f"{x},{y}" for x, y in pts)
    s = (f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linejoin="round" '
         f'stroke-linecap="round"{f" stroke-dasharray={chr(34)}{dash}{chr(34)}" if dash else ""}/>')
    if end:
        (x1, y1), (x2, y2) = pts[-2], pts[-1]; s += head(x2, y2, math.atan2(y2 - y1, x2 - x1), color)
    if start:
        (x1, y1), (x2, y2) = pts[1], pts[0]; s += head(x2, y2, math.atan2(y2 - y1, x2 - x1), color)
    return s


def tag(x, y, s, color, size=13):
    w = len(s) * size * .56 + 12
    return (f'<rect x="{x - w / 2:.1f}" y="{y - size - 2}" width="{w:.1f}" height="{size + 9}" rx="4" fill="#fff" '
            f'stroke="{color}" stroke-width="1"/>' + text(x, y + 1, s, size=size, fill=color, weight="bold"))


def card(x, y, w, h, title, sub, icon, color, fill="#fff", dark=False):
    tc, sc = ("#fff", "#dbe7f5") if dark else (INK, GREY)
    return (f'<rect x="{x + 3}" y="{y + 4}" width="{w}" height="{h}" rx="12" fill="#000" opacity=".07"/>'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{color}" stroke-width="2"/>'
            f'<rect x="{x}" y="{y}" width="8" height="{h}" rx="4" fill="{color}"/>'
            f'<g transform="translate({x + 44},{y + h / 2})">{icon}</g>'
            + text(x + 80, y + h / 2 - 4, title, size=17, weight="bold", fill=tc, anchor="start")
            + text(x + 80, y + h / 2 + 17, sub, size=13.5, fill=sc, anchor="start"))


# ---------- biểu tượng (tâm 0,0, trong vòng tròn r=22) ----------
def disc(color, inner, ring="#fff"):
    return f'<circle r="23" fill="{color}"/><g stroke="{ring}" fill="none" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">{inner}</g>'

ICON_AC = disc(ORANGE, '<path d="M3,-14 L-7,2 L1,2 L-3,14 L8,-3 L0,-3 Z" fill="#fff" stroke="none"/>')
ICON_GEN = disc(ORANGE, '<rect x="-13" y="-9" width="26" height="18" rx="3"/><circle cx="-3" cy="0" r="5"/><path d="M7,-4 v8 M-13,9 v4 M13,9 v4"/>')
ICON_ATS = disc(ORANGE, '<circle cx="-11" cy="-7" r="2.5"/><circle cx="-11" cy="7" r="2.5"/><circle cx="11" cy="0" r="2.5"/><path d="M-8,-6 L8,-1"/>')
ICON_REC = disc("#fff", f'<path d="M-15,-6 q4,-6 8,0 t8,0" stroke="{NAVY}"/><path d="M-12,10 L12,-12" stroke="{NAVY}"/><path d="M1,6 h14 M1,11 h14" stroke="{NAVY}" stroke-dasharray="3 2"/>', ring=NAVY)
ICON_BAT = disc(GREEN, '<rect x="-14" y="-9" width="26" height="18" rx="3"/><path d="M12,-3 h3 v6 h-3"/><path d="M-9,0 h6 M-6,-3 v6 M2,0 h6"/>')
ICON_MON = disc(RED, '<path d="M-14,6 A14,14 0 0 1 14,6"/><path d="M0,6 L7,-6"/><circle cx="0" cy="6" r="2" fill="#fff"/>')
ICON_NMS = disc(NAVY, '<rect x="-14" y="-11" width="28" height="18" rx="2"/><path d="M-6,13 h12 M0,7 v6"/><path d="M-9,1 l5,-5 l4,3 l6,-6"/>')

def small_icon(kind):
    c = NAVY
    if kind == "sw":
        return f'<rect x="-16" y="-8" width="32" height="16" rx="3" fill="{c}"/>' + "".join(f'<rect x="{-12 + i * 7}" y="-2" width="4" height="4" fill="#8fd18f"/>' for i in range(4))
    if kind == "rt":
        return f'<circle r="13" fill="{c}"/><path d="M-7,0 h14 M0,-7 v14" stroke="#fff" stroke-width="2.4"/>'
    if kind == "olt":
        return f'<rect x="-14" y="-13" width="28" height="26" rx="3" fill="{c}"/>' + "".join(f'<rect x="-10" y="{-9 + i * 7}" width="20" height="4" fill="#9cc3ea"/>' for i in range(3))
    return (f'<path d="M0,-14 L-9,14 M0,-14 L9,14 M-5,2 h10 M-7,8 h14" stroke="{c}" stroke-width="2.4" fill="none"/>'
            f'<path d="M-9,-14 q-4,4 0,8 M9,-14 q4,4 0,8" stroke="{c}" stroke-width="2" fill="none"/>')


b = []
# Tiêu đề vùng
b.append(text(40, 34, "NGUỒN XOAY CHIỀU (AC)", size=13, weight="bold", fill=ORANGE, anchor="start"))
b.append(text(40, 448, "NGUỒN MỘT CHIỀU -48V DC", size=13, weight="bold", fill=NAVY, anchor="start"))
b.append(f'<line x1="40" y1="412" x2="{W - 40}" y2="412" stroke="#d5dde7" stroke-width="1.5" stroke-dasharray="6 6"/>')

# Hàng 1: hai nguồn AC
b.append(card(40, 52, 300, 84, "Điện lưới AC", "220/380V – nguồn chính", ICON_AC, ORANGE, "#fff7ef"))
b.append(card(400, 52, 300, 84, "Máy phát điện", "Dự phòng, tự khởi động", ICON_GEN, ORANGE, "#fff7ef"))
# Hàng 2: ATS
b.append(card(220, 186, 300, 84, "Tủ ATS", "Chuyển nguồn tự động", ICON_ATS, ORANGE, "#fff7ef"))
b.append(path([(190, 136), (190, 160), (300, 160), (300, 184)], ORANGE))
b.append(path([(550, 136), (550, 160), (440, 160), (440, 184)], ORANGE))
b.append(tag(190, 168, "chính", ORANGE, 12)); b.append(tag(550, 168, "dự phòng", ORANGE, 12))
# Hàng 3: Rectifier
b.append(card(195, 316, 350, 90, "Rectifier", "Chỉnh lưu AC → -48V DC, nạp ắc quy", ICON_REC, NAVY, NAVY, dark=True))
b.append(path([(370, 270), (370, 314)], ORANGE))
b.append(tag(420, 297, "AC", ORANGE, 12))

# Thanh cái DC
BUS_Y = 500
b.append(f'<rect x="60" y="{BUS_Y - 7}" width="{W - 120}" height="14" rx="7" fill="{NAVY}"/>')
b.append(text(W - 70, BUS_Y - 16, "Thanh cái -48V DC", size=14, weight="bold", fill=NAVY, anchor="end"))
b.append(path([(370, 406), (370, BUS_Y - 9)], NAVY, w=5))
b.append(tag(420, 460, "-48V DC", NAVY, 12))

# Ắc quy
b.append(card(40, 590, 280, 90, "Tổ ắc quy", "-48V DC, dự phòng khi mất AC", ICON_BAT, GREEN, "#eef8f1"))
b.append(path([(140, BUS_Y + 9), (140, 588)], GREEN, w=4))
b.append(path([(230, 588), (230, BUS_Y + 9)], GREEN, w=4, dash="9 6"))
b.append(tag(140, 553, "nạp", GREEN, 12)); b.append(tag(230, 553, "xả khi mất AC", GREEN, 12))

# Tải: thiết bị viễn thông
loads = [("sw", "Switch"), ("rt", "Router"), ("olt", "OLT"), ("bts", "BTS")]
x0, lw, gap = 380, 158, 16
b.append(f'<rect x="{x0 - 14}" y="574" width="{len(loads) * (lw + gap) - gap + 28}" height="134" rx="14" fill="#f4f8fc" stroke="#c9d6e5" stroke-width="1.5"/>')
b.append(text(x0 + (len(loads) * (lw + gap) - gap) / 2, 728, "Thiết bị viễn thông (tải)", size=14, weight="bold", fill=NAVY))
for i, (k, name) in enumerate(loads):
    x = x0 + i * (lw + gap)
    b.append(path([(x + lw / 2, BUS_Y + 9), (x + lw / 2, 588)], NAVY, w=3.5))
    b.append(f'<rect x="{x}" y="590" width="{lw}" height="100" rx="10" fill="#fff" stroke="{BLUE}" stroke-width="1.8"/>')
    b.append(f'<g transform="translate({x + lw / 2},628)">{small_icon(k)}</g>')
    b.append(text(x + lw / 2, 672, name, size=15.5, weight="bold"))

# Giám sát nguồn -> NMS
b.append(card(760, 186, 300, 84, "Khối giám sát nguồn", "Đo điện áp, ắc quy, nhiệt độ", ICON_MON, RED, "#fdf0ee"))
b.append(card(760, 52, 300, 84, "Hệ thống NMS", "Trung tâm điều hành", ICON_NMS, NAVY, LIGHT))
b.append(path([(910, 186), (910, 138)], RED, w=3))
b.append(tag(910, 167, "SNMP / cảnh báo", RED, 12))
b.append(path([(545, 360), (650, 360), (650, 228), (758, 228)], RED, w=2.5, dash="5 6"))
b.append(path([(520, 228), (650, 228)], RED, w=2.5, dash="5 6", end=False))
b.append(f'<circle cx="650" cy="228" r="4.5" fill="{RED}"/>')
# Ô liệt kê cảnh báo
b.append(f'<rect x="760" y="296" width="300" height="104" rx="10" fill="#fff" stroke="{RED}" stroke-width="1.4" stroke-dasharray="4 4"/>')
b.append(text(778, 320, "Cảnh báo gửi về NMS:", size=14, weight="bold", fill=RED, anchor="start"))
for i, s in enumerate(["Mất điện AC", "Ắc quy điện áp thấp", "Rectifier lỗi", "Nhiệt độ phòng cao"]):
    b.append(f'<circle cx="{786 + (i % 2) * 140}" cy="{346 + (i // 2) * 30}" r="3.5" fill="{RED}"/>')
    b.append(text(796 + (i % 2) * 140, 351 + (i // 2) * 30, s, size=13, anchor="start"))

# Chú giải
lx, ly = 40, 722
for i, (c, dash, s) in enumerate([(ORANGE, "", "Điện AC"), (NAVY, "", "Điện DC -48V"), (GREEN, "9 6", "Ắc quy dự phòng"), (RED, "5 6", "Tín hiệu giám sát")]):
    x = lx + (i % 2) * 150; y = ly + (i // 2) * 24
    b.append(f'<line x1="{x}" y1="{y - 4}" x2="{x + 28}" y2="{y - 4}" stroke="{c}" stroke-width="4"{f" stroke-dasharray={chr(34)}{dash}{chr(34)}" if dash else ""}/>')
    b.append(text(x + 36, y, s, size=12.5, fill=GREY, anchor="start"))

svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><rect width="{W}" height="{H}" fill="#fff"/>{"".join(b)}</svg>'
(OUT / "hinh2-6-nguon-dc.svg").write_text(svg, encoding="utf-8")
html = OUT / "hinh2-6-nguon-dc.html"
html.write_text(f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;overflow:hidden}}</style>{svg}', encoding="utf-8")
subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={W},{H}",
                "--force-device-scale-factor=2", f"--screenshot={OUT / 'hinh2-6-nguon-dc.png'}", html.as_uri()],
               check=True, capture_output=True)
print("đã vẽ", OUT / "hinh2-6-nguon-dc.png")
