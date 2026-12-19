const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let token = sessionStorage.getItem("tok"), me = null, ctxPatient = null, chatLog = [];
const dlg = $("#dlg");

async function api(path, opt = {}) {
  opt.headers = Object.assign({}, opt.headers, token ? {Authorization: "Bearer " + token} : {});
  if (opt.json) { opt.body = JSON.stringify(opt.json); opt.headers["Content-Type"] = "application/json"; opt.method = opt.method || "POST"; }
  const r = await fetch(path, opt);
  if (r.status === 401 && token) { logout(); throw new Error("Session expired"); }
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch {} throw new Error(m); }
  return r.headers.get("content-type")?.includes("json") ? r.json() : r;
}
function logout() { token = null; sessionStorage.removeItem("tok"); me = null; chatLog = []; ctxPatient = null; show(); }
$("#out").onclick = logout;
$("#lf").onsubmit = async e => {
  e.preventDefault(); $("#lerr").textContent = "";
  try { const r = await api("/api/login", {json: {username: $("#u").value, password: $("#p").value}});
    token = r.token; sessionStorage.setItem("tok", token); me = r.user; $("#p").value = ""; show(); }
  catch (err) { $("#lerr").textContent = err.message; }
};
const TABS = {
  chat: ["Assistant", () => true], upload: ["Upload", u => u.permissions.includes("upload")],
  review: ["Review queue", u => u.permissions.includes("review")],
  patients: ["Patients", u => u.permissions.includes("patients_read") || u.permissions.includes("patients_basic")],
  docs: ["Documents", u => u.permissions.includes("documents_read")],
  audit: ["Audit log", u => u.permissions.includes("audit")], home: ["Dashboard", () => true],
};
let tab = "chat";
async function show() {
  if (!token) { $("#app").classList.add("hidden"); $("#login").classList.remove("hidden"); return; }
  if (!me) { try { me = await api("/api/me"); } catch { return; } }
  $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
  $("#who").textContent = `${me.name} (${me.role})`;
  const names = Object.keys(TABS).filter(k => TABS[k][1](me));
  if (!names.includes(tab)) tab = names[0];
  $("#nav").innerHTML = names.map(k => `<button data-t="${k}" class="${k === tab ? "on" : ""}">${TABS[k][0]}</button>`).join("");
  $("#nav").onclick = e => { if (e.target.dataset.t) { tab = e.target.dataset.t; show(); } };
  health(); VIEWS[tab]();
}
async function health() {
  try { const h = await api("/api/health");
    $("#health").innerHTML = `<span title="Local LLM (${esc(h.model)})"><span class="dot ${h.ollama ? "ok" : ""}"></span>LLM</span> &nbsp;` +
      `<span title="Embedding model for semantic search"><span class="dot ${h.embeddings ? "ok" : ""}"></span>Embeddings</span> &nbsp;` +
      `<span title="Vector database (Chroma): ${h.vectors || 0} vectors"><span class="dot ${h.vector_db && h.vectors ? "ok" : ""}"></span>VectorDB</span> &nbsp;` +
      `<span title="OCR"><span class="dot ${h.tesseract ? "ok" : ""}"></span>OCR</span>`; } catch {}
}
const badge = s => ({processed: "ok", needs_check: "warn", review: "bad", duplicate: ""}[s] ?? "");
const warnList = w => w && w.length ? `<ul class="warns">${w.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : "";

async function openDoc(id, title) {
  try {
    const r = await api(`/api/documents/${encodeURIComponent(id)}/file`);
    const b = await r.blob(); const url = URL.createObjectURL(b);
    $("#dt").textContent = title || id;
    $("#db").innerHTML = b.type.startsWith("image") ? `<img src="${url}">` : `<iframe src="${url}"></iframe>`;
    dlg.showModal();
  } catch (e) { alert(e.message); }
}
window.openDoc = openDoc;

/* ---------- chat ---------- */
function chatView() {
  const sugg = me.permissions.includes("patient_chat")
    ? ["Show the medications of HMS-00012", "How many casual leaves do I get?", "How many sick leaves do I have left?"]
    : ["How many casual leaves do I get?", "How many sick leaves do I have left?", "What is the notice period for resignation?"];
  $("#view").innerHTML = `<div class="card"><div class="ctx" id="ctx"></div><div id="chatbox"></div>
    <div class="sugg" id="sugg">${sugg.map(s => `<button>${esc(s)}</button>`).join("")}</div>
    <form class="chatbar" id="cf"><input id="ci" type="text" placeholder="Ask about a patient, an HR policy, or your leave…" autocomplete="off"><button class="btn">Send</button></form></div>`;
  $("#sugg").onclick = e => { if (e.target.tagName === "BUTTON") send(e.target.textContent); };
  $("#cf").onsubmit = e => { e.preventDefault(); const v = $("#ci").value.trim(); if (v) { $("#ci").value = ""; send(v); } };
  renderCtx(); renderChat();
}
function renderCtx() {
  const c = $("#ctx"); if (!c) return;
  c.innerHTML = ctxPatient ? `Current patient: <span class="chip">${esc(ctxPatient.name)} · ${esc(ctxPatient.id)} <button title="Clear">✕</button></span>` : "No patient selected — name one in your question.";
  c.querySelector("button")?.addEventListener("click", () => { ctxPatient = null; renderCtx(); });
}
function renderChat() {
  const box = $("#chatbox"); if (!box) return;
  box.innerHTML = chatLog.length ? chatLog.map((m, i) => m.role === "u" ? `<div class="msg u">${esc(m.text)}</div>` :
    `<div class="msg a">${m.pending ? '<span class="spin"></span> thinking…' : `<div class="txt">${esc(m.text)}</div>`}
      ${(m.citations || []).length ? `<div class="cites">${m.citations.map(c => c.viewable ? `<span class="cite" onclick="openDoc('${esc(c.doc_id)}','${esc(c.label)}')">📄 ${esc(c.label)}</span>` : `<span class="cite" style="cursor:default">📄 ${esc(c.label)}</span>`).join("")}</div>` : ""}
      ${(m.candidates || []).length ? `<div class="cands">${m.candidates.map(c => `<button class="btn sm ghost" data-pid="${esc(c.id)}" data-name="${esc(c.name)}" data-i="${i}">${esc(c.id)} · born ${esc(c.dob)}</button>`).join("")}</div>` : ""}</div>`).join("")
    : '<div class="mut" style="padding:20px">Ask a question to get started. Answers cite the source document.</div>';
  box.onclick = e => { const b = e.target.closest("button[data-pid]"); if (b) { ctxPatient = {id: b.dataset.pid, name: b.dataset.name}; renderCtx();
    const prev = [...chatLog].slice(0, +b.dataset.i).reverse().find(m => m.role === "u"); if (prev) send(prev.text, true); } };
  box.scrollTop = box.scrollHeight;
}
async function send(text, silent) {
  if (!silent) chatLog.push({role: "u", text});
  const m = {role: "a", pending: true}; chatLog.push(m); renderChat();
  try {
    const r = await api("/api/chat", {json: {message: text, patient_id: ctxPatient?.id || null}});
    Object.assign(m, {pending: false, text: r.answer, citations: r.citations, candidates: r.candidates});
    if (r.patient) ctxPatient = r.patient;
  } catch (e) { Object.assign(m, {pending: false, text: "Error: " + e.message}); }
  renderCtx(); renderChat();
}

/* ---------- upload ---------- */
const OUT = {attach: ["ok", "Filed to existing patient"], new: ["ok", "New patient registered"], review: ["bad", "Sent to review"],
  duplicate: ["", "Duplicate — already uploaded"], rejected: ["bad", "Rejected"], error: ["bad", "Error"]};
function uploadView() {
  $("#view").innerHTML = `<div class="card"><h2>Upload scanned records</h2>
    <div class="drop" id="drop"><p>Drag PDF / image files here, or</p><input type="file" id="fi" multiple accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.bmp"></div>
    <p class="mut">Each file is read with OCR, matched to a patient (or sent to the review queue if unsure), and indexed for the assistant.</p></div><div id="up"></div>`;
  const d = $("#drop");
  d.ondragover = e => { e.preventDefault(); d.classList.add("over"); }; d.ondragleave = () => d.classList.remove("over");
  d.ondrop = e => { e.preventDefault(); d.classList.remove("over"); doUpload(e.dataTransfer.files); };
  $("#fi").onchange = e => doUpload(e.target.files);
}
async function doUpload(files) {
  if (!files.length) return;
  const out = $("#up"); const rows = [...files].map(f => ({f, el: null}));
  out.innerHTML = `<div class="card"><table><thead><tr><th>File</th><th>Result</th><th>Patient</th><th>OCR</th></tr></thead><tbody id="ub"></tbody></table></div>`;
  const tb = $("#ub");
  rows.forEach(r => { r.el = document.createElement("tr"); r.el.innerHTML = `<td>${esc(r.f.name)}</td><td colspan="3"><span class="spin"></span> reading…</td>`; tb.appendChild(r.el); });
  for (const r of rows) {                       // one at a time so progress is visible and OCR doesn't overload the PC
    const fd = new FormData(); fd.append("files", r.f);
    try { const x = (await api("/api/upload", {method: "POST", body: fd})).results[0];
      const [cls, label] = OUT[x.outcome] || ["", x.outcome];
      r.el.innerHTML = `<td>${esc(r.f.name)}</td><td><span class="badge ${cls}">${label}</span>${x.status === "needs_check" ? ' <span class="badge warn">needs check</span>' : ""}
        <div class="mut" style="font-size:12px">${esc(x.reason || "")}</div>${warnList(x.warnings)}</td>
        <td>${x.patient ? esc(x.patient.name) + `<div class="mut" style="font-size:12px">${esc(x.patient.id)}</div>` : "—"}</td><td>${x.confidence ?? ""}</td>`;
    } catch (e) { r.el.innerHTML = `<td>${esc(r.f.name)}</td><td colspan="3"><span class="badge bad">Error</span> ${esc(e.message)}</td>`; }
  }
}

/* ---------- review ---------- */
async function reviewView() {
  $("#view").innerHTML = '<div class="card"><span class="spin"></span></div>';
  const items = await api("/api/review");
  $("#view").innerHTML = `<div class="card"><h2>Review queue <span class="badge">${items.length}</span></h2>
    <p class="mut">Documents the system was not sure about. Nothing is filed until a person decides.</p></div>` +
    (items.map(it => `<div class="card" data-id="${it.id}"><div class="flex"><b>${esc(it.doc_id)}</b><span class="badge bad">${esc(it.reason.replace(/_/g, " "))}</span>
      <span class="mut">${esc(it.doc_type || "")} · OCR ${it.confidence}</span><button class="btn sm ghost" onclick="openDoc('${esc(it.doc_id)}')">View scan</button></div>
      <p>Name read from the document: <b>${esc(it.extracted_name || "(none)")}</b></p>${warnList(it.warnings)}
      <div class="flex">${(it.candidates || []).map(c => `<button class="btn sm" data-a="attach" data-p="${esc(c.patient_id)}">Attach to ${esc(c.name)} (${esc(c.patient_id)}${c.score ? ", " + Math.round(c.score) + "%" : ""})</button>`).join("")}
      ${it.extracted_name ? '<button class="btn sm ghost" data-a="new">Register as new patient</button>' : ""}</div>
      <div class="flex" style="margin-top:8px"><input type="text" placeholder="…or enter patient ID" style="width:200px;margin:0"><button class="btn sm ghost" data-a="id">Attach to ID</button></div></div>`).join("") || '<div class="card mut">Nothing waiting. 🎉</div>');
  $("#view").onclick = async e => {
    const b = e.target.closest("button[data-a]"); if (!b) return;
    const card = b.closest("[data-id]"); const id = card.dataset.id; let body;
    if (b.dataset.a === "attach") body = {patient_id: b.dataset.p};
    else if (b.dataset.a === "new") { if (!confirm("Register a new patient from this document?")) return; body = {create_new: true}; }
    else { const v = card.querySelector("input").value.trim(); if (!v) return; body = {patient_id: v}; }
    try { await api(`/api/review/${id}/resolve`, {json: body}); reviewView(); } catch (er) { alert(er.message); }
  };
}

/* ---------- patients ---------- */
async function patientsView() {
  $("#view").innerHTML = `<div class="card"><h2>Patients</h2><input type="search" id="q" placeholder="Search by name, ID or phone"><div id="pl"></div></div>`;
  const full = me.permissions.includes("patients_read");
  const load = async () => {
    const rows = await api("/api/patients?q=" + encodeURIComponent($("#q").value));
    $("#pl").innerHTML = `<table><thead><tr><th>ID</th><th>Name</th><th>Gender</th><th>DOB</th><th>Phone</th></tr></thead><tbody>` +
      rows.map(p => `<tr class="${full ? "click" : ""}" data-id="${esc(p.id)}"><td>${esc(p.id)}</td><td>${esc(p.name)}</td><td>${esc(p.gender)}</td><td>${esc(p.dob)}</td><td>${esc(p.phone)}</td></tr>`).join("") + "</tbody></table>";
  };
  let t; $("#q").oninput = () => { clearTimeout(t); t = setTimeout(load, 250); };
  $("#pl").onclick = e => { const tr = e.target.closest("tr[data-id]"); if (full && tr) patientDetail(tr.dataset.id); };
  load();
}
async function patientDetail(id) {
  const d = await api("/api/patients/" + encodeURIComponent(id)); const p = d.patient;
  const tbl = (cols, rows) => rows.length ? `<table><thead><tr>${cols.map(c => `<th>${c[0]}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${cols.map(c => `<td>${esc(r[c[1]])}</td>`).join("")}</tr>`).join("")}</tbody></table>` : '<p class="mut">None recorded.</p>';
  $("#view").innerHTML = `<div class="flex" style="margin-bottom:10px"><button class="btn ghost sm" onclick="patientsView()">← Back</button>
    <button class="btn sm" id="askb">Ask the assistant about this patient</button></div>
    <div class="card"><h2>${esc(p.name)} <span class="mut">${esc(p.id)}</span></h2>
    <div class="grid">${[["Gender", p.gender], ["Date of birth", p.dob], ["Blood group", p.blood_group], ["Phone", p.phone], ["Allergies", p.allergies], ["Emergency contact", p.emergency_contact]]
      .map(x => `<div><div class="mut">${x[0]}</div>${esc(x[1] || "—")}</div>`).join("")}</div></div>
    <div class="card"><h3>Visits</h3>${tbl([["Date", "date"], ["Diagnosis", "diagnosis"], ["Doctor", "doctor"], ["Dept", "department"]], d.visits)}</div>
    <div class="card"><h3>Lab results</h3>${tbl([["Date", "date"], ["Test", "test"], ["Value", "value"], ["Unit", "unit"], ["Range", "range"], ["Flag", "flag"]], d.labs)}</div>
    <div class="card"><h3>Medications</h3>${tbl([["Date", "date"], ["Drug", "name"], ["Dose", "dose"], ["Frequency", "frequency"], ["Duration", "duration"]], d.medications)}</div>
    <div class="card"><h3>Source documents</h3><table><tbody>${d.documents.map(x => `<tr><td>${esc(x.type)}</td><td>${esc(x.date)}</td><td><span class="badge ${badge(x.status)}">${esc(x.status)}</span>${warnList(x.warnings)}</td><td><button class="btn sm ghost" onclick="openDoc('${esc(x.doc_id)}')">View scan</button></td></tr>`).join("")}</tbody></table></div>`;
  $("#askb").onclick = () => { ctxPatient = {id: p.id, name: p.name}; tab = "chat"; show(); };
}
window.patientsView = patientsView;

/* ---------- documents / audit / dashboard ---------- */
async function docsView() {
  const rows = await api("/api/documents");
  $("#view").innerHTML = `<div class="card"><h2>Documents</h2><div class="flex"><select id="sf"><option value="">All</option><option>needs_check</option><option>review</option><option>processed</option><option>duplicate</option></select></div><div id="dl"></div></div>`;
  const draw = () => { const f = $("#sf").value; $("#dl").innerHTML = `<table><thead><tr><th>ID</th><th>Type</th><th>Date</th><th>Patient</th><th>Status</th><th>OCR</th><th></th></tr></thead><tbody>` +
    rows.filter(r => !f || r.status === f).map(r => `<tr><td>${esc(r.doc_id)}</td><td>${esc(r.type)}</td><td>${esc(r.date)}</td><td>${esc(r.patient_id)}</td><td><span class="badge ${badge(r.status)}">${esc(r.status)}</span>${warnList(r.warnings)}</td><td>${r.confidence}</td><td><button class="btn sm ghost" onclick="openDoc('${esc(r.doc_id)}')">View</button></td></tr>`).join("") + "</tbody></table>"; };
  $("#sf").onchange = draw; draw();
}
async function auditView() {
  const rows = await api("/api/audit?limit=300");
  $("#view").innerHTML = `<div class="card"><h2>Audit log</h2><p class="mut">Every login, patient lookup, upload and review decision.</p><table><thead><tr><th>Time</th><th>User</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead><tbody>` +
    rows.map(r => `<tr><td>${esc(r.ts.replace("T", " "))}</td><td>${esc(r.actor)}</td><td>${esc(r.action)}</td><td>${esc(r.target)}</td><td>${esc(r.detail)}</td></tr>`).join("") + "</tbody></table></div>";
}
async function homeView() {
  const [s, h] = await Promise.all([api("/api/stats"), api("/api/hr/me")]);
  const L = {patients: "Patients", documents: "Documents", needs_check: "Need checking", pending_review: "In review queue", hr_chunks: "HR policy sections"};
  $("#view").innerHTML = `<div class="card"><h2>Overview</h2><div class="grid">${Object.keys(s).map(k => `<div class="stat"><b>${s[k]}</b>${L[k] || k}</div>`).join("")}</div></div>` +
    (h.employee ? `<div class="card"><h2>My leave</h2><p class="mut">${esc(h.employee.name)} · ${esc(h.employee.role)} · joined ${esc(h.employee.joining_date)}</p>
    <div class="grid">${Object.entries(h.employee.balances).map(([k, v]) => `<div class="stat"><b>${v}</b>${k} days left</div>`).join("")}</div></div>` : "");
}
const VIEWS = {chat: chatView, upload: uploadView, review: reviewView, patients: patientsView, docs: docsView, audit: auditView, home: homeView};
for (const k in VIEWS) { const f = VIEWS[k]; VIEWS[k] = () => Promise.resolve(f()).catch(e => { $("#view").innerHTML = `<div class="card err">${esc(e.message)}</div>`; }); }
show();
