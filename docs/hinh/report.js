// Sinh báo cáo Word cho VNPT-NetGuard: node report.js <thư mục hình> <file .docx>
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, ImageRun, Table, TableRow, TableCell, AlignmentType, HeadingLevel,
  WidthType, ShadingType, BorderStyle, LevelFormat, PageBreak, Footer, PageNumber, TableOfContents, VerticalAlign,
} = require("docx");

const FIG = process.argv[2];
const OUT = process.argv[3];
const FONT = "Times New Roman";
const W = 9071; // bề rộng vùng chữ: A4 trừ lề trái 3 cm, phải 2 cm (DXA)

// ---------- tiện ích ----------
const runs = (s, o = {}) => {
  // **đậm** trong chuỗi
  return s.split(/(\*\*[^*]+\*\*)/).filter(Boolean).map(t =>
    t.startsWith("**") ? new TextRun({ text: t.slice(2, -2), bold: true, ...o }) : new TextRun({ text: t, ...o }));
};
const P = (s, o = {}) => new Paragraph({ children: runs(s), alignment: AlignmentType.JUSTIFIED, ...o });
const H1 = s => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun(s)] });
const H2 = s => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [new TextRun(s)] });
const B = s => new Paragraph({ numbering: { reference: "bul", level: 0 }, alignment: AlignmentType.JUSTIFIED, children: runs(s) });
const N = (s, ref = "num1") => new Paragraph({ numbering: { reference: ref, level: 0 }, alignment: AlignmentType.JUSTIFIED, children: runs(s) });
const CODE = lines => lines.map((l, i) => new Paragraph({
  spacing: { before: i ? 0 : 60, after: i === lines.length - 1 ? 120 : 0, line: 260 },
  shading: { type: ShadingType.CLEAR, fill: "F2F4F7", color: "auto" }, indent: { left: 200 },
  children: [new TextRun({ text: l, font: "Courier New", size: 19 })],
}));

let fig = 0, tab = 0;
const IMG = (file, caption, widthPx = 605) => {
  const buf = fs.readFileSync(path.join(FIG, file));
  const w = buf.readUInt32BE(16), h = buf.readUInt32BE(20);
  fig += 1;
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 120, after: 60 }, keepNext: true,
      children: [new ImageRun({ type: "png", data: buf, transformation: { width: widthPx, height: Math.round(widthPx * h / w) },
        altText: { title: caption, description: caption, name: file } })] }),
    new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 200 },
      children: [new TextRun({ text: `Hình ${fig}. `, bold: true, italics: true }), new TextRun({ text: caption, italics: true })] }),
  ];
};

const border = { style: BorderStyle.SINGLE, size: 4, color: "9AA7B5" };
const borders = { top: border, bottom: border, left: border, right: border };
const TABLE = (caption, headers, rows, widths, opts = {}) => {
  tab += 1;
  const sum = widths.reduce((a, b) => a + b, 0);
  const ws = widths.map(x => Math.round(x * W / sum));
  ws[ws.length - 1] += W - ws.reduce((a, b) => a + b, 0);
  const cell = (t, i, head, shade) => new TableCell({
    borders, width: { size: ws[i], type: WidthType.DXA }, verticalAlign: VerticalAlign.CENTER,
    shading: head ? { type: ShadingType.CLEAR, fill: "1F4E79", color: "auto" } : (shade ? { type: ShadingType.CLEAR, fill: shade, color: "auto" } : undefined),
    margins: { top: 50, bottom: 50, left: 90, right: 90 },
    children: String(t).split("\n").map(line => new Paragraph({
      spacing: { before: 0, after: 0, line: 276 },
      alignment: (opts.right || []).includes(i) && !head ? AlignmentType.RIGHT : AlignmentType.LEFT,
      children: runs(line, { size: 22, color: head ? "FFFFFF" : undefined, bold: head ? true : undefined }),
    })),
  });
  return [
    new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 160, after: 80 }, keepNext: true,
      children: [new TextRun({ text: `Bảng ${tab}. `, bold: true, italics: true }), new TextRun({ text: caption, italics: true })] }),
    new Table({
      width: { size: W, type: WidthType.DXA }, columnWidths: ws,
      rows: [new TableRow({ tableHeader: true, children: headers.map((h, i) => cell(h, i, true)) }),
        ...rows.map((r, k) => new TableRow({ cantSplit: true, children: r.map((t, i) => cell(t, i, false, opts.shade ? opts.shade(r, k) : (k % 2 ? "F5F8FB" : undefined))) }))],
    }),
    new Paragraph({ spacing: { after: 120 }, children: [] }),
  ];
};

// ---------- nội dung ----------
const title = [
  new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 600, after: 120 }, children: [new TextRun({ text: "ĐỒ ÁN TỐT NGHIỆP", bold: true, size: 28 })] }),
  new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 1400 }, children: [new TextRun({ text: "Phần thực nghiệm (Chương 4 và Chương 5)", size: 26 })] }),
  new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 240 }, children: [new TextRun({ text: "BÁO CÁO XÂY DỰNG VÀ KIỂM THỬ", bold: true, size: 36, color: "1F4E79" })] }),
  new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 120 }, children: [new TextRun({ text: "HỆ THỐNG GIÁM SÁT VÀ CẢNH BÁO SỰ CỐ MẠNG", bold: true, size: 32, color: "1F4E79" })] }),
  new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 480 }, children: [new TextRun({ text: "VNPT\u2011NETGUARD", bold: true, size: 40, color: "1F4E79" })] }),
  new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 1600 }, children: [new TextRun({ text: "Đề tài: Nghiên cứu tổng quan hạ tầng mạng viễn thông và ứng dụng hệ thống NMS trong giám sát, cảnh báo sự cố mạng tại Trung tâm Hạ tầng VNPT", italics: true, size: 26 })] }),
  new Paragraph({ indent: { left: 2200 }, spacing: { after: 160 }, children: [new TextRun({ text: "Sinh viên thực hiện: ............................................................", size: 26 })] }),
  new Paragraph({ indent: { left: 2200 }, spacing: { after: 160 }, children: [new TextRun({ text: "Giảng viên hướng dẫn: ........................................................", size: 26 })] }),
  new Paragraph({ indent: { left: 2200 }, spacing: { after: 1600 }, children: [new TextRun({ text: "Lớp: ...................................................................................", size: 26 })] }),
  new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ text: "Khánh Hòa, tháng 12 năm 2026", size: 26 })] }),
  new Paragraph({ children: [new PageBreak()] }),
  new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 240 }, children: [new TextRun({ text: "MỤC LỤC", bold: true, size: 30 })] }),
  new TableOfContents("Mục lục", { hyperlink: true, headingStyleRange: "1-2" }),
  new Paragraph({ children: [new PageBreak()] }),
];

const body = [
  H1("1. TỔNG QUAN KẾT QUẢ"),
  P("Hệ thống VNPT-NetGuard tự động giám sát toàn bộ mô hình hạ tầng thử nghiệm gồm 11 thiết bị (Core, MAN-E, OLT, LSW, BTS) và 31 cổng mạng. Khi một cổng hoặc thiết bị mất kết nối, hệ thống gửi tin cho người quản lý trong vòng một phút, ghi rõ cổng nào nối tới thiết bị nào và bao nhiêu thuê bao bị ảnh hưởng. Khi sự cố được khắc phục, người quản lý nhận thêm một tin “đã khắc phục” qua đúng các kênh đã báo."),
  P("Toàn bộ hệ thống đã được dựng lại và kiểm thử từ đầu đến cuối ngày 05/12/2026. Kết quả chính:"),
  B("**8/8 kịch bản sự cố đạt yêu cầu:** sự cố được phát hiện và gửi tin sau 7,7–57,1 giây; tin “đã khắc phục” đến sau 15,7–35,8 giây kể từ lúc khôi phục."),
  B("**Tin nhắn chỉ rõ vị trí sự cố:** ví dụ khi đứt uplink của MAN-E Ninh Hòa, SMS ghi “cong eth1->core-nt01 DOWN, AH: 7 thiet bi, 160 FTTH, 1 BTS”."),
  B("**Leo thang hoạt động đúng:** sự cố không được xác nhận sau 3 phút thì SMS được gửi tiếp tới số trưởng ca."),
  B("**Kiểm thử phát hiện 2 lỗi và đã sửa:** cảnh báo CPU giả khi đứt cổng (lỗi của bộ mô phỏng) và thẻ sự cố trên NOC Dashboard chưa hiện cổng, phạm vi ảnh hưởng. Còn 2 điểm chưa xử lý, nêu ở mục 6."),

  H1("2. MÔ HÌNH HẠ TẦNG MẠNG THỬ NGHIỆM"),
  H2("2.1. Cấu trúc phân lớp"),
  P("Mô hình mô phỏng hạ tầng của ba khu vực Nha Trang, Ninh Hòa và Vạn Giã theo ba lớp. Lớp lõi có một Core Router nối lên mạng IP/MPLS. Lớp tập trung có ba switch MAN-E đặt tại POP của từng khu vực. Lớp truy nhập gồm OLT phục vụ cáp quang FTTH, switch truy nhập (LSW) tới các trạm lân cận, và trạm BTS phát sóng di động. POP Vạn Giã nối tiếp qua POP Ninh Hòa theo tuyến Quốc lộ 1."),
  ...IMG("hinh1-so-do-mang.png", "Sơ đồ mạng mô phỏng với cổng và dải IP của từng đường truyền"),
  P("Khu vực Ninh Hòa có đủ ba nhánh truy nhập: MAN-E agg-nh01 dùng cổng eth2 xuống OLT, eth3 xuống LSW Ninh Diêm, eth5 xuống trạm BTS, eth4 nối sang POP Vạn Giã và eth1 làm uplink lên Core. Splitter và ONT là thiết bị thụ động hoặc đặt tại nhà khách hàng, nên hệ thống theo dõi chúng gián tiếp qua số ONU online do OLT báo về."),
  H2("2.2. Danh sách thiết bị"),
  ...TABLE("Thiết bị trong mô hình thử nghiệm", ["Thiết bị", "Vai trò", "Khu vực", "IP quản lý", "Cổng → thiết bị đầu xa"], [
    ["core-nt01", "Core Router (IP/MPLS)", "Nha Trang", "172.30.0.101", "eth1 → agg-nt01\neth2 → agg-nh01"],
    ["agg-nt01", "MAN-E (POP Nha Trang)", "Nha Trang", "172.30.0.111", "eth1 uplink → core-nt01\neth2 → olt-nt01\neth3 → asw-vl01"],
    ["olt-nt01", "OLT GPON, 128 ONU", "Nha Trang", "172.30.0.112", "eth1 uplink → agg-nt01"],
    ["asw-vl01", "LSW, trạm Vĩnh Lương", "Nha Trang", "172.30.0.113", "eth1 uplink → agg-nt01"],
    ["agg-nh01", "MAN-E (POP Ninh Hòa)", "Ninh Hòa", "172.30.0.121", "eth1 uplink → core-nt01\neth2 → olt-nh01\neth3 → asw-nd01\neth4 → agg-vg01\neth5 → bts-nh01"],
    ["olt-nh01", "OLT GPON, 96 ONU", "Ninh Hòa", "172.30.0.122", "eth1 uplink → agg-nh01"],
    ["asw-nd01", "LSW, trạm Ninh Diêm", "Ninh Hòa", "172.30.0.123", "eth1 uplink → agg-nh01"],
    ["bts-nh01", "Trạm BTS 4G/5G", "Ninh Hòa", "172.30.0.124", "eth1 uplink → agg-nh01"],
    ["agg-vg01", "MAN-E (POP Vạn Giã)", "Vạn Giã", "172.30.0.131", "eth1 uplink → agg-nh01\neth2 → olt-vg01\neth3 → asw-dl01"],
    ["olt-vg01", "OLT GPON, 64 ONU", "Vạn Giã", "172.30.0.132", "eth1 uplink → agg-vg01"],
    ["asw-dl01", "LSW, trạm Đại Lãnh", "Vạn Giã", "172.30.0.133", "eth1 uplink → agg-vg01"],
  ], [13, 22, 12, 15, 26]),
  H2("2.3. Quy hoạch địa chỉ IP"),
  B("**Mạng quản lý 172.30.0.0/24:** Zabbix hỏi SNMP và ping qua mạng này, tách riêng khỏi đường truyền dữ liệu. Trên mọi thiết bị, eth0 là cổng quản lý. Các máy chủ dịch vụ dùng 172.30.0.10–15."),
  B("**Đường truyền:** mỗi đường truyền là một mạng /29 riêng 10.20.<n>.0/29, đầu trên dùng địa chỉ .2, đầu dưới dùng .3. Mô hình có 10 đường truyền, từ 10.20.1.0/29 tới 10.20.10.0/29."),
  B("**Nguồn cấu hình duy nhất:** file lab/topology.json khai báo thiết bị, vị trí, đấu nối và số ONU. Từ file này sinh ra docker-compose.yml, cấu hình Zabbix và bảng tra cổng dùng trong tin nhắn, nên ba phần luôn khớp nhau."),
  H2("2.4. Cách mô phỏng thiết bị"),
  P("Mỗi thiết bị là một container Alpine Linux chạy net-snmp. Container trả lời các MIB chuẩn (SNMPv2-MIB, IF-MIB) nên Zabbix giám sát nó như router, switch thật. CPU và RAM được đo riêng cho từng container qua cgroup, nên tạo tải trên một thiết bị không làm thiết bị khác báo động. Lưu lượng nền 3–15 Mbps chạy liên tục trên mọi đường truyền để mô phỏng traffic khách hàng. OLT báo tổng số ONU khai báo và số ONU đang online."),
  P("Mô hình không dùng EVE-NG hay GNS3 vì hai công cụ này cần CPU x86 có ảo hóa lồng, chạy kém trên máy Mac Apple Silicon dùng để thực hiện đề tài."),

  H1("3. KIẾN TRÚC HỆ THỐNG GIÁM SÁT"),
  P("Hệ thống gồm ba tầng: thiết bị mạng sinh dữ liệu, Zabbix phát hiện sự cố, và Alert Gateway quyết định gửi tin gì, cho ai, qua kênh nào. Alert Gateway là phần tự xây dựng của đề tài; Zabbix, PostgreSQL, Grafana và Mailpit là phần mềm mã nguồn mở có sẵn. Toàn bộ chạy bằng Docker trên một máy tính, tổng cộng 17 container."),
  ...IMG("hinh2-kien-truc.png", "Kiến trúc hệ thống giám sát và cảnh báo VNPT-NetGuard"),
  ...TABLE("Các thành phần của hệ thống", ["Thành phần", "Công nghệ", "Vai trò", "Địa chỉ"], [
    ["Thiết bị mô phỏng", "Alpine Linux, net-snmp, iperf3", "Trả lời SNMP, sinh lưu lượng nền", "172.30.0.101–133"],
    ["Zabbix server", "Zabbix 7.0", "Thu thập, so ngưỡng, sinh sự kiện, leo thang", "172.30.0.10"],
    ["Cơ sở dữ liệu", "PostgreSQL 16", "Lưu cấu hình và lịch sử đo của Zabbix", "172.30.0.12"],
    ["Zabbix web", "Zabbix 7.0 frontend", "Giao diện quản trị NMS", "localhost:8080"],
    ["Alert Gateway", "Python, FastAPI, SQLite", "Tra cổng, chống nhiễu, phiếu sự cố, gửi tin, NOC Dashboard", "localhost:8000"],
    ["Mailpit", "Mailpit", "Hộp thư nhận email cảnh báo trong demo", "localhost:8025"],
    ["Grafana", "Grafana 11.3 + plugin Zabbix", "Dashboard tùy biến", "localhost:3000"],
  ], [18, 24, 38, 20]),

  H1("4. CÁCH HỆ THỐNG HOẠT ĐỘNG"),
  H2("4.1. Thu thập dữ liệu"),
  P("Zabbix chủ động hỏi (poll) từng thiết bị theo chu kỳ cố định. Bảng 3 liệt kê các thông số được thu thập."),
  ...TABLE("Thông số được thu thập", ["Thông số", "Giao thức, nguồn", "Chu kỳ", "Dùng để phát hiện"], [
    ["Còn kết nối, độ trễ, mất gói", "ICMP ping", "20 s", "Thiết bị mất kết nối, mất gói"],
    ["Trạng thái từng cổng", "SNMP IF-MIB ifOperStatus", "30 s", "Cổng DOWN, đứt cáp"],
    ["Lưu lượng vào, ra từng cổng", "SNMP IF-MIB ifHCInOctets, ifHCOutOctets", "10 s", "Băng thông vượt ngưỡng"],
    ["CPU, RAM", "SNMP NET-SNMP-EXTEND-MIB", "30 s", "Thiết bị quá tải"],
    ["Số ONU khai báo, online", "SNMP NET-SNMP-EXTEND-MIB", "30 s – 5 phút", "Đứt cáp quang, hỏng splitter"],
    ["Tên, mô tả, uptime", "SNMPv2-MIB", "1 phút – 1 giờ", "Nhận dạng, thiết bị khởi động lại"],
  ], [26, 30, 14, 30]),
  P("Zabbix tự phát hiện cổng (Low-Level Discovery): cứ 2 phút nó duyệt bảng ifDescr của thiết bị và tự tạo mục đo cùng trigger cho mỗi cổng ethX tìm thấy. Nhờ vậy, thêm cổng hay thêm thiết bị không phải cấu hình tay. Toàn bộ template, trigger và ngưỡng được tạo tự động qua Zabbix API bằng script zabbix/bootstrap.py."),
  H2("4.2. Phát hiện sự cố và phân mức độ"),
  P("Mỗi điều kiện lỗi là một trigger của Zabbix. Khi điều kiện đúng, Zabbix sinh sự kiện PROBLEM với một mức độ; Alert Gateway đổi mức này sang bốn mức của NetGuard để chọn kênh gửi."),
  ...TABLE("Trigger và mức độ cảnh báo", ["Sự cố", "Điều kiện", "Mức Zabbix", "Mức NetGuard"], [
    ["Thiết bị mất kết nối", "3 lần ping liên tiếp thất bại (khoảng 60 s)", "Disaster", "CRITICAL"],
    ["Cổng bị DOWN", "ifOperStatus = 2", "High", "MAJOR"],
    ["CPU quá tải", "CPU > 80% suốt 1 phút", "High", "MAJOR"],
    ["Mất ONU hàng loạt", "ONU online < 80% số ONU khai báo", "High", "MAJOR"],
    ["Băng thông vượt ngưỡng", "Trung bình 1 phút > 50 Mbps", "Average", "MINOR"],
    ["RAM quá tải", "RAM > 85% suốt 1 phút", "Average", "MINOR"],
    ["Mất gói", "> 20% suốt 2 phút", "Warning", "WARNING"],
  ], [24, 40, 16, 20]),
  P("Các trigger cổng, CPU, RAM, băng thông phụ thuộc vào trigger “mất kết nối” của cùng thiết bị (trigger dependency). Khi thiết bị chết hẳn, Zabbix chỉ báo một cảnh báo gốc thay vì hàng loạt cảnh báo con."),
  H2("4.3. Luồng từ sự cố đến tin nhắn"),
  P("Hình 3 lấy ví dụ kịch bản đứt cổng eth5 của MAN-E Ninh Hòa nối xuống trạm BTS, theo dõi sự cố qua bốn bên: thiết bị, Zabbix, Alert Gateway và người quản lý."),
  ...IMG("hinh3-luong-xu-ly.png", "Luồng xử lý một sự cố, từ lúc đứt cổng đến tin “đã khắc phục”"),
  N("**Thu thập:** Zabbix hỏi trạng thái cổng mỗi 30 giây và thấy ifOperStatus của eth5 bằng 2 (down)."),
  N("**So ngưỡng:** trigger “cổng bị DOWN” đúng điều kiện, Zabbix sinh sự kiện PROBLEM mức High."),
  N("**Gọi webhook:** action của Zabbix đóng gói sự kiện thành JSON, kèm token bí mật và tên cổng, rồi gửi sang Alert Gateway."),
  N("**Tra cổng:** Gateway tra sơ đồ đấu nối, biết eth5 nối tới bts-nh01 và tính các thiết bị, thuê bao phía sau bị mất kết nối."),
  N("**Lọc nhiễu và gửi tin:** nếu không trùng lặp, không chập chờn, Gateway mở phiếu sự cố rồi gửi song song qua các kênh theo mức độ, ghi kết quả và độ trễ của từng kênh."),
  N("**Leo thang:** nếu sau 3 phút chưa ai bấm xác nhận (ACK), Zabbix gửi lại sự kiện với tiêu đề [ESCALATION] và Gateway gửi SMS tới số trưởng ca."),
  N("**Khắc phục:** khi cổng lên lại, Zabbix sinh sự kiện RESOLVED cùng mã sự kiện. Gateway đóng phiếu, tính thời gian kéo dài và gửi tin “đã khắc phục” qua đúng các kênh đã báo sự cố."),
  H2("4.4. Xác định cổng và phạm vi ảnh hưởng"),
  P("Tin cảnh báo gốc của Zabbix chỉ ghi “Interface eth5 trên agg-nh01 bị DOWN”, chưa đủ để người quản lý biết phải cử người đi đâu. Alert Gateway bổ sung hai thông tin, tra từ lab/topology.json:"),
  B("**Cổng nối tới đâu:** thiết bị đầu xa, vai trò và trạm của nó. Cổng uplink được ghi rõ chữ “uplink”."),
  B("**Ảnh hưởng tới đâu:** nếu cổng xuống bị đứt, toàn bộ nhánh phía sau thiết bị đầu xa mất kết nối; nếu cổng uplink bị đứt, chính thiết bị và nhánh của nó mất kết nối. Gateway đếm số thiết bị, cộng số thuê bao FTTH của các OLT và số trạm BTS trong nhánh đó."),
  P("Các tin SMS dưới đây được hệ thống gửi thật trong lần kiểm thử (SMS chạy ở chế độ giả lập nên được ghi vào nhật ký thay vì gửi qua mạng di động):"),
  ...CODE([
    "[MAJOR] agg-nh01: cong eth1->core-nt01 DOWN 10:13:21 AH: 7 thiet bi, 160 FTTH, 1 BTS TK#19",
    "[OK] agg-nh01: cong eth1->core-nt01 da ket noi lai luc 10:13:51 (keo dai 30s) TK#19",
    "[MAJOR] agg-nh01: cong eth5->bts-nh01 DOWN 10:24:51 AH: 1 thiet bi, 1 BTS TK#28",
    "[ESC] agg-nh01: cong eth5->bts-nh01 DOWN 10:24:51 AH: 1 thiet bi, 1 BTS TK#28",
    "[CRITICAL] olt-vg01: Thiet bi olt-vg01 mat ket noi ... AH: 1 thiet bi, 64 FTTH TK#16",
  ]),
  P("SMS được viết không dấu để vừa 160 ký tự một tin. Telegram và Email giữ tiếng Việt có dấu và có thêm hai dòng “Cổng” và “Ảnh hưởng” (hoặc “Khôi phục” trong tin đã khắc phục)."),
  H2("4.5. Phân kênh, leo thang và chống nhiễu"),
  P("Mức độ quyết định kênh gửi. Riêng sự cố đứt cổng nối tới trạm khác luôn gửi thêm SMS, cả lúc sự cố lẫn lúc khắc phục, vì đó là loại sự cố người quản lý cần biết ngay. Ma trận nằm trong file alert-gateway/routing.yaml, thay đổi không cần sửa mã nguồn."),
  ...TABLE("Ma trận mức độ và kênh gửi", ["Trường hợp", "SMS", "Telegram", "Email"], [
    ["CRITICAL", "Có", "Có", "Có"],
    ["MAJOR, MINOR", "–", "Có", "Có"],
    ["WARNING", "–", "–", "Có"],
    ["Đứt cổng nối tới trạm khác", "Có", "Theo mức", "Theo mức"],
    ["Leo thang (chưa ACK sau 3 phút)", "Có, tới số trưởng ca", "Có", "–"],
    ["Đã khắc phục", "Theo các kênh đã báo", "Theo các kênh đã báo", "Theo các kênh đã báo"],
  ], [34, 22, 22, 22]),
  ...TABLE("Các cơ chế chống nhiễu cảnh báo", ["Trường hợp", "Cách nhận biết", "Xử lý"], [
    ["Thiết bị chết hẳn", "Trigger con phụ thuộc trigger mất kết nối", "Chỉ báo một cảnh báo gốc"],
    ["Gửi lại (retry)", "Cùng mã sự kiện đã có phiếu", "Không gửi lại"],
    ["Trùng lặp", "Cùng thiết bị, cùng sự cố đang mở phiếu", "Không gửi"],
    ["Chập chờn (flapping)", "Cùng sự cố lặp từ 3 lần trong 10 phút", "Ngừng gửi"],
    ["Bão cảnh báo (alarm storm)", "Hơn 10 sự cố mới trong 60 giây", "Gộp thành 1 tin tổng hợp qua Telegram"],
  ], [26, 42, 32]),
  P("Cảnh báo bị lọc vẫn được lưu vào cơ sở dữ liệu và hiện trên dashboard kèm lý do. Mỗi sự cố mới tự mở một phiếu sự cố; phiếu tự đóng khi khắc phục, từ đó hệ thống tính thời gian khắc phục trung bình (MTTR)."),
  H2("4.6. Giao diện giám sát"),
  P("NOC Dashboard là màn hình trực ca do đề tài tự xây dựng, tự cập nhật mỗi 5 giây. Hình 5 chụp màn hình thật trong lúc chạy kịch bản đứt cổng xuống trạm BTS: thẻ sự cố ghi rõ cổng eth5 nối tới bts-nh01, phạm vi ảnh hưởng, kênh đã gửi và nút xác nhận xử lý; trên bản đồ, tuyến POP Ninh Hòa ↔ BTS được đánh dấu đứt."),
  ...IMG("hinh5-noc-su-co.png", "NOC Dashboard trong lúc có sự cố đứt cổng xuống trạm BTS (ảnh chụp thật)"),
  ...TABLE("Các giao diện của hệ thống", ["Giao diện", "Địa chỉ", "Dùng để"], [
    ["NOC Dashboard", "http://localhost:8000", "Màn hình trực ca: sự cố, bản đồ, tốc độ, trạng thái từng cổng, ACK"],
    ["Phiếu sự cố, API", "localhost:8000/alerts, /docs", "Lịch sử sự cố, kênh đã gửi, độ trễ; tài liệu API"],
    ["Zabbix", "http://localhost:8080", "Quản trị NMS: thiết bị, trigger, ngưỡng, action"],
    ["Mailpit", "http://localhost:8025", "Hộp thư nhận email cảnh báo trong demo"],
    ["Grafana", "http://localhost:3000", "Dashboard tùy biến từ dữ liệu Zabbix"],
  ], [20, 30, 50]),

  H1("5. KIỂM THỬ HỆ THỐNG"),
  H2("5.1. Môi trường và phương pháp"),
  P("Kiểm thử chạy trên máy Mac Apple Silicon với Docker Desktop. Hệ thống được dựng lại từ đầu: khởi động 17 container (make up), xóa sạch và tạo lại toàn bộ cấu hình Zabbix (make reset), rồi chạy lần lượt các kịch bản bằng script scenarios/run.py."),
  P("Mỗi kịch bản tạo một sự cố thật trên container (tắt container, tắt cổng mạng, tạo tải CPU, RAM, lưu lượng, hoặc giảm số ONU online), chờ cảnh báo, khôi phục, rồi chờ tin “đã khắc phục”. Script đọc nhật ký của Alert Gateway để đo thời gian và ghi vào results/ket-qua-thu-nghiem.csv."),
  P("Điều kiện kênh gửi trong lần kiểm thử: Email gửi vào Mailpit; SMS chạy chế độ giả lập (ghi nội dung vào nhật ký); Telegram chưa cấu hình bot nên được bỏ qua có ghi nhận."),
  H2("5.2. Kiểm tra cấu hình và kết nối"),
  ...TABLE("Kết quả kiểm tra cấu hình", ["Hạng mục", "Cách kiểm tra", "Kết quả"], [
    ["Container", "docker compose ps", "17/17 đang chạy"],
    ["Đấu nối", "So tên cổng, IP trong từng container với topology.json", "11/11 thiết bị khớp"],
    ["SNMP", "snmpget sysName trên từng thiết bị", "11/11 trả lời đúng tên"],
    ["Cấu hình Zabbix", "make reset", "Tạo đủ 2 template, 11 host, webhook, action leo thang"],
    ["Tự dò cổng", "API NOC sau 3 phút", "31/31 cổng được phát hiện, trạng thái UP, có lưu lượng"],
    ["Tên thiết bị đầu xa", "API NOC", "31/31 cổng hiện đúng thiết bị đầu xa"],
    ["Kênh gửi", "make test-alert", "SMS giả lập và Email gửi được; Telegram bỏ qua (chưa có token)"],
    ["Giao diện web", "Gọi HTTP 6 địa chỉ", "6/6 trả mã 200"],
  ], [22, 42, 36]),
  H2("5.3. Kết quả các kịch bản sự cố"),
  P("Cả 8 kịch bản đều phát hiện đúng sự cố, gửi đúng kênh theo ma trận và gửi tin “đã khắc phục” sau khi khôi phục."),
  ...TABLE("Kết quả kiểm thử các kịch bản (05/12/2026)", ["Kịch bản", "Mức", "Phát hiện và gửi (s)", "Kênh đã gửi", "Báo khắc phục (s)", "Kết quả"], [
    ["KB1 Thiết bị olt-vg01 mất kết nối", "CRITICAL", "57,1", "SMS, Email", "15,7", "Đạt"],
    ["KB2 Cổng MAN-E Ninh Hòa → LSW Ninh Diêm DOWN", "MAJOR", "7,7", "SMS, Email", "25,6", "Đạt"],
    ["KB2b Cổng MAN-E Ninh Hòa → trạm BTS DOWN", "MAJOR", "24,5", "SMS, Email", "24,3", "Đạt"],
    ["KB2c Uplink MAN-E Ninh Hòa → Core DOWN", "MAJOR", "24,3", "SMS, Email", "24,1", "Đạt"],
    ["KB3 Băng thông POP Nha Trang → OLT 80 Mbps", "MINOR", "34,9", "Email", "35,8", "Đạt"],
    ["KB4a CPU core-nt01 tăng cao", "MAJOR", "55,6", "Email", "25,5", "Đạt"],
    ["KB4b RAM core-nt01 tăng cao", "MINOR", "55,3", "Email", "25,2", "Đạt"],
    ["KB6 Đứt cáp quang sau OLT Ninh Hòa (40/96 ONU)", "MAJOR", "29,0", "Email", "25,9", "Đạt"],
    ["Leo thang: giữ KB2b 4 phút, không ACK (chạy lại sau khi sửa lỗi)", "MAJOR", "22,5; SMS leo thang sau 179 s", "SMS, Email; SMS trưởng ca", "25,1", "Đạt"],
  ], [36, 12, 14, 14, 13, 11], { right: [2, 4] }),
  P("Cột “Kênh đã gửi” không tính Telegram vì chưa cấu hình bot. Kênh này đã được hệ thống gọi đúng theo ma trận và ghi nhận “bỏ qua” trong nhật ký."),
  ...IMG("hinh4-thoi-gian.png", "Thời gian phát hiện và báo khắc phục của từng kịch bản", 560),
  H2("5.4. Nhận xét"),
  B("**Thời gian phát hiện do chu kỳ đo và cửa sổ trigger quyết định.** Cổng DOWN được đọc mỗi 30 giây nên báo sau 8–25 giây. CPU, RAM phải vượt ngưỡng suốt 1 phút nên báo sau khoảng 55 giây. Thiết bị mất kết nối cần 3 lần ping lỗi cách nhau 20 giây nên báo sau 57 giây. Mọi sự cố đều được báo trong vòng 1 phút."),
  B("**Gateway gửi tin gần như tức thì.** Thời điểm Email và SMS được gửi trùng với thời điểm Gateway nhận sự kiện (chênh dưới 0,1 giây), tức độ trễ chủ yếu nằm ở khâu phát hiện của Zabbix."),
  B("**Tin nhắn có ích cho người quản lý.** Mọi tin về cổng đều ghi đúng thiết bị đầu xa. Kịch bản đứt uplink cho thấy giá trị rõ nhất: chỉ một cảnh báo cổng, nhưng tin ghi đủ 7 thiết bị, 160 thuê bao FTTH và 1 trạm BTS bị ảnh hưởng."),
  B("**So với lần đo ngày 02/12/2026** trên phiên bản mô hình trước, thời gian nằm trong cùng khoảng (mất kết nối 47,6–62,3 s; cổng DOWN 16,1 s), cho thấy kết quả ổn định giữa các lần chạy."),

  H1("6. VẤN ĐỀ PHÁT HIỆN KHI KIỂM THỬ"),
  P("Lần kiểm thử phát hiện bốn vấn đề. Hai vấn đề đã được sửa và kiểm tra lại; hai vấn đề còn lại được ghi nhận làm hạn chế hoặc chờ quyết định."),
  ...TABLE("Vấn đề phát hiện và cách xử lý", ["Vấn đề", "Nguyên nhân", "Xử lý", "Trạng thái"], [
    ["Khi đứt cổng agg-nh01 → BTS, Zabbix báo thêm “CPU agg-nh01 vượt 80%” và gửi SMS leo thang thừa", "Lỗi của bộ mô phỏng: tiến trình iperf3 tạo lưu lượng nền lặp lỗi và dùng 100% CPU khi cổng down", "Vòng lặp tạo lưu lượng nền canh trạng thái cổng, cổng down thì dừng iperf3 (lab/device/entrypoint.sh)", "Đã sửa. Kiểm tra lại: CPU 1,4–2,2% khi cổng down; chạy lại kịch bản leo thang không còn cảnh báo CPU"],
    ["Thẻ sự cố lớn trên NOC Dashboard chưa hiện cổng và phạm vi ảnh hưởng", "Chỉ danh sách sự cố nhỏ được cập nhật", "Thêm hai dòng “Cổng” và “Ảnh hưởng” vào thẻ sự cố", "Đã sửa (Hình 5)"],
    ["Vượt băng thông sinh 2 cảnh báo cho cùng một tuyến, ở hai đầu", "Mỗi đầu tuyến có trigger riêng", "Gộp cảnh báo theo tuyến", "Chưa xử lý, ghi vào hướng phát triển"],
    ["Grafana không đăng nhập được bằng admin/admin như tài liệu", "Mật khẩu đã đổi ở lần đăng nhập đầu và lưu trong volume dữ liệu", "Đặt lại bằng lệnh grafana cli admin reset-admin-password", "Chờ quyết định của người dùng"],
  ], [28, 26, 28, 18]),

  H1("7. HẠN CHẾ VÀ HƯỚNG PHÁT TRIỂN"),
  H2("7.1. Hạn chế"),
  B("Thiết bị là container mô phỏng, chưa thử với router, switch, OLT thật của Huawei, ZTE, Cisco; các hãng này có MIB riêng."),
  B("Quy mô 11 thiết bị, chưa đánh giá hiệu năng ở mức hàng nghìn thiết bị."),
  B("SNMP dùng phiên bản v2c, chưa dùng SNMPv3; chưa có SNMP Trap nên độ trễ phát hiện phụ thuộc chu kỳ poll (8–57 giây)."),
  B("SMS và Telegram chưa thử với SIM và bot thật; trong kiểm thử, SMS chạy chế độ giả lập."),
  H2("7.2. Hướng phát triển"),
  B("**SNMP Trap** để thiết bị chủ động báo khi cổng down, rút thời gian phát hiện xuống vài giây."),
  B("**SNMPv3** (xác thực và mã hóa) để giám sát an toàn trên mạng thật."),
  B("**Tương quan theo tuyến:** gộp cảnh báo ở hai đầu một đường truyền và suy ra nguyên nhân gốc theo sơ đồ đấu nối."),
  B("**Thiết bị thật hoặc ảo hóa:** dùng template có sẵn của Zabbix như Cisco IOS by SNMP; trên máy x86 có thể dùng EVE-NG, GNS3 hoặc containerlab."),
  B("**Streaming Telemetry** (gNMI, NETCONF) và dự báo quá tải; nối phiếu sự cố với hệ thống quản lý của đơn vị."),

  H1("PHỤ LỤC. LỆNH VẬN HÀNH"),
  ...TABLE("Các lệnh vận hành chính", ["Lệnh", "Tác dụng"], [
    ["make up", "Khởi động hoặc cập nhật toàn bộ hệ thống"],
    ["make bootstrap", "Cấu hình Zabbix: template, thiết bị, trigger, kênh gửi, leo thang"],
    ["make reset", "Xóa sạch cấu hình NetGuard trong Zabbix rồi tạo lại"],
    ["make test-alert", "Gửi thử một cảnh báo giả qua các kênh"],
    ["python3 scenarios/run.py <kịch bản>", "Chạy một kịch bản: device-down, if-down, bts-link, uplink-down, bandwidth, cpu, mem, fiber-cut, all"],
    ["python3 scenarios/run.py bts-link --hold 240", "Giữ sự cố 4 phút không xác nhận để thử leo thang"],
    ["make logs", "Xem nhật ký Alert Gateway, kể cả tin SMS giả lập"],
    ["make down / make clean", "Tắt hệ thống, giữ dữ liệu / tắt và xóa toàn bộ dữ liệu"],
  ], [40, 60]),
];

const doc = new Document({
  creator: "VNPT-NetGuard",
  title: "Báo cáo xây dựng và kiểm thử hệ thống VNPT-NetGuard",
  features: { updateFields: true },
  styles: {
    default: { document: { run: { font: FONT, size: 26 }, paragraph: { spacing: { line: 312, after: 100 } } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 28, bold: true, color: "1F4E79" }, paragraph: { spacing: { before: 360, after: 160 }, keepNext: true, outlineLevel: 0 } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: 26, bold: true, color: "1F2D3D" }, paragraph: { spacing: { before: 240, after: 100 }, keepNext: true, outlineLevel: 1 } },
    ],
  },
  numbering: { config: [
    { reference: "bul", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 500, hanging: 260 } } } }] },
    { reference: "num1", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 500, hanging: 360 } } } }] },
  ] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1134, bottom: 1134, left: 1701, right: 1134 } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [new TextRun({ children: [PageNumber.CURRENT], size: 22 })] })] }) },
    children: [...title, ...body],
  }],
});

Packer.toBuffer(doc).then(b => { fs.writeFileSync(OUT, b); console.log("Đã ghi", OUT); });
