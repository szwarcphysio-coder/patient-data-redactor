const { invoke } = window.__TAURI__.core;
const { open } = window.__TAURI__.dialog;
const { listen } = window.__TAURI__.event;

const $ = (id) => document.getElementById(id);

let running = false;

function setStatus(label, state) {
  const pill = $("status-pill");
  pill.textContent = label;
  if (state) pill.dataset.state = state;
  else delete pill.dataset.state;
}

function logRow(text, cls = "ok", html = false) {
  const row = document.createElement("span");
  row.className = `row ${cls}`;
  if (html) row.innerHTML = text;
  else row.textContent = text;
  $("log").appendChild(row);
  $("log").scrollTop = $("log").scrollHeight;
}

function clearLog() { $("log").innerHTML = ""; }

async function pickFolder() {
  const path = await open({ directory: true, multiple: false });
  if (path) $("folder").value = path;
}

function formatHits(hits) {
  const entries = Object.entries(hits);
  if (entries.length === 0) return '<span class="meta">brak wzorców</span>';
  return entries
    .map(([cat, info]) => {
      const samples = info.samples.join(", ");
      return `<span class="meta">${cat}</span> ${samples} <span class="meta">(${info.count}×)</span>`;
    })
    .join("  ·  ");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function run() {
  if (running) return;
  const folder = $("folder").value.trim();
  if (!folder) {
    logRow("⚠  Wybierz najpierw folder.", "error");
    return;
  }
  const phrases = $("phrases").value.split("\n").map((s) => s.trim()).filter(Boolean);
  const preview = $("preview").checked;

  running = true;
  $("run").disabled = true;
  setStatus("praca…", "running");

  try {
    await invoke("redact_folder", { input: { folder, phrases, preview } });
  } catch (e) {
    logRow(`BŁĄD: ${e}`, "error");
    setStatus("błąd", "error");
  } finally {
    running = false;
    $("run").disabled = false;
  }
}

function handleEvent(ev) {
  const p = ev.payload || ev;
  switch (p.type) {
    case "start":
      logRow(`— ${p.mode === "preview" ? "PODGLĄD" : "REDAKCJA"} · ${p.count} plik(ów) —`, "head");
      break;
    case "file": {
      const name = `<span class="name">${escapeHtml(p.name)}</span>`;
      const hits = formatHits(p.hits || {});
      logRow(`  ${name}  ·  ${hits}`, "ok", true);
      if (p.output) logRow(`    → ${escapeHtml(p.output)}`, "muted");
      break;
    }
    case "file_error":
      logRow(`  ${p.name}  BŁĄD: ${p.error}`, "error");
      break;
    case "error":
      logRow(`⚠  ${p.message}`, "error");
      setStatus("błąd", "error");
      break;
    case "stderr":
      logRow(`stderr: ${p.message}`, "error");
      break;
    case "done":
      logRow("— gotowe —", "head");
      setStatus("gotowe", "done");
      break;
  }
}

window.addEventListener("DOMContentLoaded", () => {
  $("pick").addEventListener("click", pickFolder);
  $("run").addEventListener("click", run);
  $("clear").addEventListener("click", () => { clearLog(); setStatus("gotowy"); });
  listen("redact://event", handleEvent);
});
