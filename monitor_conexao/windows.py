"""Main window, floating reading, and settings."""

from decimal import Decimal

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .desktop import autostart_enabled, set_autostart
from .measurement import STATE_LABELS
from .settings import (
    APP_NAME,
    DEFAULTS,
    HOST,
    MAX_OPACITY,
    MIN_OPACITY,
    Settings,
    integer,
    interval_ms,
    number,
    spike_ms,
)
from .shortcuts import normalize_shortcut


def monitor_icon():
    image = QPixmap(64, 64)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#176658"))
    painter.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
    painter.setPen(QPen(QColor("#ffffff"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for start, end in zip([(13, 35), (23, 35), (31, 22), (39, 44)],
                          [(23, 35), (31, 22), (39, 44), (51, 29)]):
        painter.drawLine(QPoint(*start), QPoint(*end))
    painter.end()
    return QIcon(image)


def format_number(value):
    return format(Decimal(str(value)).normalize(), "f").replace(".", ",")


def latency_text(value):
    if value is None:
        return "—"
    if value < 1:
        return "<1 ms"
    return f"{value:.0f} ms"


def loss_text(reading):
    if reading.total == 0:
        return "Nenhum ping no último minuto"
    return f"{reading.failures} de {reading.total} pings sem resposta no último minuto"


class ReadingLabel(QLabel):
    def set_state(self, state):
        self.setText(STATE_LABELS[state])
        base = self.palette().color(QPalette.ColorRole.Window)
        colors = {
            "stable": ("#12643c", "#74dda3"),
            "unstable": ("#8a4906", "#ffbd79"),
            "lost": ("#a52342", "#ff9eaf"),
        }
        pair = colors.get(state)
        if pair:
            color = pair[1] if base.lightness() < 128 else pair[0]
            self.setStyleSheet(f"color: {color};")
        else:
            self.setStyleSheet("")


class MainWindow(QWidget):
    show_overlay = Signal()
    show_settings = Signal()
    quit_app = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(480, 285)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        heading = QLabel(APP_NAME)
        heading_font = heading.font()
        heading_font.setPointSize(heading_font.pointSize() + 5)
        heading_font.setBold(True)
        heading.setFont(heading_font)
        layout.addWidget(heading)

        self.status = ReadingLabel()
        self.status.setAccessibleName("Estado da conexão")
        status_font = self.status.font()
        status_font.setBold(True)
        self.status.setFont(status_font)
        self.latency = QLabel("—")
        self.latency.setAccessibleName("Tempo de resposta do último ping")
        latency_font = self.latency.font()
        latency_font.setPointSize(latency_font.pointSize() + 9)
        self.latency.setFont(latency_font)
        self.history = QLabel()
        self.history.setWordWrap(True)

        reading = QFrame()
        reading.setFrameShape(QFrame.Shape.StyledPanel)
        reading_layout = QVBoxLayout(reading)
        reading_layout.setContentsMargins(15, 12, 15, 12)
        reading_layout.addWidget(self.status)
        reading_layout.addWidget(self.latency)
        reading_layout.addWidget(self.history)
        layout.addWidget(reading)

        self.notice = QLabel(f"Destino do teste: {HOST}")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)

        actions = QHBoxLayout()
        self.overlay_button = QPushButton("Mostrar sobreposição")
        self.overlay_button.clicked.connect(self.show_overlay)
        settings_button = QPushButton("Configurações")
        settings_button.clicked.connect(self.show_settings)
        quit_button = QPushButton("Sair")
        quit_button.clicked.connect(self.quit_app)
        actions.addWidget(self.overlay_button)
        actions.addStretch()
        actions.addWidget(settings_button)
        actions.addWidget(quit_button)
        layout.addLayout(actions)

    def set_reading(self, reading):
        self.status.set_state(reading.state)
        self.latency.setText(latency_text(reading.latency_ms))
        self.history.setText(loss_text(reading))
        self.notice.setText(reading.error or f"Destino do teste: {HOST}")

    def closeEvent(self, event):
        event.ignore()
        self.hide()


class Overlay(QWidget):
    visibility_changed = Signal(bool)

    def __init__(self, opacity):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                 Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setWindowTitle(APP_NAME)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._positioned = False
        self._drag_offset = None
        surface = QFrame(self)
        surface.setObjectName("overlaySurface")
        surface.setStyleSheet(
            "QFrame#overlaySurface { background-color: palette(window);"
            " border: 1px solid palette(mid); border-radius: 10px; }"
            "QFrame#overlayReading, QFrame#overlayDetails {"
            " background-color: palette(window); border-radius: 6px; }"
        )
        self._opacity_effect = QGraphicsOpacityEffect(surface)
        surface.setGraphicsEffect(self._opacity_effect)
        self.set_opacity(opacity)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(surface)
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)

        reading = QFrame()
        reading.setObjectName("overlayReading")
        reading.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        readings = QHBoxLayout(reading)
        readings.setContentsMargins(7, 4, 7, 4)
        self.status = ReadingLabel()
        self.status.setAccessibleName("Estado da conexão")
        font = self.status.font()
        font.setBold(True)
        self.status.setFont(font)
        metrics = QFontMetrics(font)
        self.status.setMinimumWidth(max(metrics.horizontalAdvance(text) for text in STATE_LABELS.values()) + 2)
        self.latency = QLabel("—")
        self.latency.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.latency.setMinimumWidth(self.latency.fontMetrics().horizontalAdvance("9999 ms"))
        self.latency.setAccessibleName("Tempo de resposta do último ping")
        readings.addWidget(self.status)
        readings.addWidget(self.latency)
        row.addWidget(reading)

        self.details_button = QPushButton("Detalhes")
        self.details_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.details_button.clicked.connect(self._toggle_details)
        close = QPushButton("×")
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setFixedWidth(30)
        close.setAccessibleName("Esconder sobreposição")
        close.setToolTip("Esconder sobreposição")
        close.clicked.connect(self.hide)
        row.addWidget(self.details_button)
        row.addWidget(close)
        layout.addLayout(row)

        self.details = QFrame()
        self.details.setObjectName("overlayDetails")
        self.details.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        details_layout = QVBoxLayout(self.details)
        details_layout.setContentsMargins(7, 4, 7, 4)
        self.history = QLabel()
        self.history.setWordWrap(True)
        details_layout.addWidget(self.history)
        self.details.hide()
        layout.addWidget(self.details)

    def show_overlay(self):
        self.details.hide()
        self.details_button.setText("Detalhes")
        self.adjustSize()
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            geometry = screen.availableGeometry()
            if self._positioned:
                self._keep_on_screen()
            else:
                self.move(geometry.right() - self.width() - 15, geometry.top() + 16)
                self._positioned = True
        self.show()
        self.raise_()

    def _keep_on_screen(self):
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            region = screen.availableGeometry()
            self.move(max(region.left(), min(self.x(), region.right() - self.width() + 1)),
                      max(region.top(), min(self.y(), region.bottom() - self.height() + 1)))

    def _toggle_details(self):
        visible = not self.details.isVisible()
        self.details.setVisible(visible)
        self.details_button.setText("Recolher" if visible else "Detalhes")
        self.adjustSize()
        self._keep_on_screen()

    def set_reading(self, reading):
        self.status.set_state(reading.state)
        self.latency.setText(latency_text(reading.latency_ms))
        self.history.setText(reading.error or loss_text(reading))

    def set_opacity(self, opacity):
        self._opacity_effect.setOpacity(opacity / 100)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.windowHandle()
            if handle is None or not handle.startSystemMove():
                self._drag_offset = event.globalPosition().toPoint() - self.pos()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None

    def showEvent(self, event):
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        self.visibility_changed.emit(False)


class SettingsDialog(QDialog):
    submit = Signal(object)

    def __init__(self, settings, parent):
        super().__init__(parent)
        self.setWindowTitle("Configurações")
        self.setModal(True)
        self.resize(505, 330)
        self._unit = settings.interval_unit
        self._busy = False

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        self.general = QWidget()
        general = QVBoxLayout(self.general)
        self.autostart = QCheckBox("Iniciar com o sistema")
        try:
            self.autostart.setChecked(autostart_enabled())
        except OSError:
            self.autostart.setEnabled(False)
        self.autostart.clicked.connect(self._change_autostart)
        general.addWidget(self.autostart)
        self.autostart_info = QLabel("A mudança é aplicada ao marcar ou desmarcar a opção.")
        self.autostart_info.setWordWrap(True)
        general.addWidget(self.autostart_info)
        general.addStretch()
        self.tabs.addTab(self.general, "Geral")

        self.overlay_tab = QWidget()
        overlay = QFormLayout(self.overlay_tab)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(MIN_OPACITY, MAX_OPACITY)
        self.opacity.setValue(settings.opacity)
        self.opacity_label = QLabel(f"{settings.opacity}%")
        self.opacity.setAccessibleName("Opacidade da sobreposição")
        self.opacity_label.setMinimumWidth(self.opacity_label.fontMetrics().horizontalAdvance("100%"))
        self.opacity.valueChanged.connect(lambda value: self.opacity_label.setText(f"{value}%"))
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(self.opacity)
        opacity_row.addWidget(self.opacity_label)
        overlay.addRow("Opacidade da sobreposição", opacity_row)

        self.shortcut = QKeySequenceEdit(QKeySequence.fromString(settings.shortcut))
        self.shortcut.setMaximumSequenceLength(1)
        self.shortcut.setEnabled(False)
        self.shortcut.setAccessibleName("Atalho da sobreposição")
        self.change_shortcut = QPushButton("Alterar")
        self.change_shortcut.clicked.connect(self._edit_shortcut)
        shortcut_row = QHBoxLayout()
        shortcut_row.addWidget(self.shortcut)
        shortcut_row.addWidget(self.change_shortcut)
        overlay.addRow("Atalho da sobreposição", shortcut_row)
        self.shortcut_info = QLabel()
        self.shortcut_info.setWordWrap(True)
        overlay.addRow(self.shortcut_info)
        self.tabs.addTab(self.overlay_tab, "Sobreposição")

        self.advanced = QWidget()
        test = QFormLayout(self.advanced)
        test.addRow(QLabel("Avançado"))
        self.interval = QLineEdit()
        self.unit = QComboBox()
        self.unit.addItems(["ms", "s"])
        self.unit.setAccessibleName("Unidade do intervalo")
        self.unit.setCurrentText(self._unit)
        self.unit.currentTextChanged.connect(self._change_unit)
        interval_row = QHBoxLayout()
        interval_row.addWidget(self.interval)
        interval_row.addWidget(self.unit)
        self.interval.setAccessibleName("Intervalo entre pings")
        test.addRow("Intervalo entre pings", interval_row)
        self.threshold = QLineEdit()
        test.addRow("Limiar de pico (ms acima do habitual)", self.threshold)
        self.failures = QLineEdit()
        test.addRow("Falhas consecutivas para Sem resposta", self.failures)
        restore = QPushButton("Restaurar padrões")
        restore.clicked.connect(lambda: self._set_test_fields(DEFAULTS))
        test.addRow(restore)
        self._set_test_fields(settings)
        self.tabs.addTab(self.advanced, "Teste de conexão")

        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.hide()
        layout.addWidget(self.feedback)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _change_autostart(self, enabled):
        try:
            set_autostart(enabled)
        except OSError:
            self.autostart.setChecked(not enabled)
            self.autostart_info.setText("Não foi possível alterar a inicialização com o sistema.")
        else:
            self.autostart_info.setText("Inicialização ativada." if enabled else "Inicialização desativada.")

    def _edit_shortcut(self):
        self.shortcut.setEnabled(True)
        self.shortcut.setFocus()
        self.shortcut_info.setText("Pressione a nova combinação e clique em Salvar.")

    def set_shortcut_info(self, message):
        self.shortcut_info.setText(message)

    def _change_unit(self, unit):
        try:
            amount = number(self.interval.text())
            self.interval.setText(format_number(amount * (1000 if unit == "ms" else Decimal("0.001"))))
        except ValueError:
            pass
        self._unit = unit

    def _set_test_fields(self, settings):
        self.unit.setCurrentText(settings.interval_unit)
        duration = Decimal(str(settings.interval_ms))
        if settings.interval_unit == "s":
            duration /= 1000
        self.interval.setText(format_number(duration))
        self.threshold.setText(format_number(settings.spike_ms))
        self.failures.setText(str(settings.failure_count))

    def _save(self):
        self.feedback.hide()
        values = {}
        validators = (
            ("interval_ms", self.advanced, self.interval, "Intervalo entre pings",
             lambda: interval_ms(self.interval.text(), self._unit)),
            ("spike_ms", self.advanced, self.threshold, "Limiar de pico",
             lambda: spike_ms(self.threshold.text())),
            ("failure_count", self.advanced, self.failures, "Falhas consecutivas",
             lambda: integer(self.failures.text(), 1)),
            ("shortcut", self.overlay_tab, self.shortcut, "Atalho",
             lambda: normalize_shortcut(self.shortcut.keySequence().toString(QKeySequence.SequenceFormat.PortableText))),
        )
        for field, tab, widget, label, validator in validators:
            try:
                values[field] = validator()
            except ValueError as error:
                self.tabs.setCurrentWidget(tab)
                widget.setFocus()
                self.show_error(f"{label}: {error}")
                return
        self.submit.emit(Settings(**values, interval_unit=self._unit, opacity=self.opacity.value()))

    def set_busy(self, busy):
        self._busy = busy
        self.tabs.setEnabled(not busy)
        self.buttons.setEnabled(not busy)
        if busy:
            self.show_error("Aguardando confirmação do atalho pelo sistema…")

    def show_error(self, text):
        self.feedback.setText(text)
        self.feedback.show()

    def reject(self):
        if not self._busy:
            super().reject()
