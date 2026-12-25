"""Adds spoken audio in an Aniwaffle voice to the notes selected in Anki's browser."""

from aqt import gui_hooks, mw
from aqt.operations import QueryOp
from aqt.qt import QAction, qconnect
from aqt.utils import showInfo

LABEL = "Add Aniwaffle audio..."
_window = None


def open_window(browser) -> None:
    from . import notes
    from .dialog import VoiceWindow

    global _window
    if _window and not _window.gone:
        if _window.worker:
            _window.activateWindow()
            _window.raise_()
            return
        _window.close()

    nids = list(browser.selected_notes())
    if not nids:
        showInfo("Select one or more notes in the list first.", parent=browser)
        return

    def loaded(selection: notes.Selection) -> None:
        global _window
        if not selection.names:
            showInfo("These notes have no field in common. Select notes of one type.", parent=browser)
            return
        _window = VoiceWindow(nids, selection)
        _window.show()

    QueryOp(parent=browser, op=lambda col: notes.load(col, nids), success=loaded).with_progress().run_in_background()


def add_action(browser, menu) -> None:
    action = QAction(LABEL, menu)
    # Text still being typed in the editor is saved first, so that it is read too.
    qconnect(action.triggered, lambda: browser.editor.call_after_note_saved(lambda: open_window(browser)))
    menu.addSeparator()
    menu.addAction(action)


def on_profile_will_close() -> None:
    if _window and not _window.gone:
        _window.profile_closes()


gui_hooks.browser_menus_did_init.append(lambda browser: add_action(browser, browser.form.menu_Notes))
gui_hooks.browser_will_show_context_menu.append(add_action)
gui_hooks.profile_will_close.append(on_profile_will_close)
