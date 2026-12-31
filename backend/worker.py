"""One background thread that runs transcriptions in order.

ThreadPoolExecutor is not used because Python joins its threads at exit: Ctrl+C with a transcription running would
leave the server alive until the model finished. This thread is a daemon, so the process can always stop.
"""
from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)


class SerialWorker:
    def __init__(self, name: str):
        self._name = name
        self._tasks: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._closed = False

    def submit(self, task: Callable[..., Any], *args: Any) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("The worker is shutting down")
            self._tasks.put((task, args))
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                self._thread.start()

    def _run(self) -> None:
        while (item := self._tasks.get()) is not None:
            task, args = item
            try:
                task(*args)
            except BaseException:  # this is the only thread; if it ends, every later task waits for ever
                logger.exception("A background task failed")

    def shutdown(self, wait: bool = True, timeout: float | None = None) -> bool:
        """Take no more work, finish what is queued, and report whether the thread ended within `timeout`."""
        with self._lock:
            if not self._closed:
                self._closed = True
                self._tasks.put(None)
            thread = self._thread
        if thread is None:
            return True
        if wait:
            thread.join(timeout)
        return not thread.is_alive()
