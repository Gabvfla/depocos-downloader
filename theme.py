"""Shared appearance and button motion for the desktop windows."""
import ctypes
from math import cos, exp, sin, sqrt

from PyQt5.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PyQt5.QtGui import QPainter
from PyQt5.QtWidgets import QApplication, QPushButton, QStyle, QStyleOptionButton, QStylePainter


STYLE = """
QWidget { color: #f8f3fc; font-family: "Segoe UI"; font-size: 14px; }
QFrame#shell {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #2c2336, stop:.45 #201a29, stop:1 #19161f);
    border: 1px solid #594763;
    border-radius: 20px;
}
QScrollArea, QWidget#body, QWidget#viewport { background: transparent; border: 0; }
QLabel { background: transparent; }
QLabel#brand { font-size: 17px; font-weight: 700; }
QLabel#section, QLabel#mediaTitle { font-weight: 600; }
QLabel#muted, QLabel#status { color: #c5b7d1; font-size: 13px; }
QLabel#status[tone="error"] { color: #ffb6c1; }
QLabel#status[tone="success"] { color: #b7e7cd; }
QFrame#surface { background: #282132; border: 1px solid #44364f; border-radius: 13px; }
QLineEdit, QComboBox, QPlainTextEdit {
    background: #17131f; border: 1px solid #51415d; border-radius: 9px;
    padding: 7px 10px; selection-background-color: #8054b9;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #d9b5ff;
}
QComboBox#quality {
    background: #31253e; border-color: #665073; border-radius: 11px;
    padding: 8px 33px 8px 12px; font-weight: 600;
}
QComboBox#quality:hover { background: #3c2c4c; }
QComboBox#quality:focus, QComboBox#quality:on { border-color: #d2a7f2; }
QComboBox#quality::drop-down { border: 0; width: 30px; }
QComboBox#quality::down-arrow { image: none; }
QListView#qualityMenu {
    background: #271f32; border: 1px solid #685175; border-radius: 10px; padding: 4px;
}
QPlainTextEdit { font-family: Consolas; font-size: 12px; }
QPushButton {
    background: #3a2d48; border: 1px solid #584466; border-radius: 10px;
    padding: 7px 11px; font-weight: 600;
}
QPushButton:hover { background: #49365a; }
QPushButton:pressed { background: #2e2339; }
QPushButton:focus { border-color: #d9b5ff; }
QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled { color: #a294af; }
QPushButton#link, QPushButton#chrome, QPushButton#close {
    background: transparent; border-color: transparent; color: #e0c9f4;
}
QPushButton#link:hover, QPushButton#chrome:hover { background: #49365a; }
QPushButton#link:focus, QPushButton#chrome:focus, QPushButton#close:focus {
    border-color: #d9b5ff;
}
QPushButton#link:disabled { color: #a294af; }
QPushButton#close:hover { background: #5e2e47; color: #fff; }
QPushButton#chrome, QPushButton#close { font-size: 19px; padding: 0; }
QPushButton#downloads { background: #211927; border-color: #584466; border-radius: 9px; padding: 0; }
QPushButton#downloads:hover { background: #392941; }
QPushButton#downloads:checked { background: #463351; border-color: #936cac; }
QPushButton#downloads:focus { border-color: #d9b5ff; }
QPushButton#downloadItem { text-align: left; background: transparent; border-color: transparent; padding: 9px; }
QPushButton#downloadItem:hover { background: #392e43; }
QPushButton#downloadItem:focus { border-color: #d9b5ff; }
QPushButton#primary {
    background: #d8b3ff; border: 1px solid #e4caff; color: #251437;
    font-size: 15px; font-weight: 700;
}
QPushButton#primary:hover { background: #e6ccff; }
QPushButton#primary:pressed { background: #c49aea; }
QPushButton#primary:focus { border: 2px solid #fff3ff; }
QPushButton#primary:disabled { background: #44354e; border-color: #554162; color: #c4b5d1; }
QTabBar::tab { padding: 10px 14px; font-weight: 600; }
QProgressBar { background: #40334d; border: 0; border-radius: 3px; }
QProgressBar::chunk { background: #c998ff; border-radius: 3px; }
QScrollBar:vertical { width: 8px; background: #211a2a; }
QScrollBar::handle:vertical { min-height: 20px; border-radius: 4px; background: #7b628e; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


def motion_enabled():
    if QApplication.platformName() != 'windows':
        return False
    enabled = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return bool(enabled.value)


def panel_easing():
    curve = QEasingCurve(QEasingCurve.BezierSpline)
    curve.addCubicBezierSegment(QPointF(.16, 1), QPointF(.3, 1), QPointF(1, 1))
    return curve


SPRING_DURATION_MS = 480
SPRING_DECAY = 22 / 2
SPRING_FREQUENCY = sqrt(260 - SPRING_DECAY ** 2)


def spring_progress(progress):
    # Damped spring with unit mass, stiffness 260 and damping 22.
    if progress >= 1:
        return 1.0
    seconds = progress * SPRING_DURATION_MS / 1000
    angle = SPRING_FREQUENCY * seconds
    return 1 - exp(-SPRING_DECAY * seconds) * (
        cos(angle) + SPRING_DECAY / SPRING_FREQUENCY * sin(angle)
    )


def spring_easing():
    curve = QEasingCurve()
    curve.setCustomType(spring_progress)
    return curve


class PressButton(QPushButton):
    def __init__(self, text):
        super().__init__(text)
        self.scale = 1.0
        self.motion = QVariantAnimation(self)
        self.motion.valueChanged.connect(self.update_scale)
        if motion_enabled():
            self.pressed.connect(self.compress)
            self.released.connect(self.rebound)

    def update_scale(self, scale):
        self.scale = scale
        self.update()

    def animate_scale(self, scale, duration, easing):
        self.motion.stop()
        self.motion.setDuration(duration)
        self.motion.setEasingCurve(easing)
        self.motion.setStartValue(self.scale)
        self.motion.setEndValue(scale)
        self.motion.start()

    def compress(self):
        self.animate_scale(.965, 75, QEasingCurve(QEasingCurve.OutQuad))

    def rebound(self):
        # A fast click can release before Qt draws a frame of the press.
        self.update_scale(min(self.scale, .977))
        self.animate_scale(1.0, SPRING_DURATION_MS, spring_easing())

    def paintEvent(self, event):
        if self.scale == 1.0:
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        painter = QStylePainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        center = QRectF(option.rect).center()
        painter.translate(center)
        painter.scale(self.scale, self.scale)
        painter.translate(-center)
        painter.drawControl(QStyle.CE_PushButton, option)


def button(text, action, role=''):
    control = PressButton(text)
    control.setObjectName(role)
    control.setCursor(Qt.PointingHandCursor)
    control.clicked.connect(action)
    return control
