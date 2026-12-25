"""The one window of the add-on."""

from __future__ import annotations

import os
import re
import tempfile

from anki.notes import NoteId
from aqt import mw
from aqt.operations import QueryOp, on_op_finished
from aqt.qt import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    Qt,
    QVBoxLayout,
    QWidget,
    qconnect,
)
from aqt.sound import av_player
from aqt.utils import askUser, tooltip

from . import api, notes
from .text import guess_source, guess_target
from .worker import Worker

ADDON = __name__.split(".")[0]
MODELS = [
    ("waffle:0.1-preview", "Waffle Mono"),
    ("waffle:0.1-flash-preview", "Waffle Mono Flash (half the credits per minute of audio)"),
]
SAVE_EVERY = 10
RIGHTS = "Free is for personal use only. For commercial use, generate on a paid plan with Kohana, Miharu or Shiho."


def count(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def start_of(text: str) -> str:
    return f"“{text[:20]}{'...' if len(text) > 20 else ''}”"


class VoiceWindow(QWidget):
    def __init__(self, nids: list[NoteId], selection: notes.Selection):
        super().__init__(mw, Qt.WindowType.Window)
        self.nids, self.selection = nids, selection
        self.config = mw.addonManager.getConfig(ADDON) or {}
        self.worker: Worker | None = None
        self.gone = False  # the profile or the window is closed
        self.closing = False
        self.pending: list[tuple[notes.Job, bytes]] = []
        self.plan = notes.Plan([], 0, 0, 0, 0)
        self.counting = 0  # the latest count of a long selection that runs in the background
        self.can_read = False  # the voices are loaded
        self.takes: dict[tuple[str, str, str], bytes] = {}  # already heard, not paid for twice
        self.saving = False
        self.jobs: dict[NoteId, notes.Job] = {}  # what is being read, empty for a preview
        self.expired: list[notes.Job] = []
        self.failed, self.problem, self.cut_short = 0, "", False
        self._build()
        self._fill_fields()
        self._show_key_row(not self.config.get("api_key"))
        self.refresh()
        if self.config.get("api_key"):
            self.load_voices(self.config["api_key"])

    # -- layout

    def _build(self) -> None:
        self.setWindowTitle("Add Aniwaffle audio")
        self.setMinimumWidth(520)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("awp_...")
        self.key_save = QPushButton("Save key")
        self.key_link = QLabel('<a href="https://aniwaffle.com/app/keys">Get a key</a>')
        self.key_link.setOpenExternalLinks(True)
        self.key_saved = QLabel("Saved")
        self.key_change = QPushButton("Change")
        key_row = QHBoxLayout()
        key_row.addWidget(self.key_edit, 1)
        for widget in (self.key_save, self.key_link, self.key_saved, self.key_change):
            key_row.addWidget(widget)
        key_row.addStretch(0)
        form.addRow("API key", key_row)

        self.voice, self.model = QComboBox(), QComboBox()
        self.voice.setMaxVisibleItems(20)
        self.voice.addItem(self.config.get("voice_name") or "Kohana", self.config.get("voice") or "builtin_voice_068")
        for model, label in MODELS:
            self.model.addItem(label, model)
        self.model.setCurrentIndex(max(0, self.model.findData(self.config.get("model"))))
        self.source, self.target = QComboBox(), QComboBox()
        form.addRow("Voice", self.voice)
        rights = QLabel(RIGHTS)
        rights.setWordWrap(True)
        form.addRow("", rights)
        form.addRow("Model", self.model)
        form.addRow("Read this field", self.source)
        form.addRow("Add the audio to", self.target)
        self.replace = QCheckBox("Replace audio that is already there")
        form.addRow("", self.replace)

        self.summary, self.status = QLabel(), QLabel()
        for label in (self.summary, self.status):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            # Room for two lines, so that Stop does not move while someone reaches for it.
            label.setMinimumHeight(2 * label.fontMetrics().lineSpacing())
            label.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.search = QLineEdit()  # finds the notes that the status speaks of
        self.search.setReadOnly(True)
        self.search.setMaxLength(2_000_000)  # as much as the search box of Browse takes
        self.search.hide()
        self.bar = QProgressBar()
        policy = self.bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.bar.setSizePolicy(policy)
        self.bar.hide()
        self.listen, self.go = QPushButton("Listen to one first"), QPushButton()
        buttons = QHBoxLayout()
        buttons.addWidget(self.listen)
        buttons.addStretch()
        buttons.addWidget(self.go)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.summary)
        layout.addWidget(self.bar)
        layout.addWidget(self.status)
        layout.addWidget(self.search)
        layout.addStretch()
        layout.addLayout(buttons)

        qconnect(self.key_save.clicked, self.save_key)
        qconnect(self.key_edit.returnPressed, self.save_key)
        qconnect(self.key_change.clicked, lambda: self._show_key_row(True))
        qconnect(self.source.currentIndexChanged, self.refresh)
        qconnect(self.target.currentIndexChanged, self.refresh)
        qconnect(self.replace.toggled, self.refresh)
        qconnect(self.listen.clicked, self.on_listen)
        qconnect(self.go.clicked, self.on_go)

    def _fill_fields(self) -> None:
        names = self.selection.names
        source = self.config.get("source")
        source = source if source in names else guess_source(names)
        target = self.config.get("target")
        target = target if target in names else guess_target(names, source, self.selection.played)
        for box, chosen in ((self.source, source), (self.target, target)):
            box.blockSignals(True)
            box.addItems(names)
            box.setCurrentText(chosen)
            box.blockSignals(False)

    def _show_key_row(self, editing: bool) -> None:
        for widget in (self.key_edit, self.key_save, self.key_link):
            widget.setVisible(editing)
        for widget in (self.key_saved, self.key_change):
            widget.setVisible(not editing)
        if editing:
            self.key_edit.setFocus()

    # -- key and voices

    def save_key(self) -> None:
        key = self.key_edit.text().strip()
        if not re.fullmatch(r"awp_[!-~]+", key):
            self.say("An Aniwaffle API key starts with awp_. Copy the whole key and paste it again.")
            return
        self.key_save.setEnabled(False)
        self.say("Checking the key...")
        self.load_voices(key, new=True)

    def load_voices(self, key: str, new: bool = False) -> None:
        def done(future) -> None:
            if self.gone:
                return
            self.key_save.setEnabled(True)
            try:
                found = future.result()
            except api.ApiError as exc:
                self.say(str(exc) + ("" if new else " Then open this window again."))
                return
            self.can_read = True
            if new:
                self.config["api_key"] = key
                self.write_config()
                self.key_edit.clear()
                self._show_key_row(False)
                self.say("The key works. Choose a voice.")
            chosen = self.voice.currentData()
            self.voice.clear()
            for voice, label in found:
                self.voice.addItem(label, voice)
            self.voice.setCurrentIndex(max(0, self.voice.findData(chosen)))
            self.refresh()

        mw.taskman.run_in_background(lambda: api.voices(key), done, uses_collection=False)

    def write_config(self) -> None:
        mw.addonManager.writeConfig(ADDON, self.config)

    def remember_choices(self) -> None:
        self.config.update(
            voice=self.voice.currentData(),
            voice_name=self.voice.currentText(),
            model=self.model.currentData(),
            source=self.source.currentText(),
            target=self.target.currentText(),
        )
        self.write_config()

    # -- what will happen

    def say(self, text: str, search: str = "") -> None:
        self.status.setText(text)
        self.search.setText(search)
        self.search.setVisible(bool(search))
        self.search.selectAll()
        self.resize(self.width(), max(self.height(), self.layout().heightForWidth(self.width())))  # long texts need room

    def refresh(self, *_args) -> None:
        source, target = self.source.currentText(), self.target.currentText()
        rows = self.selection.rows if source else []
        self.counting += 1
        if all(source in row.words for row in rows):
            self.show_plan(notes.plan(rows, source, target, self.replace.isChecked()), source, target)
            return
        # Cleaning thousands of fields takes a while, so the window does not wait for it.
        this_count = self.counting

        def counted(future) -> None:
            future.result()
            if not self.gone and this_count == self.counting:
                self.refresh()

        self.show_plan(None, source, target)
        mw.taskman.run_in_background(lambda: [row.text(source) for row in rows], counted, uses_collection=False)

    def show_plan(self, plan: notes.Plan | None, source: str, target: str) -> None:
        counted = plan is not None
        self.plan = plan = plan or notes.Plan([], 0, 0, 0, 0)
        lines = []
        if plan.todo:
            lines.append(
                f"Will read {count(len(plan.todo), 'note')} ({count(plan.cards, 'card')}), "
                f"{count(plan.characters, 'character')} in total."
            )
        else:
            lines.append("There is nothing to read." if counted else "Counting...")
        if plan.replaced:
            lines.append(f"Replaces the audio in “{target}” of {count(len(plan.replaced), 'note')}.")
        if plan.have_audio:
            lines.append(f"Skips {count(plan.have_audio, 'note')} with audio in “{target}”.")
        if plan.empty:
            lines.append(f"Skips {count(plan.empty, 'note')} with no text in “{source}”.")
        long = sum(api.characters(job.text) > api.FREE_LIMIT for job in plan.todo)
        if long:
            lines.append(f"{count(long, 'text')} over {api.FREE_LIMIT} characters. The Free plan cannot read those.")
        if target not in self.selection.played:
            lines.append(f"“{target}” is not on the card, so you would not hear it. Choose another field.")
        self.summary.setText("\n".join(lines))
        busy = self.worker is not None
        ready = bool(plan.todo and self.config.get("api_key") and self.can_read) and not busy
        self.listen.setEnabled(ready)
        self.go.setEnabled(ready or busy)
        self.go.setText("Stop" if busy else f"Read {count(len(plan.todo), 'note')}")
        for widget in (self.voice, self.model, self.source, self.target, self.replace, self.key_change):
            widget.setEnabled(not busy)

    def reload(self, then) -> None:
        """Reads the notes again. When their fields are not the ones shown any more, the person has to choose again."""
        source, target = self.source.currentText(), self.target.currentText()

        def load(col) -> notes.Selection:
            selection = notes.load(col, self.nids)
            if source in selection.names:
                for row in selection.rows:
                    row.text(source)
            return selection

        def loaded(selection: notes.Selection) -> None:
            if self.gone:
                return
            old, self.selection = self.selection, selection
            if selection.names == old.names and (target in selection.played) == (target in old.played):
                then(True)
                return
            for box in (self.source, self.target):
                box.blockSignals(True)
                box.clear()
                box.blockSignals(False)
            if selection.names:
                self._fill_fields()
            then(False)

        QueryOp(parent=self, op=load, success=loaded).run_in_background()

    # -- listening

    def on_listen(self) -> None:
        nid, text = self.plan.todo[0].nid, self.plan.todo[0].text
        take = (text, self.voice.currentData(), self.model.currentData())
        if take in self.takes:
            self.play(self.takes[take])
            return
        self.jobs = {}
        self.say("Getting one note...")

        def result(_nid, audio: bytes) -> None:
            self.takes[take] = audio
            self.say("This is how it sounds. Reading the notes keeps this one.")
            self.play(audio)

        def done() -> None:
            if self.status.text().startswith(("Getting", "Stopping")):
                self.say("")
            self.end_run()

        self.start_worker([(nid, text)], result, done)

    def play(self, audio: bytes) -> None:
        handle, path = tempfile.mkstemp(suffix=".aac", prefix="aniwaffle-")
        with os.fdopen(handle, "wb") as file:
            file.write(audio)
        av_player.play_file(path)
        mw.progress.timer(120_000, lambda: os.path.exists(path) and os.remove(path), False, parent=mw)

    # -- reading

    def start_worker(self, jobs, on_result, on_done) -> None:
        key = self.config["api_key"]
        self.spoken = voice, model = self.voice.currentData(), self.model.currentData()

        def speak(nid: NoteId, text: str, run: api.Run) -> bytes:
            return self.takes.get((text, voice, model)) or api.speak(key, nid, text, voice, model, run)

        def on_main(callback):
            def call(*args) -> None:
                if not self.gone:  # Anki may be shutting down
                    mw.taskman.run_on_main(lambda: None if self.gone else callback(*args))

            return call

        self.worker = Worker(jobs, speak, on_main(on_result), on_main(self.on_error), on_main(on_done))
        self.refresh()
        self.worker.start()

    def end_run(self) -> None:
        self.worker = None
        self.refresh()
        if self.closing:
            self.close()

    def on_error(self, nid: NoteId, error: api.ApiError) -> None:
        if not self.jobs:  # a preview
            self.say(str(error))
            if error.expired:
                api.forget(nid, self.plan.todo[0].text, *self.spoken)
        elif error.expired:
            self.expired.append(self.jobs[nid])
        else:
            self.failed += 1
            if not error.note_only:
                self.problem = str(error)
                self.cut_short = True
            elif not self.problem:
                self.problem = f"{start_of(self.jobs[nid].text)}: {error}"

    def on_go(self) -> None:
        if self.worker:
            self.stop()
            return
        replaced = self.plan.replaced
        if replaced and not askUser(
            f"“{self.target.currentText()}” has audio in {count(len(replaced), 'note')}. Replace it with the new audio?\n\n"
            "Your own recordings are replaced too. "
            "Anki deletes sound files that no note uses when you run Tools > Check Media.",
            parent=self, defaultno=True,
        ):
            return
        promised = (len(self.plan.todo), replaced)
        self.go.setEnabled(False)
        self.reload(lambda same: self.start(promised, same))

    def start(self, promised: tuple[int, list[notes.Job]], same_fields: bool) -> None:
        if self.worker:
            return
        self.refresh()
        if not same_fields:
            self.say("The fields or cards of these notes have changed. Choose the fields again.")
            return
        if (len(self.plan.todo), self.plan.replaced) != promised:
            self.say("Your notes have changed. Check the numbers and start again.")
            return
        self.remember_choices()
        self.jobs = {job.nid: job for job in self.plan.todo}
        self.total = promised[0]
        self.added = self.missed = self.failed = self.undo_step = 0
        self.expired, self.problem, self.cut_short = [], "", False
        self.options = (self.source.currentText(), self.target.currentText(), self.replace.isChecked())
        self.voice_name = self.voice.currentText()
        self.finished = False
        self.bar.setRange(0, self.total)
        self.bar.setValue(0)
        self.bar.show()
        self.say(f"Reading 0 of {self.total:,}. You can keep using Anki.")
        self.start_worker([(job.nid, job.text) for job in self.plan.todo], self.on_audio, self.on_all_read)

    def on_audio(self, nid: NoteId, audio: bytes) -> None:
        self.pending.append((self.jobs[nid], audio))
        self.bar.setValue(self.bar.value() + 1)
        if self.go.isEnabled():
            self.say(f"Reading {self.bar.value():,} of {self.total:,}. You can keep using Anki.")
        if len(self.pending) >= SAVE_EVERY:
            self.save()

    def on_all_read(self) -> None:
        self.finished = True
        self.save()

    def save(self) -> None:
        if self.saving:
            return
        if not self.pending:
            if self.finished:
                self.reload(lambda _same: self.report())
            return
        items, self.pending, self.saving = self.pending, [], True

        def saved(result: notes.Saved) -> None:
            self.saving = False
            self.count_saved(result)
            on_op_finished(mw, result.changes, None)  # Anki redraws what changed
            if not self.gone and (self.finished or len(self.pending) >= SAVE_EVERY):
                mw.progress.single_shot(0, self.save, False)

        def failed(exc: Exception) -> None:
            self.saving = False
            self.problem = f"Anki could not save the audio: {exc}"
            self.failed += len(items)
            if self.worker:
                self.worker.cancel()
            if self.finished:
                self.save()

        # Not CollectionOp: when the disk is slow it opens a box that blocks Anki and the Stop button.
        QueryOp(parent=self, op=lambda col: self.write(col, items), success=saved).failure(failed).run_in_background()

    def write(self, col, items) -> notes.Saved:
        result = notes.save(col, items, *self.options, self.voice_name, self.undo_step)
        for job in result.added:
            api.forget(job.nid, job.text, *self.spoken)
        return result

    def count_saved(self, result: notes.Saved) -> None:
        self.added += len(result.added)
        self.missed += result.changed_meanwhile
        self.undo_step = result.undo_step

    def report(self) -> None:
        if not self.worker:
            return
        lines = [f"Added audio to {count(self.added, 'note')}."]
        if self.missed:
            lines.append(f"Left {count(self.missed, 'note')} alone, because they changed meanwhile.")
        if self.cut_short:
            lines.append(f"Stopped early. {self.problem}")
        elif self.failed:
            lines.append(f"{count(self.failed, 'note')} failed. {self.problem}")
        if self.expired:
            lines.append(
                f"The audio of {count(len(self.expired), 'note')} has expired, and may already have been charged. "
                "To see which, copy this search into Browse. Read again to order it once more."
            )
            self.closing = False  # this has to be seen before the notes can be ordered again
        self.bar.hide()
        self.say("\n".join(lines), notes.search(self.expired) if self.expired else "")
        for job in self.expired:
            api.forget(job.nid, job.text, *self.spoken)
        if self.closing:
            tooltip(lines[0], parent=mw)
        self.end_run()

    # -- closing

    def closeEvent(self, event) -> None:
        if self.worker and not self.gone:
            self.closing = True
            if self.go.isEnabled():
                self.stop()
            event.ignore()
            return
        self.gone = True
        event.accept()
        self.deleteLater()

    def stop(self) -> None:
        self.worker.cancel()
        self.go.setEnabled(False)
        self.say("Stopping. Keeping the audio that is already here...")

    def profile_closes(self) -> None:
        """Anki is closing the collection now, so save what has arrived and let go."""
        if self.worker:
            self.worker.cancel()
        items, self.pending = self.pending, []
        self.gone = True
        if items:
            self.write(mw.col, items)
        self.close()
