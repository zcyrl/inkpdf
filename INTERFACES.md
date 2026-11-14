# InkPDF module interfaces

All geometry is in PDF points, y grows downward. Coordinates are "page display
space": the coordinate system of `page.rect` (i.e. after page rotation has been
applied by PyMuPDF). The GUI works exclusively in this space.

## analysis/lines.py

```python
@dataclass(frozen=True)
class AnswerLine:
    page: int
    x0: float
    x1: float
    y: float          # baseline / the drawn line itself
    block_id: int = -1
    pitch: float = 0.0

@dataclass
class AnswerBlock:
    block_id: int
    page: int
    lines: list[AnswerLine]
    pitch: float

def detect_answer_lines(page: pymupdf.Page, page_number: int = 0) -> list[AnswerLine]: ...
def group_answer_blocks(lines: list[AnswerLine]) -> list[AnswerBlock]: ...
def detect_answer_blocks(page: pymupdf.Page, page_number: int = 0) -> tuple[list[AnswerLine], list[AnswerBlock]]: ...
def nearest_line(lines: list[AnswerLine], x: float, y: float,
                 y_tol: float = 14.0, x_margin: float = 6.0) -> AnswerLine | None: ...
def adjacent_line(lines: list[AnswerLine], line: AnswerLine, direction: int) -> AnswerLine | None: ...
```

Detection rules are in SPEC section 7.1. Merge vector segments (tolerance 0.8),
merge dotted text spans, group into blocks, store pitch.

## analysis/text_style.py

```python
@dataclass
class TextStyle:
    text: str
    font: str
    size: float
    color: tuple[int, int, int]      # 0..255
    flags: int
    origin: tuple[float, float]
    bbox: tuple[float, float, float, float]
    ascender: float
    descender: float
    char_spacing: float
    block_no: int
    line_no: int
    span_no: int
    italic: bool
    bold: bool
    mono: bool
    serif: bool

@dataclass
class TextLineInfo:
    text: str
    bbox: tuple[float, float, float, float]
    spans: list[TextStyle]
    block_no: int
    line_no: int
    direction: tuple[float, float]

def extract_text_lines(page: pymupdf.Page) -> list[TextLineInfo]: ...
def line_at(lines: list[TextLineInfo], x: float, y: float) -> TextLineInfo | None: ...
def style_at(lines: list[TextLineInfo], x: float, y: float) -> TextStyle | None: ...
```

## analysis/background.py

```python
def background_color(page: pymupdf.Page,
                     bbox: tuple[float, float, float, float],
                     fallback: tuple[int, int, int] = (255, 255, 255)) -> tuple[int, int, int]: ...
def sample_pixel(page: pymupdf.Page, x: float, y: float) -> tuple[int, int, int]: ...
```

Topmost filled drawing containing the bbox wins; fall back to median of a
rendered strip around the bbox; then to `fallback`.

## analysis/fonts.py

```python
@dataclass
class ResolvedFont:
    fontfile: str | None
    fontname: str
    display_name: str
    bold: bool
    italic: bool
    mono: bool
    serif: bool
    embedded: bool
    missing_glyphs: bool

def strip_subset_prefix(name: str) -> str: ...
def font_supports(fontfile: str, text: str) -> bool: ...
def find_system_font(family: str, bold: bool, italic: bool) -> str | None: ...
def resolve_style_font(doc: pymupdf.Document, page: pymupdf.Page, style: TextStyle) -> ResolvedFont: ...
```
