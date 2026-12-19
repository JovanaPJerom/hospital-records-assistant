import { useState } from "react";
import { ShieldCheck, HardDrive, ScanText } from "lucide-react";
import { api, setToken } from "../api.js";
import { Pulse, Spinner } from "../components/ui.jsx";

const DEMO = [
  ["Doctor", "dr.daksh.bakshi", "Demo@1234"],
  ["Receptionist", "pahal.chaudry", "Demo@1234"],
  ["HR", "chakradhar.rai", "Demo@1234"],
  ["Admin", "admin", "Admin@1234"],
];

export default function Login({ onLogin }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setErr(""); setBusy(true);
    try {
      const r = await api("/api/login", { json: { username: u, password: p } });
      setToken(r.token);
      onLogin(r.user);
    } catch (x) { setErr(x.message); } finally { setBusy(false); }
  }

  return (
    <div className="signin">
      <section className="signin-hero">
        <div className="brand">
          <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#17304a" /><path d="M3 17h7l3-8 5 15 3-9 2 2h6" fill="none" stroke="#12A37F" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
          Records Assistant
        </div>
        <div>
          <h1>Scanned records, answered in plain words.</h1>
          <p>Upload a report, ask about a patient or a leave policy, and see exactly which document the answer came from.</p>
          <div className="trace" style={{ marginTop: 36 }}><Pulse live height={64} beats={5} /></div>
        </div>
        <div className="facts">
          <div><HardDrive size={16} /> Runs on this computer. Nothing is sent to the cloud.</div>
          <div><ScanText size={16} /> Unsure matches go to a person, never a guess.</div>
          <div><ShieldCheck size={16} /> Every lookup is recorded in the audit log.</div>
        </div>
      </section>
      <section className="signin-form">
        <form onSubmit={submit}>
          <h2>Sign in</h2>
          <p className="mute" style={{ margin: 0 }}>Use your hospital username.</p>
          <label className="lbl" htmlFor="u">Username</label>
          <input id="u" className="field" value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" autoFocus required />
          <label className="lbl" htmlFor="p">Password</label>
          <input id="p" className="field" type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" required />
          {err && <div className="errornote" role="alert">{err}</div>}
          <button className="btn" disabled={busy}>{busy ? <Spinner /> : "Sign in"}</button>
          <div className="demo">
            Demo accounts (synthetic data)
            {DEMO.map(([r, a, b]) => (
              <button type="button" key={a} onClick={() => { setU(a); setP(b); }}><span>{r}</span><span>{a}</span></button>
            ))}
          </div>
        </form>
      </section>
    </div>
  );
}
