import { useEffect, useMemo, useState } from "react";
import { Eye } from "lucide-react";
import { api } from "../api.js";
import { Badge, Empty, ErrorNote, PageHead, Spinner, statusLabel, statusTone, Warnings } from "../components/ui.jsx";

export default function Documents({ openDoc }) {
  const [rows, setRows] = useState(null);
  const [f, setF] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { api("/api/documents").then(setRows).catch((e) => setErr(e.message)); }, []);
  const shown = useMemo(() => (rows || []).filter((r) => !f || r.status === f), [rows, f]);
  return (
    <div className="page">
      <PageHead title="Documents" sub="Every scan the system has read, newest first.">
        <select className="field" style={{ width: 190 }} value={f} onChange={(e) => setF(e.target.value)} aria-label="Filter by status">
          <option value="">All statuses</option>
          <option value="needs_check">Needs checking</option>
          <option value="review">In review</option>
          <option value="processed">Filed</option>
          <option value="duplicate">Duplicate</option>
        </select>
      </PageHead>
      <ErrorNote error={err} />
      {!rows ? <Spinner /> : !shown.length ? <div className="panel"><Empty title="No documents match" /></div> : (
        <div className="panel table-wrap">
          <table className="t">
            <thead><tr><th>Document</th><th>Type</th><th>Date</th><th>Patient</th><th>Status</th><th>OCR</th><th /></tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.doc_id}>
                  <td>{r.doc_id}</td><td>{(r.type || "").replace(/_/g, " ")}</td><td>{r.date || "–"}</td><td>{r.patient_id || "–"}</td>
                  <td><Badge tone={statusTone(r.status)}>{statusLabel(r.status)}</Badge><Warnings items={r.warnings} /></td>
                  <td>{r.confidence}</td>
                  <td><button className="btn quiet small" onClick={() => openDoc({ id: r.doc_id, label: r.doc_id })}><Eye size={14} /> View</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
