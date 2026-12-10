import { useState } from "react";
import { post } from "../api/client";
import type { Incident } from "../api/types";
import { usePoll } from "../api/usePoll";
import { ago, Badge, Card, ErrorText } from "../components/ui";

function duration(from: string, to: string | null): string {
  const s = Math.round(((to ? new Date(to).getTime() : Date.now()) - new Date(from).getTime()) / 1000);
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

export function IncidentTable({
  rows,
  canWrite,
  onChange,
  empty,
}: {
  rows: Incident[] | null;
  canWrite: boolean;
  onChange: () => void;
  empty: string;
}) {
  const [error, setError] = useState<string | null>(null);

  async function ack(i: Incident) {
    try {
      await post(`/incidents/${i.id}/ack`);
      onChange();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <>
      <ErrorText error={error} />
      <table>
        <thead>
          <tr>
            <th>Mức</th>
            <th>Trạng thái</th>
            <th>Mô tả</th>
            <th>Bắt đầu</th>
            <th>Thời lượng</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows?.map((i) => (
            <tr key={i.id}>
              <td>
                <Badge value={i.severity} />
              </td>
              <td>
                <Badge value={i.status} />
              </td>
              <td className="strong">{i.title}</td>
              <td className="muted">{ago(i.opened_at)}</td>
              <td className="mono">{duration(i.opened_at, i.resolved_at)}</td>
              <td className="actions">
                {canWrite && i.status === "open" && (
                  <button className="ghost" onClick={() => ack(i)}>
                    Xác nhận
                  </button>
                )}
              </td>
            </tr>
          ))}
          {rows?.length === 0 && (
            <tr>
              <td colSpan={6} className="muted center-text">
                {empty}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </>
  );
}

export default function IncidentsPage({ canWrite }: { canWrite: boolean }) {
  const [status, setStatus] = useState("");
  const q = usePoll<Incident[]>(`/incidents?limit=200${status ? `&status=${status}` : ""}`);
  return (
    <Card
      title="Lịch sử sự cố"
      actions={
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Tất cả</option>
          <option value="active">Chưa khôi phục</option>
          <option value="resolved">Đã khôi phục</option>
        </select>
      }
    >
      <ErrorText error={q.error} />
      <IncidentTable rows={q.data} canWrite={canWrite} onChange={q.reload} empty="Chưa có sự cố." />
    </Card>
  );
}
