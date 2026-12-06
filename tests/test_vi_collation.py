"""Vietnamese alphabetical ordering of category names."""

import random

from app.services.vi_collation import vi_sort_key

# Order produced by Postgres' ICU "vi-x-icu" collation on the real category list.
VI_ORDER = [
    "Ăn ngoài",
    "Ăn uống",
    "Ba mẹ",
    "Bảo hiểm",
    "Bất động sản",
    "Chi phí khác",
    "Công đức",
    "Công việc",
    "Dằn túi",
    "Du lịch",
    "Đám cưới",
    "Đầu tư",
    "Đi lại",
    "Đồ dùng",
    "Hóa đơn",
    "Hoá mĩ phẩm",
    "Quần áo",
    "Quích",
    "Sửa chữa xe",
    "Sức khoẻ",
    "Tết",
    "Thể thao",
    "Thu nhập khác",
    "Thưởng",
]


def test_modified_letters_sort_next_to_their_base_letter():
    shuffled = VI_ORDER[:]
    random.Random(0).shuffle(shuffled)
    assert sorted(shuffled, key=vi_sort_key) == VI_ORDER


def test_tones_only_break_ties_and_case_is_ignored():
    assert sorted(["bạ", "bã", "bả", "bá", "Bà", "ba", "bb"], key=vi_sort_key) == [
        "ba",
        "Bà",
        "bá",
        "bả",
        "bã",
        "bạ",
        "bb",
    ]


def test_none_and_empty_sort_first():
    assert sorted(["a", None, ""], key=vi_sort_key)[-1] == "a"


def test_categories_api_returns_vietnamese_order(client):
    for name in ["Đi lại", "Ăn uống", "Du lịch", "Ba mẹ"]:
        r = client.post("/api/categories/", json={"name": name, "type": "expense", "color": "#000", "icon": "x"})
        assert r.status_code == 200
    names = [c["name"] for c in client.get("/api/categories/?type=expense").json()]
    picked = [n for n in names if n in {"Đi lại", "Ăn uống", "Du lịch", "Ba mẹ"}]
    assert picked == ["Ăn uống", "Ba mẹ", "Du lịch", "Đi lại"]
