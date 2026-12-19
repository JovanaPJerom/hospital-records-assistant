import { useEffect, useState } from "react";
import { api } from "../api.js";
import { PageHead, Spinner } from "../components/ui.jsx";

const LABEL = { patients: "Patients", documents: "Documents read", needs_check: "Need checking", pending_review: "Waiting for review", hr_chunks: "Policy sections" };

export default function Overview({ user, stats }) {
  const [hr, setHr] = useState(null);
  useEffect(() => { api("/api/hr/me").then(setHr).catch(() => setHr({})); }, []);
  const e = hr?.employee;
  const keys = Object.keys(stats).filter((k) => LABEL[k]);
  return (
    <div className="page">
      <PageHead title={`Hello, ${user.name.split(" ")[0]}`} sub="Where things stand today." />
      {keys.length > 0 && <div className="stats">{keys.map((k) => <div className="stat" key={k}><b>{stats[k]}</b><span>{LABEL[k]}</span></div>)}</div>}
      <div className="panel" style={{ marginTop: 18 }}>
        <header><h2>My leave balance</h2>{e && <span className="mute">{e.role}, {e.department} · joined {e.joining_date}</span>}</header>
        {!hr ? <div className="pad"><Spinner /></div> : !e ? <div className="pad mute">This account is not linked to an employee record.</div> : (
          <div className="balances">
            <div><b>{e.balances.casual}</b><span>Casual days left</span></div>
            <div><b>{e.balances.sick}</b><span>Sick days left</span></div>
            <div><b>{e.balances.earned}</b><span>Earned days left</span></div>
          </div>
        )}
      </div>
    </div>
  );
}
