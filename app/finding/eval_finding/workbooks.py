"""Read the expected supplier names and export an evaluation run to Excel."""

from openpyxl import Workbook, load_workbook
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


HSBC_RED = "DB0011"
CHARCOAL = "252525"
LIGHT_GREY = "F4F4F4"

INC_HEADER = "Supplier Name in INC"
ENG_HEADER = "Supplier Name in ENG"
METRICS = ("expected", "found", "correct", "extra", "missed", "precision", "recall")


def read_name(cell, row_number, header):
    value = cell.value
    if value is None:
        return ""
    if not isinstance(value, str) or cell.data_type in {"f", "e"}:
        raise ValueError(f"Row {row_number}: enter {header} as plain text in Excel.")
    return value.strip()


def read_expectations(path):
    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        rows = workbook.worksheets[0].iter_rows()
        headers = [str(cell.value or "").strip() for cell in next(rows, ())]
        for header in (INC_HEADER, ENG_HEADER):
            if headers.count(header) != 1:
                raise ValueError(f"The first worksheet needs exactly one '{header}' header in row 1.")
        inc_index = headers.index(INC_HEADER)
        eng_index = headers.index(ENG_HEADER)
        expectations = {}
        for row_number, row in enumerate(rows, start=2):
            query = read_name(row[inc_index], row_number, INC_HEADER)
            name = read_name(row[eng_index], row_number, ENG_HEADER)
            if not query:
                if name:
                    raise ValueError(f"Row {row_number}: fill in {INC_HEADER} for '{name}'.")
                continue
            names = expectations.setdefault(query, [])
            if name:
                names.append(name)
        if not expectations:
            raise ValueError("The first worksheet has no supplier names to evaluate.")
        return expectations
    finally:
        workbook.close()


def append_values(sheet, values):
    # Explicit text also preserves supplier names beginning with "=" or an Excel error code.
    cells = []
    for value in values:
        cell = Cell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = "s"
        cells.append(cell)
    sheet.append(cells)


def format_table(sheet, widths, filter_end):
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(widths))}{filter_end}"
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.sheet_properties.tabColor = HSBC_RED
    red_rule = Side(style="medium", color=HSBC_RED)
    header_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor=HSBC_RED if cell.column == 1 else CHARCOAL)
        cell.font = header_font
        cell.border = Border(bottom=red_rule)
        cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 28

    body_font = Font(name="Arial", size=10, color=CHARCOAL)
    band = PatternFill("solid", fgColor=LIGHT_GREY)
    for row in sheet.iter_rows(min_row=2, max_row=filter_end):
        for cell in row:
            cell.font = body_font
            if cell.row % 2 == 1:
                cell.fill = band


def write_results(path, summaries, details, totals):
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.append([INC_HEADER, *(key.title() for key in METRICS)])
    for row in summaries:
        append_values(summary, [row["query"], *(row[key] for key in METRICS)])
    append_values(summary, ["Overall (micro)", *(totals[key] for key in METRICS)])
    for row in summary.iter_rows(min_row=2, min_col=7, max_col=8):
        for cell in row:
            if cell.value is None:
                cell.value = "N/A"
            cell.number_format = "0.0%"
            cell.alignment = Alignment(horizontal="right")
    format_table(summary, [42, 14, 14, 14, 14, 14, 16, 16], summary.max_row - 1)
    for cell in summary[summary.max_row]:
        cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=CHARCOAL)
        cell.border = Border(top=Side(style="medium", color=HSBC_RED))
    summary.row_dimensions[summary.max_row].height = 21

    detail = workbook.create_sheet("Details")
    detail.append([INC_HEADER, ENG_HEADER, "Expected", "Found", "Result"])
    for row in details:
        result = row["result"]
        expected = "No" if result == "FALSE_POSITIVE" else "Yes"
        found = "No" if result == "FALSE_NEGATIVE" else "Yes"
        append_values(detail, [row["query"], row["name"], expected, found, result])
    format_table(detail, [42, 68, 14, 14, 24], detail.max_row)
    workbook.save(path)
