"""What to read from a field, and how to put audio into one. No Anki or Qt here."""

from __future__ import annotations

import html
import re

SOUND = re.compile(r"\[sound:[^\]]+\]")
_ANKI_PLAY = re.compile(r"\[/?anki:(?:play|tts)[^\[\]]*\]")  # the marks only: the words between them are read
_CLOZE = re.compile(r"\{\{c\d+::((?:(?!\{\{|::|\}\}).)*)(?:::(?:(?!\{\{|\}\}).)*)?\}\}", re.S)  # innermost first
_HIDDEN = re.compile(r"<!--.*?-->|<(style|script|rt|rp)\b.*?</\1>", re.S | re.I)
_BREAK = re.compile(r"</?(?:br|div|p|li)\b[^>]*>", re.I)
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
# The brackets of Anki's own furigana notation, " 漢字[かんじ]", also with pitch marks such as [た,べる;h].
# Only kana may stand in them, so a voice tag such as [laughing] is left alone.
_READING = re.compile(r"\[([\u3040-\u30ff,;、・ 0-9a-z]*)\]")
_KANA = re.compile(r"[\u3040-\u30ff]")
# The tags of the Waffle models, and the escapes a writer may use. Any other [, < or \ is a character to speak.
_PIECE = re.compile(
    r"\\[\[<\\]|</?(?:happy|sad|angry|afraid|disgusted|surprised|embarrassed|aroused|whispering|shouting|center"
    r"|(?:left|right):(?:near|far))>|\[(?:sighing|gasping|panting|sniffing|laughing|groaning|crying|coughing|licking)\]"
    r"|[\[<\\]"
)


def without_readings(text: str) -> str:
    """Drops the readings and the space that marks where a reading begins. One pass, however long the text is."""
    out, done = [], 0
    for match in _READING.finditer(text):
        base = max(text.rfind(c, done, match.start()) for c in " []<>\n") + 1 or done
        if base == match.start() or not _KANA.search(match[1]):
            continue
        out.append(text[done : base - (base > done and text[base - 1] == " ")])
        out.append(text[base : match.start()])
        done = match.end()
    return "".join(out) + text[done:]


def speakable(field: str) -> str:
    """The words in a field: no HTML, sounds, readings or cloze marks. Voice tags stay, other brackets are spoken."""
    text = SOUND.sub("", field)
    text = _ANKI_PLAY.sub("", text)
    text = _HIDDEN.sub("", text)
    while _CLOZE.search(text):
        text = _CLOZE.sub(r"\1", text)
    # Anki stores a typed "<happy>" as "&lt;happy&gt;", so real HTML goes first.
    text = html.unescape(_TAG.sub("", _BREAK.sub("\n", text))).replace("\u00a0", " ")
    text = _PIECE.sub(lambda m: m[0] if len(m[0]) > 1 else "\\" + m[0], without_readings(text))
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    # Not a line break: the voice can speak one as an extra sound.
    return " ".join(line for line in lines if line)


def has_audio(field: str) -> bool:
    return bool(SOUND.search(field)) or "<audio" in field.lower()


def with_audio(field: str, filename: str, replace: bool) -> str | None:
    """The field with the sound added after its text, or None when it must stay as it is."""
    if has_audio(field):
        if not replace:
            return None
        field = SOUND.sub("", field)
        field = re.sub(r"<audio\b.*?</audio>", "", field, flags=re.S | re.I)
    field = field.rstrip()
    return f"{field}{' ' if field else ''}[sound:{filename}]"


def played_fields(templates: list[dict]) -> set[str]:
    """Fields whose sound can be heard on at least one side of a card."""
    names = set()
    for template in templates:
        for tag in re.findall(r"\{\{([^{}]+)\}\}", template["qfmt"] + template["afmt"]):
            tag = tag.strip()
            if tag[:1] in "#^/!" or tag.startswith(("tts ", "type:")):
                continue
            names.add(tag.split(":")[-1].strip())
    return names


def guess_source(names: list[str]) -> str:
    skip = re.compile(r"audio|sound|meaning|translation|english|furigana|reading|音声|発音|訳|意味|読み", re.I)
    for name in names:
        if re.search(r"sentence|example|expression|例文|文", name, re.I) and not skip.search(name):
            return name
    return names[0]


def guess_target(names: list[str], source: str, played: set[str]) -> str:
    """An audio field that is on the card, or else the field that is read."""
    audio = [n for n in names if n in played and re.search(r"audio|sound|音声|発音", n, re.I)]
    audio.sort(key=lambda n: not re.search(r"sentence|example|例文", n, re.I))
    return audio[0] if audio else source
