"""Desktop entry point and coordination between windows and measurement."""

import argparse
import os
import sys

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .desktop import Instance, install_launcher
from .measurement import Monitor
from .settings import APP_ID, APP_NAME, APP_STORAGE_NAME, load_settings, store_settings
from .shortcuts import create_shortcut, normalize_shortcut, wayland_session
from .windows import MainWindow, Overlay, SettingsDialog, monitor_icon


class Application(QObject):
    def __init__(self, app, instance):
        super().__init__(app)
        self.app = app
        self.instance = instance
        self.settings = load_settings(QSettings(), normalize_shortcut)
        self.dialog = None
        self.tray = None
        self.shortcut_info = "Aguardando o registro do atalho…"
        self.shortcut_pending = False

        self.monitor = Monitor(self.settings, self)
        self.window = MainWindow()
        self.overlay = Overlay(self.settings.opacity)
        self.window.installEventFilter(self)
        self.window.show_overlay.connect(self.toggle_overlay)
        self.window.show_settings.connect(self.show_settings)
        self.window.quit_app.connect(app.quit)
        self.overlay.visibility_changed.connect(self._overlay_changed)
        self.monitor.updated.connect(self.window.set_reading)
        self.monitor.updated.connect(self.overlay.set_reading)
        self.monitor.publish()

        self._check_focus = QTimer(self)
        self._check_focus.setSingleShot(True)
        self._check_focus.timeout.connect(self._sync_measurement)
        app.focusWindowChanged.connect(lambda _: self._check_focus.start(0))
        self.instance.requested.connect(self.open)
        self.shortcut = create_shortcut(app, self.toggle_overlay)
        self._setup_tray()
        app.aboutToQuit.connect(self.close)

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self.app.windowIcon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu(self.window)
        menu.addAction("Abrir monitor", self.show_main)
        self._tray_overlay = menu.addAction("Mostrar sobreposição", self.toggle_overlay)
        menu.addAction("Configurações", self.show_settings)
        menu.addSeparator()
        menu.addAction("Sair", self.app.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_main()

    def open(self, request):
        if request == b"T":
            self.toggle_overlay()
        elif request == b"S":
            self.show_main()

    def show_main(self):
        if self.window.isMinimized():
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.activateWindow()
        self._check_focus.start(0)

    def toggle_overlay(self):
        if self.overlay.isVisible():
            self.overlay.hide()
        else:
            self.overlay.show_overlay()

    def _overlay_changed(self, visible):
        label = "Esconder sobreposição" if visible else "Mostrar sobreposição"
        self.window.overlay_button.setText(label)
        if self.tray is not None:
            self._tray_overlay.setText(label)
        self._sync_measurement()

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() in (
            QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.WindowActivate,
            QEvent.Type.WindowDeactivate, QEvent.Type.WindowStateChange,
        ):
            if event.type() in (QEvent.Type.Hide, QEvent.Type.WindowDeactivate) and not self.overlay.isVisible():
                self.monitor.set_active(False)
            self._check_focus.start(0)
        return super().eventFilter(watched, event)

    def _sync_measurement(self):
        foreground = self.window.isVisible() and not self.window.isMinimized() and self.window.isActiveWindow()
        self.monitor.set_active(foreground or self.overlay.isVisible())

    def load_shortcut(self):
        self.shortcut_pending = True

        def registered(error, shortcut):
            self.shortcut_pending = False
            self.shortcut_info = error or f"Atalho ativo: {shortcut}"
            if self.dialog is not None:
                self.dialog.set_shortcut_info(self.shortcut_info)

        self.shortcut.register(self.settings.shortcut, registered)

    def show_settings(self):
        self.show_main()
        if self.dialog is not None:
            self.dialog.raise_()
            return
        self.dialog = SettingsDialog(self.settings, self.window)
        self.dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.dialog.set_shortcut_info(self.shortcut_info)
        self.dialog.submit.connect(self._save_settings)
        self.dialog.finished.connect(self._dialog_finished)
        self.dialog.show()

    def _dialog_finished(self, _):
        self.dialog = None

    def _save_settings(self, settings):
        dialog = self.dialog
        if dialog is None:
            return
        if settings.shortcut == self.settings.shortcut:
            self._apply_settings(dialog, settings)
            return
        if self.shortcut_pending:
            dialog.show_error("Aguarde a confirmação do primeiro atalho pelo sistema e tente novamente.")
            return
        dialog.set_busy(True)

        def registered(error, shortcut):
            if self.dialog is not dialog:
                return
            dialog.set_busy(False)
            if error:
                dialog.tabs.setCurrentWidget(dialog.overlay_tab)
                dialog.show_error(error)
                return
            self.shortcut_info = f"Atalho ativo: {shortcut}"
            self._apply_settings(dialog, settings)

        self.shortcut.register(settings.shortcut, registered)

    def _apply_settings(self, dialog, settings):
        storage = QSettings()
        store_settings(storage, settings)
        self.settings = settings
        self.overlay.set_opacity(settings.opacity)
        self.monitor.set_settings(settings)
        if storage.status() != QSettings.Status.NoError:
            QMessageBox.warning(dialog, "Configurações",
                                "As alterações foram aplicadas nesta sessão, mas não puderam ser salvas.")
        dialog.accept()

    def close(self):
        self.monitor.shutdown()
        self.shortcut.close()
        if self.tray is not None:
            self.tray.hide()
        self.instance.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=APP_NAME)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--show", action="store_const", const=b"S", dest="request", help="abre a janela principal")
    modes.add_argument("--background", action="store_const", const=b"B", dest="request", help="inicia pausado")
    modes.add_argument("--toggle-overlay", action="store_const", const=b"T", dest="request", help="alternar a sobreposição")
    parser.set_defaults(request=b"S")
    arguments = parser.parse_args(argv)

    if wayland_session() and os.environ.get("DISPLAY"):
        # With XWayland the window manager can position the floating Qt widget.
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb;wayland")
    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_STORAGE_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("MonitorConexao")
    app.setDesktopFileName(APP_ID)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(monitor_icon())

    try:
        instance = Instance(app)
        if not instance.start(arguments.request):
            return 0
    except OSError as error:
        QMessageBox.critical(None, APP_NAME, str(error))
        return 1

    try:
        install_launcher()
    except OSError as error:
        print(f"Não foi possível criar o atalho do aplicativo: {error}", file=sys.stderr)

    controller = Application(app, instance)
    controller.open(arguments.request)
    QTimer.singleShot(0, controller.load_shortcut)
    return app.exec()
