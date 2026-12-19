import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, MessageSquareText, Eye, Search } from "lucide-react";
import { api } from "../api.js";
import { Badge, Empty, ErrorNote, PageHead, Spinner, statusLabel, statusTone, Warnings } from "../components/ui.jsx";

export default function Patients({ user, go, setChat, openDoc }) {
  const full = user.permissions.includes("patients_read");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState(null);
  const [sel, setSel] = useState(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    const t = setTimeout(() => api(`/api/patients?q=${encodeURIComponent(q)}`).then(setRows).catch((e) => setErr(e.message)), 220);
    return () => clearTimeout(t);
  }, [q]);

  if (sel) return <Detail id={sel} back={() => setSel(null)} go={go} setChat={setChat} openDoc={openDoc} />;
  return (
    <div className="page">
      <PageHead title="Patients" sub={full ? "Select a patient to see their visits, results and medicines." : "Basic details only. Clinical data is for clinical staff."}>
        <div style={{ position: "relative" }}>
          <Search size={16} style={{ position: "absolute", left: 11, top: 12, color: "#5e7080" }} />
          <input className="field" style={{ width: 280, paddingLeft: 34 }} placeholder="Search name, ID or phone" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search patients" />
        </div>
      </PageHead>
      <ErrorNote error={err} />
      {!rows ? <Spinner /> : !rows.length ? <div className="panel"><Empty title="No patients found">Try a different spelling or the patient ID.</Empty></div> : (
        <div className="panel table-wrap">
          <table className="t">
            <thead><tr><th>ID</th><th>Name</th><th>Gender</th><th>Date of birth</th><th>Phone</th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id} className={full ? "click" : ""} onClick={() => full && setSel(p.id)}>
                  <td>{p.id}</td><td><b style={{ fontWeight: 500 }}>{p.name}</b></td><td>{p.gender}</td><td>{p.dob}</td><td>{p.phone}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Detail({ id, back, go, setChat, openDoc }) {
  const [d, setD] = useState(null);
  const [tab, setTab] = useState("visits");
  const [err, setErr] = useState("");
  useEffect(() => { api(`/api/patients/${encodeURIComponent(id)}`).then(setD).catch((e) => setErr(e.message)); }, [id]);
  const ask = useCallback(() => { setChat((c) => ({ ...c, patient: { id: d.patient.id, name: d.patient.name } })); go("chat"); }, [d, go, setChat]);
  if (err) return <div className="page"><ErrorNote error={err} /></div>;
  if (!d) return <div className="page"><Spinner /></div>;
  const p = d.patient;
  const tabs = [["visits", `Visits (${d.visits.length})`], ["labs", `Lab results (${d.labs.length})`], ["meds", `Medicines (${d.medications.length})`], ["docs", `Documents (${d.documents.length})`]];
  const T = ({ cols, rows, empty }) => !rows.length ? <Empty title={empty} /> : (
    <div className="table-wrap"><table className="t"><thead><tr>{cols.map((c) => <th key={c[0]}>{c[0]}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c[0]}>{c[2] ? c[2](r) : r[c[1]] ?? "–"}</td>)}</tr>)}</tbody></table></div>
  );
  return (
    <div className="page">
      <button className="btn quiet small" onClick={back} style={{ marginBottom: 14 }}><ArrowLeft size={15} /> All patients</button>
      <PageHead title={p.name} sub={`${p.id} · ${p.gender || "–"} · born ${p.dob || "–"}`}>
        <button className="btn" onClick={ask}><MessageSquareText size={17} /> Ask about this patient</button>
      </PageHead>
      <div className="panel" style={{ marginBottom: 16 }}>
        <dl className="kv" style={{ gridTemplateColumns: "auto 1fr auto 1fr", gap: "8px 24px" }}>
          <dt>Blood group</dt><dd>{p.blood_group || "–"}</dd><dt>Phone</dt><dd>{p.phone || "–"}</dd>
          <dt>Allergies</dt><dd>{p.allergies || "–"}</dd><dt>Emergency contact</dt><dd>{p.emergency_contact || "–"}</dd>
          <dt>Address</dt><dd style={{ gridColumn: "2 / 5" }}>{p.address || "–"}</dd>
        </dl>
      </div>
      <div className="panel">
        <div className="tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}</div>
        {tab === "visits" && <T empty="No visits recorded" rows={d.visits} cols={[["Date", "date"], ["Diagnosis", "diagnosis"], ["Doctor", "doctor"], ["Department", "department"]]} />}
        {tab === "labs" && <T empty="No lab results recorded" rows={d.labs} cols={[["Date", "date"], ["Test", "test"], ["Result", "value", (r) => <span className={r.flag ? `flag-${r.flag[0]}` : ""}>{r.value} {r.unit || ""}</span>], ["Normal range", "range"], ["Flag", "flag", (r) => (r.flag ? <Badge tone={r.flag[0] === "H" ? "bad" : "info"}>{r.flag}</Badge> : "")]]} />}
        {tab === "meds" && <T empty="No medicines recorded" rows={d.medications} cols={[["Date", "date"], ["Medicine", "name"], ["Dose", "dose"], ["How often", "frequency"], ["For", "duration"]]} />}
        {tab === "docs" && <T empty="No documents" rows={d.documents} cols={[["Type", "type", (r) => (r.type || "").replace(/_/g, " ")], ["Date", "date"], ["Status", "status", (r) => <><Badge tone={statusTone(r.status)}>{statusLabel(r.status)}</Badge><Warnings items={r.warnings} /></>], ["", "doc_id", (r) => <button className="btn quiet small" onClick={() => openDoc({ id: r.doc_id, label: `${r.type} ${r.date || ""}` })}><Eye size={14} /> View scan</button>]]} />}
      </div>
    </div>
  );
}
