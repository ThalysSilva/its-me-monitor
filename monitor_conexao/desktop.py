"""Desktop launchers, optional autostart and single-instance activation."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, sleep

from PySide6.QtCore import QLockFile, QObject, QStandardPaths, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .settings import APP_ID, APP_NAME


def command(*arguments):
    if getattr(sys, "frozen", False):
        return [sys.executable, *arguments]
    script = Path(__file__).resolve().parents[1] / "run_monitor.py"
    entry = [str(script)] if script.is_file() else ["-m", "monitor_conexao"]
    executable = Path(sys.executable)
    if sys.platform == "win32" and executable.with_name("pythonw.exe").is_file():
        executable = executable.with_name("pythonw.exe")
    return [str(executable), *entry, *arguments]


def _desktop_path(autostart):
    if autostart:
        folder = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart"
    else:
        folder = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
    return folder / f"{APP_ID}.desktop"


def _desktop_argument(argument):
    # Desktop entries unescape the value before parsing quoted Exec arguments.
    escaped = argument.replace("\\", "\\\\\\\\").replace('"', '\\\\"')
    escaped = escaped.replace("$", "\\\\$").replace("`", "\\\\`").replace("%", "%%")
    return f'"{escaped}"'


def _write_desktop_entry(autostart):
    path = _desktop_path(autostart)
    invocation = command("--background" if autostart else "--show")
    action = " ".join(map(_desktop_argument, invocation))
    contents = (f"[Desktop Entry]\nType=Application\nName={APP_NAME}\nExec={action}\n"
                "Icon=network-transmit-receive\nTerminal=false\nCategories=Network;Utility;\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == contents:
        return
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(contents)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def install_launcher():
    if sys.platform.startswith("linux"):
        _write_desktop_entry(autostart=False)


_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_enabled():
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
                return bool(winreg.QueryValueEx(key, APP_ID)[0])
        except FileNotFoundError:
            return False
    return _desktop_path(autostart=True).is_file()


def set_autostart(enabled):
    if sys.platform == "win32":
        import winreg

        if enabled:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
                winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ, subprocess.list2cmdline(command("--background")))
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, APP_ID)
            except FileNotFoundError:
                pass
    elif enabled:
        _write_desktop_entry(autostart=True)
    else:
        _desktop_path(autostart=True).unlink(missing_ok=True)


class Instance(QObject):
    requested = Signal(bytes)

    def __init__(self, parent=None):
        super().__init__(parent)
        directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        directory.mkdir(parents=True, exist_ok=True)
        identifier = hashlib.sha256(os.fsencode(directory)).hexdigest()[:16]
        self.name = f"monitor-conexao-{identifier}"
        self.lock = QLockFile(str(directory / "instance.lock"))
        self.lock.setStaleLockTime(0)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._accept)

    def start(self, request):
        deadline = monotonic() + 2
        while True:
            if self.lock.tryLock(0):
                QLocalServer.removeServer(self.name)
                if not self.server.listen(self.name):
                    self.lock.unlock()
                    raise OSError(self.server.errorString())
                return True
            if request == b"B":
                return False
            connection = QLocalSocket()
            connection.connectToServer(self.name)
            if connection.waitForConnected(100):
                connection.write(request)
                connection.flush()
                if connection.bytesToWrite():
                    connection.waitForBytesWritten(300)
                connection.disconnectFromServer()
                return False
            if monotonic() >= deadline:
                raise OSError("O programa já está em execução e demorou para responder.")
            sleep(0.05)

    def _accept(self):
        while self.server.hasPendingConnections():
            connection = self.server.nextPendingConnection()
            connection.readyRead.connect(lambda connection=connection: self._read(connection))
            connection.disconnected.connect(connection.deleteLater)
            self._read(connection)

    def _read(self, connection):
        request = bytes(connection.readAll())[:1]
        if request in (b"S", b"T"):
            self.requested.emit(request)
        if request:
            connection.disconnectFromServer()

    def close(self):
        self.server.close()
        self.lock.unlock()
