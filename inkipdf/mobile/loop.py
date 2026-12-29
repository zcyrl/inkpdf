"""A small event loop: the thread InkPDF's own logic runs on.

Android's main thread must never wait, but desktop dialogs return their answer
directly.  Here everything runs on one thread of its own, so ``ask`` may simply
block until the person has answered.
"""

from __future__ import annotations

import heapq
import itertools
import queue
import threading
import time
import traceback
from typing import Any, Callable


class Loop:
    def __init__(self) -> None:
        self._tasks: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._timers: list[tuple[float, int, Callable[[], None]]] = []
        self._order = itertools.count()
        self._asks: dict[int, queue.Queue[Any]] = {}
        self._ask_ids = itertools.count(1)
        self._stopped = False
        self._flushed = 0.0
        # Set by the app: deliver one event to the screen, and flush page state.
        self.send: Callable[[dict[str, Any], bytes | None], None] = lambda event, blob: None
        self.after_task: Callable[[], None] = lambda: None

    # -- any thread ------------------------------------------------------
    def post(self, task: Callable[[], None]) -> None:
        self._tasks.put(task)

    def reply(self, ask_id: int, value: Any) -> None:
        waiting = self._asks.get(ask_id)
        if waiting is not None:
            waiting.put(value)

    def stop(self) -> None:
        self._stopped = True
        self._tasks.put(None)
        for waiting in list(self._asks.values()):
            waiting.put(None)

    # -- loop thread -----------------------------------------------------
    def at(self, delay: float, task: Callable[[], None]) -> None:
        heapq.heappush(self._timers, (time.monotonic() + delay, next(self._order), task))

    def ask(self, kind: str, **fields: Any) -> Any:
        """Show a dialog and wait for its answer; None means cancelled."""
        if self._stopped:
            return None
        ask_id = next(self._ask_ids)
        answer: queue.Queue[Any] = queue.Queue()
        self._asks[ask_id] = answer
        try:
            self.after_task()     # the screen should be current behind the dialog
            self.send({"type": "ask", "id": ask_id, "kind": kind, **fields}, None)
            return answer.get()
        finally:
            del self._asks[ask_id]

    def _run(self, task: Callable[[], None]) -> None:
        try:
            task()
            # Many finger moves may be waiting: draw the result of all of them
            # once, but never let a steady stream hold the picture back.
            now = time.monotonic()
            if self._tasks.empty() or now - self._flushed > 0.03:
                self.after_task()
                self._flushed = now
        except Exception as exc:
            traceback.print_exc()
            self.send({"type": "flash", "text": f"Something went wrong: {exc}"}, None)

    def step(self, timeout: float = 0.5) -> bool:
        """Run what is due.  Returns False once stopped."""
        now = time.monotonic()
        while self._timers and self._timers[0][0] <= now:
            self._run(heapq.heappop(self._timers)[2])
        if self._timers:
            timeout = min(timeout, max(0.0, self._timers[0][0] - time.monotonic()))
        try:
            task = self._tasks.get(timeout=timeout)
        except queue.Empty:
            return not self._stopped
        if task is not None:
            self._run(task)
        return not self._stopped

    def run(self) -> None:
        while self.step():
            pass

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self.run, name="inkpdf-ui", daemon=True)
        thread.start()
        return thread


# Timers and dialogs are created all over the shared code without being handed
# a loop, exactly as with Qt.
LOOP = Loop()
