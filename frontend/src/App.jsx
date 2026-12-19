import { useCallback, useEffect, useMemo, useState } from "react";
import { MessageSquareText, UploadCloud, ClipboardCheck, Users, Files, ScrollText, LayoutDashboard, LogOut } from "lucide-react";
import { api, hasToken, onSessionExpired, setToken } from "./api.js";
import Login from "./pages/Login.jsx";
import Chat from "./pages/Chat.jsx";
import Upload from "./pages/Upload.jsx";
import Review from "./pages/Review.jsx";
import Patients from "./pages/Patients.jsx";
import Documents from "./pages/Documents.jsx";
import Audit from "./pages/Audit.jsx";
import Overview from "./pages/Overview.jsx";
import { DocViewer } from "./components/ui.jsx";

const NAV = [
  { id: "chat", label: "Assistant", icon: MessageSquareText, show: () => true },
  { id: "upload", label: "Upload", icon: UploadCloud, show: (p) => p.includes("upload") },
  { id: "review", label: "Review queue", icon: ClipboardCheck, show: (p) => p.includes("review") },
  { id: "patients", label: "Patients", icon: Users, show: (p) => p.includes("patients_read") || p.includes("patients_basic") },
  { id: "docs", label: "Documents", icon: Files, show: (p) => p.includes("documents_read") },
  { id: "audit", label: "Audit log", icon: ScrollText, show: (p) => p.includes("audit") },
  { id: "overview", label: "Overview", icon: LayoutDashboard, show: () => true },
];
const PAGES = { chat: Chat, upload: Upload, review: Review, patients: Patients, docs: Documents, audit: Audit, overview: Overview };

export default function App() {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(hasToken());
  const [tab, setTab] = useState(() => location.hash.slice(1) || "chat");
  const [health, setHealth] = useState(null);
  const [stats, setStats] = useState({});
  const [chat, setChat] = useState({ messages: [], patient: null });   // lives here so it survives tab changes
  const [viewing, setViewing] = useState(null);

  const logout = useCallback(() => { setToken(null); setUser(null); setChat({ messages: [], patient: null }); }, []);
  useEffect(() => onSessionExpired(logout), [logout]);
  useEffect(() => {
    if (!hasToken()) return;
    api("/api/me").then(setUser).catch(() => setToken(null)).finally(() => setBooting(false));
  }, []);
  useEffect(() => {
    const h = () => setTab(location.hash.slice(1) || "chat");
    window.addEventListener("hashchange", h);
    return () => window.removeEventListener("hashchange", h);
  }, []);

  const go = useCallback((t) => { location.hash = t; setTab(t); }, []);
  const refresh = useCallback(() => {
    api("/api/health").then(setHealth).catch(() => {});
    api("/api/stats").then(setStats).catch(() => {});
  }, []);
  useEffect(() => {
    if (!user) return;
    refresh();
    const t = setInterval(refresh, 30000);
    return () => clearInterval(t);
  }, [user, refresh]);

  const nav = useMemo(() => (user ? NAV.filter((n) => n.show(user.permissions)) : []), [user]);
  if (booting) return null;
  if (!user) return <Login onLogin={setUser} />;

  const current = nav.find((n) => n.id === tab) ? tab : nav[0].id;
  const Page = PAGES[current];
  const ctx = { user, go, chat, setChat, openDoc: setViewing, refresh, stats, health };
  const svc = health && [
    ["Language model", health.ollama], ["Embeddings", health.embeddings],
    [`Vector database${health.vectors ? ` (${health.vectors})` : ""}`, health.vector_db && health.vectors > 0], ["OCR", health.tesseract],
  ];

  return (
    <div className="shell">
      <aside className="rail">
        <div className="brand">
          <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#17304a" /><path d="M3 17h7l3-8 5 15 3-9 2 2h6" fill="none" stroke="#12A37F" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
          <span>Records Assistant</span>
        </div>
        <nav aria-label="Main">
          {nav.map((n) => (
            <button key={n.id} className={n.id === current ? "on" : ""} onClick={() => go(n.id)} aria-current={n.id === current ? "page" : undefined}>
              <n.icon size={18} /><span className="t">{n.label}</span>
              {n.id === "review" && stats.pending_review > 0 && <span className="count">{stats.pending_review}</span>}
            </button>
          ))}
        </nav>
        {svc && (
          <div className="services" aria-label="Service status">
            {svc.map(([n, ok]) => <div className="svc" key={n}><span className={`dot ${ok ? "ok" : ""}`} />{n}{ok ? "" : " – off"}</div>)}
          </div>
        )}
        <div className="me">
          <div className="avatar">{user.name.split(" ").map((w) => w[0]).slice(0, 2).join("")}</div>
          <div className="who"><b>{user.name}</b><small>{user.role}</small></div>
          <button className="icon-btn" onClick={logout} aria-label="Sign out" title="Sign out"><LogOut size={17} /></button>
        </div>
      </aside>
      <main className="stage"><Page {...ctx} /></main>
      {viewing && <DocViewer doc={viewing} onClose={() => setViewing(null)} />}
    </div>
  );
}
