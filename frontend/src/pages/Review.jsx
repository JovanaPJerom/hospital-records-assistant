import { useCallback, useEffect, useState } from "react";
import { Eye } from "lucide-react";
import { api } from "../api.js";
import { Badge, Empty, ErrorNote, PageHead, Spinner, Warnings } from "../components/ui.jsx";

const REASON = {
  low_ocr_confidence: "Scan is hard to read",
  no_patient_name_found: "No patient name found",
  ambiguous_same_name: "More than one patient has this name",
  multiple_patients_match_identifiers: "Matches more than one patient",
  uhid_conflicts_with_name_or_dob: "ID and name or birth date disagree",
  identifier_conflict_or_weak_name: "Name or ID does not match well",
  unknown_patient_needs_registration: "Not a registered patient",
};

export default function Review({ openDoc, refresh }) {
  const [items, setItems] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(null);
  const [manual, setManual] = useState({});

  const load = useCallback(() => api("/api/review").then(setItems).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);

  async function resolve(it, body) {
    setBusy(it.id); setErr("");
    try { await api(`/api/review/${it.id}/resolve`, { json: body }); await load(); refresh(); }
    catch (e) { setErr(e.message); } finally { setBusy(null); }
  }

  return (
    <div className="page">
      <PageHead title="Review queue" sub="Documents the system was not sure about. Nothing is filed until a person decides." />
      <ErrorNote error={err} />
      {!items ? <Spinner /> : !items.length ? (
        <div className="panel"><Empty title="Nothing waiting">New uncertain scans will show up here.</Empty></div>
      ) : (
        <div className="panel">
          {items.map((it) => (
            <div className="review-item" key={it.id} style={{ borderBottom: "1px solid var(--line-soft)" }}>
              <div>
                <div className="row"><b>{it.doc_id}</b><Badge tone="bad">{REASON[it.reason] || it.reason.replace(/_/g, " ")}</Badge></div>
                <div className="mute" style={{ fontSize: 14, margin: "4px 0 10px" }}>{[it.doc_type?.replace(/_/g, " "), `OCR confidence ${it.confidence}`].filter(Boolean).join(" · ")}</div>
                <div>Name read from the scan: <b>{it.extracted_name?.replace(/^[^A-Za-z0-9]+/, "") || "none found"}</b></div>
                <Warnings items={it.warnings} />
                <button className="btn quiet small" style={{ marginTop: 12 }} onClick={() => openDoc({ id: it.doc_id, label: it.doc_id })}><Eye size={15} /> View scan</button>
              </div>
              <div>
                {it.candidates?.length > 0 && <div className="mute" style={{ fontSize: 13, marginBottom: 8 }}>Possible patients</div>}
                {it.candidates?.map((c) => (
                  <div className="cand" key={c.patient_id}>
                    <span><b>{c.name}</b> <span className="mute">{c.patient_id}{c.score ? ` · ${Math.round(c.score)}% name match` : ""}</span></span>
                    <button className="btn small" disabled={busy === it.id} onClick={() => resolve(it, { patient_id: c.patient_id })}>Attach</button>
                  </div>
                ))}
                <div className="row" style={{ marginTop: 6 }}>
                  <input className="field" style={{ width: 180 }} placeholder="Other patient ID" value={manual[it.id] || ""} onChange={(e) => setManual({ ...manual, [it.id]: e.target.value })} aria-label="Patient ID" />
                  <button className="btn quiet small" disabled={!manual[it.id]?.trim() || busy === it.id} onClick={() => resolve(it, { patient_id: manual[it.id].trim() })}>Attach to ID</button>
                  {it.extracted_name && <button className="btn quiet small" disabled={busy === it.id} onClick={() => window.confirm(`Register ${it.extracted_name.replace(/^[^A-Za-z0-9]+/, "")} as a new patient?`) && resolve(it, { create_new: true })}>Register as new patient</button>}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
