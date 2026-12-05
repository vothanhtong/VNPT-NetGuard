// Media type "NetGuard Gateway" (Webhook) – chạy bên trong Zabbix server.
// Gửi toàn bộ thông tin sự kiện sang Alert Gateway để phân kênh Telegram/Email/SMS.
var p = JSON.parse(value);
var url = p.url, token = p.token;
delete p.url;
delete p.token;

var req = new HttpRequest();
req.addHeader('Content-Type: application/json');
req.addHeader('X-NetGuard-Token: ' + token);

var resp = req.post(url, JSON.stringify(p));
var code = req.getStatus();
if (code < 200 || code >= 300) {
    throw 'NetGuard gateway HTTP ' + code + ': ' + resp;
}
return 'OK';
