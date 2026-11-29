"""Global shortcuts using Win32, X11, or the Wayland desktop portal."""

import asyncio
import ctypes
import os
import sys
from collections.abc import Sequence
from threading import Thread
from typing import cast
from uuid import uuid4

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QKeyCombination,
    QObject,
    QSocketNotifier,
    Qt,
    Signal,
)
from PySide6.QtGui import QKeySequence

MODIFIERS = {
    Qt.KeyboardModifier.ControlModifier: (0x0002, 4, "CTRL"),
    Qt.KeyboardModifier.AltModifier: (0x0001, 8, "ALT"),
    Qt.KeyboardModifier.ShiftModifier: (0x0004, 1, "SHIFT"),
    Qt.KeyboardModifier.MetaModifier: (0x0008, 64, "LOGO"),
}

SPECIAL_KEYS = {
    Qt.Key.Key_Space: (0x20, "space"), Qt.Key.Key_Tab: (0x09, "Tab"),
    Qt.Key.Key_Return: (0x0D, "Return"), Qt.Key.Key_Backspace: (0x08, "BackSpace"),
    Qt.Key.Key_Escape: (0x1B, "Escape"), Qt.Key.Key_Delete: (0x2E, "Delete"),
    Qt.Key.Key_Insert: (0x2D, "Insert"), Qt.Key.Key_Home: (0x24, "Home"),
    Qt.Key.Key_End: (0x23, "End"), Qt.Key.Key_PageUp: (0x21, "Page_Up"),
    Qt.Key.Key_PageDown: (0x22, "Page_Down"), Qt.Key.Key_Left: (0x25, "Left"),
    Qt.Key.Key_Up: (0x26, "Up"), Qt.Key.Key_Right: (0x27, "Right"),
    Qt.Key.Key_Down: (0x28, "Down"),
}
REGISTRATION_ERROR = "O sistema recusou esse atalho. Ele pode estar reservado ou em uso."


def wayland_session():
    return bool(sys.platform.startswith("linux") and (
        os.environ.get("XDG_SESSION_TYPE") == "wayland" or os.environ.get("WAYLAND_DISPLAY")
    ))


def shortcut_parts(value):
    sequence = QKeySequence.fromString(str(value), QKeySequence.SequenceFormat.PortableText)
    if sequence.count() != 1:
        raise ValueError("Pressione uma combinação de teclas.")
    # PySide6 exposes indexing at runtime, but its QKeySequence stub omits it.
    combination = cast(Sequence[QKeyCombination], sequence)[0]
    modifiers = [mapping for modifier, mapping in MODIFIERS.items()
                 if combination.keyboardModifiers() & modifier]
    if not modifiers:
        raise ValueError("Inclua Ctrl, Alt, Shift ou Super na combinação.")

    key = combination.key()
    if Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
        codes = (key.value, chr(key.value).lower())
    elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
        offset = key.value - Qt.Key.Key_F1.value
        codes = (0x70 + offset, f"F{offset + 1}")
    elif key in SPECIAL_KEYS:
        codes = SPECIAL_KEYS[key]
    else:
        raise ValueError("Use uma letra, número, tecla de função ou de navegação.")
    return sequence.toString(QKeySequence.SequenceFormat.PortableText), modifiers, codes


def normalize_shortcut(value):
    return shortcut_parts(value)[0]


class UnavailableShortcut:
    def register(self, shortcut, callback):
        callback("O ambiente gráfico não disponibilizou um atalho global.", "")

    def close(self):
        pass


if sys.platform == "win32":
    class WindowsShortcut(QAbstractNativeEventFilter):
        def __init__(self, application, activated):
            super().__init__()
            from ctypes import wintypes

            self._app = application
            self._activated = activated
            self._message_type = wintypes.MSG
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            self._user32.RegisterHotKey.restype = wintypes.BOOL
            self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            self._user32.UnregisterHotKey.restype = wintypes.BOOL
            self._id = None
            self._current = None
            application.installNativeEventFilter(self)

        def register(self, shortcut, callback):
            portable, modifiers, (key, _) = shortcut_parts(shortcut)
            if portable == self._current:
                callback("", portable)
                return
            identifier = 2 if self._id == 1 else 1
            flags = sum(modifier[0] for modifier in modifiers) | 0x4000  # MOD_NOREPEAT
            if not self._user32.RegisterHotKey(None, identifier, flags, key):
                callback(REGISTRATION_ERROR, "")
                return
            if self._id is not None:
                self._user32.UnregisterHotKey(None, self._id)
            self._id, self._current = identifier, portable
            callback("", portable)

        def nativeEventFilter(self, event_type, message):
            if event_type in (b"windows_dispatcher_MSG", b"windows_generic_MSG"):
                event = self._message_type.from_address(int(message))
                if event.message == 0x0312 and event.wParam == self._id:  # WM_HOTKEY
                    self._activated()
                    return True, 0
            return False, 0

        def close(self):
            if self._id is not None:
                self._user32.UnregisterHotKey(None, self._id)
            self._app.removeNativeEventFilter(self)


if sys.platform == "linux":
    from dbus_next.aio.message_bus import MessageBus
    from dbus_next.constants import MessageType
    from dbus_next.errors import AuthError, DBusError
    from dbus_next.message import Message
    from dbus_next.signature import Variant
    from Xlib import XK, X, display, error
    from Xlib.error import DisplayError

    class X11Shortcut(QObject):
        def __init__(self, activated, parent=None):
            super().__init__(parent)
            self._x, self._keys, self._errors = X, XK, error
            self._display = display.Display()
            self._roots = [self._display.screen(index).root for index in range(self._display.screen_count())]
            self._activated = activated
            self._binding = None
            self._pressed = False
            self._released_at = None
            self._notifier = QSocketNotifier(self._display.fileno(), QSocketNotifier.Type.Read, self)
            self._notifier.activated.connect(self._read_events)

        def _locks(self):
            num_lock = self._display.keysym_to_keycode(self._keys.string_to_keysym("Num_Lock"))
            modifier_map = self._display.get_modifier_mapping()
            num_mask = next((1 << index for index, codes in enumerate(modifier_map) if num_lock in codes), 0)
            return {0, self._x.LockMask, num_mask, self._x.LockMask | num_mask}

        def register(self, shortcut, callback):
            portable, modifiers, (_, symbol) = shortcut_parts(shortcut)
            keycode = self._display.keysym_to_keycode(self._keys.string_to_keysym(symbol))
            if not keycode:
                callback("Essa tecla não está disponível no layout atual.", "")
                return
            flags = sum(modifier[1] for modifier in modifiers)
            masks = {flags | extra for extra in self._locks()}
            desired = {(keycode, mask) for mask in masks}
            current = self._binding or set()
            additions = desired - current
            errors = []
            for root in self._roots:
                for key, mask in additions:
                    request_error = self._errors.CatchError(self._errors.BadAccess)
                    root.grab_key(key, mask, False, self._x.GrabModeAsync, self._x.GrabModeAsync,
                                  onerror=request_error)
                    errors.append(request_error)
            self._display.sync()
            if any(error.get_error() for error in errors):
                self._ungrab(additions)
                callback(REGISTRATION_ERROR, "")
                return
            self._ungrab(current - desired)
            self._binding = desired
            self._pressed = False
            self._released_at = None
            callback("", portable)

        def _ungrab(self, binding):
            for root in self._roots:
                for key, mask in binding:
                    root.ungrab_key(key, mask)
            self._display.flush()

        def _read_events(self, *_):
            while self._display.pending_events():
                event = self._display.next_event()
                if event.type == self._x.KeyRelease:
                    self._pressed = False
                    self._released_at = event.time
                elif (event.type == self._x.KeyPress and self._binding
                      and any(key == event.detail for key, _ in self._binding)):
                    if not self._pressed and event.time != self._released_at:
                        self._activated()
                    self._pressed = True

        def close(self):
            self._notifier.setEnabled(False)
            self._display.close()


    class PortalError(Exception):
        pass


    class WaylandShortcut(QObject):
        _finished = Signal(object)
        _pressed = Signal()
        _service = "org.freedesktop.portal.Desktop"
        _path = "/org/freedesktop/portal/desktop"
        _interface = "org.freedesktop.portal.GlobalShortcuts"

        def __init__(self, activated, parent=None):
            super().__init__(parent)
            self._loop = asyncio.new_event_loop()
            self._bus: MessageBus | None = None
            self._session = None
            self._responses = {}
            self._closed = False
            self._current = None
            self._effective = ""
            self._finished.connect(self._report, Qt.ConnectionType.QueuedConnection)
            self._pressed.connect(activated, Qt.ConnectionType.QueuedConnection)
            self._thread = Thread(target=self._run, name="shortcut-portal", daemon=True)
            self._thread.start()

        def _run(self):
            asyncio.set_event_loop(self._loop)
            self._loop.run_forever()
            pending = asyncio.all_tasks(self._loop)
            for task in pending:
                task.cancel()
            if pending:
                self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self._loop.close()

        def register(self, shortcut, callback):
            portable, modifiers, (_, symbol) = shortcut_parts(shortcut)
            if portable == self._current and self._session:
                callback("", self._effective)
                return
            trigger = "+".join([modifier[2] for modifier in modifiers] + [symbol])
            future = asyncio.run_coroutine_threadsafe(self._register(trigger), self._loop)
            future.add_done_callback(lambda result: self._finish(result, portable, callback))

        def _finish(self, result, portable, callback):
            if not self._closed:
                self._finished.emit((result, portable, callback))

        def _report(self, message):
            result, portable, callback = message
            if self._closed:
                return
            try:
                self._effective = result.result() or portable
            except (PortalError, asyncio.TimeoutError, OSError) as error:
                callback(str(error) or "O portal demorou para confirmar o atalho.", "")
            except (AuthError, DBusError, EOFError, KeyError, RuntimeError, TypeError, ValueError):
                callback("Seu ambiente Wayland não disponibilizou o atalho global.", "")
            else:
                self._current = portable
                callback("", self._effective)

        async def _connect(self):
            if self._bus is not None:
                return
            bus = await asyncio.wait_for(MessageBus().connect(), 5)
            bus.add_message_handler(self._message)
            try:
                for interface, member in (("Request", "Response"), ("GlobalShortcuts", "Activated")):
                    rule = (f"type='signal',sender='{self._service}',"
                            f"interface='org.freedesktop.portal.{interface}',member='{member}'")
                    await self._call(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus",
                                     "org.freedesktop.DBus", "AddMatch", "s", [rule])
            except Exception:
                bus.disconnect()
                raise
            self._bus = bus

        async def _call(self, bus: MessageBus, destination, path, interface, member, signature="", body=None):
            reply = await asyncio.wait_for(bus.call(Message(destination=destination, path=path,
                                                            interface=interface, member=member,
                                                            signature=signature, body=body or [])), 8)
            if reply is None or reply.message_type == MessageType.ERROR:
                raise PortalError("O ambiente Wayland não conseguiu registrar o atalho global.")
            return reply.body

        async def _request(self, member, signature, *parameters, **option_values):
            bus = self._bus
            if bus is None or bus.unique_name is None:
                raise PortalError("O portal de atalhos globais está desconectado.")
            token = "request" + uuid4().hex
            sender = bus.unique_name.lstrip(":").replace(".", "_")
            expected_path = f"{self._path}/request/{sender}/{token}"
            response = self._loop.create_future()
            self._responses[expected_path] = response
            path = expected_path
            options = {"handle_token": Variant("s", token),
                       **{key: Variant("s", value) for key, value in option_values.items()}}
            try:
                (path,) = await self._call(bus, self._service, self._path, self._interface,
                                           member, signature, [*parameters, options])
                self._responses[path] = response
                code, results = await asyncio.wait_for(response, 45)
                if code:
                    raise PortalError("O atalho não foi confirmado no painel do sistema.")
                return results
            finally:
                self._responses.pop(expected_path, None)
                self._responses.pop(path, None)

        def _message(self, message):
            if message.message_type != MessageType.SIGNAL:
                return False
            if message.interface == "org.freedesktop.portal.Request" and message.member == "Response":
                response = self._responses.get(message.path)
                if response is not None and not response.done():
                    response.set_result(message.body)
            elif (message.interface == self._interface and message.member == "Activated"
                  and message.body[:2] == [self._session, "toggle-overlay"] and not self._closed):
                self._pressed.emit()
            return False

        async def _register(self, trigger):
            await self._connect()
            results = await self._request("CreateSession", "a{sv}", session_handle_token="session" + uuid4().hex)
            session = results["session_handle"].value
            try:
                shortcuts = [["toggle-overlay", {
                    "description": Variant("s", "Mostrar ou esconder a sobreposição"),
                    "preferred_trigger": Variant("s", trigger),
                }]]
                results = await self._request("BindShortcuts", "oa(sa{sv})sa{sv}", session, shortcuts, "")
                bound = dict(results["shortcuts"].value)
                if "toggle-overlay" not in bound:
                    raise PortalError(REGISTRATION_ERROR)
                description = bound["toggle-overlay"].get("trigger_description")
            except Exception:
                await self._close_session(session)
                raise
            old_session, self._session = self._session, session
            if old_session:
                await self._close_session(old_session)
            return description.value if description else ""

        async def _close_session(self, session):
            bus = self._bus
            if bus is None:
                return
            try:
                await self._call(bus, self._service, session, "org.freedesktop.portal.Session", "Close")
            except (PortalError, asyncio.TimeoutError):
                pass

        def close(self):
            self._closed = True

            def stop():
                if self._bus:
                    self._bus.disconnect()
                self._loop.stop()

            self._loop.call_soon_threadsafe(stop)
            self._thread.join(timeout=0.5)


def create_shortcut(application, activated):
    if sys.platform == "win32":
        return WindowsShortcut(application, activated)
    if sys.platform == "linux":
        if wayland_session():
            return WaylandShortcut(activated, application)
        if os.environ.get("DISPLAY"):
            try:
                return X11Shortcut(activated, application)
            except (DisplayError, OSError):
                pass
    return UnavailableShortcut()
