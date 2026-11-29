"""ICMP echo on Windows and Linux, with no shell or elevated privileges."""

import ctypes
import errno
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
from time import monotonic, sleep

from .settings import MIN_INTERVAL_MS

TIMEOUT_MS = 1200
PAYLOAD = b"MonitorConexao"
_LINUX_TIME = re.compile(rb"time[=<]\s*(\d+(?:\.\d+)?)\s*ms")


@dataclass(frozen=True)
class Attempt:
    sent_at: float
    latency_ms: float | None


class ProbeUnavailable(Exception):
    """Local support for ICMP is unavailable."""


class SendGate:
    def __init__(self):
        self._lock = Lock()
        self._session = None
        self._last_send = float("-inf")

    def set_session(self, session):
        with self._lock:
            self._session = session

    def begin(self, session):
        while True:
            with self._lock:
                if self._session != session:
                    return None
                now = monotonic()
                wait = MIN_INTERVAL_MS / 1000 - (now - self._last_send)
                if wait <= 0:
                    self._last_send = now
                    return now
            sleep(wait)


def probe(address, sequence, begin):
    if sys.platform == "win32":
        return _windows_probe(address, begin)
    if sys.platform.startswith("linux"):
        return _linux_probe(address, sequence, begin)
    raise ProbeUnavailable("O teste de ping está disponível no Windows e no Linux.")


def _linux_probe(address, sequence, begin):
    try:
        connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
    except OSError as error:
        if error.errno in (errno.EACCES, errno.EPERM, errno.EPROTONOSUPPORT):
            return _linux_command(address, begin)
        raise ProbeUnavailable("O Linux não conseguiu abrir uma conexão ICMP.") from error

    with connection:
        sequence &= 0xFFFF
        request = struct.pack("!BBHHH", 8, 0, 0, 0, sequence) + PAYLOAD
        sent_at = begin()
        if sent_at is None:
            return None
        deadline = sent_at + TIMEOUT_MS / 1000
        try:
            connection.sendto(request, (address, 0))
            while (remaining := deadline - monotonic()) > 0:
                connection.settimeout(remaining)
                reply, source = connection.recvfrom(256)
                if (len(reply) >= 8 and reply[0] == 0 and source[0] == address
                        and int.from_bytes(reply[6:8], "big") == sequence and reply[8:] == PAYLOAD):
                    return Attempt(sent_at, (monotonic() - sent_at) * 1000)
        except OSError:
            pass
        return Attempt(sent_at, None)


def _linux_command(address, begin):
    executable = shutil.which("ping")
    if executable is None:
        raise ProbeUnavailable("O teste ICMP precisa do utilitário ping neste Linux.")
    sent_at = begin()
    if sent_at is None:
        return None
    try:
        reply = subprocess.run(
            [executable, "-n", "-c", "1", "-W", "1", address],
            capture_output=True, timeout=TIMEOUT_MS / 1000,
            env={**os.environ, "LC_ALL": "C"}, check=False,
        )
    except subprocess.TimeoutExpired:
        return Attempt(sent_at, None)
    except OSError as error:
        raise ProbeUnavailable("O Linux não conseguiu executar o utilitário ping.") from error
    result = _LINUX_TIME.search(reply.stdout) if reply.returncode == 0 else None
    if reply.returncode == 2 and b"permitted" in reply.stderr:
        raise ProbeUnavailable("O Linux não concedeu permissão para enviar pings.")
    return Attempt(sent_at, float(result[1]) if result else None)


@lru_cache(maxsize=1)
def _icmp_api():
    if sys.platform != "win32":
        raise ProbeUnavailable("A API de ICMP do Windows está indisponível neste sistema.")
    from ctypes import wintypes

    api = ctypes.WinDLL("iphlpapi", use_last_error=True)
    api.IcmpCreateFile.argtypes = []
    api.IcmpCreateFile.restype = wintypes.HANDLE
    api.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    api.IcmpCloseHandle.restype = wintypes.BOOL
    api.IcmpSendEcho.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.WORD,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
    ]
    api.IcmpSendEcho.restype = wintypes.DWORD
    return api


def _windows_probe(address, begin):
    api = _icmp_api()
    handle = api.IcmpCreateFile()
    if not handle or handle == ctypes.c_void_p(-1).value:
        raise ProbeUnavailable("O Windows não conseguiu abrir uma conexão ICMP.")
    try:
        reply = ctypes.create_string_buffer(256)
        payload = ctypes.create_string_buffer(PAYLOAD)
        ip_address = struct.unpack("=I", socket.inet_aton(address))[0]
        sent_at = begin()
        if sent_at is None:
            return None
        received = api.IcmpSendEcho(handle, ip_address, payload, len(PAYLOAD), None,
                                    reply, len(reply), TIMEOUT_MS)
        # ICMP_ECHO_REPLY begins with IPv4 address, status and round-trip time.
        _, status, rtt = struct.unpack_from("=III", reply)
        return Attempt(sent_at, float(rtt) if received and status == 0 else None)
    finally:
        api.IcmpCloseHandle(handle)
