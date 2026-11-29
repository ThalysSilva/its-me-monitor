"""Recent readings and the foreground-only measurement scheduler."""

import socket
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import ceil
from statistics import median
from time import monotonic

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from .probes import Attempt, ProbeUnavailable, SendGate, probe
from .settings import HOST, MIN_INTERVAL_MS

HISTORY_SECONDS = 60
ISSUE_SECONDS = 5
MIN_BASELINE_RESPONSES = 3
MAX_PROBES = 16
MAX_TIMER_MS = 2_147_000_000

STATE_LABELS = {
    "paused": "Pausado",
    "testing": "Testando conexão",
    "stable": "Conexão estável",
    "unstable": "Conexão oscilando",
    "lost": "Sem resposta",
    "unavailable": "Teste indisponível",
}


@dataclass(frozen=True)
class Reading:
    state: str
    latency_ms: float | None
    failures: int
    total: int
    error: str = ""


class History:
    def __init__(self):
        self.samples = deque()
        self.last = None
        self.last_issue = float("-inf")
        self.failures_in_a_row = 0
        self.has_baseline = False

    def start(self):
        self.last = None
        self.last_issue = float("-inf")
        self.failures_in_a_row = 0
        self.has_baseline = False

    def _prune(self, timestamp):
        while self.samples and self.samples[0].sent_at < timestamp - HISTORY_SECONDS:
            self.samples.popleft()

    def record(self, attempt, threshold):
        self._prune(attempt.sent_at)
        replies = [sample.latency_ms for sample in self.samples if sample.latency_ms is not None]
        self.has_baseline = len(replies) >= MIN_BASELINE_RESPONSES
        self.last = attempt.latency_ms
        if self.last is None:
            self.last_issue = attempt.sent_at
            self.failures_in_a_row += 1
        else:
            self.failures_in_a_row = 0
            if self.has_baseline and self.last - median(replies) >= threshold:
                self.last_issue = attempt.sent_at
        self.samples.append(attempt)

    def reading(self, timestamp, active, failure_count, error):
        self._prune(timestamp)
        missing = sum(sample.latency_ms is None for sample in self.samples)
        state = "testing"
        if not active:
            state = "paused"
        elif error:
            state = "unavailable"
        elif self.failures_in_a_row >= failure_count:
            state = "lost"
        elif timestamp - self.last_issue <= ISSUE_SECONDS:
            state = "unstable"
        elif self.has_baseline and len(self.samples) - missing > MIN_BASELINE_RESPONSES:
            state = "stable"
        return Reading(state, self.last if active and not error else None, missing, len(self.samples), error)


class Monitor(QObject):
    updated = Signal(object)
    _resolved = Signal(object)
    _probed = Signal(object)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.history = History()
        self.active = False
        self._session = 0
        self._gate = SendGate()
        self._pool = ThreadPoolExecutor(max_workers=MAX_PROBES + 1, thread_name_prefix="ping")
        self._resolving = False
        self._address = None
        self._address_expires = 0.0
        self._last_queued = float("-inf")
        self._pending = 0
        self._completed = {}
        self._next_attempt = self._next_result = 0
        self._error = ""
        self._closed = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._sample)
        self._refresh_timer = QTimer(self, interval=1000)
        self._refresh_timer.timeout.connect(self.publish)
        self._resolved.connect(self._accept_address, Qt.ConnectionType.QueuedConnection)
        self._probed.connect(self._accept_probe, Qt.ConnectionType.QueuedConnection)

    def set_settings(self, settings):
        if settings.spike_ms != self.settings.spike_ms:
            # Earlier spikes were classified using the previous threshold.
            self.history.last_issue = float("-inf")
        self.settings = settings
        if self.active and self._address is not None:
            self._sample()
        self.publish()

    def set_active(self, active):
        if self._closed or self.active == active:
            return
        self.active = active
        self._session += 1
        self._gate.set_session(self._session if active else None)
        self._next_attempt = self._next_result = 0
        self._completed.clear()
        self._error = ""
        self.history.start()
        if active:
            self._last_queued = float("-inf")
            if monotonic() >= self._address_expires:
                self._address = None
            self._refresh_timer.start()
            self._sample()
        else:
            self._timer.stop()
            self._refresh_timer.stop()
        self.publish()

    def _sample(self):
        if not self.active:
            return
        if self._address is None:
            if not self._resolving:
                self._resolving = True
                future = self._pool.submit(socket.gethostbyname, HOST)
                future.add_done_callback(lambda result: self._deliver(self._resolved, result))
            return

        now = monotonic()
        due = self._last_queued + self.settings.interval_ms / 1000
        if due > now:
            self._timer.start(ceil(min(MAX_TIMER_MS, (due - now) * 1000)))
            return
        if self._pending >= MAX_PROBES:
            self._timer.start(MIN_INTERVAL_MS)
            return

        session = self._session
        attempt = self._next_attempt
        self._next_attempt += 1
        self._pending += 1
        self._last_queued = now
        future = self._pool.submit(probe, self._address, attempt, lambda: self._gate.begin(session))
        future.add_done_callback(lambda result: self._deliver(self._probed, result, session, attempt))
        self._timer.start(ceil(min(MAX_TIMER_MS, self.settings.interval_ms)))

    def _deliver(self, signal, future, *metadata):
        if not self._closed:
            signal.emit((*metadata, future))

    def _accept_address(self, message):
        self._resolving = False
        if self._closed:
            return
        (future,) = message
        try:
            self._address = future.result()
            self._address_expires = monotonic() + HISTORY_SECONDS
        except OSError:
            if self.active:
                self._error = f"Não foi possível encontrar {HOST}. O teste tentará novamente."
                self._timer.start(3000)
        else:
            if self.active:
                self._error = ""
                self._sample()
        self.publish()

    def _accept_probe(self, message):
        self._pending -= 1
        session, index, future = message
        if self._closed or not self.active or session != self._session:
            return
        try:
            self._completed[index] = future.result()
        except ProbeUnavailable as error:
            self._completed[index] = error
        except OSError:
            self._completed[index] = ProbeUnavailable("Não foi possível executar o teste de ping.")

        while self._next_result in self._completed:
            result = self._completed.pop(self._next_result)
            self._next_result += 1
            if isinstance(result, Attempt):
                self._error = ""
                self.history.record(result, self.settings.spike_ms)
            elif isinstance(result, ProbeUnavailable):
                self._error = str(result)
                self._timer.start(3000)
        self.publish()

    def publish(self):
        self.updated.emit(self.history.reading(
            monotonic(), self.active, self.settings.failure_count, self._error if self.active else "",
        ))

    def shutdown(self):
        self.set_active(False)
        self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=True)
