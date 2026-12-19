import { useEffect, useState } from "react";
import { X, FileText } from "lucide-react";
import { api } from "../api.js";

/** The ECG trace: the one decorative motif. `beats` sets its length; `live` makes it scroll like a monitor. */
export function Pulse({ live = false, className = "", height = 40, beats = 2 }) {
  let d = "M0 20";
  for (let k = 0; k < beats; k++) {
    const x = k * 120;
    d += ` H${x + 30} L${x + 36} 20 L${x + 42} 4 L${x + 50} 36 L${x + 56} 20 H${x + 76} L${x + 82} 13 L${x + 88} 20 H${x + 120}`;
  }
  return (
    <svg className={`pulse ${live ? "live" : ""} ${className}`} viewBox={`0 0 ${beats * 120} 40`} height={height} preserveAspectRatio="none" aria-hidden="true">
      <path d={d} pathLength="1000" />
    </svg>
  );
}

export function Spinner() { return <span className="spinner" role="status" aria-label="Loading" />; }

export function Thinking() {
  return (
    <div className="thinking" role="status" aria-label="Working on an answer">
      <Pulse live height={22} beats={2} />
      <span>Reading the records</span>
    </div>
  );
}

const TONES = { ok: "ok", warn: "warn", bad: "bad", info: "info", mute: "mute" };
export function Badge({ tone = "mute", children }) {
  return <span className={`badge ${TONES[tone] || "mute"}`}>{children}</span>;
}

export const statusTone = (s) => ({ processed: "ok", needs_check: "warn", review: "bad", duplicate: "mute" }[s] || "mute");
export const statusLabel = (s) => ({ processed: "Filed", needs_check: "Needs checking", review: "In review", duplicate: "Duplicate" }[s] || s);

export function Warnings({ items }) {
  if (!items || !items.length) return null;
  return <ul className="warnings">{items.map((w, i) => <li key={i}>{w}</li>)}</ul>;
}

export function PageHead({ title, sub, children }) {
  return (
    <div className="pagehead">
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {children && <div className="pagehead-actions">{children}</div>}
    </div>
  );
}

export function Empty({ title, children }) {
  return (
    <div className="empty">
      <Pulse height={28} />
      <strong>{title}</strong>
      {children && <p>{children}</p>}
    </div>
  );
}

export function ErrorNote({ error }) {
  return error ? <div className="errornote" role="alert">{error}</div> : null;
}

/** Opens a scanned document (PDF or image) in a dialog. Fetched with the login token, so it cannot be opened without access. */
export function DocViewer({ doc, onClose }) {
  const [url, setUrl] = useState(null);
  const [type, setType] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    let u;
    api(`/api/documents/${encodeURIComponent(doc.id)}/file`, { raw: true })
      .then((r) => r.blob())
      .then((b) => { u = URL.createObjectURL(b); setType(b.type); setUrl(u); })
      .catch((e) => setErr(e.message));
    return () => u && URL.revokeObjectURL(u);
  }, [doc.id]);
  useEffect(() => {
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="scrim" onClick={onClose}>
      <div className="viewer" role="dialog" aria-modal="true" aria-label={doc.label || doc.id} onClick={(e) => e.stopPropagation()}>
        <div className="viewer-bar">
          <span><FileText size={16} /> {doc.label || doc.id}</span>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div className="viewer-body">
          {err ? <ErrorNote error={err} /> : !url ? <Spinner /> : type.startsWith("image") ? <img src={url} alt={doc.label || doc.id} /> : <iframe title={doc.id} src={url} />}
        </div>
      </div>
    </div>
  );
}
