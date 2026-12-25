import http.server
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

# Import the package folder without running its __init__, which needs a running Anki.
import types

ROOT = Path(__file__).resolve().parent.parent / "aniwaffle_voice"
package = types.ModuleType("aniwaffle_voice")
package.__path__ = [str(ROOT)]
sys.modules.setdefault("aniwaffle_voice", package)

from aniwaffle_voice import api, text  # noqa: E402
from aniwaffle_voice.worker import Worker  # noqa: E402

try:
    from anki.collection import Collection
except ImportError:
    Collection = None


class Text(unittest.TestCase):
    def test_reads_words_only(self):
        cases = {
            "今日は<b>雨</b>です。[sound:a.mp3]": "今日は雨です。",
            " 雨[あめ]が 降[ふ]る。": "雨が降る。",
            "雨[あめ;h]が 食[た,べる;a]べる": "雨が食べる",
            "<ruby>雨<rp>(</rp><rt>あめ</rt><rp>)</rp></ruby>です": "雨です",
            "{{c1::傘::item}}を{{c2::持って}}いく": "傘を持っていく",
            "{{c1::傘を{{c2::持って}}いく}}": "傘を持っていく",
            "お茶を<br>一緒に<div>飲もう。</div><div>いいね！</div>": "お茶を 一緒に 飲もう。 いいね！",
            "a&nbsp;&amp;&nbsp;b": "a & b",
            "<br> &nbsp;": "",
            "[anki:tts lang=ja_JP]雨です。[/anki:tts] [anki:play:q:0]傘": "雨です。 傘",
            "文[1]です。": "文\\[1]です。",
        }
        for field, words in cases.items():
            self.assertEqual(text.speakable(field), words)

    def test_only_waffle_tags_are_tags(self):
        cases = {
            "[NASA]": "\\[NASA]",
            "Press [Enter]": "Press \\[Enter]",
            "a&lt;b and c&gt;d": "a\\<b and c>d",
            "[笑]": "\\[笑]",
            "[happy] &lt;laughing&gt;": "\\[happy] \\<laughing>",
            "C:\\path": "C:\\\\path",
            "[docs](https://example.org)": "\\[docs](https://example.org)",
            "\\[1] \\&lt;b&gt; \\\\": "\\[1] \\<b> \\\\",
            "&lt;happy&gt;&lt;whispering&gt;Hi&lt;/whispering&gt;&lt;/happy&gt;": "<happy><whispering>Hi</whispering></happy>",
            "[laughing]&lt;left:near&gt;Hi&lt;/left:near&gt;": "[laughing]<left:near>Hi</left:near>",
        }
        for field, words in cases.items():
            self.assertEqual(text.speakable(field), words)

    def test_long_fields_are_cleaned_in_one_pass(self):
        for unit in ("吾輩は猫である。", "雨", " 雨[あめ]", "[", "[あ", "<b>雨</b>", "&lt;"):
            field = (unit * 20_000)[:20_000]
            start = time.process_time()
            text.speakable(field)
            self.assertLess(time.process_time() - start, 0.05, unit)

    def test_audio_is_never_replaced_unless_asked(self):
        self.assertIsNone(text.with_audio("文[sound:old.mp3]", "new.aac", False))
        self.assertIsNone(text.with_audio('<audio src="old.mp3"></audio>', "new.aac", False))
        self.assertEqual(text.with_audio("文 [sound:old.mp3]", "new.aac", True), "文 [sound:new.aac]")
        self.assertEqual(text.with_audio("文", "new.aac", False), "文 [sound:new.aac]")
        self.assertEqual(text.with_audio("", "new.aac", False), "[sound:new.aac]")

    def test_field_guesses(self):
        names = ["Word", "Sentence", "Sentence Meaning", "Word Audio", "Sentence Audio"]
        self.assertEqual(text.guess_source(names), "Sentence")
        self.assertEqual(text.guess_target(names, "Sentence", set(names)), "Sentence Audio")
        self.assertEqual(text.guess_target(names, "Sentence", {"Word", "Sentence"}), "Sentence")
        self.assertEqual(text.guess_source(["Front", "Back"]), "Front")

    def test_played_fields(self):
        template = {"qfmt": "{{furigana:Sentence}}{{#Hint}}x{{/Hint}}", "afmt": "{{FrontSide}}{{tts ja_JP:Word}}{{ Audio }}"}
        self.assertEqual(text.played_fields([template]), {"Sentence", "FrontSide", "Audio"})


class Server(http.server.BaseHTTPRequestHandler):
    """A stand-in for Aniwaffle. `answers` is a list of (status, headers, body), the last one repeats."""

    protocol_version = "HTTP/1.1"

    def reply(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.path, dict(self.headers)))
        if len(self.server.seen) > 60:  # a loop without end: no answer any more
            self.close_connection = True
            return
        answers = self.server.answers
        status, headers, body = answers.pop(0) if len(answers) > 1 else answers[0]
        self.send_response(status)
        for name, value in {"Content-Length": str(len(body)), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        self.server.hold.wait(5)
        self.close_connection = True

    do_GET = do_POST = reply

    def log_message(self, *_):
        pass


AAC = b"\xff\xf1" + b"a" * 20


def error(status, code="", detail="", retryable=False, **headers):
    return status, headers, json.dumps({"code": code, "detail": detail, "retryable": retryable}).encode()


class Api(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.server.seen, self.server.hold = [], threading.Event()
        self.server.hold.set()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        patch = mock.patch.object(api, "BASE", self.address)
        patch.start()
        self.addCleanup(patch.stop)
        api._orders.clear()

    def speak(self, *answers, words="文", key="awp_secret"):
        """The audio or the error. The waits between tries are only written down."""
        self.server.answers, self.server.seen[:] = list(answers), []
        run, self.waits = api.Run(), []
        run.ended.wait = lambda seconds: self.waits.append(seconds) or self.assertLess(len(self.waits), 60, "a loop without end")
        try:
            return api.speak(key, 1, words, "v", "m", run)
        except api.ApiError as exc:
            return exc

    def voices(self, *found):
        self.server.answers = [(200, {}, json.dumps({"voices": list(found)}).encode())]
        return api.voices("k")

    def keys(self):
        return [headers.get("Idempotency-Key") for _, headers in self.server.seen]

    def test_every_call_names_the_add_on_and_its_version(self):
        version = json.loads((ROOT / "manifest.json").read_text())["human_version"]
        self.speak((200, {}, AAC))
        self.voices({"id": "a", "name": "A"})
        self.assertEqual([h["X-Aniwaffle-Client"] for _, h in self.server.seen], [f"anki/{version}"] * 2)

    def test_a_new_install_speaks_with_a_voice_for_commercial_use(self):
        config = json.loads((ROOT / "config.json").read_text())
        self.assertEqual((config["voice"], config["voice_name"]), ("builtin_voice_068", "Kohana"))

    def test_a_lost_answer_and_a_429_keep_one_idempotency_key(self):
        busy = error(429, "rate_limited", retryable=True, **{"Retry-After": "7"})
        self.assertEqual(self.speak((200, {"Content-Length": "99"}, AAC), busy, (200, {}, AAC)), AAC)
        self.assertEqual((len(self.keys()), len(set(self.keys())), self.waits), (3, 1, [1.0, 7.0]))

    def test_a_result_that_is_gone_is_not_ordered_again(self):
        gone = self.speak((200, {"Content-Length": "99"}, AAC), error(410, "idempotency_result_unavailable"), (200, {}, AAC))
        self.assertEqual((len(self.keys()), len(set(self.keys())), gone.note_only), (2, 1, True))
        self.assertIn("may already have been charged", str(gone))

    def test_reading_again_is_the_same_order_until_it_is_forgotten(self):
        def order(answer, nid=1, text="again"):
            self.server.answers, self.server.seen[:] = [answer], []
            run = api.Run()
            run.ended.wait = lambda _: self.assertLess(len(self.server.seen), 60)
            try:
                api.speak("k", nid, text, "v", "m", run)
            except api.ApiError as exc:
                self.assertEqual(exc.expired, answer[0] == 410)
            return set(self.keys())

        first = order((200, {"Content-Length": "99"}, AAC))  # no answer
        self.assertEqual(len(first), 1)
        for answer in (error(402), error(400, "invalid_request"), error(503), error(410), (200, {}, AAC)):
            self.assertEqual(order(answer), first)
        self.assertFalse(order((200, {}, AAC), nid=2) & first)  # another note with the same words
        api.forget(1, "again", "v", "m")
        self.assertFalse(order((200, {}, AAC)) & first)

    def test_errors_that_end_the_run_and_errors_of_one_note(self):
        self.assertFalse(self.speak(error(401)).note_only)
        self.assertTrue(self.speak(error(400, "invalid_request", "bad tag")).note_only)
        empty = self.speak(error(402, "insufficient_credit", "The balance is too low."))
        self.assertEqual((str(empty), empty.note_only), ("The balance is too low. (402 insufficient_credit)", False))
        long = self.speak(error(402, "insufficient_credit", "The balance is too low."), words="あ" * 501)
        self.assertTrue(long.note_only)
        self.assertIn("The balance is too low. (402 insufficient_credit) This text has 501", str(long))

    def test_a_redirect_is_refused(self):
        for status in (301, 302, 307, 308):
            self.assertIn("redirect", str(self.speak((status, {"Location": self.address + "/other"}, b""))))
            self.assertEqual([path for path, _ in self.server.seen], ["/tts"])

    def test_an_error_shows_its_reason_but_never_the_key(self):
        shown = str(self.speak(error(400, "invalid_request", "bad \x1b[31m awp_secret\r\n" + "x" * 1000)))
        self.assertIn("bad [31m [key] xxx", shown)
        self.assertNotIn("awp_secret", shown)
        self.assertTrue(shown.isprintable() and len(shown) < 350)

    def test_a_key_that_cannot_be_a_key_is_refused_before_any_request(self):
        for key in ("awp_a b", "awp_a\nb", "awp_é", ""):
            shown = str(self.speak((200, {}, AAC), key=key))
            self.assertIn("Copy it again", shown)
            self.assertEqual(self.server.seen, [])
            self.assertFalse(key and key in shown)

    def test_what_is_not_audio_is_not_saved(self):
        for body in (b"", b"<html>", b"\xff"):
            self.assertTrue(self.speak((200, {}, body)).note_only)
        with mock.patch.object(api, "AUDIO_LIMIT", 4):
            self.assertIsInstance(self.speak((200, {}, AAC)), api.ApiError)

    def test_only_voices_that_waffle_can_speak_with(self):
        good = ["pcm_24000", "pcm_48000", api.FORMAT]
        found = self.voices({"id": "x", "name": "X", "output_formats": good, "commercial_use": "prohibited"},
                            {"id": "builtin_1", "name": "B", "output_formats": good, "commercial_use": "allowed"},
                            {"id": "old", "name": "Old", "commercial_use": "unspecified"},
                            {"id": "other", "name": "O", "output_formats": [api.FORMAT]},
                            {"id": "other2", "name": "O", "output_formats": good[:2]})
        self.assertEqual(found, [("builtin_1", "B"), ("old", "Old (licence not stated)"), ("x", "X (non-commercial)")])
        for broken in (b"[]", b"{}", b"<html>", b'{"voices": [1]}', b'{"voices": []}'):
            self.server.answers = [(200, {}, broken)]
            with self.assertRaises(api.ApiError):
                api.voices("k")

    def test_cancel_ends_a_wait_and_an_answer_on_its_way(self):
        self.server.hold.clear()
        for answer in ((200, {"Content-Length": "99"}, AAC), error(429, retryable=True, **{"Retry-After": "60"})):
            if answer[0] == 429:
                self.server.hold.set()
            self.server.answers, self.server.seen[:] = [answer], []
            run, ended = api.Run(), []

            def read():
                try:
                    api.speak("k", 1, "文", "v", "m", run)
                except BaseException as exc:
                    ended.append(type(exc))

            thread = threading.Thread(target=read, daemon=True)
            thread.start()
            while not self.server.seen:
                time.sleep(0.01)
            time.sleep(0.1)
            start = time.monotonic()
            run.cancel()
            thread.join(4)
            self.assertEqual(ended, [api.Stopped])
            self.assertLess(time.monotonic() - start, 2)


class Work(unittest.TestCase):
    def run_worker(self, jobs, speak, after=None):
        done, results, errors = threading.Event(), {}, {}
        worker = Worker([(i, str(i)) for i in range(jobs)], speak, results.__setitem__, errors.__setitem__, done.set)
        worker.start()
        if after:
            after(worker)
        self.assertTrue(done.wait(5))
        return results, errors

    def test_three_at_once_at_most(self):
        lock, now, most = threading.Lock(), 0, 0

        def speak(_job, _text, _stop):
            nonlocal now, most
            with lock:
                now += 1
                most = max(most, now)
            time.sleep(0.01)
            with lock:
                now -= 1
            return b"a"

        results, _ = self.run_worker(20, speak)
        self.assertEqual((len(results), most), (20, 3))

    def test_cancel_starts_nothing_new_and_waits_for_nothing(self):
        started = threading.Semaphore(0)

        def speak(_job, text, run):
            started.release()
            if text == "0":
                return b"a"
            run.ended.wait(5)
            raise ConnectionError if text == "1" else api.Stopped

        def after(worker):
            for _ in range(4):
                started.acquire()
            worker.cancel()

        results, errors = self.run_worker(20, speak, after)
        self.assertEqual((results, errors), ({0: b"a"}, {}))

    def test_an_error_that_ends_the_run_keeps_what_is_on_its_way(self):
        both = threading.Barrier(3)

        def speak(_job, text, run):
            both.wait(5)
            if text == "0":
                raise api.ApiError("x")
            run.ended.wait(5)
            if run.cancelled:
                raise api.Stopped
            return b"a"

        results, errors = self.run_worker(20, speak)
        self.assertEqual((set(results), set(errors)), ({1, 2}, {0}))

    def test_one_bad_note_does_not_end_the_run_but_a_bad_key_does(self):
        def bad_note(_job, text, _stop):
            if text == "0":
                raise api.ApiError("x", True)
            return b"a"

        results, errors = self.run_worker(6, bad_note)
        self.assertEqual((len(results), len(errors)), (5, 1))

        def bad_key(_job, _text, _stop):
            raise api.ApiError("x")

        results, errors = self.run_worker(20, bad_key)
        self.assertEqual(results, {})
        self.assertLessEqual(len(errors), 3)


@unittest.skipUnless(Collection, "needs Anki's own Python packages")
class Notes(unittest.TestCase):
    def setUp(self):
        import tempfile

        from aniwaffle_voice import notes

        self.notes = notes
        self.dir = tempfile.TemporaryDirectory()
        self.col = Collection(str(Path(self.dir.name) / "collection.anki2"))
        self.nids = [self.add(f"文{i}") for i in range(3)] + [self.add("済", "[sound:mine.mp3]"), self.add("<br>")]

    def tearDown(self):
        self.col.close()
        self.dir.cleanup()

    def add(self, front, back=""):
        note = self.col.new_note(self.col.models.by_name("Basic"))
        note["Front"], note["Back"] = front, back
        self.col.add_note(note, 1)
        return note.id

    def back(self, i):
        return self.col.get_note(self.nids[i])["Back"]

    def test_plan_save_and_a_single_undo(self):
        selection = self.notes.load(self.col, self.nids)
        self.assertEqual((selection.names, selection.played >= {"Front", "Back"}), (["Front", "Back"], True))
        plan = self.notes.plan(selection.rows, "Front", "Back", False)
        self.assertEqual((len(plan.todo), plan.cards, plan.characters, plan.have_audio, plan.empty), (3, 3, 6, 1, 1))

        step = 0
        for job in plan.todo:
            saved = self.notes.save(self.col, [(job, job.text.encode())], "Front", "Back", False, "Kohana", step)
            step = saved.undo_step
        name = self.back(0)[len("[sound:") : -1]
        self.assertRegex(name, r"^aniwaffle-kohana-[0-9a-f]{12}\.aac$")
        self.assertEqual((Path(self.col.media.dir()) / name).read_bytes(), "文0".encode())
        self.assertEqual(self.back(3), "[sound:mine.mp3]")
        self.col.undo()
        self.assertEqual([self.back(i) for i in range(3)], ["", "", ""])

    def test_edits_made_during_the_run_win(self):
        def change(i, field, value):
            note = self.col.get_note(self.nids[i])
            note[field] = value
            self.col.update_note(note)

        change(0, "Front", "別の文")
        change(1, "Back", "[sound:mine.mp3]")
        self.col.remove_notes([self.nids[2]])
        items = [(self.notes.Job(self.nids[i], f"文{i}", ""), b"a") for i in range(3)]
        saved = self.notes.save(self.col, items, "Front", "Back", False, "Kohana", 0)
        self.assertEqual((saved.added, saved.changed_meanwhile), ([], 3))
        self.assertEqual((self.back(0), self.back(1)), ("", "[sound:mine.mp3]"))

    def test_replace_never_takes_out_a_sound_that_came_later(self):
        """Once with a field of its own for the audio, once with the sentence and the audio in one field."""
        for source, target in (("Front", "Back"), ("Front", "Front")):
            nids = [self.add("雨[sound:old.mp3]", "[sound:old.mp3]") for _ in range(3)]
            rows = self.notes.load(self.col, nids).rows
            plan = self.notes.plan(rows, source, target, True)
            self.assertEqual((len(plan.todo), len(plan.replaced)), (3, 3))
            for i, change in ((1, "雨[sound:mine.mp3]"), (2, "雨[sound:old.mp3][sound:mine.mp3]")):
                note = self.col.get_note(nids[i])
                note[target] = change
                self.col.update_note(note)
            saved = self.notes.save(self.col, [(job, b"a") for job in plan.todo], source, target, True, "Kohana", 0)
            self.assertEqual((saved.added, saved.changed_meanwhile), (plan.todo[:1], 2))
            held = [self.col.get_note(nid)[target] for nid in nids]
            self.assertRegex(held[0], r"^(雨 )?\[sound:aniwaffle-kohana-[0-9a-f]{12}\.aac\]$")
            self.assertEqual(held[1:], ["雨[sound:mine.mp3]", "雨[sound:old.mp3][sound:mine.mp3]"])

    def test_every_field_that_holds_audio_is_counted_before_it_is_replaced(self):
        for held in ("[sound:mine.mp3]", "[sound:aniwaffle-kohana-0123456789ab.aac]", '<audio src = "mine.ogg"></audio>',
                     '<AUDIO controls><source src="mine.mp3" type="audio/mpeg"></AUDIO>'):
            rows = self.notes.load(self.col, [self.add("雨", held)]).rows
            self.assertEqual(len(self.notes.plan(rows, "Front", "Back", True).replaced), 1, held)
            self.assertEqual(self.notes.plan(rows, "Front", "Back", False).todo, [])

    def test_a_media_file_is_never_overwritten(self):
        name = self.notes.media_name("Kohana", "文0")
        (Path(self.col.media.dir()) / name).write_bytes(b"mine")
        self.notes.save(self.col, [(self.notes.Job(self.nids[0], "文0", ""), b"a")], "Front", "Back", False, "Kohana", 0)
        self.assertEqual((Path(self.col.media.dir()) / name).read_bytes(), b"mine")
        self.assertRegex(self.back(0), r"^\[sound:aniwaffle-kohana-[0-9a-f]{12}-[0-9a-f]+\.aac\]$")

    def test_the_search_finds_every_expired_note_and_no_other(self):
        alike = [self.add(f"The same first words in every note, number {i}") for i in range(15)]
        jobs = [self.notes.Job(nid, "The same first words", "") for nid in alike[:12]]
        self.assertEqual(set(self.col.find_notes(self.notes.search(jobs))), set(alike[:12]))

    def test_text_is_cleaned_once_per_field(self):
        row = self.notes.load(self.col, self.nids[:1]).rows[0]
        with mock.patch.object(self.notes, "speakable", return_value="x") as clean:
            for _ in range(5):
                self.notes.plan([row], "Front", "Back", False)
        clean.assert_called_once()


if __name__ == "__main__":
    unittest.main()
