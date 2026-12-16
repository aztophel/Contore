from __future__ import annotations

import codecs
import re
import unicodedata
from unidecode import unidecode
from collections import Counter
from dataclasses import dataclass
from random import Random
from typing import Iterable

# bad practice but i cannot be bothered to separate this thing out into some other core file
from cogs.haiku import _KAKASI


_STYLES: dict[str, dict[str, str]] = {}
_FANCY: dict[str, tuple[str, str]] = {}

_STYLE_ALIASES = { "BLACK-LETTER": "FRAKTUR" }
_NO_OUTPUT_STYLES = frozenset({ "REGIONAL" })
_UPPER, _LOWER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"


_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g", "ў": "u", "ђ": "dj", "ј": "j", "љ": "lj", "њ": "nj", "ћ": "c", "џ": "dzh",
    "ѕ": "dz", "ө": "o", "ү": "u", "қ": "k", "ғ": "g", "ң": "n", "һ": "h", "ә": "a"
}
_GREEK = {
    "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k", "λ": "l",
    "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f",
    "χ": "ch", "ψ": "ps", "ω": "o"
}
_LATIN_EXTRA = { "ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ð": "d", "þ": "th", "ł": "l", "đ": "d", "ı": "i", "ħ": "h", "ŧ": "t", "ĳ": "ij" }

_KANA = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o", "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so", "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no", "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo", "や": "ya", "ゆ": "yu", "よ": "yo",
    "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro", "わ": "wa", "ゐ": "i", "ゑ": "e", "を": "o", "ん": "n",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go", "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do", "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po", "ゔ": "vu", "ゕ": "ka", "ゖ": "ke",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o", "ゎ": "wa"
}
_SMALL_VOWELS = { "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o" }
_SMALL_Y = { "ゃ": "a", "ゅ": "u", "ょ": "o" }
_FOREIGN_STEM = { "ふ": "f", "つ": "ts", "ゔ": "v", "う": "w", "し": "sh", "ち": "ch", "じ": "j", "て": "t", "で": "d", "と": "t", "ど": "d", "く": "kw", "ぐ": "gw", "す": "s", "ず": "z" }


_HANGUL_INITIAL = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
_HANGUL_VOWEL = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
_HANGUL_FINAL = ["", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "l", "l", "l", "p", "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t"]


_VOWELS = frozenset("aeiou")
_DIGRAPHS = frozenset("sch tch sh ch th ph wh gh ck qu kh zh".split())

_ONSET2 = frozenset("bl br cl cr dr dw fl fr gl gr kl kr kn ph pl pr ps pf sc sh sk sl sm sn sp st sv sw th tr tw ts tz vl vr wh wr zh zl zr gn mn ch qu".split())
_ONSET3 = frozenset("str spr spl scr shr thr chr sch squ sph phr phl shl shm shn skr skl".split())
_CODA2 = frozenset("""nd nt ng nk ns nz nn st sk sp ss sh ch th ck rd rt rn rm rk rs rl rb rp rf rg rc rz ld lt lk ls lm lf lp lb ll lv lz ct ft pt mp mb mn ms md dd tt ff gg kk zz bb pp rr mm tz ph gh sm xt ps ts ds ks bs gs gn""".split())
_CODA3 = frozenset("nds rst rts rds lds lts nks ngs nts sts sks mps rks rns rms lms lfs fts cts pts tch dge rch nch lch rsh nth lth".split())
_ONSETS = _ONSET2 | _ONSET3
_CODAS = _CODA2 | _CODA3
_COMMON_V2 = frozenset("ai au ay ea ee ei eu ey ia ie io oa oi oo ou ow oy ua ue ui".split())
_OK_V3 = frozenset("eau iou aie eia uai uie oui ioa aia eio".split())
_COMMON_END = frozenset("nrlsmdtkh")

_SUBSTRINGS = tuple(codecs.decode("shpx fuvg phag avtt sntt ergneq chffl cravf intvan juber", "rot13").split())
_WORDS = frozenset(codecs.decode("nff gvg gvgf phz qvpx pbpx snt sntf xvxr fcvp pbba puvax anmv encr nany nahf frk cbea qvyqb qlxr", "rot13").split())


_COSTS = {
    "sound": 0.8, "over": 1.2, "under": 1.0, "tiny": 3.4, "balance": 3.5, "kept": -6.1,
    "swap": -4.9, "swap_long": 0.25, "stub": 0.0, "swap_short": 2.5, "whole3": -1.6, "whole4": 0.0, "whole5": 0.4,
    "whole_second": -0.4, "glued": 2.2, "shared": -1.8, "echo": 0.0, "prefix": 1.5, "soft": 0.3,
    "tail_vowel": 0.4, "flipped": 1.9
}


_HAN = re.compile(r"[㐀-䶿一-鿿]")


_SMALL_KANA = frozenset("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")
_LEADING_VOWELS = frozenset("เแโใไເແໂໃໄ")


def _register(char: str, plain: str, style: str) -> None:
    _FANCY[char] = (plain, style)
    _STYLES.setdefault(style, {}).setdefault(plain, char)


def _build_fancy() -> None:
    for lo, hi in ((0x1D400, 0x1D7FF), (0xFF21, 0xFF5A), (0x1F130, 0x1F149), (0x2071, 0x24FF), (0x2C7C, 0x2C7D), (0x1D2C, 0x1DBF)):
        for cp in range(lo, hi + 1):
            ch = chr(cp)
            parts = unicodedata.decomposition(ch).split()
            if len(parts) != 2 or not parts[0].startswith("<"):
                continue
            plain = chr(int(parts[1], 16))
            if not (plain.isascii() and plain.isalpha()):
                continue
            tag, name = parts[0].strip("<>").upper(), unicodedata.name(ch, "")
            if tag == "FONT":
                style = name.removeprefix("MATHEMATICAL ").split(" CAPITAL ")[0].split(" SMALL ")[0]
                style = "ITALIC" if name == "PLANCK CONSTANT" else _STYLE_ALIASES.get(style, style)
            else:
                style = tag
            _register(ch, plain, style)

    for char, plain in (("ℯ", "e"), ("ℊ", "g"), ("ℴ", "o")):
        _register(char, plain, "SCRIPT")

    for start, run, style in ((0x249C, _LOWER, "PARENTHESIZED"), (0x1F150, _UPPER, "NEGATIVE-CIRCLED"), (0x1F170, _UPPER, "NEGATIVE-SQUARED"), (0x1F1E6, _UPPER, "REGIONAL")):
        for offset, plain in enumerate(run):
            _register(chr(start + offset), plain, style)

    for char, plain in zip("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘꞯʀꜱᴛᴜᴠᴡʏᴢ", "abcdefghijklmnopqrstuvwyz"):
        _register(char, plain, "SMALL-CAPS")
    _STYLES["SMALL-CAPS"]["x"] = "x"

    for style in [s for s, table in _STYLES.items() if len({p.lower() for p in table}) < 24]:
        _NO_OUTPUT_STYLES_BUILT.add(style)


_NO_OUTPUT_STYLES_BUILT: set[str] = set(_NO_OUTPUT_STYLES)
_build_fancy()


_LOOKALIKES: dict[str, str] = {
    "ᗩ": "A", "ᗷ": "B", "ᑕ": "C", "ᗪ": "D", "ᗴ": "E", "ᖴ": "F", "ᘜ": "G", "ᕼ": "H", "ᒍ": "J", "ᛕ": "K",
    "ᒪ": "L", "ᗰ": "M", "ᑎ": "N", "ᗝ": "O", "ᑭ": "P", "ᑫ": "Q", "ᖇ": "R", "ᔕ": "S", "ᑌ": "U", "ᐯ": "V",
    "ᗯ": "W", "᙭": "X", "ᘔ": "Z", "¢": "c", "∂": "d", "ƒ": "f"
}
_CONFUSABLES: dict[str, str] = {
    "А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H", "К": "K", "М": "M", "О": "O", "Р": "P", "Т": "T", "Х": "X",
    "Ү": "Y", "І": "I", "Ј": "J", "Ѕ": "S", "а": "a", "с": "c", "е": "e", "о": "o", "р": "p", "х": "x", "у": "y",
    "і": "i", "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d", "ԛ": "q", "ԝ": "w", "в": "b", "н": "h", "к": "k", "м": "m",
    "т": "t", "п": "n", "я": "r", "є": "e", "ё": "e",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P",
    "Τ": "T", "Υ": "Y", "Χ": "X", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t",
    "υ": "u", "χ": "x", "σ": "o", "η": "n", "ω": "w"
}
_FLIPPED_ONLY: dict[str, str] = {
    "ɐ": "a", "ɔ": "c", "ǝ": "e", "ɟ": "f", "ƃ": "g", "ɥ": "h", "ᴉ": "i", "ɾ": "j", "ʞ": "k", "ɯ": "m", "ɹ": "r",
    "ʇ": "t", "ʌ": "v", "ʍ": "w", "ʎ": "y", "∀": "A", "ᗺ": "B", "Ɔ": "C", "ᗡ": "D", "Ǝ": "E", "Ⅎ": "F", "⅁": "G",
    "⅂": "L", "Ԁ": "P", "ᴚ": "R", "⊥": "T", "∩": "U"
}
_FLIPPED_SWAPS: dict[str, str] = { "q": "b", "p": "d", "d": "p", "b": "q", "n": "u", "u": "n", "M": "W", "W": "M" }

_APOSTROPHES = frozenset("'’ʼ‘`´")
_BLANKS = frozenset("ㅤᅟᅠﾠ")

_BRACKETS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|（[^）]*）|［[^］]*］|｛[^｝]*｝|【[^】]*】|〔[^〕]*〕|「[^」]*」|『[^』]*』|《[^》]*》|〈[^〉]*〉")
_X_DECORATION = re.compile(r"(?:xX|Xx|xx)(.{3,}?)(?:Xx|xX|xx)")

_FILLER = frozenset("""
the a an of and im its mr mrs ms mx dr sir lady lord king queen prince princess captain miss master professor prof
just real official only lil big little mini xx uwu owo yt ttv tv irl afk vtuber offline online busy dnd idle bot app
mod admin staff dev he him his she her hers they them their theirs it xe xem ze zir ey em fae faer any all pronouns
""".split())

_LEET = { "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t" }


@dataclass(frozen=True)
class Name:
    text: str
    script: str
    style: str
    case: str


def _script_of(ch: str) -> str:
    word = unicodedata.name(ch, "").split(" ", 1)[0]
    if word in ("HIRAGANA", "KATAKANA", "KATAKANA-HIRAGANA", "CJK", "BOPOMOFO", "IDEOGRAPHIC"):
        return "cjk"
    return word.lower() if word in ("LATIN", "CYRILLIC", "GREEK", "HANGUL") else f"other:{word}"


def _case_of(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    cased = [c for c in letters if c.isupper() or c.islower()]
    if not cased:
        return "none"
    if not any(c.isupper() for c in cased):
        return "lower"
    if len(cased) > 1 and not any(c.islower() for c in cased):
        return "upper"
    if cased[0] is letters[0] and not any(c.isupper() for c in cased[1:]):
        return "title"
    return "mixed"


def _glyphs(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for ch in unicodedata.normalize("NFC", text):
        if ch in _FANCY:
            out.append(_FANCY[ch])
        elif ch in _LOOKALIKES or ch in _FLIPPED_ONLY:
            out.append((ch, ""))
        elif ch in _APOSTROPHES:
            out.append(("'", ""))
        elif ch in _BLANKS:
            out.append((" ", ""))
        else:
            category = unicodedata.category(ch)
            if category[0] == "L":
                folded = unicodedata.normalize("NFKC", ch)
                if folded != ch and folded.isalpha():
                    out.extend((c, "") for c in folded)
                else:
                    out.append((ch, ""))
            elif category[0] == "M":
                out.append((ch, ""))
            elif category == "Nd":
                out.append((str(unicodedata.digit(ch, 0)), ""))
            else:
                out.append((" ", ""))
    return out


def _unflip(chars: list[str]) -> list[str]:
    flipped = sum(c in _FLIPPED_ONLY for c in chars)
    letters = sum(c.isalpha() for c in chars)
    if flipped >= 2 or (flipped and flipped * 3 >= letters):
        return [_FLIPPED_ONLY.get(c) or _FLIPPED_SWAPS.get(c, c) for c in reversed(chars)]
    return chars


def _unleet(chars: list[str]) -> list[str]:
    interior_leet = any(c in _LEET for c in chars[:-1] if c.isdigit())
    if not (len(chars) > 1 and chars[-1] in _LEET and interior_leet):
        while chars and chars[-1].isdigit():
            chars = chars[:-1]
    if sum(c.isalpha() for c in chars) < 2:
        return [c for c in chars if not c.isdigit()]
    out: list[str] = []
    for k, c in enumerate(chars):
        if not c.isdigit():
            out.append(c)
        elif c == "1" and (k == 0 or not chars[k - 1].isalpha()) and k + 1 < len(chars) and chars[k + 1] in "aeiou":
            out.append("l")
        elif c in _LEET:
            out.append(_LEET[c])
    return out


def _clean_marks(text: str) -> str:
    clusters: list[list] = []
    for c in unicodedata.normalize("NFD", text):
        if unicodedata.category(c)[0] == "M" and clusters:
            clusters[-1][1].append(c)
        else:
            clusters.append([c, []])
    alphabetic = [cl for cl in clusters if cl[0].isalpha() and _script_of(cl[0]) in ("latin", "greek", "cyrillic")]
    marks = sum(len(cl[1]) for cl in alphabetic)
    zalgo = marks > len(alphabetic) * 0.9 or any(len(cl[1]) > 3 for cl in alphabetic)
    out = []
    for base, attached in clusters:
        if base.isalpha() and _script_of(base) in ("latin", "greek", "cyrillic"):
            composed = unicodedata.normalize("NFC", base + "".join(attached)) if not zalgo else base
            out.append(composed if len(composed) == 1 else base)
        else:
            out.append(base + "".join(attached))
    return unicodedata.normalize("NFC", "".join(out))


def _token_to_name(glyphs: list[tuple[str, str]]) -> Name | None:
    fonts = [font for char, font in glyphs if char.isalpha()]
    chars = [c for c in _unleet(_unflip([c for c, _ in glyphs])) if c != "'"]
    chars = [_LOOKALIKES.get(c, c) for c in chars]
    scripts = { _script_of(c) for c in chars if c.isalpha() }
    if ("latin" in scripts and scripts & {"cyrillic", "greek"}) or {"cyrillic", "greek"} <= scripts:
        chars = [_CONFUSABLES.get(c, c) for c in chars]

    text = _clean_marks("".join(chars))
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return None
    text = "".join(c for c in text if c.isalpha() or unicodedata.category(c)[0] == "M")

    style = ""
    if fonts:
        top, count = Counter(fonts).most_common(1)[0]
        if top and count * 2 >= len(fonts):
            style = top
    script = Counter(_script_of(c) for c in letters).most_common(1)[0][0]
    return Name(text, script, style, _case_of(text))


def _split_tokens(text: str) -> list[list[tuple[str, str]]]:
    stripped = _BRACKETS.sub(" ", text)
    if sum(g[0].isalpha() for g in _glyphs(stripped)) < 2:
        stripped = text
    tokens: list[list[tuple[str, str]]] = [[]]
    for glyph in _glyphs(stripped):
        if glyph[0] == " ":
            if tokens[-1]:
                tokens.append([])
        else:
            tokens[-1].append(glyph)

    merged: list[list[tuple[str, str]]] = []
    run: list[list[tuple[str, str]]] = []

    def flush() -> None:
        merged.extend([[g for t in run for g in t]] if len(run) >= 3 else run)
        run.clear()

    for token in tokens:
        if not token:
            continue
        if len(token) == 1 and token[0][0].isalpha():
            run.append(token)
        else:
            flush()
            merged.append(token)
    flush()
    return merged


def _camel_split(token: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    text = "".join(c for c, _ in token)
    if not text.isascii() or any(font for _, font in token):
        return [token]
    if _X_DECORATION.fullmatch(text):
        token, text = token[2:-2], text[2:-2]
    pieces, last = [], 0
    for cut in [m.start() for m in re.finditer(r"(?<=[a-z])(?=[A-Z])", text)] + [len(text)]:
        if cut - last >= 3 or cut == len(text):
            pieces.append(token[last:cut])
            last = cut
    if len(pieces) > 1 and len(pieces[-1]) < 3:
        tail = pieces.pop()
        pieces[-1] = pieces[-1] + tail
    return pieces or [token]


def extract_name(*sources: str | None) -> Name | None:
    for source in sources:
        if not source:
            continue
        names = [n for token in _split_tokens(source) for piece in _camel_split(token) if (n := _token_to_name(piece))]
        good = [n for n in names if len(n.text) >= (1 if n.script in ("cjk", "hangul") else 2)
                and re.sub(r"[^a-z]", "", n.text.lower()) not in _FILLER]
        if good:
            return good[0]
        if longer := [n for n in names if len(n.text) >= 2]:
            return longer[0]
    return None


def pseudo_name(seed: int) -> Name:
    rng = Random(seed)
    onsets = ["k", "m", "r", "s", "t", "l", "n", "v", "z", "d", "b", "f", "j", "h", "sh", "ch", "br", "tr", "kr"]
    vowels = ["a", "e", "i", "o", "u", "a", "e", "i", "o", "ia", "ei"]
    text = "".join(rng.choice(onsets) + rng.choice(vowels) for _ in range(rng.choice((2, 2, 3))))
    return Name((text + rng.choice(["", "", "n", "r", "l", "s", "m"])).capitalize(), "latin", "", "title")


def _to_hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def _to_katakana(text: str) -> str:
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in text)


def _kana_to_romaji(text: str) -> str:
    kana = _to_hiragana(text)
    out: list[str] = []
    doubled = False
    i = 0
    while i < len(kana):
        ch = kana[i]
        nxt = kana[i + 1] if i + 1 < len(kana) else ""
        i += 1
        if ch == "っ":
            doubled = True
            continue
        if ch == "ー":
            if out and out[-1][-1] in "aeiou":
                out.append(out[-1][-1])
            continue
        base = _KANA.get(ch)
        if base is None:
            continue
        if nxt in _SMALL_Y and len(base) > 1:
            stem = base[:-1]
            base = stem + _SMALL_Y[nxt] if stem in ("sh", "ch", "j") else stem + "y" + _SMALL_Y[nxt]
            i += 1
        elif nxt in _SMALL_VOWELS and ch in _FOREIGN_STEM or nxt in _SMALL_VOWELS and ch == "う":
            base = _FOREIGN_STEM.get(ch, base[:-1]) + _SMALL_VOWELS[nxt]
            if ch in "てで" and nxt == "ぃ" or ch in "とど" and nxt == "ぅ":
                base = _FOREIGN_STEM[ch] + _SMALL_VOWELS[nxt]
            i += 1
        if doubled:
            base = ("t" if base.startswith("ch") else base[0]) + base
            doubled = False
        out.append(base)
    return "".join(out)


def _hangul_to_latin(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            out.append(_HANGUL_INITIAL[code // 588] + _HANGUL_VOWEL[code % 588 // 28] + _HANGUL_FINAL[code % 28])
        else:
            out.append(ch)
    return "".join(out)


def _greek_to_latin(text: str) -> str:
    out = []
    plain = [c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn"]
    for k, c in enumerate(plain):
        if c == "υ" and k and plain[k - 1] in "αεο":
            out.append("u")
        else:
            out.append(_GREEK.get(c, c))
    return "".join(out)


def _han_to_latin(text: str) -> str:
    japanese = "".join(item["passport"] for item in _KAKASI.convert(text))
    if re.search(r"[぀-ヿ]", text):
        return japanese or unidecode(text)
    return unidecode(text) or japanese or ""


def _to_latin(name: Name) -> str | None:
    if name.script == "latin":
        return name.text
    text, low = name.text, name.text.lower()
    if name.script == "cyrillic":
        out = "".join(_CYRILLIC.get(c, c) for c in low)
        out = re.sub(r"iy$", "y", re.sub(r"([^aeiou])iya$", r"\1ia", out))
    elif name.script == "greek":
        out = _greek_to_latin(low)
    elif name.script == "hangul":
        out = _hangul_to_latin(unicodedata.normalize("NFC", low))
    elif name.script == "cjk" and all(("぀" <= c <= "ヿ" or c in "ー々") for c in text):
        out = re.sub(r"(?<=[ou])u|(?<=o)o|(?<=o)u(?=[^aeiou]|$)", "", _kana_to_romaji(text))
    elif name.script == "cjk":
        out = _han_to_latin(text)
    else:
        out = unidecode(text)
    out = re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", out.lower()))
    if len(out) < 2:
        return None
    if sum(c in "aeiouy" for c in out) * 5 < len(out):
        out = _fill_vowels(out)
    return out.capitalize() if len(out) >= 2 else None


def _fill_vowels(text: str) -> str:
    letters = re.findall(r"sh|kh|th|zh|gh|ch|[a-z]", text)
    out = ""
    for k, letter in enumerate(letters):
        if k and letter[0] not in "aeiouy" and letters[k - 1][0] not in "aeiouy":
            out += "a"
        out += letter
    return out


def _unwanted(text: str) -> bool:
    low = text.lower()
    return low in _WORDS or any(bad in low for bad in _SUBSTRINGS)


def _skeleton_char(ch: str, script: str) -> str:
    if script == "cyrillic":
        return _CYRILLIC.get(ch, ch)
    if script == "greek":
        return _greek_to_latin(ch)
    if ch in _LATIN_EXTRA:
        return _LATIN_EXTRA[ch]
    base = unicodedata.normalize("NFD", ch)[0]
    return base if base.isascii() else ch


def _vowel_flags(sk: str) -> list[bool]:
    out = []
    for k, ch in enumerate(sk):
        next_vowel = k + 1 < len(sk) and sk[k + 1] in _VOWELS
        if ch in _VOWELS:
            out.append(True)
        elif ch == "y":
            out.append(not next_vowel)
        elif ch == "w":
            out.append(k > 0 and sk[k - 1] in _VOWELS and not next_vowel)
        else:
            out.append(False)
    return out


def _units(sk: str) -> list[tuple[int, int, bool]]:
    flags, units, k = _vowel_flags(sk), [], 0
    while k < len(sk):
        end = k + 1
        if flags[k]:
            while end < len(sk) and flags[end]:
                end += 1
        else:
            for size in (3, 2):
                chunk = sk[k:k + size]
                if len(chunk) == size and chunk in _DIGRAPHS and (chunk == "qu" or not any(flags[k:k + size])):
                    end = k + size
                    break
        units.append((k, end, flags[k]))
        k = end
    return units


@dataclass(frozen=True)
class _Word:
    text: str
    sk: str
    at: tuple[int, ...]
    cuts: tuple[int, ...]
    soft: tuple[int, ...]


def _prepare(name: Name) -> _Word:
    text = "".join(c.lower() if len(c.lower()) == 1 else c for c in name.text)[:20]
    parts = [_skeleton_char(c, name.script) for c in text]
    at = [0]
    for part in parts:
        at.append(at[-1] + len(part))
    sk = "".join(parts)
    starts = {start for start, _end, _vowel in _units(sk)} | {len(sk)}
    flags = _vowel_flags(sk)
    cuts = tuple(i for i in range(len(text) + 1) if at[i] in starts and (i == len(text) or parts[i]))
    soft = tuple(i for i in range(1, len(text)) if parts[i] and at[i] not in starts and flags[at[i]] and flags[at[i] - 1])
    return _Word(text, sk, tuple(at), cuts, soft)


def _onset_end(word: _Word) -> int:
    for start, _end, is_vowel in _units(word.sk):
        if is_vowel:
            return next((i for i, a in enumerate(word.at) if a >= start), len(word.text))
    return len(word.text)


@dataclass
class _Context:
    clusters: frozenset[str]
    vowel_runs: frozenset[str]
    endings: frozenset[str]


def _context(*words: _Word) -> _Context:
    clusters: set[str] = set()
    runs: set[str] = set()
    for word in words:
        cluster = ""
        for start, end, is_vowel in _units(word.sk) + [(0, 0, True)]:
            if is_vowel:
                if cluster:
                    clusters.add(cluster)
                cluster = ""
                if end > start:
                    runs.add(word.sk[start:end])
            else:
                cluster += word.sk[start:end]
    return _Context(frozenset(clusters), frozenset(runs), frozenset(w.sk[-1:] for w in words))


def _cluster_cost(cluster: str, where: str, ctx: _Context) -> float:
    n = len(cluster)
    if n == 1 or cluster in ctx.clusters:
        return 0.0
    if n == 2 and cluster[0] == cluster[1]:
        return 1.0 if where == "start" else 0.0
    if where == "start":
        return 0.15 * (n - 1) if cluster in _ONSETS else 1.4 + 0.7 * (n - 2)
    if where == "end":
        return 0.15 * (n - 1) if cluster in _CODAS else 1.2 + 0.7 * (n - 2)
    best = None
    for k in range(n + 1):
        coda, onset = cluster[:k], cluster[k:]
        if (len(coda) > 1 and coda not in _CODAS) or (len(onset) > 1 and onset not in _ONSETS):
            continue
        cost = 0.1 * len(coda) + 0.1 * len(onset)
        best = cost if best is None else min(best, cost)
    return best if best is not None else 1.2 + 0.7 * (n - 2)


def _vowel_cost(run: str, ctx: _Context) -> float:
    n = len(run)
    if n == 1 or run in ctx.vowel_runs:
        return 0.0
    if n == 2:
        return 0.05 if run in _COMMON_V2 else (0.9 if run[0] == run[1] and run[0] in "iu" else 0.4)
    return 0.5 if (n == 3 and run in _OK_V3) else 1.6 + 0.9 * (n - 3)


def _sound_cost(sk: str, ctx: _Context) -> float:
    units = _units(sk)
    if not any(vowel for _s, _e, vowel in units):
        return 4.0
    cost, cluster, seen_vowel = 0.0, "", False
    for start, end, is_vowel in units:
        if is_vowel:
            if cluster:
                cost += _cluster_cost(cluster, "mid" if seen_vowel else "start", ctx)
                cluster = ""
            cost += _vowel_cost(sk[start:end], ctx)
            seen_vowel = True
        else:
            cluster += sk[start:end]
    if cluster:
        cost += _cluster_cost(cluster, "end", ctx)
        if len(cluster) == 1 and cluster not in _COMMON_END and cluster not in ctx.endings:
            cost += 0.35
    elif sk[-1] == "u":
        cost += 0.2
    if re.search(r"(.)\1\1", sk):
        cost += 4.0
    return cost


def _ideal_length(a: int, b: int) -> float:
    return min(11.0, max(5.0, max(a, b) + 0.3))


def _features(first: _Word, second: _Word, ctx: _Context, flipped: bool) -> list[tuple[str, dict[str, float]]]:
    x_onset, y_onset = _onset_end(first), _onset_end(second)
    n1, n2 = len(first.text), len(second.text)
    heads = [(i, 0) for i in first.cuts if i] + [(i, 1) for i in first.soft]
    pieces = [
        (j, second.text[j:], second.sk[second.at[j]:], True, soft)
        for j, soft in [(j, 0) for j in second.cuts if j < n2] + [(j, 1) for j in second.soft]
    ]
    pieces += [
        (k, second.text[:k], second.sk[:second.at[k]], False, soft)
        for k, soft in [(k, 0) for k in second.cuts if 2 <= k < n2] + [(k, 1) for k in second.soft if k >= 2]
    ]
    ideal = _ideal_length(n1, n2)
    out: list[tuple[str, dict[str, float]]] = []
    for i, head_soft in heads:
        head, head_sk = first.text[:i], first.sk[:first.at[i]]
        for j, piece, piece_sk, is_tail, soft in pieces:
            text, sk = head + piece, head_sk + piece_sk
            size = len(text)
            swap = is_tail and i == x_onset and j == y_onset and i < n1
            f = {
                "sound": _sound_cost(sk, ctx),
                "over": 0.5 * (max(0.0, size - ideal) / 1.4) ** 2 + max(0, size - 12) * 0.8,
                "under": 0.45 * (max(0.0, ideal - size) / 1.2) ** 2,
                "tiny": float(size < 4 <= max(n1, n2)),
                "balance": abs(i / size - 0.5),
                "kept": min(i / n1, len(piece) / n2, 0.6),
                "swap": float(swap),
                "swap_long": float(swap) * max(0, len(piece) - 5),
                "swap_short": float(swap and i == 1 and n1 <= 3),
                "stub": float(not swap and (i == 1 or len(piece) == 1)),
                "whole3": float(i == n1 <= 3),
                "whole4": float(i == n1 == 4),
                "whole5": float(i == n1 == 5),
                "whole_second": float(is_tail and j == 0),
                "glued": float(is_tail and j == 0 and i == n1),
                "shared": float(is_tail and j > 0 and first.text[i - 1] == second.text[j - 1]),
                "echo": float(not (is_tail and j > 0 and first.text[i - 1] == second.text[j - 1]) and first.text[i - 1] == piece[0]),
                "prefix": float(not is_tail),
                "soft": float(head_soft + soft),
                "tail_vowel": float(is_tail and second.sk[second.at[j]] in _VOWELS),
                "flipped": float(flipped)
            }
            out.append((text, f))
    return out


def _cost(text: str, f: dict[str, float], first: _Word, second: _Word) -> float:
    cost = sum(_COSTS[k] * v for k, v in f.items())
    if text in (first.text, second.text):
        cost += 6.0
    elif text in first.text or text in second.text:
        cost += 3.0
    return cost + (50.0 if _unwanted(text) else 0.0)


def _candidates(first: _Word, second: _Word, ctx: _Context, flipped: bool) -> list[tuple[float, str]]:
    return [(_cost(text, f, first, second), text) for text, f in _features(first, second, ctx, flipped)]


def _blend_alphabet(a: Name, b: Name) -> str:
    wa, wb = _prepare(a), _prepare(b)
    ctx = _context(wa, wb)
    pool = _candidates(wa, wb, ctx, False) + _candidates(wb, wa, ctx, True)
    return min(pool)[1] if pool else wa.text + wb.text


def _atoms(name: Name) -> list[str]:
    atoms: list[str] = []
    carry = ""
    for ch in name.text:
        if atoms and (unicodedata.category(ch)[0] == "M" or ch in _SMALL_KANA or ch in "ーッっ"):
            atoms[-1] += ch
        elif ch in _LEADING_VOWELS:
            carry += ch
        else:
            atoms.append(carry + ch)
            carry = ""
    return atoms + ([carry] if carry else [])


def _kana_only(text: str) -> bool:
    return bool(text) and all("ぁ" <= c <= "ヿ" for c in text)


def _blend_atoms(a: Name, b: Name) -> str:
    xa, xb = _atoms(a), _atoms(b)
    best: tuple[float, str] | None = None
    for penalty, first, second in ((0.0, xa, xb), (0.5, xb, xa)):
        whole_first, whole_second = "".join(first), "".join(second)
        ideal = max(len(first), len(second), 2) + (1 if max(len(first), len(second)) < 3 else 0)
        for i in range(1, len(first) + 1):
            for j in range(len(second)):
                head, atoms = first[:i], first[:i] + second[j:]
                if atoms[0][0] in "んンーッっ" or atoms[-1][-1] in "ッっ":
                    continue
                text = "".join(atoms)
                cost = penalty + 0.5 * (len(atoms) - ideal) ** 2 + abs(len(head) / len(atoms) - 0.5)
                if head[-1] == second[j]:
                    cost += 1.0
                if text in (whole_first, whole_second):
                    cost += 6.0
                elif text in whole_first or text in whole_second:
                    cost += 3.0
                if best is None or (cost, text) < best:
                    best = (cost, text)
    text = best[1] if best else a.text + b.text
    if _kana_only(a.text + b.text):
        text = _to_katakana(text) if _kana_only(a.text) and a.text == _to_katakana(a.text) else _to_hiragana(text)
    return text


def _apply_case(text: str, a: Name, b: Name) -> str:
    cases = {a.case, b.case} - {"none"}
    if cases == {"lower"}:
        return text.lower()
    if cases == {"upper"}:
        return text.upper()
    return text[:1].upper() + text[1:].lower()


def _apply_style(text: str, style: str) -> str:
    table = _STYLES.get(style)
    if not table or style in _NO_OUTPUT_STYLES_BUILT:
        return text
    return "".join(table.get(c) or table.get(c.swapcase()) or table.get(c.lower()) or table.get(c.upper()) or c for c in text)


def _same_alphabet(a: Name, b: Name) -> tuple[Name, Name] | None:
    if a.script == b.script and not (a.script == "cjk" and (_HAN.search(a.text) or _HAN.search(b.text))):
        return a, b
    spelled = (_to_latin(a), _to_latin(b))
    if not all(spelled):
        return None
    return tuple(Name(s, "latin", n.style, n.case) for s, n in zip(spelled, (a, b)))


def blend(a: Name, b: Name) -> str:
    pair = _same_alphabet(a, b)
    left, right = pair or (a, b)
    if pair is None and a.script != b.script:
        return f"{a.text} × {b.text}"
    if left.text.casefold() == right.text.casefold():
        text = f"{left.text}²"
    else:
        alphabetic = left.script == right.script and left.script in ("latin", "cyrillic", "greek")
        text = _apply_case(_blend_alphabet(left, right) if alphabetic else _blend_atoms(left, right), left, right)
    style = left.style if left.style == right.style else ""
    return unicodedata.normalize("NFC", _apply_style(text, style))


def ship_name(first: Iterable[str | None], second: Iterable[str | None], seeds: tuple[int, int] = (0, 0)) -> str:
    a = extract_name(*first) or pseudo_name(seeds[0])
    b = extract_name(*second) or pseudo_name(seeds[1])
    return blend(a, b)