"""The two Aniwaffle calls the add-on makes. No Qt here."""

from __future__ import annotations

import json
import re
import socket
import threading
import time
import uuid
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3 import HTTPConnectionPool, HTTPSConnectionPool

BASE = "https://aniwaffle.com/v1"
VERSION = json.loads(Path(__file__).with_name("manifest.json").read_text(encoding="utf-8"))["human_version"]
FORMAT = "aac_44100_128"  # small, and phones play it
FREE_LIMIT = 500
ATTEMPTS = 5
AUDIO_LIMIT = 64 << 20  # more than an hour
READ_SECONDS = 180  # for one answer, from its first byte


class ApiError(Exception):
    """`note_only` is true when other notes can still work, `expired` when the audio of an earlier try is gone."""

    def __init__(self, message: str, note_only: bool = False, expired: bool = False):
        super().__init__(message)
        self.note_only, self.expired = note_only, expired


class Stopped(Exception):
    pass


class Run:
    """What the reads of one run share: its end, and the connections that a cancel has to close."""

    def __init__(self) -> None:
        self.ended = threading.Event()  # nothing new starts, and waits are over
        self.cancelled = False  # answers on their way are not awaited either
        self._sockets: list[socket.socket] = []
        self._lock = threading.Lock()

    def end(self) -> None:
        self.ended.set()

    def cancel(self) -> None:
        self.end()
        with self._lock:
            self.cancelled = True
            for sock in self._sockets:
                _hang_up(sock)

    def connected(self, sock: socket.socket) -> None:
        with self._lock:
            self._sockets = [s for s in self._sockets if s.fileno() != -1] + [sock]
            if self.cancelled:
                _hang_up(sock)


def _hang_up(sock: socket.socket) -> None:
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)  # wakes the thread that reads from it
    except OSError:
        pass


class _Adapter(HTTPAdapter):
    """Tells the run about every connection it opens."""

    def __init__(self, run: Run):
        self.run = run
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self._watch(self.poolmanager)

    def proxy_manager_for(self, *args, **kwargs):
        manager = super().proxy_manager_for(*args, **kwargs)
        self._watch(manager)
        return manager

    def _watch(self, manager) -> None:
        run = self.run

        def watched(pool):
            class Connection(pool.ConnectionCls):
                def connect(self):
                    super().connect()
                    run.connected(self.sock)

            return type(pool.__name__, (pool,), {"ConnectionCls": Connection})

        manager.pool_classes_by_scheme = {"http": watched(HTTPConnectionPool), "https": watched(HTTPSConnectionPool)}


def clean(text: object, key: str) -> str:
    """Text from outside, safe to show: without the key and control characters, and short."""
    shown = str(text).replace(key, "[key]")
    return " ".join("".join(c if c.isprintable() else " " for c in shown).split())[:300]


def _ask(run: Run, method: str, path: str, key: str, limit: int, headers=None, **body) -> tuple[int, dict, bytes]:
    """Status, headers and body of one answer. Redirects are not followed: they would take the key elsewhere."""
    if not re.fullmatch(r"[!-~]+", key):
        raise ApiError("The API key has a space, a line break or a special character in it. Copy it again.")
    headers = {"Authorization": f"Bearer {key}", "User-Agent": f"aniwaffle-anki/{VERSION}",
               "X-Aniwaffle-Client": f"anki/{VERSION}", **(headers or {})}
    with requests.Session() as session:
        session.mount("https://", _Adapter(run))
        session.mount("http://", _Adapter(run))
        with session.request(method, BASE + path, headers=headers, timeout=(10, 120), stream=True,
                             allow_redirects=False, **body) as response:
            end, parts, size = time.monotonic() + READ_SECONDS, [], 0
            if response.status_code != 200:
                limit = 64 << 10
            for part in response.iter_content(1 << 16):
                parts.append(part)
                size += len(part)
                if size > limit:
                    raise ApiError("Aniwaffle sent more than expected.", True)
                if time.monotonic() > end:
                    raise requests.Timeout
            if run.cancelled:
                raise Stopped
            return response.status_code, response.headers, b"".join(parts)


def _explain(status: int, body: bytes, key: str, text: str) -> tuple[ApiError, bool]:
    """The error to show, and whether to try again."""
    if 300 <= status < 400:
        return ApiError(f"Aniwaffle answered with a redirect ({status}), which this add-on does not follow."), False
    try:
        info = json.loads(body)
        info = info if isinstance(info, dict) else {}
    except ValueError:
        info = {}
    code, detail = clean(info.get("code") or "", key), clean(info.get("detail") or "", key)
    where = f"({status} {code})" if code else f"({status})"
    again = info.get("retryable") is True or status in (409, 429) and info.get("retryable") is not False
    if status == 401:
        return ApiError(f"Aniwaffle did not accept the API key {where}. Copy it again and save it here."), False
    if status == 402:
        long = characters(text) > FREE_LIMIT
        hint = f" This text has {characters(text)} characters. The Free plan reads up to {FREE_LIMIT}." if long else ""
        return ApiError(f"{detail or 'There are not enough credits left.'} {where}{hint}", long), False
    if status == 410:
        return ApiError(f"The audio of an earlier try is gone {where}. This text may already have been charged. "
                        "Read it again to order it once more.", True, True), False
    if status in (400, 422) and code == "invalid_request":
        return ApiError(f"{detail or 'Aniwaffle could not read this text.'} {where}", True), False
    return ApiError(f"{detail or 'Aniwaffle answered with an error.'} {where}"), again or (not info and status >= 500)


def characters(text: str) -> int:
    """Counts like the API, which takes an emoji for two."""
    return len(text.encode("utf-16-le")) // 2


def voices(key: str) -> list[tuple[str, str]]:
    """(id, label) of every voice that can be saved to a card, built-in voices first."""
    try:
        status, _, body = _ask(Run(), "GET", "/voices", key, 4 << 20)
    except requests.RequestException as exc:
        raise ApiError("Could not reach aniwaffle.com. Check your connection.") from exc
    if status != 200:
        raise _explain(status, body, key, "")[0]
    needed = {FORMAT, "pcm_24000", "pcm_48000"}  # the list also names voices of other suppliers, which do not work here
    rights = {"allowed": "", "prohibited": " (non-commercial)"}
    try:
        found = [v for v in json.loads(body)["voices"]
                 if v.get("output_formats") is None or needed <= set(v["output_formats"])]
        found.sort(key=lambda v: (not v["id"].startswith("builtin_"), v["name"].lower()))
        found = [(v["id"], v["name"] + rights.get(v.get("commercial_use"), " (licence not stated)")) for v in found]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ApiError("Aniwaffle sent a voice list that this add-on cannot read. Try again later.") from exc
    if not found:
        raise ApiError("This key has no voice that can be saved to a card.")
    return found


_orders: dict[tuple, str] = {}  # order numbers by note, text, voice and model


def forget(*order) -> None:
    """The audio is saved, or the person has read that it is gone. Reading this again is a new order."""
    _orders.pop(order, None)


def speak(key: str, nid: int, text: str, voice: str, model: str, run: Run) -> bytes:
    """Audio for the text of one note. Waits and retries when busy.

    Every try has the same order number until forget() is called, so it is charged once.
    """
    headers = {"Idempotency-Key": _orders.setdefault((nid, text, voice, model), str(uuid.uuid4()))}
    body = {"text": text, "voice_id": voice, "model": model, "output_format": FORMAT}
    for attempt in range(ATTEMPTS):
        wait = float(2**attempt)
        try:
            status, answer, audio = _ask(run, "POST", "/tts", key, AUDIO_LIMIT, headers, json=body)
        except requests.RequestException:
            error = ApiError("Could not reach aniwaffle.com. Check your connection.")
        else:
            if status == 200:
                if audio[:1] != b"\xff" or len(audio) < 8:  # every AAC frame starts with this
                    raise ApiError("Aniwaffle returned no audio.", True)
                return audio
            error, again = _explain(status, audio, key, text)
            if not again:
                raise error
            try:
                wait = max(wait, float(answer.get("Retry-After", 0)))
            except ValueError:
                pass
        if run.cancelled or attempt < ATTEMPTS - 1 and run.ended.wait(min(wait, 60)):
            raise Stopped
    raise error
