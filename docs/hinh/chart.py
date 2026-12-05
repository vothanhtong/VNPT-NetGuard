import sys, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams["font.family"] = "Arial"
data = [("KB2  Cổng MAN-E → LSW Ninh Diêm DOWN", 7.7, 25.6), ("KB2c Uplink MAN-E Ninh Hòa → Core DOWN", 24.3, 24.1),
        ("KB2b Cổng MAN-E → trạm BTS DOWN", 24.5, 24.3), ("KB6  Đứt cáp quang sau OLT (40/96 ONU)", 29.0, 25.9),
        ("KB3  Băng thông vượt 50 Mbps", 34.9, 35.8), ("KB4b RAM core-nt01 > 85%", 55.3, 25.2),
        ("KB4a CPU core-nt01 > 80%", 55.6, 25.5), ("KB1  Thiết bị olt-vg01 mất kết nối", 57.1, 15.7)][::-1]
fig, ax = plt.subplots(figsize=(10, 5.2), dpi=220)
y = range(len(data)); h = 0.36
b1 = ax.barh([i + h / 2 for i in y], [d[1] for d in data], h, color="#163a63", label="Từ lúc tạo sự cố đến khi gửi tin SỰ CỐ")
b2 = ax.barh([i - h / 2 for i in y], [d[2] for d in data], h, color="#3fb0ae", label="Từ lúc khôi phục đến khi gửi tin ĐÃ KHẮC PHỤC")
for bars in (b1, b2):
    for r in bars:
        ax.text(r.get_width() + 0.8, r.get_y() + r.get_height() / 2, f"{r.get_width():.1f}".replace(".", ","), va="center", fontsize=9, color="#1d2733")
ax.set_yticks(list(y)); ax.set_yticklabels([d[0] for d in data], fontsize=10)
ax.set_xlabel("giây", fontsize=10); ax.set_xlim(0, 68)
for s in ("top", "right"): ax.spines[s].set_visible(False)
ax.grid(axis="x", color="#e3e8ee"); ax.set_axisbelow(True)
ax.legend(loc="upper center", bbox_to_anchor=(0.35, -0.13), ncol=2, fontsize=9, frameon=False)
ax.set_title("Mọi sự cố được báo trong vòng 1 phút; tin khắc phục đến sau 16–36 giây", loc="left", fontsize=12.5, fontweight="bold", color="#1d2733")
fig.tight_layout(); fig.savefig(sys.argv[1], facecolor="white")
