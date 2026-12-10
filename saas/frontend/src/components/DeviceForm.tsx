import { useState, type FormEvent } from "react";
import { patch, post } from "../api/client";
import type { Device, DeviceInput, DeviceKind } from "../api/types";
import { ErrorText } from "./ui";

const num = (v: FormDataEntryValue | null) => (v === null || v === "" ? null : Number(v));

export default function DeviceForm({ device, onSaved }: { device?: Device; onSaved: () => void }) {
  const [kind, setKind] = useState<DeviceKind>(device?.kind ?? "icmp");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body: DeviceInput = {
      name: String(f.get("name")),
      kind,
      host: String(f.get("host")),
      port: kind === "tcp" ? num(f.get("port")) : null,
      interval_s: num(f.get("interval_s")) ?? 60,
      timeout_ms: num(f.get("timeout_ms")) ?? 3000,
      fail_threshold: num(f.get("fail_threshold")) ?? 3,
      latency_warn_ms: num(f.get("latency_warn_ms")),
      enabled: f.get("enabled") === "on",
    };
    try {
      if (device) {
        const { kind: _k, ...changes } = body; // kind không đổi sau khi tạo
        await patch(`/devices/${device.id}`, changes);
      } else {
        await post("/devices", body);
      }
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <form className="form" onSubmit={submit}>
      <label>
        Tên thiết bị
        <input name="name" required defaultValue={device?.name} placeholder="core-sw-hni-01" />
      </label>
      <label>
        Kiểu kiểm tra
        <select value={kind} disabled={!!device} onChange={(e) => setKind(e.target.value as DeviceKind)}>
          <option value="icmp">ICMP (ping)</option>
          <option value="tcp">TCP port</option>
          <option value="http">HTTP(S)</option>
        </select>
      </label>
      <div className="row">
        <label className="grow">
          {kind === "http" ? "URL" : "Host / IP"}
          <input
            name="host"
            required
            defaultValue={device?.host}
            placeholder={kind === "http" ? "https://example.vn/health" : "203.162.4.1"}
          />
        </label>
        {kind === "tcp" && (
          <label>
            Port
            <input name="port" type="number" min={1} max={65535} required defaultValue={device?.port ?? 22} />
          </label>
        )}
      </div>
      <div className="row">
        <label>
          Chu kỳ (giây)
          <input name="interval_s" type="number" min={10} max={3600} defaultValue={device?.interval_s ?? 60} />
        </label>
        <label>
          Timeout (ms)
          <input name="timeout_ms" type="number" min={100} max={30000} defaultValue={device?.timeout_ms ?? 3000} />
        </label>
      </div>
      <div className="row">
        <label>
          Lỗi liên tiếp → DOWN
          <input name="fail_threshold" type="number" min={1} max={20} defaultValue={device?.fail_threshold ?? 3} />
        </label>
        <label>
          Ngưỡng trễ (ms, tuỳ chọn)
          <input name="latency_warn_ms" type="number" min={1} defaultValue={device?.latency_warn_ms ?? ""} />
        </label>
      </div>
      <label className="check">
        <input name="enabled" type="checkbox" defaultChecked={device?.enabled ?? true} /> Bật giám sát
      </label>
      <ErrorText error={error} />
      <button>{device ? "Lưu thay đổi" : "Thêm thiết bị"}</button>
    </form>
  );
}
