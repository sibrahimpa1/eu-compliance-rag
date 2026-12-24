"""The background worker: runs due jobs every few seconds (retries included) and starts the nightly
comparison with EUR-Lex at the hour in the settings. stop() lets the current job finish."""
import logging
import threading
import time

log = logging.getLogger("worker")


class Worker:
    def __init__(self, jobs, clock=time.time, every=2.0, nightly=None, hour=None):
        self.jobs, self.clock, self.every, self.nightly, self.hour = jobs, clock, every, nightly, hour
        self._stop, self._thread = threading.Event(), None

    def tick(self):
        if self.nightly and time.gmtime(self.clock()).tm_hour == self.hour():
            self.nightly(time.strftime("%Y-%m-%d", time.gmtime(self.clock())))   # keyed by day: once a night
        return self.jobs.run_due(limit=20)

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001 - one bad round must not end the worker
                log.error("worker round failed", extra={"ctx": {"error": type(e).__name__}})
            self._stop.wait(self.every)

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="clause-worker", daemon=True)
        self._thread.start()
        return self

    def alive(self):
        return bool(self._thread and self._thread.is_alive())

    def stop(self, timeout=30):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
