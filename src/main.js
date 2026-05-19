const { invoke, convertFileSrc } = window.__TAURI__.core;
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
    running = false;
    $("run").disabled = false;
    return;
  }

  if (preview) {
    running = false;
    $("run").disabled = false;
    return;
  }

  try {
    await invoke("redact_dicoms", { folder });
  } catch (e) {
    logRow(`Pomijam DICOM: ${e}`, "muted");
  }

  try {
    const images = await invoke("list_images", { folder });
    if (images.length > 0) {
      logRow(`— EDYTOR OBRAZÓW · ${images.length} plik(ów) —`, "head");
      await runImageEditor(images);
    }
  } catch (e) {
    logRow(`Błąd przy ładowaniu obrazów: ${e}`, "error");
  } finally {
    running = false;
    $("run").disabled = false;
  }
}

function handleEvent(ev) {
  const p = ev.payload || ev;
  switch (p.type) {
    case "start":
      logRow(`— ${p.mode === "preview" ? "PODGLĄD" : "REDAKCJA PDF"} · ${p.count} plik(ów) —`, "head");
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
      logRow("— PDF gotowe —", "head");
      setStatus("PDF gotowe", "done");
      break;
    case "dicom_start":
      logRow(`— DICOM · ${p.count} plik(ów) —`, "head");
      break;
    case "dicom_file": {
      const name = `<span class="name">${escapeHtml(p.name)}</span>`;
      const uids = p.uids_remapped !== undefined ? `, ${p.uids_remapped} UID(ów) podmienionych` : "";
      logRow(`  ${name}  ·  ${p.tags_removed} tag(ów) usuniętych${uids} → ${escapeHtml(p.output)}`, "ok", true);
      break;
    }
    case "dicom_file_error":
      logRow(`  ${p.name}  BŁĄD DICOM: ${p.error}`, "error");
      break;
    case "dicom_done":
      logRow("— DICOM gotowe —", "head");
      break;
  }
}

// === Image editor ===========================================================

const editor = {
  queue: [],
  index: 0,
  image: null,           // HTMLImageElement at source resolution (current)
  prefetched: new Map(), // path -> Image (already loaded)
  rotation: 0,           // degrees: 0/90/180/270
  rects: [],             // committed rects in CANVAS (post-rotation) coords [{x,y,w,h}]
  current: null,         // in-progress rect during drag
  dragStart: null,
  resolve: null,
};

function showEditor(show) {
  $("editor").hidden = !show;
}

function setEditorCounter() {
  $("ed-counter").textContent = `obraz ${editor.index + 1} z ${editor.queue.length}`;
  $("ed-filename").textContent = editor.queue[editor.index];
}

function getCanvasMetrics() {
  const c = $("ed-canvas");
  const rect = c.getBoundingClientRect();
  return {
    scaleX: c.width / rect.width,
    scaleY: c.height / rect.height,
    boundingRect: rect,
  };
}

function applyRotationToCanvas() {
  const c = $("ed-canvas");
  const ctx = c.getContext("2d");
  const img = editor.image;
  if (!img) return;
  const r = editor.rotation % 360;
  if (r === 90 || r === 270) {
    c.width = img.naturalHeight;
    c.height = img.naturalWidth;
  } else {
    c.width = img.naturalWidth;
    c.height = img.naturalHeight;
  }
  ctx.save();
  ctx.translate(c.width / 2, c.height / 2);
  ctx.rotate((r * Math.PI) / 180);
  ctx.drawImage(img, -img.naturalWidth / 2, -img.naturalHeight / 2);
  ctx.restore();
}

function drawEditor() {
  applyRotationToCanvas();
  const c = $("ed-canvas");
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#000";
  for (const r of editor.rects) ctx.fillRect(r.x, r.y, r.w, r.h);
  if (editor.current) {
    const r = editor.current;
    ctx.fillStyle = "rgba(216, 90, 48, 0.55)";
    ctx.fillRect(r.x, r.y, r.w, r.h);
    ctx.strokeStyle = "#D85A30";
    ctx.lineWidth = Math.max(1, c.width / 600);
    ctx.strokeRect(r.x, r.y, r.w, r.h);
  }
}

function eventToCanvas(ev) {
  const m = getCanvasMetrics();
  return {
    x: (ev.clientX - m.boundingRect.left) * m.scaleX,
    y: (ev.clientY - m.boundingRect.top) * m.scaleY,
  };
}

function startDrag(ev) {
  if (!editor.image) return;
  ev.preventDefault();
  const p = eventToCanvas(ev);
  editor.dragStart = p;
  editor.current = { x: p.x, y: p.y, w: 0, h: 0 };
}

function moveDrag(ev) {
  if (!editor.dragStart) return;
  const p = eventToCanvas(ev);
  const s = editor.dragStart;
  editor.current = {
    x: Math.min(s.x, p.x),
    y: Math.min(s.y, p.y),
    w: Math.abs(p.x - s.x),
    h: Math.abs(p.y - s.y),
  };
  drawEditor();
}

function endDrag() {
  if (!editor.current || !editor.dragStart) {
    editor.current = null;
    editor.dragStart = null;
    return;
  }
  const r = editor.current;
  if (r.w > 2 && r.h > 2) editor.rects.push(r);
  editor.current = null;
  editor.dragStart = null;
  drawEditor();
}

function undoLast() {
  if (editor.rects.length === 0) return;
  editor.rects.pop();
  drawEditor();
}

function rotateBy(delta) {
  if (!editor.image) return;
  // Po obrocie współrzędne rectów stają się nieaktualne — najprościej je wyczyścić
  // (rzadko zaznaczasz przed obrotem; jeśli użytkownik obracał najpierw, jest OK)
  editor.rects = [];
  editor.rotation = ((editor.rotation + delta) % 360 + 360) % 360;
  drawEditor();
}

function loadImage(path) {
  if (editor.prefetched.has(path)) return editor.prefetched.get(path);
  const img = new Image();
  img.crossOrigin = "anonymous";
  img.src = convertFileSrc(path);
  const p = new Promise((res, rej) => {
    img.onload = () => res(img);
    img.onerror = () => rej(new Error(`Nie można załadować obrazu: ${path}`));
  });
  editor.prefetched.set(path, p);
  return p;
}

function prefetchNext() {
  const next = editor.queue[editor.index + 1];
  if (next) loadImage(next).catch(() => {});
}

async function loadCurrentImage() {
  const path = editor.queue[editor.index];
  const img = await loadImage(path);
  editor.image = img;
  editor.rotation = 0;
  editor.rects = [];
  editor.current = null;
  drawEditor();
  setEditorCounter();
  prefetchNext();
}

async function saveCurrentImage() {
  if (!editor.image) return;
  const path = editor.queue[editor.index];
  const srcExt = (path.split(".").pop() || "png").toLowerCase();
  let targetExt = srcExt;
  let mime = "image/png";
  if (srcExt === "jpg" || srcExt === "jpeg") {
    mime = "image/jpeg";
    targetExt = srcExt;
  } else if (srcExt === "heic" || srcExt === "heif") {
    mime = "image/png";
    targetExt = "png";
  } else if (srcExt === "png") {
    mime = "image/png";
    targetExt = "png";
  } else {
    mime = "image/png";
    targetExt = "png";
  }

  const c = $("ed-canvas");
  const blob = await new Promise((res) => c.toBlob(res, mime, 0.95));
  if (!blob) throw new Error("toBlob zwrócił null");
  const bytes = new Uint8Array(await blob.arrayBuffer());

  const saved = await invoke("save_redacted_image", {
    sourcePath: path,
    targetExt,
    bytes,
  });
  const base = saved.split("/").pop();
  logRow(`  <span class="name">${escapeHtml(path.split("/").pop())}</span>  ·  ${editor.rects.length} obszar(ów), obrót ${editor.rotation}° → ${escapeHtml(base)}`, "ok", true);
}

async function nextImage(saved) {
  if (saved) {
    try { await saveCurrentImage(); } catch (e) { logRow(`Błąd zapisu: ${e}`, "error"); }
  } else {
    logRow(`  <span class="muted">pominięto: ${escapeHtml(editor.queue[editor.index].split("/").pop())}</span>`, "muted", true);
  }
  // wyczyść prefetch poprzedniego (zwolnij pamięć)
  editor.prefetched.delete(editor.queue[editor.index]);

  editor.index++;
  if (editor.index >= editor.queue.length) {
    showEditor(false);
    editor.prefetched.clear();
    logRow("— edytor obrazów zamknięty —", "head");
    setStatus("gotowe", "done");
    if (editor.resolve) editor.resolve();
    return;
  }
  try {
    await loadCurrentImage();
  } catch (e) {
    logRow(`Błąd ładowania: ${e}`, "error");
    editor.index++;
    if (editor.index < editor.queue.length) await loadCurrentImage();
  }
}

async function runImageEditor(images) {
  editor.queue = images;
  editor.index = 0;
  editor.prefetched.clear();
  showEditor(true);
  try {
    await loadCurrentImage();
  } catch (e) {
    logRow(`Nie udało się otworzyć pierwszego obrazu: ${e}`, "error");
    showEditor(false);
    return;
  }
  await new Promise((res) => { editor.resolve = res; });
}

function bindEditor() {
  const c = $("ed-canvas");
  c.addEventListener("mousedown", startDrag);
  window.addEventListener("mousemove", moveDrag);
  window.addEventListener("mouseup", endDrag);

  $("ed-undo").addEventListener("click", undoLast);
  $("ed-save").addEventListener("click", () => nextImage(true));
  $("ed-skip").addEventListener("click", () => nextImage(false));
  $("ed-rot-left").addEventListener("click", () => rotateBy(-90));
  $("ed-rot-right").addEventListener("click", () => rotateBy(90));

  window.addEventListener("keydown", (e) => {
    if ($("editor").hidden) return;
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === "z") {
      e.preventDefault();
      undoLast();
    } else if (e.key === "Escape") {
      nextImage(false);
    } else if (mod && e.key === "Enter") {
      e.preventDefault();
      nextImage(true);
    } else if (mod && e.key === "[") {
      e.preventDefault();
      rotateBy(-90);
    } else if (mod && e.key === "]") {
      e.preventDefault();
      rotateBy(90);
    }
  });
}

// === Init ===================================================================

window.addEventListener("DOMContentLoaded", () => {
  $("pick").addEventListener("click", pickFolder);
  $("run").addEventListener("click", run);
  $("clear").addEventListener("click", () => { clearLog(); setStatus("gotowy"); });
  listen("redact://event", handleEvent);
  bindEditor();
});
