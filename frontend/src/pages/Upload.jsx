import { useRef, useState } from "react";
import { UploadCloud, FileText } from "lucide-react";
import { api } from "../api.js";
import { Badge, PageHead, Spinner, Warnings } from "../components/ui.jsx";

const OUTCOME = {
  attach: ["ok", "Filed to an existing patient"],
  new: ["ok", "New patient registered"],
  review: ["bad", "Sent to the review queue"],
  duplicate: ["mute", "Already uploaded"],
  rejected: ["bad", "File type not supported"],
  error: ["bad", "Could not be read"],
};

export default function Upload({ go, refresh }) {
  const [items, setItems] = useState([]);
  const [over, setOver] = useState(false);
  const input = useRef(null);

  async function run(files) {
    const list = [...files];
    if (!list.length) return;
    const base = items.length;
    setItems((s) => [...s, ...list.map((f) => ({ name: f.name, state: "wait" }))]);
    for (let i = 0; i < list.length; i++) {            // one at a time: OCR is heavy on a laptop
      const at = base + i;
      setItems((s) => s.map((x, k) => (k === at ? { ...x, state: "run" } : x)));
      try {
        const fd = new FormData();
        fd.append("files", list[i]);
        const { results } = await api("/api/upload", { body: fd });
        setItems((s) => s.map((x, k) => (k === at ? { ...x, state: "done", r: results[0] } : x)));
      } catch (e) {
        setItems((s) => s.map((x, k) => (k === at ? { ...x, state: "done", r: { outcome: "error", reason: e.message } } : x)));
      }
    }
    refresh();
  }
  const pending = items.filter((x) => x.r?.outcome === "review").length;

  return (
    <div className="page">
      <PageHead title="Upload records" sub="PDF or image scans. Each file is read, matched to a patient, and made searchable." />
      <div
        className={`drop ${over ? "over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); run(e.dataTransfer.files); }}
      >
        <UploadCloud size={30} color="#12a37f" />
        <strong>Drop files here</strong>
        <span className="mute">or</span>
        <div style={{ marginTop: 10 }}>
          <button className="btn" onClick={() => input.current.click()}>Choose files</button>
          <input ref={input} type="file" hidden multiple accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp" onChange={(e) => { run(e.target.files); e.target.value = ""; }} />
        </div>
      </div>

      {items.length > 0 && (
        <div className="panel" style={{ marginTop: 18 }}>
          <header>
            <h2>This session</h2>
            <span className="mute">{items.filter((x) => x.state === "done").length} of {items.length} done</span>
            <span className="grow" />
            {pending > 0 && <button className="btn small" onClick={() => go("review")}>Open review queue ({pending})</button>}
          </header>
          {items.map((x, i) => {
            const [tone, label] = x.r ? OUTCOME[x.r.outcome] || ["mute", x.r.outcome] : [];
            return (
              <div className="queue-item" key={i}>
                <div>
                  <div className="row"><FileText size={15} /> <b style={{ fontWeight: 500 }}>{x.name}</b></div>
                  {x.r && (
                    <div style={{ fontSize: 14, marginTop: 4 }}>
                      {x.r.patient && <span>{x.r.patient.name} <span className="mute">({x.r.patient.id})</span> · </span>}
                      {x.r.confidence != null && x.r.outcome !== "rejected" && <span className="mute">OCR confidence {x.r.confidence} · </span>}
                      <span className="mute">{x.r.reason?.replace(/_/g, " ")}</span>
                      <Warnings items={x.r.warnings} />
                    </div>
                  )}
                </div>
                <div>
                  {x.state === "wait" && <Badge>Waiting</Badge>}
                  {x.state === "run" && <span className="row"><Spinner /> Reading</span>}
                  {x.state === "done" && <span className="row">{x.r?.status === "needs_check" && <Badge tone="warn">Needs checking</Badge>}<Badge tone={tone}>{label}</Badge></span>}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
