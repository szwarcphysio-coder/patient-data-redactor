# Patient Data Redactor

Local macOS app for redacting sensitive patient data from PDF files. Fully offline. No data leaves your machine.

Built for physiotherapy practice, but works on any PDF containing Polish personal data.

## What it does

Scans every `.pdf` in a chosen folder and produces `<name>_redacted.pdf` with sensitive content **physically removed** from the PDF content stream (not just covered with a black box).

Built-in patterns:

- **PESEL** (Polish national ID)
- **NIP** (tax ID)
- **Polish phone numbers** (`+48` optional)
- **Email addresses**
- **Polish postal codes** (`XX-XXX`)

Plus a free-form field for custom phrases (names, addresses, MRN numbers, etc.) — one phrase per line.

Two modes:

- **Preview** — scans and reports matches without writing any file
- **Redact** — writes `<name>_redacted.pdf` with content stream cleared

## Requirements

- **macOS 11+** (Big Sur or newer)
- **Python 3.10+** with [PyMuPDF](https://pypi.org/project/pymupdf/) (`fitz` module)
- For building from source: **Rust** + **Node.js 18+** + **Tauri CLI**

The bundled `.app` invokes `python3` from common locations (`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`) and uses the first one that has `pymupdf` importable.

## Install (end user)

### 1. Install Python and PyMuPDF

On macOS with [Homebrew](https://brew.sh/):

```bash
brew install python@3.14
/opt/homebrew/bin/pip3 install pymupdf
```

Verify:

```bash
/opt/homebrew/bin/python3 -c "import fitz; print(fitz.__doc__[:40])"
# should print: PyMuPDF 1.27.x: Python bindings for the MuPDF ...
```

### 2. Get the app

**Option A — pre-built `.app`** (when available in Releases):

Download `Redakcja-PDF.app.zip` from [Releases](https://github.com/szwarcphysio-coder/patient-data-redactor/releases), unzip, drag to `/Applications/`.

**Option B — build from source:**

See [Build from source](#build-from-source) below.

### 3. First launch

Because the app is not code-signed, macOS Gatekeeper will block it on first launch. Either:

- Right-click the app in Finder → **Open** → confirm
- Or in **System Settings → Privacy & Security**, scroll down and click **Open Anyway**

## Build from source

### Prerequisites

```bash
# Rust toolchain
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh

# Node.js 18+ (via Homebrew)
brew install node

# Tauri CLI
cargo install tauri-cli --version "^2.0" --locked

# Python + PyMuPDF
brew install python@3.14
/opt/homebrew/bin/pip3 install pymupdf
```

### Build

```bash
git clone https://github.com/szwarcphysio-coder/patient-data-redactor.git
cd patient-data-redactor
npm install
npx tauri build --bundles app
```

The bundle ends up at:

```
src-tauri/target/release/bundle/macos/Redakcja PDF.app
```

Copy it to `/Applications/`:

```bash
cp -R "src-tauri/target/release/bundle/macos/Redakcja PDF.app" /Applications/
```

> **Note on DMG bundling:** on macOS 26 (Darwin 25.x) the Tauri DMG bundler is broken. Use `--bundles app` (the command above already does this). To distribute, zip the `.app` manually:
>
> ```bash
> cd src-tauri/target/release/bundle/macos
> ditto -c -k --keepParent "Redakcja PDF.app" "Redakcja-PDF.app.zip"
> ```

## Usage

1. Launch the app.
2. Click **Wybierz** and choose a folder containing PDFs.
3. Optionally type custom phrases (one per line) in the **Dodatkowe frazy** field.
4. Keep **Tylko podgląd** checked first to see what would be matched.
5. Click **Uruchom**.
6. Review the log. Uncheck preview and run again to actually write `_redacted.pdf` files next to the originals.

Files ending in `_redacted.pdf` are skipped on subsequent runs — safe to re-run.

## How the redaction works

The Python sidecar (`src-tauri/resources/redact_engine.py`) uses PyMuPDF's `add_redact_annot` + `apply_redactions`, which:

1. Locates the matched text in the PDF content stream
2. Wipes the text glyphs from the content stream itself (not just overlays a black rectangle)
3. Re-saves the PDF with `garbage=4, deflate=True` to clean up the object tree

This means **the redacted text is not recoverable** by selecting/copying or by inspecting the raw PDF — unlike "black rectangle on top" redactions that leave the text intact underneath.

Images are not redacted (`PDF_REDACT_IMAGE_NONE`).

## Architecture

```
┌─────────────────────┐
│  Tauri 2 WebView    │  HTML/CSS/JS frontend
│  (index.html, JS)   │
└──────────┬──────────┘
           │ invoke("redact_folder", ...)
           ▼
┌─────────────────────┐
│  Rust backend       │  src-tauri/src/lib.rs
│  (lib.rs)           │  Finds python3 with pymupdf
└──────────┬──────────┘  Spawns subprocess, streams JSON events
           │ spawn python3 + stdin payload
           ▼
┌─────────────────────┐
│  Python sidecar     │  src-tauri/resources/redact_engine.py
│  (redact_engine.py) │  Regex match + PyMuPDF redaction
└─────────────────────┘
```

The Python script receives a JSON payload on stdin (`folder`, `phrases`, `preview`) and emits NDJSON events on stdout (`start`, `file`, `file_error`, `done`). The Rust backend forwards each event to the WebView via Tauri's event system.

## Security and privacy

- **100% offline** — no network calls, no telemetry, no external services
- **No file uploads** — PDFs are processed locally
- **Content stream redaction** — text is physically removed, not visually covered
- **Open source** — audit the code yourself

The redaction quality is bounded by PyMuPDF's text extraction. Scanned PDFs (image-only, no embedded text layer) **cannot be redacted** by this tool — they need OCR first. The app will report "brak wzorców" (no patterns) for such files.

## Limitations

- Image-only / scanned PDFs are not supported (no OCR)
- Custom phrases use case-insensitive literal matching (no regex from UI)
- Currently macOS only (Tauri supports Windows/Linux but build scripts are not provided)
- Not code-signed (Gatekeeper warning on first launch)

## Tech stack

- **Tauri 2** — desktop shell
- **Rust** — backend (process management, event streaming)
- **Vanilla HTML/CSS/JS** — frontend (no framework)
- **Python 3 + PyMuPDF** — redaction engine
- **Regex** for Polish patterns (PESEL with proper month/day validation)

## License

MIT — see [LICENSE](LICENSE).

## Author

Stanisław Szwarc — [szwarcphysio.pl](https://szwarcphysio.pl)
