import { useState } from "react";
import { del } from "../api/client";
import type { Device, Incident, Summary } from "../api/types";
import { usePoll } from "../api/usePoll";
import DeviceForm from "../components/DeviceForm";
import { ago, Badge, Card, ErrorText, Modal, Stat } from "../components/ui";
import { IncidentTable } from "./IncidentsPage";

export default function DashboardPage({ canWrite }: { canWrite: boolean }) {
  const summary = usePoll<Summary>("/summary");
  const devices = usePoll<Device[]>("/devices?limit=500");
  const incidents = usePoll<Incident[]>("/incidents?status=active");
  const [editing, setEditing] = useState<Device | "new" | null>(null);
  const [filter, setFilter] = useState("");

  const refresh = () => {
    summary.reload();
    devices.reload();
    incidents.reload();
  };

  async function remove(d: Device) {
    if (!confirm(`Xoá thiết bị ${d.name}? Lịch sử đo cũng bị xoá.`)) return;
    await del(`/devices/${d.id}`);
    refresh();
  }

  const s = summary.data;
  const list = (devices.data ?? []).filter((d) => d.name.toLowerCase().includes(filter.toLowerCase()));

  return (
    <>
      <div className="stats">
        <Stat label="Hoạt động" value={s?.devices.up ?? 0} tone="up" />
        <Stat label="Chậm" value={s?.devices.degraded ?? 0} tone="degraded" />
        <Stat label="Mất kết nối" value={s?.devices.down ?? 0} tone="down" />
        <Stat label="Chưa rõ" value={s?.devices.unknown ?? 0} />
        <Stat label="Sự cố nghiêm trọng" value={s?.open_incidents.critical ?? 0} tone="down" />
        <Stat label="Cảnh báo" value={s?.open_incidents.warning ?? 0} tone="degraded" />
      </div>

      <Card title="Sự cố đang mở">
        <IncidentTable rows={incidents.data} canWrite={canWrite} onChange={refresh} empty="Không có sự cố nào 🎉" />
      </Card>

      <Card
        title={`Thiết bị (${devices.data?.length ?? 0})`}
        actions={
          <>
            <input className="search" placeholder="Tìm theo tên…" value={filter} onChange={(e) => setFilter(e.target.value)} />
            {canWrite && <button onClick={() => setEditing("new")}>+ Thêm thiết bị</button>}
          </>
        }
      >
        <ErrorText error={devices.error} />
        <table>
          <thead>
            <tr>
              <th>Trạng thái</th>
              <th>Tên</th>
              <th>Đích</th>
              <th>Độ trễ</th>
              <th>Kiểm tra lần cuối</th>
              <th>Lỗi gần nhất</th>
              {canWrite && <th />}
            </tr>
          </thead>
          <tbody>
            {list.map((d) => (
              <tr key={d.id} className={d.enabled ? "" : "disabled"}>
                <td>
                  <Badge value={d.enabled ? d.status : "unknown"} />
                </td>
                <td className="strong">{d.name}</td>
                <td className="mono">
                  {d.kind.toUpperCase()} {d.host}
                  {d.port ? `:${d.port}` : ""}
                </td>
                <td className="mono">{d.last_latency_ms != null ? `${d.last_latency_ms.toFixed(1)} ms` : "—"}</td>
                <td className="muted">{ago(d.last_checked_at)}</td>
                <td className="muted ellipsis" title={d.last_error ?? ""}>
                  {d.last_error ?? ""}
                </td>
                {canWrite && (
                  <td className="actions">
                    <button className="ghost" onClick={() => setEditing(d)}>
                      Sửa
                    </button>
                    <button className="ghost danger" onClick={() => remove(d)}>
                      Xoá
                    </button>
                  </td>
                )}
              </tr>
            ))}
            {devices.data && list.length === 0 && (
              <tr>
                <td colSpan={7} className="muted center-text">
                  Chưa có thiết bị nào.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </Card>

      {editing && (
        <Modal title={editing === "new" ? "Thêm thiết bị" : `Sửa ${editing.name}`} onClose={() => setEditing(null)}>
          <DeviceForm
            device={editing === "new" ? undefined : editing}
            onSaved={() => {
              setEditing(null);
              refresh();
            }}
          />
        </Modal>
      )}
    </>
  );
}
