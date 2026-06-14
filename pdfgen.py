"""
pdfgen.py - A tiny, zero-dependency PDF writer in pure Python.

Supports:
  - Multiple pages (US Letter by default)
  - Text (Helvetica / Helvetica-Bold) with accurate-ish width metrics
  - Filled / stroked rectangles and lines (vector graphics)
  - Embedded raster images (raw RGB, 8 bits per channel)
  - Simple data tables

No third-party libraries are required. Output is a valid PDF 1.4 file.
"""

from __future__ import annotations

import struct
import zlib
from typing import List, Tuple


# --- Helvetica AFM advance widths (units per 1000 em) for accurate text width ---
# Only the printable ASCII range is included; missing glyphs fall back to 500.
_HELV_WIDTHS = {
    ' ': 278, '!': 278, '"': 355, '#': 556, '$': 556, '%': 889, '&': 667,
    "'": 191, '(': 333, ')': 333, '*': 389, '+': 584, ',': 278, '-': 333,
    '.': 278, '/': 278, '0': 556, '1': 556, '2': 556, '3': 556, '4': 556,
    '5': 556, '6': 556, '7': 556, '8': 556, '9': 556, ':': 278, ';': 278,
    '<': 584, '=': 584, '>': 584, '?': 556, '@': 1015, 'A': 667, 'B': 667,
    'C': 722, 'D': 722, 'E': 667, 'F': 611, 'G': 778, 'H': 722, 'I': 278,
    'J': 500, 'K': 667, 'L': 556, 'M': 833, 'N': 722, 'O': 778, 'P': 667,
    'Q': 778, 'R': 722, 'S': 667, 'T': 611, 'U': 722, 'V': 667, 'W': 944,
    'X': 667, 'Y': 667, 'Z': 611, '[': 278, '\\': 278, ']': 278, '^': 469,
    '_': 556, '`': 333, 'a': 556, 'b': 556, 'c': 500, 'd': 556, 'e': 556,
    'f': 278, 'g': 556, 'h': 556, 'i': 222, 'j': 222, 'k': 500, 'l': 222,
    'm': 833, 'n': 556, 'o': 556, 'p': 556, 'q': 556, 'r': 333, 's': 500,
    't': 278, 'u': 556, 'v': 500, 'w': 722, 'x': 500, 'y': 500, 'z': 500,
    '{': 334, '|': 260, '}': 334, '~': 584,
}


def text_width(text: str, font_size: float) -> float:
    """Approximate rendered width of `text` in points for Helvetica."""
    total = sum(_HELV_WIDTHS.get(ch, 500) for ch in text)
    return total / 1000.0 * font_size


def _escape(text: str) -> str:
    return text.replace('\\', r'\\').replace('(', r'\(').replace(')', r'\)')


class Image:
    """A raw RGB image (8 bits per channel)."""

    def __init__(self, width: int, height: int, rgb_bytes: bytes):
        assert len(rgb_bytes) == width * height * 3, "rgb_bytes size mismatch"
        self.width = width
        self.height = height
        self.data = rgb_bytes

    @classmethod
    def gradient(cls, width: int, height: int,
                 top: Tuple[int, int, int] = (37, 99, 235),
                 bottom: Tuple[int, int, int] = (147, 197, 253)) -> "Image":
        """Build a smooth vertical gradient image."""
        rows = bytearray()
        for y in range(height):
            t = y / max(1, height - 1)
            r = int(top[0] + (bottom[0] - top[0]) * t)
            g = int(top[1] + (bottom[1] - top[1]) * t)
            b = int(top[2] + (bottom[2] - top[2]) * t)
            rows.extend(bytes((r, g, b)) * width)
        return cls(width, height, bytes(rows))


class JPEGImage:
    """A JPEG image embedded directly via the PDF /DCTDecode filter.

    The original JPEG bytes are stored verbatim (no re-encoding); we only
    parse the header to discover dimensions and color space.
    """

    # Start-Of-Frame markers that carry frame geometry. DHT (C4), JPG (C8)
    # and DAC (CC) are deliberately excluded.
    _SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                    0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}

    def __init__(self, width: int, height: int, components: int, data: bytes):
        self.width = width
        self.height = height
        self.components = components
        self.data = data
        if components == 1:
            self.colorspace = "/DeviceGray"
            self.decode_entry = ""
        elif components == 3:
            self.colorspace = "/DeviceRGB"
            self.decode_entry = ""
        elif components == 4:
            # Adobe-produced CMYK JPEGs store inverted samples; the Decode
            # array flips them back so colors render correctly.
            self.colorspace = "/DeviceCMYK"
            self.decode_entry = "/Decode [1 0 1 0 1 0 1 0] "
        else:
            raise ValueError(f"Unsupported JPEG component count: {components}")

    @classmethod
    def load(cls, path: str) -> "JPEGImage":
        with open(path, "rb") as f:
            return cls.from_bytes(f.read())

    @classmethod
    def from_bytes(cls, data: bytes) -> "JPEGImage":
        if data[:2] != b"\xff\xd8":
            raise ValueError("Not a JPEG file (missing SOI marker 0xFFD8)")
        i, n = 2, len(data)
        while i < n:
            # Markers begin with 0xFF; skip any fill bytes.
            if data[i] != 0xFF:
                i += 1
                continue
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            # Standalone markers (no length): RSTn, SOI, EOI, TEM.
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                continue
            if i + 2 > n:
                break
            seg_len = (data[i] << 8) | data[i + 1]
            if marker in cls._SOF_MARKERS:
                # payload: precision(1) height(2) width(2) numComponents(1)
                height = (data[i + 3] << 8) | data[i + 4]
                width = (data[i + 5] << 8) | data[i + 6]
                comps = data[i + 7]
                return cls(width, height, comps, data)
            i += seg_len  # skip this segment's payload
        raise ValueError("No Start-Of-Frame marker found (unsupported JPEG)")


class Page:
    def __init__(self, doc: "PDF", width: float, height: float):
        self.doc = doc
        self.width = width
        self.height = height
        self._ops: List[str] = []
        self._images: List[Tuple[str, Image]] = []

    # -- low level --
    def _add(self, op: str) -> None:
        self._ops.append(op)

    # -- text --
    def text(self, x: float, y: float, s: str, size: float = 12,
             bold: bool = False, color: Tuple[float, float, float] = (0, 0, 0)) -> None:
        font = "F2" if bold else "F1"
        r, g, b = color
        self._add(f"{r:.3f} {g:.3f} {b:.3f} rg")
        self._add(f"BT /{font} {size} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({_escape(s)}) Tj ET")

    def text_centered(self, cx: float, y: float, s: str, size: float = 12,
                      bold: bool = False, color: Tuple[float, float, float] = (0, 0, 0)) -> None:
        w = text_width(s, size)
        self.text(cx - w / 2, y, s, size, bold, color)

    # -- vector graphics --
    def rect(self, x: float, y: float, w: float, h: float,
             fill: Tuple[float, float, float] | None = None,
             stroke: Tuple[float, float, float] | None = None,
             line_width: float = 1.0) -> None:
        if fill is not None:
            self._add(f"{fill[0]:.3f} {fill[1]:.3f} {fill[2]:.3f} rg")
        if stroke is not None:
            self._add(f"{stroke[0]:.3f} {stroke[1]:.3f} {stroke[2]:.3f} RG")
            self._add(f"{line_width} w")
        self._add(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re")
        if fill is not None and stroke is not None:
            self._add("B")
        elif fill is not None:
            self._add("f")
        else:
            self._add("S")

    def line(self, x1: float, y1: float, x2: float, y2: float,
             color: Tuple[float, float, float] = (0, 0, 0), width: float = 1.0) -> None:
        self._add(f"{color[0]:.3f} {color[1]:.3f} {color[2]:.3f} RG")
        self._add(f"{width} w")
        self._add(f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S")

    # -- images --
    def image(self, img: Image, x: float, y: float, w: float, h: float) -> None:
        name = f"Im{len(self.doc._images)}"
        self.doc._images.append((name, img))
        self._add("q")
        self._add(f"{w:.2f} 0 0 {h:.2f} {x:.2f} {y:.2f} cm")
        self._add(f"/{name} Do")
        self._add("Q")
        self._images.append((name, img))

    def jpeg(self, img: "JPEGImage", x: float, y: float,
             w: float | None = None, h: float | None = None,
             max_w: float | None = None, max_h: float | None = None) -> Tuple[float, float]:
        """Place a JPEG. If w/h are omitted they are derived from the image's
        native pixel size; pass max_w/max_h to scale down while preserving the
        aspect ratio. Returns the (width, height) actually used in points."""
        if w is None and h is None:
            w, h = float(img.width), float(img.height)
        elif w is None:
            w = h * img.width / img.height
        elif h is None:
            h = w * img.height / img.width
        if max_w is not None and w > max_w:
            scale = max_w / w
            w, h = w * scale, h * scale
        if max_h is not None and h > max_h:
            scale = max_h / h
            w, h = w * scale, h * scale
        self.image(img, x, y, w, h)
        return w, h

    # -- table --
    def table(self, x: float, y: float, col_widths: List[float], rows: List[List[str]],
              row_height: float = 22, font_size: float = 11,
              header: bool = True) -> float:
        """Draw a table with top-left at (x, y). Returns the y of the bottom edge."""
        total_w = sum(col_widths)
        cur_y = y
        for i, row in enumerate(rows):
            is_header = header and i == 0
            # row background
            if is_header:
                self.rect(x, cur_y - row_height, total_w, row_height, fill=(0.145, 0.388, 0.922))
            elif i % 2 == 0:
                self.rect(x, cur_y - row_height, total_w, row_height, fill=(0.945, 0.957, 0.976))
            # cell text
            cx = x
            for j, cell in enumerate(row):
                tcolor = (1, 1, 1) if is_header else (0.1, 0.1, 0.1)
                self.text(cx + 6, cur_y - row_height + (row_height - font_size) / 2 + 1,
                          str(cell), font_size, bold=is_header, color=tcolor)
                cx += col_widths[j]
            cur_y -= row_height
        # grid lines
        grid = (0.8, 0.8, 0.8)
        n = len(rows)
        for i in range(n + 1):
            yy = y - i * row_height
            self.line(x, yy, x + total_w, yy, color=grid, width=0.5)
        cx = x
        self.line(cx, y, cx, y - n * row_height, color=grid, width=0.5)
        for w in col_widths:
            cx += w
            self.line(cx, y, cx, y - n * row_height, color=grid, width=0.5)
        return y - n * row_height

    def content(self) -> bytes:
        return ("\n".join(self._ops)).encode("latin-1")


class PDF:
    LETTER = (612, 792)
    A4 = (595, 842)

    def __init__(self):
        self.pages: List[Page] = []
        self._images: List[Tuple[str, Image]] = []

    def add_page(self, size: Tuple[float, float] = LETTER) -> Page:
        p = Page(self, size[0], size[1])
        self.pages.append(p)
        return p

    def save(self, path: str) -> None:
        objects: List[bytes] = []

        def add_obj(body: bytes) -> int:
            objects.append(body)
            return len(objects)  # 1-based object number

        # Reserve: 1=catalog, 2=pages, then fonts, images, pages, contents.
        # Build fonts
        font_regular = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
        font_bold = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

        # Build image XObjects (one per unique image reference)
        image_obj_nums = {}
        for name, img in self._images:
            if isinstance(img, JPEGImage):
                # JPEG bytes are embedded verbatim using the DCTDecode filter.
                raw = img.data
                body = (
                    f"<< /Type /XObject /Subtype /Image /Width {img.width} "
                    f"/Height {img.height} /ColorSpace {img.colorspace} "
                    f"/BitsPerComponent 8 {img.decode_entry}"
                    f"/Filter /DCTDecode /Length {len(raw)} >>\nstream\n"
                ).encode("latin-1") + raw + b"\nendstream"
            else:
                # Raw RGB images are zlib-compressed with FlateDecode.
                comp = zlib.compress(img.data)
                body = (
                    f"<< /Type /XObject /Subtype /Image /Width {img.width} "
                    f"/Height {img.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 "
                    f"/Filter /FlateDecode /Length {len(comp)} >>\nstream\n"
                ).encode("latin-1") + comp + b"\nendstream"
            image_obj_nums[name] = add_obj(body)

        # Page + content objects
        page_obj_nums = []
        for page in self.pages:
            content = page.content()
            ccomp = zlib.compress(content)
            content_body = (
                f"<< /Filter /FlateDecode /Length {len(ccomp)} >>\nstream\n".encode("latin-1")
                + ccomp + b"\nendstream"
            )
            content_num = add_obj(content_body)

            # XObject resources for this page
            xobj_entries = "".join(
                f"/{name} {image_obj_nums[name]} 0 R " for name, _ in page._images
            )
            xobj_res = f"/XObject << {xobj_entries}>>" if xobj_entries else ""
            page_dict = (
                f"<< /Type /Page /Parent 2 0 R "
                f"/MediaBox [0 0 {page.width} {page.height}] "
                f"/Resources << /Font << /F1 {font_regular} 0 R /F2 {font_bold} 0 R >> {xobj_res} >> "
                f"/Contents {content_num} 0 R >>"
            ).encode("latin-1")
            page_obj_nums.append(add_obj(page_dict))

        # Pages tree (object 2 conceptually, but we appended fonts first; fix by using real numbers)
        kids = " ".join(f"{n} 0 R" for n in page_obj_nums)
        pages_num = add_obj(
            f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>".encode("latin-1")
        )
        catalog_num = add_obj(
            f"<< /Type /Catalog /Pages {pages_num} 0 R >>".encode("latin-1")
        )

        # Patch /Parent references (we used "2 0 R" placeholder) to the real pages_num
        for i, page in enumerate(self.pages):
            idx = page_obj_nums[i] - 1
            objects[idx] = objects[idx].replace(b"/Parent 2 0 R", f"/Parent {pages_num} 0 R".encode("latin-1"))

        # Assemble file with xref
        out = bytearray()
        out += b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
        offsets = [0] * (len(objects) + 1)
        for i, body in enumerate(objects, start=1):
            offsets[i] = len(out)
            out += f"{i} 0 obj\n".encode("latin-1") + body + b"\nendobj\n"

        xref_pos = len(out)
        n = len(objects)
        out += f"xref\n0 {n + 1}\n".encode("latin-1")
        out += b"0000000000 65535 f \n"
        for i in range(1, n + 1):
            out += f"{offsets[i]:010d} 00000 n \n".encode("latin-1")
        out += (
            f"trailer\n<< /Size {n + 1} /Root {catalog_num} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")

        with open(path, "wb") as f:
            f.write(out)
