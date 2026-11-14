"""Font resolution, embedded font extraction, glyph coverage checks, and system fallback."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from fontTools.ttLib import TTFont

from ..settings import cache_dir
from .text_style import TextStyle

_SUBSET_RE = re.compile(r"^[A-Z]{6}\+")
_STYLE_SUFFIX_RE = re.compile(
    r"[\s,\-_]*(?:bolditalic|boldoblique|bold|italic|oblique|regular|roman|medium|light|psmt|mt|ps)$",
    re.IGNORECASE,
)
_FC_LIST_CACHE: list[tuple[str, list[str], str]] | None = None


@dataclass
class ResolvedFont:
    """Resolved font file and metadata for editing or writing text."""

    fontfile: str | None
    fontname: str
    display_name: str
    bold: bool
    italic: bool
    mono: bool
    serif: bool
    embedded: bool
    missing_glyphs: bool


def strip_subset_prefix(name: str) -> str:
    """Strip a 6-letter uppercase PDF subset prefix such as 'ABCDEF+' from a font name."""
    return _SUBSET_RE.sub("", name.strip())


def _normalize_family(name: str) -> str:
    """Normalize a PDF font name into a clean family string for matching."""
    cleaned = strip_subset_prefix(name)
    cleaned = cleaned.replace("_", " ").replace("-", " ")
    cleaned = _STYLE_SUFFIX_RE.sub("", cleaned).strip()
    return cleaned or strip_subset_prefix(name)


def _candidate_families(family: str) -> list[str]:
    """Return ordered candidate family names derived from a PDF font name."""
    raw = strip_subset_prefix(family).strip()
    norm = _normalize_family(raw)
    spaced = raw.replace("-", " ").replace("_", " ").strip()
    aliases: dict[str, list[str]] = {
        "helvetica": ["Helvetica", "Arial", "Liberation Sans", "Noto Sans", "DejaVu Sans"],
        "arial": ["Arial", "Liberation Sans", "Noto Sans", "DejaVu Sans"],
        "times": ["Times New Roman", "Liberation Serif", "Noto Serif", "DejaVu Serif"],
        "times new roman": ["Times New Roman", "Liberation Serif", "Noto Serif", "DejaVu Serif"],
        " timesnewroman": ["Times New Roman", "Liberation Serif", "Noto Serif", "DejaVu Serif"],
        "courier": ["Courier New", "Liberation Mono", "Noto Sans Mono", "DejaVu Sans Mono"],
        "courier new": ["Courier New", "Liberation Mono", "Noto Sans Mono", "DejaVu Sans Mono"],
    }
    out: list[str] = []
    for item in (raw, spaced, norm):
        if item and item not in out:
            out.append(item)
    low = norm.lower()
    for alias in aliases.get(low, []):
        if alias not in out:
            out.append(alias)
    return out


def font_supports(fontfile: str, text: str) -> bool:
    """Return True if fontfile has a valid cmap covering all printable characters in text."""
    path = Path(fontfile)
    if not path.is_file():
        return False

    try:
        with TTFont(str(path), fontNumber=0, lazy=True) as tt:
            if "cmap" not in tt:
                return False
            codepoints: set[int] = set()
            best = tt.getBestCmap()
            if best:
                for cp, glyph_name in best.items():
                    if glyph_name and glyph_name != ".notdef":
                        codepoints.add(int(cp))
            for table in tt["cmap"].tables:
                cmap_dict = getattr(table, "cmap", None)
                if cmap_dict:
                    for cp, glyph_name in cmap_dict.items():
                        if glyph_name and glyph_name != ".notdef":
                            codepoints.add(int(cp))
            if not codepoints:
                return False
            for ch in text:
                if ch in ("\n", "\r", "\t"):
                    continue
                if ord(ch) not in codepoints:
                    return False
            return True
    except Exception:
        return False


def _bundled_fonts_dir() -> Path:
    """Return the package assets/fonts directory."""
    return Path(__file__).resolve().parent.parent / "assets" / "fonts"


def _search_bundled_and_user_fonts(family: str) -> str | None:
    """Search bundled assets/fonts and ~/.local/share/fonts for a matching family."""
    candidates = [c.lower().replace(" ", "").replace("-", "") for c in _candidate_families(family)]
    search_dirs = [
        _bundled_fonts_dir(),
        Path.home() / ".local" / "share" / "fonts",
    ]
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.ttf")):
            stem_norm = _normalize_family(path.stem).lower().replace(" ", "").replace("-", "")
            full_norm = path.stem.lower().replace(" ", "").replace("-", "")
            if any(cand and (cand == stem_norm or cand == full_norm or cand in full_norm) for cand in candidates):
                return str(path)
    return None


def _load_fc_list() -> list[tuple[str, list[str], str]]:
    """Load and cache installed system fonts from fc-list."""
    global _FC_LIST_CACHE
    if _FC_LIST_CACHE is not None:
        return _FC_LIST_CACHE

    entries: list[tuple[str, list[str], str]] = []
    try:
        proc = subprocess.run(
            ["fc-list", "--format=%{file}|%{family}|%{style}\\n"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        for line in proc.stdout.splitlines():
            parts = line.strip().split("|")
            if len(parts) < 2:
                continue
            filepath = parts[0].strip()
            if not filepath or not filepath.lower().endswith((".ttf", ".otf", ".ttc")):
                continue
            families = [f.strip().lower() for f in parts[1].split(",") if f.strip()]
            style = parts[2].strip().lower() if len(parts) >= 3 else ""
            if os.path.isfile(filepath):
                entries.append((filepath, families, style))
    except Exception:
        pass

    _FC_LIST_CACHE = entries
    return entries


def _fc_match(pattern: str) -> tuple[str | None, str]:
    """Run fc-match on a fontconfig pattern and return (filepath, matched_family)."""
    try:
        proc = subprocess.run(
            ["fc-match", "--format=%{file}|%{family}\\n", pattern],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        line = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
        if "|" in line:
            filepath, fam = line.split("|", 1)
            filepath = filepath.strip()
            fam = fam.split(",")[0].strip()
            if filepath and os.path.isfile(filepath):
                return filepath, fam
    except Exception:
        pass
    return None, ""


def find_system_font(family: str, bold: bool, italic: bool) -> str | None:
    """Search bundled and system fonts via fc-list / fc-match for the given family and style."""
    if not family or not family.strip():
        return None

    bundled = _search_bundled_and_user_fonts(family)
    if bundled is not None:
        return bundled

    candidates = _candidate_families(family)
    cand_Low = [c.lower() for c in candidates if c]
    cand_compact = [c.replace(" ", "").replace("-", "") for c in cand_Low]

    # 1. Exact or prefix family match in fc-list, scored by bold/italic style match.
    best_path: str | None = None
    best_score = -1
    for filepath, fams, style in _load_fc_list():
        fam_matched = False
        exact = False
        for f in fams:
            f_comp = f.replace(" ", "").replace("-", "")
            if f in cand_Low or f_comp in cand_compact:
                fam_matched = True
                exact = True
                break
            if any(f.startswith(c) or c.startswith(f) for c in cand_Low if len(c) >= 4):
                fam_matched = True
        if not fam_matched:
            continue

        score = 10 if exact else 5
        has_bold = any(k in style for k in ("bold", "heavy", "black", "semibold", "demibold"))
        has_italic = any(k in style for k in ("italic", "oblique", "slant"))
        has_regular = any(k in style for k in ("regular", "roman", "book", "normal"))
        if bold == has_bold:
            score += 4
        if italic == has_italic:
            score += 4
        if not bold and not italic and has_regular:
            score += 2
        if filepath.lower().endswith(".ttf"):
            score += 1

        if score > best_score:
            best_score = score
            best_path = filepath

    if best_path is not None:
        return best_path

    # 2. Try fc-match with "Family:weight=:slant=" and verify family similarity or generic request.
    weight = "bold" if bold else "regular"
    slant = "italic" if italic else "roman"
    generic_names = {"sans", "sans-serif", "serif", "monospace", "mono", "system-ui"}
    for cand in candidates:
        pattern = f"{cand}:weight={weight}:slant={slant}"
        matched_file, matched_fam = _fc_match(pattern)
        if not matched_file:
            continue
        if cand.lower() in generic_names:
            return matched_file
        m_comp = matched_fam.lower().replace(" ", "").replace("-", "")
        c_comp = cand.lower().replace(" ", "").replace("-", "")
        if m_comp and c_comp and (m_comp == c_comp or m_comp in c_comp or c_comp in m_comp):
            return matched_file

    return None


def _extract_embedded_font(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    target_font: str,
) -> tuple[str | None, str, bool]:
    """Find and extract the embedded font matching target_font into ~/.cache/inkpdf/fonts."""
    try:
        page_fonts = page.get_fonts(full=True)
    except Exception:
        page_fonts = []

    target_stripped = strip_subset_prefix(target_font).strip()
    target_norm = _normalize_family(target_stripped).lower().replace(" ", "")
    target_raw_low = target_stripped.lower().replace("-", " ").replace("_", " ")

    matched_xref: int | None = None
    matched_base = target_stripped

    for entry in page_fonts:
        if len(entry) < 5:
            continue
        xref = int(entry[0])
        if xref <= 0:
            continue
        basefont = str(entry[3] or "")
        refname = str(entry[4] or "")
        stripped_base = strip_subset_prefix(basefont).strip()
        base_low = stripped_base.lower().replace("-", " ").replace("_", " ")
        base_norm = _normalize_family(stripped_base).lower().replace(" ", "")

        if (
            basefont == target_font
            or stripped_base == target_stripped
            or refname == target_font
            or base_low == target_raw_low
            or (base_norm and base_norm == target_norm)
            or (target_raw_low and (base_low.startswith(target_raw_low) or target_raw_low.startswith(base_low)))
        ):
            matched_xref = xref
            matched_base = stripped_base or target_stripped
            break

    if matched_xref is None:
        return None, target_stripped, False

    try:
        extracted = doc.extract_font(matched_xref)
    except Exception:
        return None, matched_base, False

    if not extracted or len(extracted) < 4:
        return None, matched_base, False

    _bname, ext, _subtype, content = extracted[:4]
    if not content or not isinstance(content, (bytes, bytearray)):
        return None, matched_base, False

    ext_clean = str(ext or "ttf").lstrip(".").lower()
    if ext_clean not in {"ttf", "otf", "ttc", "cff", "pfb", "pfa"}:
        ext_clean = "ttf"

    fonts_cache = cache_dir() / "fonts"
    fonts_cache.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", matched_base or "embedded_font").strip("_") or "font"
    digest = hashlib.sha1(bytes(content)).hexdigest()[:12]
    out_path = fonts_cache / f"{safe_stem}-{digest}.{ext_clean}"
    if not out_path.exists():
        out_path.write_bytes(bytes(content))

    return str(out_path), matched_base, True


def _fallback_font_chain(
    bold: bool,
    italic: bool,
    mono: bool,
    serif: bool,
) -> tuple[str | None, str]:
    """Return a fallback (fontfile, display_name) matching the style flags."""
    if mono:
        families = ["Noto Sans Mono", "DejaVu Sans Mono", "Liberation Mono", "JetBrainsMono Nerd Font Mono", "monospace"]
    elif serif:
        families = ["Noto Serif", "DejaVu Serif", "Liberation Serif", "serif"]
    else:
        families = ["Noto Sans", "DejaVu Sans", "Liberation Sans", "Roboto", "sans-serif"]

    for fam in families:
        path = find_system_font(fam, bold=bold, italic=italic)
        if path is not None:
            return path, fam

    weight = "bold" if bold else "regular"
    slant = "italic" if italic else "roman"
    generic = "monospace" if mono else ("serif" if serif else "sans-serif")
    matched_file, matched_fam = _fc_match(f"{generic}:weight={weight}:slant={slant}")
    if matched_file:
        return matched_file, matched_fam or generic

    bundled = _bundled_fonts_dir() / "Kalam-Regular.ttf"
    if bundled.is_file():
        return str(bundled), "Kalam"

    return None, "Helvetica"


def resolve_style_font(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    style: TextStyle,
) -> ResolvedFont:
    """Resolve the best usable font file for editing a span with the given TextStyle."""
    clean_name = strip_subset_prefix(style.font) or "Helvetica"
    display_family = _normalize_family(clean_name)

    # 1. Try extracting the embedded font from the PDF page.
    extracted_path, matched_base, was_embedded = _extract_embedded_font(doc, page, style.font)
    if extracted_path is not None and font_supports(extracted_path, style.text):
        return ResolvedFont(
            fontfile=extracted_path,
            fontname=matched_base or clean_name,
            display_name=display_family,
            bold=style.bold,
            italic=style.italic,
            mono=style.mono,
            serif=style.serif,
            embedded=True,
            missing_glyphs=False,
        )

    missing_glyphs = was_embedded

    # 2. Search bundled and system fonts for the same family.
    sys_font = find_system_font(clean_name, bold=style.bold, italic=style.italic)
    if sys_font is None and display_family != clean_name:
        sys_font = find_system_font(display_family, bold=style.bold, italic=style.italic)

    if sys_font is not None:
        supports = font_supports(sys_font, style.text)
        return ResolvedFont(
            fontfile=sys_font,
            fontname=clean_name,
            display_name=display_family,
            bold=style.bold,
            italic=style.italic,
            mono=style.mono,
            serif=style.serif,
            embedded=was_embedded,
            missing_glyphs=missing_glyphs or (not supports),
        )

    # 3. Fallback chain by bold/italic/mono/serif flags, then bundled fonts.
    fb_file, fb_name = _fallback_font_chain(
        bold=style.bold,
        italic=style.italic,
        mono=style.mono,
        serif=style.serif,
    )
    return ResolvedFont(
        fontfile=fb_file or extracted_path,
        fontname=fb_name,
        display_name=fb_name,
        bold=style.bold,
        italic=style.italic,
        mono=style.mono,
        serif=style.serif,
        embedded=was_embedded,
        missing_glyphs=True,
    )
