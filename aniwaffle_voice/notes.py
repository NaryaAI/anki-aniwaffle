"""Everything that touches the collection."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from anki.collection import Collection, OpChanges
from anki.errors import NotFoundError
from anki.notes import NoteId

from .api import characters
from .text import has_audio, played_fields, speakable, with_audio

UNDO_NAME = "Add Aniwaffle audio"


@dataclass
class Row:
    nid: NoteId
    cards: int
    fields: dict[str, str]
    words: dict[str, str] = field(default_factory=dict)  # by field, once they have been asked for

    def text(self, name: str) -> str:
        if name not in self.words:
            self.words[name] = speakable(self.fields[name])
        return self.words[name]


@dataclass
class Selection:
    rows: list[Row]
    names: list[str]  # the fields that every selected note has
    played: set[str]  # those of them that every note type plays on a card


@dataclass
class Job:
    nid: NoteId
    text: str
    held: str  # what the field for the audio had in it


@dataclass
class Plan:
    todo: list[Job]
    cards: int
    characters: int
    have_audio: int
    empty: int
    replaced: list[Job] = field(default_factory=list)  # those that would lose the audio they have now


def load(col: Collection, nids: list[NoteId]) -> Selection:
    rows, types = [], {}
    for nid in nids:
        try:
            note = col.get_note(nid)
        except NotFoundError:
            continue
        types[note.mid] = note.note_type()
        rows.append(Row(nid, len(note.card_ids()), dict(note.items())))
    names: list[str] = []
    played: set[str] = set()
    for i, kind in enumerate(types.values()):
        own = [f["name"] for f in kind["flds"]]
        names = own if i == 0 else [n for n in names if n in own]
        heard = played_fields(kind["tmpls"])
        played = heard if i == 0 else played & heard
    return Selection(rows, names, played)


def plan(rows: list[Row], source: str, target: str, replace: bool) -> Plan:
    result = Plan([], 0, 0, 0, 0)
    for row in rows:
        text, held = row.text(source), row.fields[target]
        if not text:
            result.empty += 1
        elif has_audio(held) and not replace:
            result.have_audio += 1
        else:
            job = Job(row.nid, text, held)
            result.todo.append(job)
            result.cards += row.cards
            result.characters += characters(text)
            if has_audio(held):
                result.replaced.append(job)
    return result


def media_name(voice_name: str, text: str) -> str:
    voice = re.sub(r"[^a-z0-9]+", "-", voice_name.split(" (")[0].lower()).strip("-")[:24] or "voice"
    return f"aniwaffle-{voice}-{hashlib.sha256(text.encode()).hexdigest()[:12]}.aac"


@dataclass
class Saved:
    changes: OpChanges
    added: list[Job]
    changed_meanwhile: int
    undo_step: int


def search(jobs: list[Job]) -> str:
    """Finds exactly these notes in Browse."""
    return "nid:" + ",".join(str(job.nid) for job in jobs)


def save(
    col: Collection,
    items: list[tuple[Job, bytes]],
    source: str,
    target: str,
    replace: bool,
    voice_name: str,
    undo_step: int,
) -> Saved:
    """Writes the audio into the media folder and the notes, read afresh from the collection.

    A note that was deleted, edited or given audio in the meantime is left alone. When audio
    is replaced, the field must still hold exactly what it held when the person agreed. All
    saves of one run share a single undo step unless the person did something in between.
    """
    updated, added, missed = [], [], 0
    for job, audio in items:
        try:
            note = col.get_note(job.nid)
        except NotFoundError:
            missed += 1
            continue
        if source not in note or target not in note or speakable(note[source]) != job.text:
            missed += 1
            continue
        if note[target] != job.held if replace else has_audio(note[target]):
            missed += 1
            continue
        filename = col.media.write_data(media_name(voice_name, job.text), audio)
        note[target] = with_audio(note[target], filename, replace)
        updated.append(note)
        added.append(job)
    if not updated:
        return Saved(OpChanges(), added, missed, undo_step)
    status = col.undo_status()
    if status.last_step != undo_step or status.undo != UNDO_NAME:
        undo_step = col.add_custom_undo_entry(UNDO_NAME)
    col.update_notes(updated)
    return Saved(col.merge_undo_entries(undo_step), added, missed, undo_step)
