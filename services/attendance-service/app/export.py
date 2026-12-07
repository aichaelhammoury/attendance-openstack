"""Export de la liste P/A (T32) : CSV et Excel, colonnes du contrat T04 « cne;nom;prenom;statut ».

- CSV : séparateur « ; » (Excel en français), UTF-8 avec BOM pour que les accents s'affichent dans Excel.
- Excel : une feuille « Présences », en-tête en gras, colonnes élargies, filtre automatique.
- Une cellule qui commence par = + - @ (ou tabulation / retour chariot) est préfixée d'une apostrophe :
  sinon un nom piégé pourrait être exécuté comme une formule à l'ouverture (injection CSV, OWASP).
"""

import csv
import io
import re
from typing import Any

HEADER = ("cne", "nom", "prenom", "statut")
CSV_TYPE = "text/csv; charset=utf-8"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: str) -> str:
    return "'" + value if value.startswith(_FORMULA_START) else value


def rows(sheet: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    return [
        (safe_cell(r["cne"]), safe_cell(r["last_name"]), safe_cell(r["first_name"]), r["status"])
        for r in sheet["records"]
    ]


def filename(sheet: dict[str, Any], extension: str) -> str:
    """Ex. ASC-GI4_2026-11-19.csv ; seuls lettres, chiffres, « - » et « _ » sont gardés dans le code."""
    code = re.sub(r"[^A-Za-z0-9_-]", "_", sheet["session"]["module_code"]) or "seance"
    return f"{code}_{sheet['session']['date']}.{extension}"


def to_csv(sheet: dict[str, Any]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(HEADER)
    writer.writerows(rows(sheet))
    return out.getvalue().encode("utf-8-sig")


def to_xlsx(sheet: dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Présences"
    ws.append(HEADER)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows(sheet):
        ws.append(row)
    for letter, width in zip("ABCD", (16, 24, 20, 8), strict=True):
        ws.column_dimensions[letter].width = width
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
