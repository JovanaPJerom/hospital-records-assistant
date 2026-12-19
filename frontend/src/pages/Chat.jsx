import { useEffect, useRef, useState } from "react";
import { ArrowUp, FileText, X } from "lucide-react";
import { api } from "../api.js";
import { Badge, Thinking } from "../components/ui.jsx";

const CLINICAL = [
  "Show the records of HMS-00008",
  "What medications was HMS-00008 prescribed at the most recent visit?",
  "How many casual leaves do I get per year?",
  "Can I apply for casual leave from 14 Dec to 17 Dec 2026?",
];
const OTHER = [
  "How many casual leaves do I get per year?",
  "How many sick leaves do I have left?",
  "What is the notice period for resignation?",
  "Can I apply for casual leave from 14 Dec to 17 Dec 2026?",
];

/** Turns the plain-text answer into paragraphs and bullet lists. */
function Body({ text }) {
  const blocks = [];
  let list = null;
  for (const line of (text || "").split("\n")) {
    if (/^\s*[-•]\s+/.test(line)) {
      (list = list || []).push(line.replace(/^\s*[-•]\s+/, ""));
    } else {
      if (list) { blocks.push({ list }); list = null; }
      if (line.trim()) blocks.push({ p: line });
    }
  }
  if (list) blocks.push({ list });
  return (
    <div className="body">
      {blocks.map((b, i) => b.list
        ? <ul key={i}>{b.list.map((x, j) => <li key={j}>{x}</li>)}</ul>
        : <p key={i} className={/^(Note|\(\d+ document)/.test(b.p) ? "note" : ""}>{b.p}</p>)}
    </div>
  );
}

function PatientPanel({ patient, canRead, last }) {
  const [d, setD] = useState(null);
  useEffect(() => {
    setD(null);
    if (patient && canRead) api(`/api/patients/${encodeURIComponent(patient.id)}`).then(setD).catch(() => {});
  }, [patient?.id, canRead]);
  const p = d?.patient;
  return (
    <aside className="chat-side" aria-label="Context">
      <section>
        <h3>Patient in focus</h3>
        {!patient ? <p className="mute" style={{ margin: 0, fontSize: 14 }}>Name a patient in your question and they appear here. Follow-up questions then refer to them.</p> : (
          <div className="pat">
            <div className="nm">{patient.name}</div>
            <span className="mute" style={{ fontSize: 13 }}>{patient.id}</span>
            {p && (
              <dl>
                <dt>Born</dt><dd>{p.dob || "–"} ({p.gender || "–"})</dd>
                <dt>Blood group</dt><dd>{p.blood_group || "–"}</dd>
                <dt>Allergies</dt><dd>{p.allergies || "–"}</dd>
                <dt>Visits</dt><dd>{d.visits.length}</dd>
                <dt>Documents</dt><dd>{d.documents.length}</dd>
              </dl>
            )}
          </div>
        )}
      </section>
      <section>
        <h3>Sources for the last answer</h3>
        {last?.citations?.length ? (
          <div className="side-list">
            {last.citations.map((c, i) => <Source key={i} c={c} open={last.open} />)}
          </div>
        ) : <p className="mute" style={{ margin: 0, fontSize: 14 }}>Every answer lists the documents it used.</p>}
      </section>
    </aside>
  );
}

function Source({ c, open }) {
  const inner = <><FileText size={14} />{c.label}</>;
  return c.viewable
    ? <button className="source" onClick={() => open({ id: c.doc_id, label: c.label })}>{inner}</button>
    : <span className="source">{inner}</span>;
}

export default function Chat({ user, chat, setChat, openDoc }) {
  const { messages, patient } = chat;
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  const canRead = user.permissions.includes("patients_read");
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages.length, busy]);

  async function send(q, silent = false, forcePatient) {
    q = q.trim();
    if (!q || busy) return;
    setText("");
    setBusy(true);
    const ctxPatient = forcePatient ?? patient;
    setChat((c) => ({ ...c, messages: silent ? c.messages : [...c.messages, { role: "user", text: q }] }));
    try {
      const r = await api("/api/chat", { json: { message: q, patient_id: ctxPatient?.id || null } });
      setChat((c) => ({ patient: r.patient || ctxPatient || c.patient, messages: [...c.messages, { role: "bot", ...r, question: q }] }));
    } catch (e) {
      setChat((c) => ({ ...c, messages: [...c.messages, { role: "bot", status: "error", answer: e.message, citations: [], candidates: [] }] }));
    } finally { setBusy(false); }
  }
  const pick = (m, c) => send(m.question, true, { id: c.id, name: c.name });
  const last = [...messages].reverse().find((m) => m.role === "bot" && m.citations?.length);
  const onKey = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } };

  return (
    <div className="chat">
      <section className="chat-main">
        <div className="chat-head">
          <h1>Ask about a patient or a policy</h1>
          <p className="mute" style={{ margin: "2px 0 0" }}>Answers come from the uploaded records and HR policies, with the source shown.</p>
        </div>
        <div className="thread" aria-live="polite">
          {!messages.length && (
            <div className="suggest">
              <h2>Try one of these</h2>
              {(canRead ? CLINICAL : OTHER).map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}
            </div>
          )}
          {messages.map((m, i) => m.role === "user"
            ? <div key={i} className="msg user">{m.text}</div>
            : (
              <div key={i} className={`msg bot ${m.status}`}>
                <Body text={m.answer} />
                {m.candidates?.length > 0 && (
                  <div className="cands">
                    {m.candidates.map((c) => <button key={c.id} className="btn quiet small" onClick={() => pick(m, c)}>{c.id}, born {c.dob}</button>)}
                  </div>
                )}
                {(m.citations?.length > 0 || m.route === "leave") && (
                  <div className="meta">
                    {m.citations.map((c, j) => <Source key={j} c={c} open={openDoc} />)}
                    {m.route === "leave" && <Badge tone="info">Checked against the leave rules</Badge>}
                  </div>
                )}
              </div>
            ))}
          {busy && <div className="msg bot"><Thinking /></div>}
          <div ref={end} />
        </div>
        <div className="composer">
          {patient && (
            <div className="row" style={{ marginBottom: 8, fontSize: 13 }}>
              <span className="mute">Asking about</span>
              <Badge tone="ok">{patient.name} · {patient.id}</Badge>
              <button className="icon-btn" onClick={() => setChat((c) => ({ ...c, patient: null }))} aria-label="Stop asking about this patient"><X size={15} /></button>
            </div>
          )}
          <form onSubmit={(e) => { e.preventDefault(); send(text); }}>
            <textarea rows={1} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} placeholder="Ask a question…" aria-label="Your question" />
            <button className="btn" disabled={busy || !text.trim()} aria-label="Send"><ArrowUp size={18} /></button>
          </form>
        </div>
      </section>
      <PatientPanel patient={patient} canRead={canRead} last={last && { ...last, open: openDoc }} />
    </div>
  );
}
