import { useEffect, useState } from "react";
import { api, setUnauthorizedHandler, token } from "./api/client";
import type { User } from "./api/types";
import AuthPage from "./pages/AuthPage";
import DashboardPage from "./pages/DashboardPage";
import IncidentsPage from "./pages/IncidentsPage";
import ChannelsPage from "./pages/ChannelsPage";

const ROUTES = {
  "#/": { label: "Tổng quan", Page: DashboardPage },
  "#/incidents": { label: "Sự cố", Page: IncidentsPage },
  "#/channels": { label: "Kênh cảnh báo", Page: ChannelsPage },
} as const;
type Route = keyof typeof ROUTES;

const currentRoute = (): Route => (location.hash in ROUTES ? (location.hash as Route) : "#/");

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [booting, setBooting] = useState(true);
  const [route, setRoute] = useState<Route>(currentRoute());

  const logout = () => {
    token.clear();
    setUser(null);
  };

  const loadMe = () =>
    api<User>("/auth/me")
      .then(setUser)
      .catch(logout)
      .finally(() => setBooting(false));

  useEffect(() => {
    setUnauthorizedHandler(logout);
    const onHash = () => setRoute(currentRoute());
    addEventListener("hashchange", onHash);
    if (token.get()) loadMe();
    else setBooting(false);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  if (booting) return <div className="center muted">Đang tải…</div>;
  if (!user) return <AuthPage onAuthed={loadMe} />;

  const { Page } = ROUTES[route];
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="logo">◆</span> VNPT-NetGuard
        </div>
        <nav>
          {(Object.keys(ROUTES) as Route[]).map((r) => (
            <a key={r} href={r} className={r === route ? "active" : ""}>
              {ROUTES[r].label}
            </a>
          ))}
        </nav>
        <div className="user">
          <span className="muted">
            {user.email} · {user.role}
          </span>
          <button className="ghost" onClick={logout}>
            Đăng xuất
          </button>
        </div>
      </header>
      <main>
        <Page canWrite={user.role !== "viewer"} />
      </main>
    </div>
  );
}
