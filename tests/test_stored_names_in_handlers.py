"""A stored name reaches a click handler as data, never as part of its script."""

from html.parser import HTMLParser

import pytest

from app.models.database import Category, TransactionType

NAMES = ["x');alert(1)//", 'back\\slash "quoted" <b>', "Mum's shop"]


class _Buttons(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "deleteCategoryDirect" in (attrs.get("onclick") or ""):
            self.found.append(attrs)


@pytest.mark.parametrize("name", NAMES)
def test_category_delete_button(client, db_session, name):
    category = Category(name=name, type=TransactionType.EXPENSE, color="#111111")
    db_session.add(category)
    db_session.commit()

    parser = _Buttons()
    parser.feed(client.get("/fragments/categories/rows").text)

    assert parser.found
    for button in parser.found:
        assert button["data-name"] == name  # what this.dataset.name returns
        assert button["onclick"] == f"deleteCategoryDirect({category.id}, this.dataset.name)"
