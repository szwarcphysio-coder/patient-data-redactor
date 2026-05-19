# Patient Data Redactor

Local macOS app for redacting sensitive patient data from **PDFs, images and DICOM medical files**. Fully offline. No data leaves your machine.

Built for physiotherapy practice, but works on any document containing Polish personal data.

## What it does

Three pipelines, one app, one folder pick. Output goes to a `redacted/` subfolder next to your originals.

### 1. PDFs — automatic, deterministic + smart heuristics

Scans every `.pdf` and produces `redacted/<name>_redacted.pdf` with sensitive content **physically removed** from the PDF content stream (not just covered with a black box).

Built-in deterministic patterns:

- **PESEL** (Polish national ID)
- **NIP** (tax ID)
- **Polish phone numbers** (`+48` optional)
- **Email addresses**
- **Polish postal codes** (`XX-XXX`)
- **Addresses** with street prefix (`ul. Polna 12`, `al. Niepodległości 100/3`)

Three-phase smart detection for harder targets:

- **Phase A — inline regex**: name after a keyword in one line (`Pacjent: Jan Kowalski`, `Imię i nazwisko: Anna Nowak`); date of birth with keyword (`ur. 1985-01-15`, `Data urodzenia: 19/12/1995`). Clinical dates (`Data badania:`, `Wykonano:`, `Wystawiono:`) are **not** matched — they're preserved.
- **Phase B — layout-aware**: for tabular forms (Medicover, NFZ, lab results) where labels and values sit in separate columns. Uses word coordinates from PyMuPDF, then greedy assignment label↔value with Manhattan distance. Other date labels ("Data wydruku", "Data pobrania") globally compete so the date of birth gets matched to its own label.
- **Phase C — standalone surname in header**: top of page (y < 150 pt), Polish strong surname suffix (`-ski`, `-cki`, `-wski`, `-wicz`, `-szczak`, `-szewski`, `-ński`), paired with a first-name candidate in the same line. Catches "Moszczyński Cezary" as a document title without any label.

False-positive guards:

- Surname candidates **must** have a Polish suffix from the strong list
- Min 4 chars
- Blacklist of ~60 medical lab terms (`Cholesterol`, `Lipidogram`, `HDL`, `BIOCHEMIA`, etc.), instytucji (`Medicover`, `CM`, `NFZ`) and top-30 Polish cities
- Permutation: when "A B" is detected, "B A" is also added (handles "Nazwisko Imię" vs "Imię Nazwisko")

Plus a free-form **Frazy** field for anything the heuristics miss (names without surname suffix, internal MRN, custom labels) — one phrase per line.

### 2. DICOM (RTG, MRI, CT, USG) — automatic metadata redaction

Recursively scans subfolders, detects DICOM files by magic bytes. For each file:

- Removes ~100 PHI tags following **DICOM PS3.15 Annex E Basic Confidentiality Profile**: PatientName, PatientID, BirthDate, Sex, Address, Telephone, all referring/performing/reading/operating physicians, institution, accession number, study/series comments, scheduled procedure info, etc.
- Strips private vendor tags
- **Remaps** StudyInstanceUID, SeriesInstanceUID, SOPInstanceUID and other identifying UIDs to fresh ones (consistent within the batch — files of the same series stay grouped in viewers). DICOM standard UIDs (SOPClassUID, TransferSyntaxUID) are preserved.

Output: `redacted/<original-subfolder>/<name>_redacted.dcm` — keeps directory structure, opens in any DICOM viewer.

> **Note:** "burned-in" PHI (text rendered into the pixel data, e.g. patient name overlaid on an X-ray) is **not** touched by the auto-pipeline. Those pixels need manual redaction — load the image into the editor (see below) if applicable.

### 3. Images (JPG, PNG, HEIC) — manual editor

Each image opens in a built-in editor:

- Drag the mouse to draw black rectangles over any area
- Rotate 90° left/right (⌘[ / ⌘])
- Undo last rectangle (⌘Z)
- Save and move to next image (⌘↵)
- Skip (Esc)
- Next image is pre-fetched in the background while you work on the current one

Output: `redacted/<name>_redacted.<ext>`. HEIC inputs save as PNG (browser engines can't encode HEIC).

## Modes

- **Preview** (default, checkbox) — scans PDFs and reports matches without writing any file. DICOM and image steps are skipped.
- **Redact** (uncheck preview) — runs all three pipelines and writes output to `redacted/`.

## Requirements

- **macOS 11+** (Big Sur or newer)
- **Python 3.10+** with:
  - [PyMuPDF](https://pypi.org/project/pymupdf/) (`fitz`) — required for PDF redaction
  - [pydicom](https://pypi.org/project/pydicom/) — required for DICOM redaction (optional if you don't use DICOM)
- For building from source: **Rust** + **Node.js 18+** + **Tauri CLI**

The bundled `.app` invokes `python3` from common locations (`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`) and selects per pipeline:

- PDF — first Python that has `pymupdf`
- DICOM — first Python that has `pydicom`

If a module is missing, only that pipeline fails (with a clear error message); the others continue. Images do not require Python.

## Install (end user)

### 1. Install Python, PyMuPDF and pydicom

On macOS with [Homebrew](https://brew.sh/):

```bash
brew install python@3.14
/opt/homebrew/bin/pip3 install pymupdf pydicom
```

Verify:

```bash
/opt/homebrew/bin/python3 -c "import fitz, pydicom; print('PyMuPDF', fitz.__doc__[:20], 'pydicom', pydicom.__version__)"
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

# Python + PyMuPDF + pydicom
brew install python@3.14
/opt/homebrew/bin/pip3 install pymupdf pydicom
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
2. Click **Wybierz** and choose a folder. It can contain PDFs, DICOM files (also in subdirectories — typical CD-ROM rips work) and images side by side.
3. Optionally type custom phrases (one per line) in the **Dodatkowe frazy** field — used only for PDFs.
4. Keep **Tylko podgląd** checked first to see what PDF patterns would be matched without writing anything.
5. Click **Uruchom**.
6. Review the log. Uncheck preview and run again to actually process all files.
7. For each image, the editor opens — draw black rectangles, save, move to next.

All output lands in `<folder>/redacted/` and is skipped on subsequent runs — safe to re-run.

## How the redaction works

### PDF

The Python sidecar (`src-tauri/resources/redact_engine.py`) uses PyMuPDF's `add_redact_annot` + `apply_redactions`, which:

1. Locates the matched text in the PDF content stream
2. Wipes the text glyphs from the content stream itself (not just overlays a black rectangle)
3. Re-saves the PDF with `garbage=4, deflate=True` to clean up the object tree

This means **the redacted text is not recoverable** by selecting/copying or by inspecting the raw PDF — unlike "black rectangle on top" redactions that leave the text intact underneath.

Images inside PDFs are not touched (`PDF_REDACT_IMAGE_NONE`).

### DICOM

The Python sidecar (`src-tauri/resources/redact_dicom.py`) uses pydicom to:

1. Recursively scan the chosen folder for DICOM files (detected by `DICM` magic bytes at byte offset 128)
2. Delete ~100 PHI tags from DICOM PS3.15 Annex E Basic Confidentiality Profile, including nested sequences
3. Strip all private vendor tags via `remove_private_tags()`
4. Walk every UID (`VR == "UI"`) and remap non-standard UIDs to freshly generated ones — preserving consistency across files in the same batch
5. Save as `.dcm` with explicit VR, little endian

Standard DICOM UIDs (prefix `1.2.840.10008.`) such as SOPClassUID, TransferSyntaxUID are preserved — these are format identifiers, not patient identifiers.

### Image

Pure client-side HTML5 Canvas. The image is drawn at native resolution; rectangles are tracked in source-pixel coordinates regardless of how the canvas is displayed. On save, the canvas is exported to JPEG (for JPG sources) or PNG (for everything else) via `toBlob`, then transmitted as raw binary to a Rust command which writes the file.

## Architecture

```
┌────────────────────────┐
│   Tauri 2 WebView      │  HTML/CSS/JS + Canvas editor
│   (index.html, main.js)│
└───────────┬────────────┘
            │ invoke commands + listen events
            ▼
┌────────────────────────┐    ┌───────────────────────┐
│   Rust backend         │───▶│  PDF sidecar          │
│   (src-tauri/src       │    │  (redact_engine.py)   │
│   /lib.rs)             │    │  pymupdf · regex      │
│                        │    └───────────────────────┘
│   Spawns Python        │    ┌───────────────────────┐
│   sidecars per         │───▶│  DICOM sidecar        │
│   pipeline. Streams    │    │  (redact_dicom.py)    │
│   NDJSON events.       │    │  pydicom · PS3.15 E   │
│                        │    └───────────────────────┘
│   Handles image        │
│   load/save via        │
│   raw binary IPC.      │
└────────────────────────┘
```

The Python scripts each receive a JSON payload on stdin and emit NDJSON events on stdout. The Rust backend forwards them to the WebView via Tauri's event system (`redact://event`).

Image load uses Tauri's asset protocol (`convertFileSrc`) — files stream directly into the WebView without IPC overhead. Image save uses Tauri 2's raw binary IPC (`Uint8Array` at top-level) — no JSON serialization, suitable for multi-megabyte photos.

## Security and privacy

- **100% offline** — no network calls, no telemetry, no external services
- **No file uploads** — PDFs are processed locally
- **Content stream redaction** — text is physically removed, not visually covered
- **Open source** — audit the code yourself

The PDF redaction quality is bounded by PyMuPDF's text extraction. Scanned PDFs (image-only, no embedded text layer) **cannot be redacted** by the PDF pipeline — they need OCR first, or you can convert pages to images and use the manual editor.

For DICOM: only metadata is redacted automatically. **Burned-in PHI** (text overlaid on the pixel data — e.g. patient name on the corner of an X-ray) requires manual editing on a per-image basis and is not currently auto-detected by this tool.

## Limitations

- Image-only / scanned PDFs are not supported (no OCR)
- Burned-in PHI on DICOM images is not auto-detected
- Custom phrases use case-insensitive literal matching (no regex from UI)
- Currently macOS only (Tauri supports Windows/Linux but build scripts are not provided)
- Not code-signed (Gatekeeper warning on first launch)
- HEIC images save as PNG (browser engines can't encode HEIC)

## Tech stack

- **Tauri 2** — desktop shell
- **Rust** — backend (process management, event streaming, binary IPC)
- **Vanilla HTML/CSS/JS + Canvas** — frontend, no framework
- **Python 3 + PyMuPDF** — PDF redaction engine
- **Python 3 + pydicom** — DICOM redaction engine
- **Regex** for Polish patterns (PESEL with proper month/day validation)

## License

MIT — see [LICENSE](LICENSE).

## Author

Stanisław Szwarc — [szwarcphysio.pl](https://szwarcphysio.pl)
