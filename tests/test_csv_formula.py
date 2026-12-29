"""Exported text is never run as a spreadsheet formula, and still imports unchanged."""

import csv
import io
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.models.database import Category, Transaction
from app.services import transaction_service

TEMPLATE = Path(__file__).parent.parent / "app" / "templates" / "transactions" / "list.html"
FORMULAS = ["=1+1", "+84 900", "-5 off", "@SUM(A1)", "\t=2", "\r=3", "'=already quoted"]
PLAIN = ["Lunch", "a=b", "'quoted'", ""]


def _exported(values: list[str]) -> list[str]:
    """Run the template's own csvTextCell in Node."""
    page = TEMPLATE.read_text(encoding="utf-8")
    function = re.search(r"function csvTextCell\(value\) \{.*?\n    \}", page, re.DOTALL)
    script = f"{function.group(0)}\nconsole.log(JSON.stringify({json.dumps(values)}.map(csvTextCell)))"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, check=True, text=True).stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_export_quotes_formulas_only():
    assert _exported(FORMULAS) == ["'" + value for value in FORMULAS]
    assert _exported(PLAIN) == PLAIN


def test_export_applies_it_to_text_columns_only():
    page = TEMPLATE.read_text(encoding="utf-8")
    assert "csvTextCell(t.category.name), csvTextCell(t.description || '')" in page
    assert "t.type === 'income' ? t.amount : -t.amount" in page


@pytest.mark.parametrize("stored", ["=1+1", "+84 900", "-5 off", "@SUM(A1)", "'=already quoted", "'quoted'", "Lunch"])
def test_import_restores_the_original_text(db_session, stored):
    cell = "'" + stored if re.match(r"'*[=+\-@]", stored) else stored  # what the export writes
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Date", "Type", "Category", "Description", "Amount"])
    writer.writerow(["2026-06-09", "expense", cell, cell, "-150000"])

    transaction_service.parse_csv_english(out.getvalue().encode("utf-8"), db_session)

    tx = db_session.query(Transaction).one()
    assert tx.description == stored
    assert db_session.query(Category).one().name == stored
    assert tx.amount == -150000
