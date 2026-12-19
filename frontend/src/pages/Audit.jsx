import { useEffect, useMemo, useState } from "react";
import { Search } from "lucide-react";
import { api } from "../api.js";
import { Empty, ErrorNote, PageHead, Spinner } from "../components/ui.jsx";

export default function Audit() {
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { api("/api/audit?limit=500").then(setRows).catch((e) => setErr(e.message)); }, []);
  const shown = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (rows || []).filter((r) => !s || [r.actor, r.action, r.target, r.detail].join(" ").toLowerCase().includes(s));
  }, [rows, q]);
  return (
    <div className="page">
      <PageHead title="Audit log" sub="Every sign-in, patient lookup, upload and review decision.">
        <div style={{ position: "relative" }}>
          <Search size={16} style={{ position: "absolute", left: 11, top: 12, color: "#5e7080" }} />
          <input className="field" style={{ width: 260, paddingLeft: 34 }} placeholder="Filter by user, action or ID" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter log" />
        </div>
      </PageHead>
      <ErrorNote error={err} />
      {!rows ? <Spinner /> : !shown.length ? <div className="panel"><Empty title="No entries match" /></div> : (
        <div className="panel table-wrap">
          <table className="t">
            <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead>
            <tbody>{shown.map((r, i) => (
              <tr key={i}><td style={{ whiteSpace: "nowrap" }}>{r.ts.replace("T", " ")}</td><td>{r.actor}</td><td>{r.action.replace(/_/g, " ")}</td><td>{r.target || "–"}</td><td className="mute">{r.detail || ""}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}
