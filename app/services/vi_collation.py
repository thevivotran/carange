"""Vietnamese alphabetical ordering for names (categories, etc.).

The database collation is en_US, which sorts Ă/Â/Đ/Ê/Ô/Ơ/Ư after Z. Vietnamese
order puts each modified letter right after its base letter
(a ă â b c d đ e ê … o ô ơ … u ư …), and tone marks only break ties
(ngang, huyền, sắc, hỏi, ngã, nặng). Matches Postgres' ICU "vi-x-icu" collation.
"""

import unicodedata

# Letter modifiers rank right after the bare letter: ă/đ (breve), â/ê/ô (circumflex), ơ/ư (horn).
_MODIFIERS = {"\u0306": 1, "\u0302": 2, "\u031b": 3}
# Tones only matter when the letters are identical.
_TONES = {"\u0300": 1, "\u0301": 2, "\u0309": 3, "\u0303": 4, "\u0323": 5}


def vi_sort_key(text: str | None) -> tuple:
    """Sort key giving Vietnamese alphabetical order, case-insensitive."""
    letters: list[tuple[str, int]] = []
    tones: list[int] = []
    for ch in unicodedata.normalize("NFD", (text or "").casefold()):
        if ch in _MODIFIERS and letters:
            letters[-1] = (letters[-1][0], _MODIFIERS[ch])
        elif ch in _TONES and tones:
            tones[-1] = _TONES[ch]
        elif unicodedata.combining(ch):
            continue
        elif ch == "đ":
            letters.append(("d", 1))
            tones.append(0)
        else:
            letters.append((ch, 0))
            tones.append(0)
    return (tuple(letters), tuple(tones), text or "")
