"""Reads many texts with at most three requests at once. No Anki or Qt here."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Hashable

from .api import ApiError, Run, Stopped

PARALLEL = 3


class Worker:
    """Calls on_result(id, audio) and on_error(id, error) per text, then on_done() once.

    All three are called from worker threads. An error that ends the run starts nothing new;
    answers on their way are still delivered. cancel() does not wait for those either.
    """

    def __init__(
        self,
        jobs: list[tuple[Hashable, str]],
        speak: Callable[[Hashable, str, Run], bytes],
        on_result: Callable[[Hashable, bytes], None],
        on_error: Callable[[Hashable, ApiError], None],
        on_done: Callable[[], None],
    ):
        self._jobs = deque(jobs)
        self._speak = speak
        self._on_result, self._on_error, self._on_done = on_result, on_error, on_done
        self._run = Run()
        self._lock = threading.Lock()
        self._alive = min(PARALLEL, len(jobs))

    def start(self) -> None:
        if not self._alive:
            self._on_done()
        for _ in range(self._alive):
            threading.Thread(target=self._loop, daemon=True).start()

    def cancel(self) -> None:
        self._run.cancel()

    def _loop(self) -> None:
        while not self._run.ended.is_set():
            try:
                job, text = self._jobs.popleft()
            except IndexError:
                break
            try:
                self._on_result(job, self._speak(job, text, self._run))
            except Stopped:
                break
            except Exception as exc:
                if self._run.cancelled:  # a connection that is closed under a read can fail in many ways
                    break
                error = exc if isinstance(exc, ApiError) else ApiError(f"Unexpected error ({type(exc).__name__}).")
                if not error.note_only:
                    self._run.end()
                self._on_error(job, error)
        with self._lock:
            self._alive -= 1
            last = self._alive == 0
        if last:
            self._on_done()
