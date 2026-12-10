import { useState, type FormEvent } from "react";
import { del, post } from "../api/client";
import type { Channel } from "../api/types";
import { usePoll } from "../api/usePoll";
import { Badge, Card, ErrorText, Modal } from "../components/ui";

function ChannelForm({ onSaved }: { onSaved: () => void }) {
  const [kind, setKind] = useState<"telegram" | "webhook">("telegram");
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    const config = kind === "telegram" ? { bot_token: f.bot_token, chat_id: f.chat_id } : { url: f.url };
    try {
      await post("/channels", { name: f.name, kind, min_severity: f.min_severity, config });
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <form className="form" onSubmit={submit}>
      <label>
        Tên kênh
        <input name="name" required placeholder="Nhóm trực NOC" />
      </label>
      <label>
        Loại
        <select value={kind} onChange={(e) => setKind(e.target.value as "telegram" | "webhook")}>
          <option value="telegram">Telegram</option>
          <option value="webhook">Webhook (Slack, Teams, hệ thống nội bộ…)</option>
        </select>
      </label>
      {kind === "telegram" ? (
        <>
          <label>
            Bot token
            <input name="bot_token" required placeholder="123456:ABC…" autoComplete="off" />
          </label>
          <label>
            Chat ID
            <input name="chat_id" required placeholder="-100123456789" />
          </label>
        </>
      ) : (
        <label>
          URL
          <input name="url" type="url" required placeholder="https://hooks.example.vn/netguard" />
        </label>
      )}
      <label>
        Gửi khi
        <select name="min_severity" defaultValue="warning">
          <option value="warning">Mọi cảnh báo</option>
          <option value="critical">Chỉ sự cố nghiêm trọng</option>
        </select>
      </label>
      <ErrorText error={error} />
      <button>Thêm kênh</button>
    </form>
  );
}

export default function ChannelsPage({ canWrite }: { canWrite: boolean }) {
  const q = usePoll<Channel[]>("/channels", 30000);
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  async function test(c: Channel) {
    await post(`/channels/${c.id}/test`);
    setNotice(`Đã xếp tin nhắn thử tới "${c.name}". Kiểm tra kênh sau vài giây.`);
  }

  async function remove(c: Channel) {
    if (!confirm(`Xoá kênh ${c.name}?`)) return;
    await del(`/channels/${c.id}`);
    q.reload();
  }

  return (
    <Card title="Kênh cảnh báo" actions={canWrite && <button onClick={() => setAdding(true)}>+ Thêm kênh</button>}>
      <ErrorText error={q.error} />
      {notice && <p className="notice">{notice}</p>}
      <table>
        <thead>
          <tr>
            <th>Tên</th>
            <th>Loại</th>
            <th>Cấu hình</th>
            <th>Mức tối thiểu</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {q.data?.map((c) => (
            <tr key={c.id}>
              <td className="strong">{c.name}</td>
              <td>{c.kind}</td>
              <td className="mono muted">
                {Object.entries(c.config)
                  .map(([k, v]) => `${k}=${v}`)
                  .join("  ")}
              </td>
              <td>
                <Badge value={c.min_severity} />
              </td>
              <td className="actions">
                {canWrite && (
                  <>
                    <button className="ghost" onClick={() => test(c)}>
                      Gửi thử
                    </button>
                    <button className="ghost danger" onClick={() => remove(c)}>
                      Xoá
                    </button>
                  </>
                )}
              </td>
            </tr>
          ))}
          {q.data?.length === 0 && (
            <tr>
              <td colSpan={5} className="muted center-text">
                Chưa có kênh nào. Sự cố sẽ chỉ hiện trên dashboard.
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {adding && (
        <Modal title="Thêm kênh cảnh báo" onClose={() => setAdding(false)}>
          <ChannelForm
            onSaved={() => {
              setAdding(false);
              q.reload();
            }}
          />
        </Modal>
      )}
    </Card>
  );
}
