import { useState, type FormEvent } from "react";
import { post, token } from "../api/client";
import { ErrorText } from "../components/ui";

export default function AuthPage({ onAuthed }: { onAuthed: () => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    setBusy(true);
    setError(null);
    try {
      const res = await post<{ access_token: string }>(`/auth/${mode}`, f);
      token.set(res.access_token);
      onAuthed();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="center">
      <form className="card auth" onSubmit={submit}>
        <div className="brand big">
          <span className="logo">◆</span> VNPT-NetGuard
        </div>
        <p className="muted">Giám sát và cảnh báo sự cố mạng</p>
        {mode === "register" && (
          <label>
            Tên tổ chức
            <input name="org_name" required minLength={2} placeholder="Trung tâm Hạ tầng mạng" />
          </label>
        )}
        <label>
          Email
          <input name="email" type="email" required autoComplete="username" />
        </label>
        <label>
          Mật khẩu
          <input
            name="password"
            type="password"
            required
            minLength={mode === "register" ? 10 : 1}
            autoComplete={mode === "register" ? "new-password" : "current-password"}
          />
        </label>
        <ErrorText error={error} />
        <button disabled={busy}>{mode === "login" ? "Đăng nhập" : "Tạo tổ chức"}</button>
        <button type="button" className="link" onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "Chưa có tài khoản? Đăng ký" : "Đã có tài khoản? Đăng nhập"}
        </button>
      </form>
    </div>
  );
}
