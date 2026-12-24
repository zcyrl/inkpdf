"""PDF outline extraction: embedded TOC, clickable TOC links, and heading detection."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

import pymupdf

_BOLD_NAME_RE = re.compile(r"(?:bold|semibold|demi|heavy|black|medi)", re.IGNORECASE)
_DOT_LEADER_RE = re.compile(r"[\s._·…\-]{2,}\s*\d+\s*$")
_TOC_ENTRY_TAIL_RE = re.compile(r"(?:[.·…_]{2,}\s*\d+|\s{2,}\d+|\s+\d+)\s*$")
_EXPLICIT_L1_RE = re.compile(
    r"^(part|unit|module|chapter|topic|theme)\s+(?:\d+|[IVXLCDM]+)\b",
    re.IGNORECASE,
)
_EXPLICIT_L1_MAJOR_RE = re.compile(
    r"^(?:part|unit|module)\s+(?:\d+|[IVXLCDM]+)\b",
    re.IGNORECASE,
)
_EXPLICIT_L1_MINOR_RE = re.compile(
    r"^(?:chapter|topic|theme)\s+(?:\d+|[IVXLCDM]+)\b",
    re.IGNORECASE,
)
_EXPLICIT_L2_RE = re.compile(
    r"^(?:section|lesson|subtopic|subunit)\s+\d+(?:\.\d+)*\b",
    re.IGNORECASE,
)
_NUMBERED_RE = re.compile(r"^(\d+(?:\.\d+){0,3})[\.)]?\s+[A-Za-z]")
_BOILERPLATE_RE = re.compile(
    r"^(?:fig(?:ure)?|table|diagram|chart|graph|source|exam\s+tip|tip|warning|"
    r"answer|mark\s+scheme|copyright|©|https?://|www\.|page\s+\d+)\b",
    re.IGNORECASE,
)
_TOC_HEADING_RE = re.compile(r"^(?:table\s+of\s+)?contents$|^index$", re.IGNORECASE)
_NAV_LABEL_RE = re.compile(
    r"^(?:contents|table\s+of\s+contents|back\s+to\s+top|next|previous|prev|home)$",
    re.IGNORECASE,
)
_PURE_PAGE_NUM_RE = re.compile(r"^(?:p(?:age|\.)?\s*)?\d+\s*$", re.IGNORECASE)
_TRAILING_DIGITS_RE = re.compile(r"\s+(\d+)\s*$")
_STRUCTURAL_END_NUM_RE = re.compile(
    r"\b(?:part|unit|module|chapter|topic|theme|section|lesson|appendix)\s+\d+\s*$",
    re.IGNORECASE,
)


def _clean_title(text: str) -> str:
    return " ".join(str(text).split())


def _is_bold_font(flags: int, font_name: str) -> bool:
    return bool(flags & 16) or bool(_BOLD_NAME_RE.search(font_name or ""))


def normalize_toc(entries: list[list[Any]], page_count: int) -> list[list[Any]]:
    """Clean TOC entries, preserve non-empty containers, and normalize levels."""
    if page_count <= 0:
        return []

    parsed: list[list[Any]] = []
    for entry in entries:
        if not isinstance(entry, (list, tuple)) or len(entry) < 3:
            continue
        try:
            level = max(1, int(entry[0]))
            page = int(entry[2])
        except (TypeError, ValueError):
            continue
        title = _clean_title(str(entry[1]))
        if not title:
            continue
        if page < 1 or page > page_count:
            page = -1
        parsed.append([level, title, page])

    if not parsed:
        return []

    # Determine which container entries (page < 1) have at least one valid descendant.
    keep = [False] * len(parsed)
    for idx, (level, _title, page) in enumerate(parsed):
        if 1 <= page <= page_count:
            keep[idx] = True
            continue
        for j in range(idx + 1, len(parsed)):
            child_level, _child_title, child_page = parsed[j]
            if child_level <= level:
                break
            if 1 <= child_page <= page_count:
                keep[idx] = True
                break

    filtered = [parsed[i] for i in range(len(parsed)) if keep[i]]
    if not filtered:
        return []

    normalized: list[list[Any]] = []
    last_level = 0
    for level, title, page in filtered:
        norm_level = 1 if last_level == 0 else max(1, min(level, last_level + 1))
        normalized.append([norm_level, title, page])
        last_level = norm_level
    return normalized


def extract_embedded_toc(doc: pymupdf.Document) -> list[list[Any]]:
    """Extract and resolve embedded PDF /Outlines without mutating the document."""
    try:
        raw_toc = doc.get_toc(simple=False) or []
    except Exception:
        try:
            raw_toc = doc.get_toc(simple=True) or []
        except Exception:
            return []

    resolved_entries: list[list[Any]] = []
    for entry in raw_toc:
        if not isinstance(entry, (list, tuple)) or len(entry) < 3:
            continue
        level, title, page = entry[0], entry[1], entry[2]
        try:
            page_num = int(page)
        except (TypeError, ValueError):
            page_num = -1

        if page_num < 1 and len(entry) >= 4 and isinstance(entry[3], dict):
            dest = entry[3]
            dest_page = dest.get("page")
            if isinstance(dest_page, int) and 0 <= dest_page < doc.page_count:
                page_num = dest_page + 1
            elif dest.get("nameddest"):
                try:
                    resolved = doc.resolve_link("#" + str(dest["nameddest"]))
                    if resolved and 0 <= int(resolved[0]) < doc.page_count:
                        page_num = int(resolved[0]) + 1
                except Exception:
                    pass
        resolved_entries.append([level, title, page_num])

    return normalize_toc(resolved_entries, doc.page_count)


def _strip_link_title(raw: str, target_page: int) -> str:
    text = _clean_title(raw)
    if not text:
        return ""
    stripped = _DOT_LEADER_RE.sub("", text).strip()
    if stripped != text:
        text = stripped
    else:
        m = _TRAILING_DIGITS_RE.search(text)
        if m and not _STRUCTURAL_END_NUM_RE.search(text):
            val = int(m.group(1))
            if val == target_page or abs(val - target_page) <= 15:
                candidate = text[: m.start()].rstrip(" .-·…_")
                if len(candidate) >= 2:
                    text = candidate
    text = text.strip(" .-·…_")
    if not text or _PURE_PAGE_NUM_RE.match(text) or _NAV_LABEL_RE.match(text):
        return ""
    return text


def _cluster_x0(values: list[float], tolerance: float = 10.0) -> list[float]:
    clusters: list[float] = []
    for val in sorted(values):
        if not clusters or abs(val - clusters[-1]) > tolerance:
            clusters.append(val)
    return clusters


def extract_link_toc(doc: pymupdf.Document, max_pages: int = 20) -> list[list[Any]]:
    """Extract a Table of Contents from clickable internal GOTO links on front pages."""
    if doc.page_count <= 0:
        return []

    limit = min(max_pages, doc.page_count)
    raw_items: list[tuple[str, int, float]] = []
    found_toc_page = False
    consecutive_non_toc = 0

    for page_index in range(limit):
        page = doc[page_index]
        try:
            links = page.get_links() or []
        except Exception:
            links = []

        goto_links: list[dict[str, Any]] = []
        for link in links:
            if link.get("kind") != pymupdf.LINK_GOTO:
                continue
            target = link.get("page", -1)
            if not isinstance(target, int) or not (0 <= target < doc.page_count):
                continue
            if target == page_index:
                continue
            rect = link.get("from")
            if rect is None:
                continue
            goto_links.append({"target": target, "rect": pymupdf.Rect(rect)})

        distinct_targets = {item["target"] for item in goto_links}
        forward_count = sum(1 for item in goto_links if item["target"] > page_index)
        is_toc_page = (
            len(goto_links) >= 3
            and len(distinct_targets) >= 3
            and forward_count > len(goto_links) / 2.0
        )

        if not is_toc_page:
            if found_toc_page:
                consecutive_non_toc += 1
                if consecutive_non_toc >= 2:
                    break
            continue

        found_toc_page = True
        consecutive_non_toc = 0
        goto_links.sort(key=lambda item: (round(item["rect"].y0, 1), round(item["rect"].x0, 1)))

        for item in goto_links:
            rect: pymupdf.Rect = item["rect"]
            target_page = int(item["target"]) + 1
            padded = pymupdf.Rect(rect.x0 - 1.5, rect.y0 - 1.5, rect.x1 + 1.5, rect.y1 + 1.5)
            text = _clean_title(page.get_textbox(padded))
            x0 = float(rect.x0)

            if not text or _PURE_PAGE_NUM_RE.match(text):
                widened = pymupdf.Rect(0.0, rect.y0 - 1.5, rect.x1 + 1.5, rect.y1 + 1.5)
                widened_text = _clean_title(page.get_textbox(widened))
                if widened_text:
                    text = widened_text
                    # Estimate left edge from words inside widened rect when link was page-num only.
                    try:
                        words = page.get_text("words", clip=widened)
                        if words:
                            x0 = min(float(w[0]) for w in words)
                    except Exception:
                        pass

            title = _strip_link_title(text, target_page)
            if title:
                raw_items.append((title, target_page, x0))

    if len(raw_items) < 3:
        return []

    # Deduplicate exact (lowercase title, page) preserving order.
    deduped: list[tuple[str, int, float]] = []
    seen: set[tuple[str, int]] = set()
    for title, target_page, x0 in raw_items:
        key = (title.lower(), target_page)
        if key in seen:
            continue
        seen.add(key)
        deduped.append((title, target_page, x0))

    if len(deduped) < 3:
        return []

    x_clusters = _cluster_x0([item[2] for item in deduped], tolerance=10.0)
    has_major = any(_EXPLICIT_L1_MAJOR_RE.match(t) for t, _, _ in deduped)
    has_minor = any(_EXPLICIT_L1_MINOR_RE.match(t) for t, _, _ in deduped)

    entries: list[list[Any]] = []
    for title, target_page, x0 in deduped:
        # Base level from x0 cluster (clamped 1..3).
        nearest_idx = min(range(len(x_clusters)), key=lambda i: abs(x_clusters[i] - x0))
        level = min(3, nearest_idx + 1)

        if _EXPLICIT_L1_MAJOR_RE.match(title):
            level = 1
        elif _EXPLICIT_L1_MINOR_RE.match(title):
            level = 2 if has_major else 1
        elif _EXPLICIT_L2_RE.match(title):
            level = 3 if (has_major and has_minor) else 2
        else:
            num_m = _NUMBERED_RE.match(title)
            if num_m:
                depth = num_m.group(1).count(".") + 1
                level = min(3, depth + (1 if has_major and depth == 1 else 0))

        entries.append([level, title, target_page])

    return normalize_toc(entries, doc.page_count)


@dataclass
class HeadingScanState:
    """Accumulates per-page heading candidates across chunked worker passes."""

    page_count: int
    size_char_counts: dict[float, int] = field(default_factory=lambda: defaultdict(int))
    edge_line_pages: dict[tuple[str, int], set[int]] = field(
        default_factory=lambda: defaultdict(set)
    )
    candidates: list[dict[str, Any]] = field(default_factory=list)


def _extract_merged_block_lines(page: pymupdf.Page) -> list[dict[str, Any]]:
    page_height = max(1.0, float(page.rect.height))
    info = page.get_text("dict", flags=0)
    merged: list[dict[str, Any]] = []

    for block in info.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        raw_lines: list[dict[str, Any]] = []
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            pieces: list[str] = []
            size_weights: dict[float, int] = defaultdict(int)
            bold_chars = 0
            total_chars = 0
            for span in spans:
                txt = str(span.get("text", ""))
                if not txt.strip():
                    pieces.append(txt)
                    continue
                pieces.append(txt)
                n_chars = len(txt.strip())
                sz = float(span.get("size", 0.0))
                if sz > 0:
                    size_weights[round(sz * 2.0) / 2.0] += n_chars
                total_chars += n_chars
                if _is_bold_font(int(span.get("flags", 0)), str(span.get("font", ""))):
                    bold_chars += n_chars

            text = _clean_title("".join(pieces))
            if not text or not size_weights:
                continue
            dom_size = max(size_weights.items(), key=lambda kv: kv[1])[0]
            is_bold = total_chars > 0 and (bold_chars >= total_chars * 0.5)
            bbox = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            raw_lines.append(
                {
                    "text": text,
                    "size": dom_size,
                    "bold": is_bold,
                    "chars": total_chars,
                    "bbox": (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])),
                }
            )

        for entry in raw_lines:
            if merged and merged[-1]["_block_id"] == id(block):
                prev = merged[-1]
                gap = entry["bbox"][1] - prev["bbox"][3]
                same_size = abs(entry["size"] - prev["size"]) <= 0.6
                same_bold = entry["bold"] == prev["bold"]
                combined_len = len(prev["text"]) + 1 + len(entry["text"])
                if (
                    same_size
                    and same_bold
                    and -entry["size"] * 0.5 <= gap <= prev["size"] * 1.6
                    and combined_len <= 140
                    and not _TOC_ENTRY_TAIL_RE.search(prev["text"])
                ):
                    prev["text"] = f"{prev['text']} {entry['text']}"
                    prev["chars"] += entry["chars"]
                    prev["bbox"] = (
                        min(prev["bbox"][0], entry["bbox"][0]),
                        min(prev["bbox"][1], entry["bbox"][1]),
                        max(prev["bbox"][2], entry["bbox"][2]),
                        max(prev["bbox"][3], entry["bbox"][3]),
                    )
                    continue

            merged.append(
                {
                    "_block_id": id(block),
                    "text": entry["text"],
                    "size": entry["size"],
                    "bold": entry["bold"],
                    "chars": entry["chars"],
                    "bbox": entry["bbox"],
                    "y_ratio": ((entry["bbox"][1] + entry["bbox"][3]) * 0.5) / page_height,
                }
            )

    for item in merged:
        item.pop("_block_id", None)
    return merged


def scan_headings_page(page: pymupdf.Page, page_index: int, state: HeadingScanState) -> None:
    """Inspect one page and record candidate heading lines into *state*."""
    lines = _extract_merged_block_lines(page)
    if not lines:
        return

    for line in lines:
        sz = float(line["size"])
        if sz > 0:
            state.size_char_counts[sz] += int(line["chars"])

    has_toc_heading = any(
        line["y_ratio"] <= 0.35 and _TOC_HEADING_RE.match(line["text"]) for line in lines
    )
    toc_tail_lines = sum(1 for line in lines if _TOC_ENTRY_TAIL_RE.search(line["text"]))
    toc_like_page = has_toc_heading and toc_tail_lines >= 5

    for line in lines:
        text = line["text"]
        y_ratio = float(line["y_ratio"])
        edge_zone = 0 if y_ratio <= 0.12 else (1 if y_ratio >= 0.88 else -1)
        is_edge = edge_zone != -1
        norm = text.lower()
        if is_edge and norm:
            state.edge_line_pages[(norm, edge_zone)].add(page_index)

        alpha_count = sum(1 for ch in text if ch.isalpha())
        if alpha_count < 2 or len(text) > 140 or len(text.split()) > 22:
            continue

        state.candidates.append(
            {
                "page": page_index + 1,
                "text": text,
                "size": float(line["size"]),
                "bold": bool(line["bold"]),
                "y_ratio": y_ratio,
                "is_edge": is_edge,
                "edge_key": (norm, edge_zone) if is_edge else None,
                "toc_like_page": toc_like_page,
            }
        )


def _cluster_sizes_descending(sizes: list[float], tolerance: float = 1.2) -> list[float]:
    tiers: list[float] = []
    for sz in sorted(sizes, reverse=True):
        if not tiers or abs(sz - tiers[-1]) > tolerance:
            tiers.append(sz)
    return tiers


def finalize_heading_toc(state: HeadingScanState) -> list[list[Any]]:
    """Classify accumulated heading candidates into a normalized outline."""
    if state.page_count <= 0 or not state.candidates:
        return []

    if state.size_char_counts:
        body_size = max(state.size_char_counts.items(), key=lambda kv: kv[1])[0]
    else:
        body_size = 11.0

    edge_threshold = max(3, int(state.page_count * 0.12))
    running_headers = {
        key for key, pages in state.edge_line_pages.items() if len(pages) >= edge_threshold
    }

    accepted: list[dict[str, Any]] = []
    for cand in state.candidates:
        if cand["edge_key"] in running_headers:
            continue
        if cand["toc_like_page"]:
            continue

        text = cand["text"]
        size = cand["size"]
        bold = cand["bold"]
        words = text.split()

        if _DOT_LEADER_RE.search(text):
            continue
        if _BOILERPLATE_RE.match(text):
            continue
        if text.endswith((",", ";", "?")):
            continue
        if text.endswith(".") and len(words) > 8:
            continue
        if _TOC_HEADING_RE.match(text):
            continue

        kind = ""
        if _EXPLICIT_L1_RE.match(text) and (size >= body_size * 1.02 or bold) and len(text) <= 110:
            kind = "EXPLICIT_L1"
        elif _EXPLICIT_L2_RE.match(text) and (size >= body_size * 1.02 or bold):
            kind = "EXPLICIT_L2"
        elif size >= body_size * 1.25 and (size <= 72.0 or len(text) >= 4):
            kind = "LARGE"
        elif bold and size >= body_size * 1.12:
            kind = "BOLD_LARGE"
        elif _NUMBERED_RE.match(text) and (size >= body_size * 1.05 or bold) and len(text) <= 100:
            kind = "NUMBERED"

        if not kind:
            continue

        accepted.append({**cand, "kind": kind})

    if not accepted:
        return []

    max_entries = max(120, state.page_count * 3)
    if len(accepted) > max_entries:
        accepted = [
            item
            for item in accepted
            if not (item["kind"] == "NUMBERED" and item["size"] < body_size * 1.12)
        ]
    if len(accepted) > max_entries:
        accepted = [item for item in accepted if item["kind"] != "BOLD_LARGE"]
    if len(accepted) > max_entries:
        top_tiers = _cluster_sizes_descending([item["size"] for item in accepted])[:3]
        min_keep = top_tiers[-1] - 1.2 if top_tiers else body_size * 1.25
        accepted = [
            item
            for item in accepted
            if item["kind"] == "EXPLICIT_L1" or item["size"] >= min_keep
        ]

    if not accepted:
        return []

    size_tiers = _cluster_sizes_descending([item["size"] for item in accepted])[:3]
    has_major = any(_EXPLICIT_L1_MAJOR_RE.match(item["text"]) for item in accepted)
    has_minor = any(_EXPLICIT_L1_MINOR_RE.match(item["text"]) for item in accepted)

    tiered: list[list[Any]] = []
    for item in accepted:
        size = item["size"]
        text = item["text"]
        kind = item["kind"]

        if size_tiers:
            tier = min(range(len(size_tiers)), key=lambda i: abs(size_tiers[i] - size)) + 1
        else:
            tier = 1

        if kind == "EXPLICIT_L1":
            if has_major and has_minor and _EXPLICIT_L1_MINOR_RE.match(text):
                level = 2
            else:
                level = 1
        elif kind == "EXPLICIT_L2":
            level = 3 if (has_major and has_minor) else 2
        else:
            level = tier
            num_m = _NUMBERED_RE.match(text)
            if num_m:
                depth = min(3, num_m.group(1).count(".") + 1)
                if has_major and depth == 1:
                    level = max(level, 2)
                else:
                    level = max(tier, depth) if depth > 1 else min(level, 2)
            level = max(1, min(3, level))

        tiered.append([level, text, int(item["page"])])

    # Deduplicate consecutive identical titles at the same level (per-chapter running headers).
    deduped: list[list[Any]] = []
    last_by_level: dict[int, str] = {}
    for level, title, page in tiered:
        norm = title.lower()
        if deduped and deduped[-1][0] == level and deduped[-1][1].lower() == norm:
            continue
        if last_by_level.get(level) == norm and deduped and deduped[-1][0] >= level:
            # Repeated header across consecutive pages inside the same section.
            continue
        deduped.append([level, title, page])
        last_by_level[level] = norm
        for deeper in [lvl for lvl in last_by_level if lvl > level]:
            del last_by_level[deeper]

    has_explicit_l1 = any(_EXPLICIT_L1_RE.match(entry[1]) for entry in deduped)
    if len(deduped) < 2 and not has_explicit_l1:
        return []

    return normalize_toc(deduped, state.page_count)


def extract_heading_toc(doc: pymupdf.Document) -> list[list[Any]]:
    """Detect headings synchronously across all pages of *doc*."""
    state = HeadingScanState(page_count=doc.page_count)
    for page_index in range(doc.page_count):
        scan_headings_page(doc[page_index], page_index, state)
    return finalize_heading_toc(state)


def extract_best_toc(doc: pymupdf.Document) -> tuple[list[list[Any]], str]:
    """Return ``(toc, source)`` using embedded -> link-TOC -> heading fallback."""
    embedded = extract_embedded_toc(doc)
    if embedded:
        return embedded, "embedded"
    links = extract_link_toc(doc)
    if links:
        return links, "links"
    headings = extract_heading_toc(doc)
    if headings:
        return headings, "headings"
    return [], "none"
