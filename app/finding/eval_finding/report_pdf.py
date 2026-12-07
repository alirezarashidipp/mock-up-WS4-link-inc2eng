"""Render a supplier-name evaluation as an English PDF report."""

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import CondPageBreak, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


INK = colors.HexColor("#252525")
HSBC_RED = colors.HexColor("#DB0011")
MUTED = colors.HexColor("#505050")
RULE = colors.HexColor("#CCCCCC")
LIGHT = colors.HexColor("#F5F5F5")
SCORE_FIELDS = ("expected", "found", "correct", "extra", "missed", "precision", "recall")
RESULT_LABELS = {
    "TRUE_POSITIVE": "Correct",
    "FALSE_POSITIVE": "Extra",
    "FALSE_NEGATIVE": "Missed",
}


def register_fonts():
    candidates = (
        (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
        (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
         Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
    )
    for regular, bold in candidates:
        if regular.is_file() and bold.is_file():
            break
    else:
        regular, bold = "Vera.ttf", "VeraBd.ttf"  # Included with ReportLab.
    for name, file in (("FindingSans", regular), ("FindingSansBold", bold)):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(file)))


def score_values(row):
    values = []
    for field in SCORE_FIELDS:
        value = row[field]
        if field in ("precision", "recall"):
            value = "N/A" if value is None else f"{value:.1%}"
        values.append(str(value))
    return values


def make_table(headers, rows, widths, numeric_from=None):
    text = ParagraphStyle("cell", fontName="FindingSans", fontSize=8.5, leading=12, textColor=INK)
    number = ParagraphStyle("number", parent=text, alignment=TA_RIGHT)
    head = ParagraphStyle("head", parent=text, fontName="FindingSansBold", fontSize=8,
                          textColor=colors.white)
    data = [[Paragraph(escape(label), head) for label in headers]]
    for row in rows:
        cells = []
        for index, value in enumerate(row):
            style = number if numeric_from is not None and index >= numeric_from else text
            cells.append(Paragraph(escape(str(value)).replace("\n", "<br/>"), style))
        data.append(cells)
    return LongTable(data, colWidths=widths, repeatRows=1, splitInRow=1, hAlign="LEFT",
                     style=TableStyle([
                         ("BACKGROUND", (0, 0), (-1, 0), INK),
                         ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
                         ("VALIGN", (0, 0), (-1, -1), "TOP"),
                         ("LEFTPADDING", (0, 0), (-1, -1), 6),
                         ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                         ("TOPPADDING", (0, 0), (-1, -1), 5),
                         ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                     ]))


def overall_scores(totals, width):
    label = ParagraphStyle("metric label", fontName="FindingSansBold", fontSize=11, leading=15,
                           textColor=INK)
    value = ParagraphStyle("metric value", fontName="FindingSansBold", fontSize=29, leading=35,
                           textColor=INK)
    note = ParagraphStyle("metric count", fontName="FindingSans", fontSize=9, leading=13,
                          textColor=MUTED)
    cells = []
    for metric, denominator in (("precision", "found"), ("recall", "expected")):
        ratio = totals[metric]
        percent = "N/A" if ratio is None else f"{ratio:.1%}"
        caption = f"{totals['correct']:,} correct / {totals[denominator]:,} {denominator}"
        cells.append([Paragraph(metric.title(), label), Paragraph(percent, value), Paragraph(caption, note)])
    return Table([cells], colWidths=[width / 2] * 2, hAlign="LEFT", style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("LINEBEFORE", (0, 0), (0, 0), 3, HSBC_RED),
        ("LINEBEFORE", (1, 0), (1, 0), 1, colors.white),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))


def write_pdf(path, summaries, details, totals, *, expectations_filename=None, engagement_filename=None):
    """Write pooled metrics, per-input metrics and the full expected/found comparison."""
    register_fonts()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=36, rightMargin=36,
                            topMargin=62, bottomMargin=44, title="Finding evaluation")
    width = doc.width - 12  # The document frame reserves six points on each side.
    title = ParagraphStyle("title", fontName="FindingSansBold", fontSize=27, leading=33,
                           textColor=INK, spaceAfter=6)
    body = ParagraphStyle("body", fontName="FindingSans", fontSize=9, leading=14,
                          textColor=MUTED, spaceAfter=5)
    section = ParagraphStyle("section", fontName="FindingSansBold", fontSize=13, leading=18,
                             spaceBefore=13, spaceAfter=6, textColor=INK)
    story = [Paragraph("Finding evaluation", title)]
    if expectations_filename or engagement_filename:
        for label, source in (("Expected names", expectations_filename), ("Engagement data", engagement_filename)):
            if source:
                story.append(Paragraph(f"{label} &nbsp; {escape(Path(source).name)}", body))
    story.append(Paragraph(f"Supplier inputs evaluated: {len(summaries):,}. Each distinct engagement "
                           "supplier name counts once per input.", body))
    story.append(Paragraph("Overall results (micro-average)", section))
    headings = ["Expected", "Found", "Correct", "Extra", "Missed", "Precision", "Recall"]
    story.append(overall_scores(totals, width))
    story.append(Spacer(1, 8))
    story.append(make_table(headings[:5], [score_values(totals)[:5]], [width / 5] * 5, numeric_from=0))
    story.append(Spacer(1, 7))
    story.append(Paragraph("Precision is correct divided by found. Recall is correct divided by "
                           "expected. Overall scores use the pooled counts. N/A indicates a zero denominator.", body))
    story.append(CondPageBreak(86))
    story.append(Paragraph("Results by input", section))
    rows = [[row["query"], *score_values(row)] for row in summaries]
    widths = [width - 350, 52, 42, 46, 38, 45, 70, 57]
    story.append(make_table(["INC supplier name", *headings], rows, widths, numeric_from=1))
    story.append(CondPageBreak(86))
    story.append(Paragraph("Name comparison", section))
    if details:
        rows = [[row["query"], row["name"], RESULT_LABELS[row["result"]]] for row in details]
        story.append(make_table(["INC supplier name", "ENG supplier name", "Result"], rows,
                                [width * .32, width * .51, width * .17]))
    else:
        story.append(Paragraph("No supplier names were expected or found.", body))

    def draw_page_frame(canvas, document):
        canvas.saveState()
        canvas.setFillColor(HSBC_RED)
        canvas.rect(42, A4[1] - 37, 4, 14, fill=1, stroke=0)
        canvas.setFont("FindingSansBold", 10)
        canvas.setFillColor(INK)
        canvas.drawString(52, A4[1] - 34, "HSBC")
        canvas.setFont("FindingSans", 9)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(A4[0] - 42, A4[1] - 34, "WS4  /  Supplier name matching")
        canvas.setStrokeColor(RULE)
        canvas.line(42, 33, A4[0] - 42, 33)
        canvas.setFont("FindingSans", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(42, 20, "Finding evaluation")
        canvas.drawRightString(A4[0] - 42, 20, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=draw_page_frame, onLaterPages=draw_page_frame)

