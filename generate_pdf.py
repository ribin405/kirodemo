"""
generate_pdf.py - Build a sample PDF report demonstrating text, an embedded
image, a bar chart (vector graphics from data), and a data table.

Run:  python3 generate_pdf.py
Output: report.pdf
"""

from pdfgen import PDF, Image, JPEGImage, text_width

# ---- Sample data ----
QUARTERLY = [
    ("Q1", 120),
    ("Q2", 180),
    ("Q3", 150),
    ("Q4", 240),
]

TABLE_ROWS = [
    ["Quarter", "Revenue ($k)", "Growth", "Region"],
    ["Q1", "120", "-", "North"],
    ["Q2", "180", "+50%", "North"],
    ["Q3", "150", "-17%", "West"],
    ["Q4", "240", "+60%", "East"],
]


def draw_bar_chart(page, x, y, w, h, data):
    """Draw a simple bar chart from (label, value) tuples in a box at (x, y)."""
    # plot frame
    page.rect(x, y, w, h, fill=(1, 1, 1), stroke=(0.8, 0.8, 0.8), line_width=1)
    pad = 30
    plot_x = x + pad
    plot_y = y + pad
    plot_w = w - pad * 1.4
    plot_h = h - pad * 1.6

    # axes
    page.line(plot_x, plot_y, plot_x, plot_y + plot_h, color=(0.4, 0.4, 0.4), width=1)
    page.line(plot_x, plot_y, plot_x + plot_w, plot_y, color=(0.4, 0.4, 0.4), width=1)

    max_val = max(v for _, v in data)
    n = len(data)
    slot = plot_w / n
    bar_w = slot * 0.55
    colors = [(0.145, 0.388, 0.922), (0.231, 0.51, 0.965),
              (0.376, 0.647, 0.98), (0.0, 0.6, 0.45)]

    for i, (label, val) in enumerate(data):
        bh = (val / max_val) * plot_h
        bx = plot_x + slot * i + (slot - bar_w) / 2
        page.rect(bx, plot_y, bar_w, bh, fill=colors[i % len(colors)])
        # value label above bar
        page.text_centered(bx + bar_w / 2, plot_y + bh + 4, str(val), 9, bold=True)
        # category label below axis
        page.text_centered(bx + bar_w / 2, plot_y - 14, label, 9)

    page.text(x + 10, y + h - 18, "Quarterly Revenue ($k)", 11, bold=True,
              color=(0.1, 0.1, 0.1))


def build():
    doc = PDF()
    page = doc.add_page(PDF.LETTER)
    W, H = page.width, page.height
    margin = 50

    # ---- Header band with embedded gradient image ----
    banner = Image.gradient(600, 90, top=(37, 99, 235), bottom=(14, 165, 233))
    page.image(banner, margin, H - 120, W - 2 * margin, 70)
    page.text(margin + 20, H - 95, "Acme Analytics Report", 26, bold=True, color=(1, 1, 1))
    page.text(margin + 20, H - 112, "Generated with a zero-dependency Python PDF engine",
              11, color=(0.92, 0.95, 1))

    # ---- Intro text ----
    y = H - 160
    paragraph = [
        "This document was produced entirely in pure Python, without reportlab or",
        "any third-party library. It demonstrates the four building blocks you asked",
        "for: formatted text, an embedded raster image, a data-driven chart rendered",
        "with vector graphics, and a styled data table.",
    ]
    page.text(margin, y, "Overview", 16, bold=True, color=(0.145, 0.388, 0.922))
    y -= 22
    for line in paragraph:
        page.text(margin, y, line, 11, color=(0.15, 0.15, 0.15))
        y -= 16

    # ---- Embedded image (a second gradient acting as a "logo/photo") ----
    y -= 10
    page.text(margin, y, "Embedded Image", 16, bold=True, color=(0.145, 0.388, 0.922))
    y -= 12
    logo = Image.gradient(160, 100, top=(16, 185, 129), bottom=(5, 150, 105))
    page.image(logo, margin, y - 105, 150, 95)
    page.text(margin + 165, y - 40, "Raster images are embedded as", 10, color=(0.2, 0.2, 0.2))
    page.text(margin + 165, y - 54, "DeviceRGB XObjects and compressed", 10, color=(0.2, 0.2, 0.2))
    page.text(margin + 165, y - 68, "with FlateDecode (zlib).", 10, color=(0.2, 0.2, 0.2))

    # ---- Chart from data ----
    y -= 130
    page.text(margin, y, "Chart (from data)", 16, bold=True, color=(0.145, 0.388, 0.922))
    y -= 12
    draw_bar_chart(page, margin, y - 180, W - 2 * margin, 180, QUARTERLY)

    # ---- Data table ----
    y -= 210
    page.text(margin, y, "Data Table", 16, bold=True, color=(0.145, 0.388, 0.922))
    y -= 10
    col_widths = [110, 130, 110, 162]
    page.table(margin, y, col_widths, TABLE_ROWS, row_height=24, font_size=11)

    # ---- Footer ----
    page.line(margin, 60, W - margin, 60, color=(0.8, 0.8, 0.8), width=0.5)
    page.text_centered(W / 2, 45, "Page 1  -  Acme Analytics  -  Confidential", 9,
                       color=(0.5, 0.5, 0.5))

    # ===================== Page 2: Embedded JPEGs =====================
    p2 = doc.add_page(PDF.LETTER)
    p2.image(Image.gradient(600, 70, top=(124, 58, 237), bottom=(168, 85, 247)),
             margin, H - 110, W - 2 * margin, 60)
    p2.text(margin + 20, H - 88, "Embedded JPEG Images (DCTDecode)", 22, bold=True,
            color=(1, 1, 1))

    y2 = H - 140
    notes = [
        "Real .jpg/.jpeg files are embedded with zero re-encoding: the original",
        "bytes are stored as-is and referenced through the PDF /DCTDecode filter.",
        "The image header is parsed only to read its dimensions and color space.",
    ]
    p2.text(margin, y2, "How it works", 15, bold=True, color=(0.486, 0.227, 0.929))
    y2 -= 20
    for line in notes:
        p2.text(margin, y2, line, 11, color=(0.15, 0.15, 0.15))
        y2 -= 16

    # First JPEG, scaled to fit a max box while preserving aspect ratio.
    y2 -= 14
    jpg1 = JPEGImage.load("sample_rgb.jpg")
    p2.text(margin, y2, f"sample_rgb.jpg  ({jpg1.width}x{jpg1.height}px, {jpg1.colorspace[1:]})",
            11, bold=True, color=(0.2, 0.2, 0.2))
    y2 -= 8
    w1, h1 = p2.jpeg(jpg1, margin, y2 - 200, max_w=W - 2 * margin, max_h=200)

    # Second JPEG, shown at a fixed display size.
    y2 -= (h1 + 40)
    jpg2 = JPEGImage.load("sample_baseline.jpeg")
    p2.text(margin, y2, f"sample_baseline.jpeg  ({jpg2.width}x{jpg2.height}px, {jpg2.colorspace[1:]})",
            11, bold=True, color=(0.2, 0.2, 0.2))
    y2 -= 8
    p2.jpeg(jpg2, margin, y2 - 160, max_w=240, max_h=160)

    p2.line(margin, 60, W - margin, 60, color=(0.8, 0.8, 0.8), width=0.5)
    p2.text_centered(W / 2, 45, "Page 2  -  Acme Analytics  -  Confidential", 9,
                     color=(0.5, 0.5, 0.5))

    doc.save("report.pdf")
    print("Wrote report.pdf")


if __name__ == "__main__":
    build()
