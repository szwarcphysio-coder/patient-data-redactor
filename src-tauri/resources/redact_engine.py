#!/usr/bin/env python3
import json
import re
import sys
from pathlib import Path

import fitz

PATTERNS = {
    "PESEL": r"(?<!\d)\d{2}(?:0[1-9]|1[0-2]|2[1-9]|3[0-2])(?:0[1-9]|[12]\d|3[01])\d{5}(?!\d)",
    "NIP": r"(?<!\d)\d{3}[- ]?\d{3}[- ]?\d{2}[- ]?\d{2}(?!\d)",
    "telefon": r"(?<!\d)(\+48[\s-]?)?\d{3}[\s-]?\d{3}[\s-]?\d{3}(?!\d)",
    "email": r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
    "kod_pocztowy": r"(?<!\d)\d{2}-\d{3}(?!\d)",
}

# === Heurystyki kontekstowe (smart detection per dokument) ===================

POLISH_UPPER = r"A-ZŁŚŻŹĆŃĘĄÓ"
POLISH_LOWER = r"a-złśżźćńęąó"
NAME_TOKEN = rf"[{POLISH_UPPER}][{POLISH_LOWER}{POLISH_UPPER}]+(?:-[{POLISH_UPPER}][{POLISH_LOWER}{POLISH_UPPER}]+)?"

# Imię + nazwisko PO słowach kluczowych (etykiety formularzy medycznych).
# Łapiemy 2-4 słowne kombinacje (drugie imię, podwójne nazwisko).
SMART_PATTERN_NAME = re.compile(
    rf"(?:(?i:Pacjent(?:ka|t)?|Imi[ęe](?:\s+i\s+nazwisko)?|Nazwisko(?:\s+i\s+imi[ęe])?|"
    rf"Wystawiono\s+dla|Dane\s+pacjenta|Skierowano|Dotyczy))[:.\s]+"
    rf"({NAME_TOKEN}(?:[ \t]+{NAME_TOKEN}){{1,2}})"
)

# Data urodzenia — tylko Z keyword przed (bez kontekstu nie ruszamy daty,
# bo to może być data badania/wykonania).
# Capture cały match (Z keyword) — zamazujemy całość, datę badania bez keyword
# search_for nie znajdzie.
SMART_PATTERN_DOB = re.compile(
    r"(?:ur\.|urodzon[ay](?:\s+w\s+dniu)?|data\s+urodzenia|DOB|Born|d\.u\.|"
    r"dzień\s+urodzenia)[:.\s]+"
    r"(?:\d{1,2}[./\-\s]\d{1,2}[./\-\s]\d{2,4}|\d{4}[./\-\s]\d{1,2}[./\-\s]\d{1,2})",
    re.IGNORECASE,
)

# Wzorce do detekcji adresów (PL).
SMART_PATTERN_ADDRESS_PREFIX = re.compile(
    r"\b(?:ul\.|al\.|pl\.|os\.|ulica|aleja|alei|plac|osiedle|rondo)\s+"
    rf"{NAME_TOKEN}(?:[ \t]+{NAME_TOKEN}){{0,3}}"
    r"[\s,]+\d+[A-Za-z]?(?:[\s/-]+\d+[A-Za-z]?)?(?:[\s,]+m\.?[\s]*\d+)?",
    re.IGNORECASE,
)
# Pattern dla samego kodu pocztowego + miasta — przydatny standalone match
SMART_PATTERN_ZIP_CITY = re.compile(
    rf"\d{{2}}-\d{{3}}\s+{NAME_TOKEN}(?:[ \t]+{NAME_TOKEN}){{0,2}}"
)

# Słowa-etykiety w PDFach kolumnowych (np. wyniki badań Medicover, NFZ)
# Mapowanie keyword (lower, bez `:`) → typ wartości którą szukamy obok
LAYOUT_LABELS_DOB = {"urodzenia", "ur", "dob", "born"}
LAYOUT_LABELS_NAME = {"pacjent", "pacjenta", "pacjentka", "karty", "nazwisko", "imię"}
LAYOUT_LABELS_ADDR = {"adres", "zamieszkania", "zamieszkały", "zamieszkała", "zam"}
# Inne etykiety dat — używane do walidacji (DOB nie powinien być przypisany do "wydruku")
LAYOUT_LABELS_OTHER_DATES = {
    "wydruku", "pobrania", "rejestracji", "wizyty", "badania",
    "wystawienia", "wykonania", "wyniku", "przyjęcia", "wypisu", "wystawiono",
}
DATE_TOKEN_RE = re.compile(
    r"^\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}$|^\d{4}[./\-]\d{1,2}[./\-]\d{1,2}$"
)


def emit(event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def build_regex(extra_phrases):
    compiled = [(name, re.compile(pat, re.IGNORECASE)) for name, pat in PATTERNS.items()]
    for phrase in extra_phrases:
        phrase = phrase.strip()
        if phrase:
            compiled.append(("custom", re.compile(re.escape(phrase), re.IGNORECASE)))
    return compiled


def _word_center(w):
    return ((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)


def _distance(label_w, candidate_w):
    """Manhattan distance z biasem: kandydat w prawo lub w dół jest preferowany."""
    lx_end = label_w[2]
    ly_mid = (label_w[1] + label_w[3]) / 2
    cx_start = candidate_w[0]
    cy_mid = (candidate_w[1] + candidate_w[3]) / 2
    # Penalty jeśli kandydat jest powyżej etykiety (nieprawidłowy układ formularza)
    if cy_mid < ly_mid - 5:
        return float("inf")
    dx = max(0, cx_start - lx_end)  # tylko poziome odsunięcie w prawo liczy się dodatnio
    dy = abs(cy_mid - ly_mid)
    return dx + dy * 1.5  # waga y nieco większa — preferuj tę samą "linię" tabeli


def _normalize_label_word(word_text):
    return word_text.lower().rstrip(":,.;")


def _greedy_assign(labels, candidates):
    """Greedy assignment: każda etykieta dostaje najbliższego (unikalnego) kandydata.
    labels: lista wordów-etykiet; candidates: lista wordów-wartości.
    Returns: dict label_idx -> candidate_idx."""
    pairs = []
    for li, lw in enumerate(labels):
        for ci, cw in enumerate(candidates):
            d = _distance(lw, cw)
            if d == float("inf"):
                continue
            pairs.append((d, li, ci))
    pairs.sort()
    used_lbls, used_cands = set(), set()
    assignment = {}
    for d, li, ci in pairs:
        if li in used_lbls or ci in used_cands:
            continue
        used_lbls.add(li)
        used_cands.add(ci)
        assignment[li] = ci
    return assignment


def smart_scan_layout(page):
    """Layout-aware scan: dopasowuje etykiety do wartości po koordynatach.
    Obsługuje formularze z layoutem kolumnowym (Medicover, CM, NFZ itp.)."""
    words = page.get_text("words")
    if not words:
        return []
    extra = []

    # === DOB: dopasuj słowa-etykiety dat do dat-tokenów ===
    date_label_words = []  # (word, label_type) — gdzie label_type w {'dob', 'other'}
    for w in words:
        norm = _normalize_label_word(w[4])
        if norm in LAYOUT_LABELS_DOB:
            date_label_words.append((w, "dob"))
        elif norm in LAYOUT_LABELS_OTHER_DATES:
            date_label_words.append((w, "other"))

    date_value_words = [w for w in words if DATE_TOKEN_RE.match(w[4])]

    if date_label_words and date_value_words:
        # Globalny greedy assignment — wszystkie typy etykiet razem (DOB + inne daty).
        # Dzięki temu data wydruku, data pobrania, etc. "konsumują" swoje wartości
        # i nie konkurują z DOB o tę samą datę.
        labels_only = [lw for lw, _ in date_label_words]
        assignment = _greedy_assign(labels_only, date_value_words)
        for li, ci in assignment.items():
            lw, label_type = date_label_words[li]
            if label_type != "dob":
                continue
            date_str = date_value_words[ci][4]
            extra.append(("data_urodzenia", re.compile(re.escape(date_str))))

    # === Nazwisko: szukaj wartości obok etykiet "Pacjent", "Numer karty", "Imię" itd. ===
    name_label_words = [w for w in words if _normalize_label_word(w[4]) in LAYOUT_LABELS_NAME]
    if name_label_words:
        # Kandydaci: sekwencje 2-3 słów spełniające NAME_TOKEN; bierzemy "starter" — pierwsze słowo
        # tokenu, potem rozszerzamy. Najpierw zbuduj listę "name starts" jako słowo początku frazy.
        name_token_re = re.compile(rf"^{NAME_TOKEN}$")
        # Filter words to those matching name token (and exclude common section headers)
        section_blacklist = {
            # nagłówki sekcji formularzy medycznych
            "DATA", "WIEK", "STRONA", "BADANIE", "WYNIK", "JEDNOSTKI", "WARTOŚCI",
            "REFERENCYJNE", "KOMENTARZ", "MATERIAŁ", "Surowica",
            "Data", "Strona", "Wynik", "Numer", "Wiek", "Płeć", "PESEL",
            "BIOCHEMIA", "MORFOLOGIA", "HEMATOLOGIA", "IMMUNOLOGIA", "ENDOKRYNOLOGIA",
            "Imię", "Nazwisko", "Adres", "Pacjent",
            # nazwy badań laboratoryjnych
            "Cholesterol", "HDL", "LDL", "VLDL", "Trójglicerydy", "Lipidogram",
            "Glukoza", "Mocznik", "Kreatynina", "Bilirubina", "Białko",
            "ALT", "AST", "GGTP", "ALP", "LDH", "CK", "CRP", "OB", "TSH", "FT3", "FT4",
            "PSA", "CEA", "AFP", "hCG", "Witamina", "Żelazo", "Wapń", "Magnez",
            "Sód", "Potas", "Chlorki", "Hemoglobina", "Erytrocyty", "Leukocyty",
            "Płytki", "Hematokryt", "MCV", "MCH", "MCHC", "RDW", "PCT", "MPV", "PDW",
            # instytucje, marki, skróty
            "CM", "NZOZ", "SPZOZ", "PZU", "NFZ", "WHO", "Medicover", "LUX",
            "Med", "Centrum", "Szpital", "Klinika", "Przychodnia", "Laboratorium",
            # popularne miasta PL (top 30)
            "Warszawa", "Kraków", "Łódź", "Wrocław", "Poznań", "Gdańsk", "Szczecin",
            "Bydgoszcz", "Lublin", "Białystok", "Katowice", "Gdynia", "Częstochowa",
            "Radom", "Toruń", "Sosnowiec", "Rzeszów", "Kielce", "Gliwice", "Olsztyn",
            "Zabrze", "Bielsko", "Bytom", "Ruda", "Tychy", "Opole", "Elbląg",
            "Łódzkie", "Mazowieckie", "Śląskie", "Małopolskie", "Wielkopolskie",
            # częste słowa "nie-nazwiska" w PDFach medycznych
            "Wartości", "Cel", "Stężenie", "Stężeń", "Zakres", "Norma",
        }
        # Polskie nazwiska zwykle mają charakterystyczne końcówki (mocne sito)
        polish_surname_suffix = re.compile(
            r"(?:ski|cki|wski|wicz|cz|szczak|szewski|szewska|sska|cka|ska|"
            r"ak|ek|ko|yk|nyk|uk|enko|uk|ich|ny|na|aty|ata)$",
            re.IGNORECASE,
        )
        name_candidates = []
        word_list = words
        for i, w in enumerate(word_list):
            if w[4] in section_blacklist:
                continue
            if not name_token_re.match(w[4]):
                continue
            # Zbuduj sekwencję 1-3 słów (po y w okolicy)
            seq = [w]
            y_w = (w[1] + w[3]) / 2
            for j in range(i + 1, min(i + 4, len(word_list))):
                nw = word_list[j]
                y_nw = (nw[1] + nw[3]) / 2
                if abs(y_nw - y_w) > 5:
                    break
                if not name_token_re.match(nw[4]):
                    break
                if nw[4] in section_blacklist:
                    break
                seq.append(nw)
            if len(seq) >= 2:
                text = " ".join(s[4] for s in seq)
                tokens = text.split()
                # Walidacja: co najmniej jedno słowo musi pasować do polskiego
                # nazwiska (suffix), inaczej to nie kandydat na nazwisko
                if not any(polish_surname_suffix.search(t) for t in tokens):
                    continue
                # Walidacja: brak słowa w section_blacklist (już sprawdzone wyżej
                # dla pierwszego słowa; sprawdź pozostałe)
                if any(t in section_blacklist for t in tokens):
                    continue
                # Walidacja: minimum 4-znakowe długie słowo
                if max(len(t) for t in tokens) < 4:
                    continue
                x0 = min(s[0] for s in seq)
                y0 = min(s[1] for s in seq)
                x1 = max(s[2] for s in seq)
                y1 = max(s[3] for s in seq)
                name_candidates.append((x0, y0, x1, y1, text, w[5] if len(w) > 5 else 0))

        if name_candidates:
            assignment = _greedy_assign(name_label_words, name_candidates)
            for li, ci in assignment.items():
                # Threshold: jeśli odległość zbyt duża, nie ufaj — skip
                lw = name_label_words[li]
                cw = name_candidates[ci]
                if _distance(lw, cw) > 350:
                    continue
                name_str = cw[4]
                extra.append(("imie_nazwisko", re.compile(re.escape(name_str), re.IGNORECASE)))
                # Permutacja: jeśli "A B" wykryte, dodaj też "B A"
                tokens = name_str.split()
                if len(tokens) == 2:
                    swapped = f"{tokens[1]} {tokens[0]}"
                    extra.append(("imie_nazwisko", re.compile(re.escape(swapped), re.IGNORECASE)))
                elif len(tokens) == 3:
                    swapped = f"{tokens[2]} {tokens[1]} {tokens[0]}"
                    extra.append(("imie_nazwisko", re.compile(re.escape(swapped), re.IGNORECASE)))

    # === Faza C: standalone surname detection w nagłówku strony ===
    # Wykrywa nazwiska BEZ keyword przed (np. tytuł dokumentu Medicover top-of-page).
    # Wymaga MOCNEJ końcówki polskiej + pozycji w nagłówku + sąsiada-imienia w tej samej linii.
    STRONG_SUFFIX = re.compile(
        r"(?:ski|cki|wski|wicz|szczak|szewski|szewska|sska|cka|ńska|ński|nski|cz)$",
        re.IGNORECASE,
    )
    page_height = page.rect.height
    header_y_limit = min(150, page_height * 0.2)
    HEADER_BLACKLIST_INSTITUTIONS = {
        "Medicover", "Łódzki", "Mazowiecki", "Śląski", "Wielkopolski", "Pomorski",
        "Sądecki", "Tarnowski", "Bielski", "Częstochowski",
    }
    firstname_re = re.compile(r"^[A-ZŁŚŻŹĆŃĘĄÓ][a-złśżźćńęąó]{2,9}$")
    section_blacklist_local = {
        "Lekarz", "Pacjent", "Jednostka", "Data", "Strona", "Wynik", "Numer",
        "Wiek", "Płeć", "PESEL", "Imię", "Nazwisko", "Adres", "Centrum",
        "Wydruk", "Wartości", "Miejsce", "Material", "Materiał",
    }
    for w in words:
        if w[1] > header_y_limit:
            continue
        word_text = w[4]
        if len(word_text) < 6:
            continue
        if not STRONG_SUFFIX.search(word_text):
            continue
        if word_text in HEADER_BLACKLIST_INSTITUTIONS:
            continue
        if word_text in section_blacklist_local:
            continue
        # Znajdź sąsiada-imienia po prawej w tej samej linii
        y_w = (w[1] + w[3]) / 2
        x_end = w[2]
        partner = None
        for o in words:
            if o is w:
                continue
            o_y = (o[1] + o[3]) / 2
            if abs(o_y - y_w) > 5:
                continue
            if o[0] < x_end:
                continue
            if o[0] - x_end > 60:
                continue
            if firstname_re.match(o[4]) and o[4] not in section_blacklist_local:
                partner = o
                break
        if partner:
            pair = f"{w[4]} {partner[4]}"
            extra.append(("imie_nazwisko", re.compile(re.escape(pair), re.IGNORECASE)))
            swapped = f"{partner[4]} {w[4]}"
            extra.append(("imie_nazwisko", re.compile(re.escape(swapped), re.IGNORECASE)))

    # === Adres: regex na całym tekście (adresy zwykle są w jednej linii) ===
    full_text = page.get_text()
    for m in SMART_PATTERN_ADDRESS_PREFIX.finditer(full_text):
        addr = m.group(0).strip()
        extra.append(("adres", re.compile(re.escape(addr), re.IGNORECASE)))
    for m in SMART_PATTERN_ZIP_CITY.finditer(full_text):
        loc = m.group(0).strip()
        extra.append(("adres", re.compile(re.escape(loc), re.IGNORECASE)))

    return extra


def smart_scan(doc):
    """Wykryj imię+nazwisko, datę urodzenia, adres przez kombinację:
    A) regex kontekstowy (flat text — keyword + wartość w jednej linii)
    B) layout-aware przez koordynaty (formularze kolumnowe)
    """
    extra = []
    seen_keys = set()  # dedupe by (label_type, normalized_value)

    def add(label, pattern_obj, value_str):
        key = (label, value_str.lower())
        if key in seen_keys:
            return
        seen_keys.add(key)
        extra.append((label, pattern_obj))

    # Faza A: flat-text regex per page
    blacklist_first = {"Wywiad", "Badanie", "Plan", "Diagnoza", "Rozpoznanie",
                       "Zalecenia", "Opis", "Wniosek", "Wynik", "Data",
                       "Strona", "Numer", "Cel", "Powód"}
    for page in doc:
        text = page.get_text()
        for m in SMART_PATTERN_NAME.finditer(text):
            name = m.group(1).strip()
            if name.split()[0] in blacklist_first:
                continue
            add("imie_nazwisko", re.compile(re.escape(name), re.IGNORECASE), name)
        for m in SMART_PATTERN_DOB.finditer(text):
            phrase = m.group(0).strip()
            add("data_urodzenia", re.compile(re.escape(phrase), re.IGNORECASE), phrase)

    # Faza B: layout-aware per page
    for page in doc:
        for label, pat in smart_scan_layout(page):
            add(label, pat, pat.pattern)

    return extra


def redact_pdf(src, dst, patterns, preview):
    doc = fitz.open(str(src))
    hits = {}

    # Faza 1: smart scan całego dokumentu — kontekstowe heurystyki dla imion i dat urodzenia
    extra_patterns = smart_scan(doc)
    all_patterns = list(patterns) + extra_patterns

    # Faza 2: główna pętla redakcji
    for page in doc:
        full_text = page.get_text()
        for name, pattern in all_patterns:
            for m in pattern.finditer(full_text):
                matched = m.group()
                areas = page.search_for(matched, quads=False)
                for rect in areas:
                    hits.setdefault(name, []).append(matched)
                    if not preview:
                        page.add_redact_annot(rect, fill=(0, 0, 0))
        if not preview:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
    if not preview:
        doc.save(str(dst), garbage=4, deflate=True)
    doc.close()
    return hits


def main():
    payload = json.loads(sys.stdin.read())
    folder = Path(payload["folder"])
    phrases = payload.get("phrases", [])
    preview = bool(payload.get("preview", True))

    if not folder.is_dir():
        emit({"type": "error", "message": f"Nie ma takiego folderu: {folder}"})
        return

    patterns = build_regex(phrases)
    files = sorted(folder.glob("*.pdf"))
    files = [f for f in files if not f.stem.endswith("_redacted")]

    emit({"type": "start", "mode": "preview" if preview else "redact", "count": len(files)})

    if not files:
        emit({"type": "done"})
        return

    redacted_dir = folder / "redacted"
    if not preview:
        redacted_dir.mkdir(exist_ok=True)

    for src in files:
        dst = redacted_dir / f"{src.stem}_redacted.pdf"
        try:
            hits = redact_pdf(src, dst, patterns, preview)
            summary = {cat: {"count": len(vals), "samples": list(dict.fromkeys(vals))[:3]}
                       for cat, vals in hits.items()}
            emit({
                "type": "file",
                "name": src.name,
                "hits": summary,
                "output": dst.name if not preview else None,
            })
        except Exception as e:
            emit({"type": "file_error", "name": src.name, "error": str(e)})

    emit({"type": "done"})


if __name__ == "__main__":
    main()
