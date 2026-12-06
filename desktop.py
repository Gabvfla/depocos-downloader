"""Windows tray, global shortcut and single-instance handling."""
import ctypes
import sys
from ctypes import wintypes
from getpass import getuser
from pathlib import Path
from subprocess import list2cmdline
from threading import Event, Thread
from time import sleep

from PyQt5.QtCore import QObject, QLockFile, QSettings, QStandardPaths, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QKeySequence
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QKeySequenceEdit,
    QLabel, QMenu, QProgressBar, QPushButton, QSystemTrayIcon, QVBoxLayout,
)
from downloader import validate_url
from theme import STYLE, button, motion_enabled
from updates import VERSION, install_latest, update_root


SHORTCUT = 'Alt+O'
SPECIAL_KEYS = {
    Qt.Key_Space: 0x20, Qt.Key_Tab: 0x09, Qt.Key_Return: 0x0D, Qt.Key_Escape: 0x1B,
    Qt.Key_Left: 0x25, Qt.Key_Up: 0x26, Qt.Key_Right: 0x27, Qt.Key_Down: 0x28,
    Qt.Key_Insert: 0x2D, Qt.Key_Delete: 0x2E, Qt.Key_Home: 0x24, Qt.Key_End: 0x23,
    Qt.Key_PageUp: 0x21, Qt.Key_PageDown: 0x22, Qt.Key_Backspace: 0x08,
}
RUN_KEY = r'HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run'
APP_NAME = 'DePocosDownloader'


def windows_shortcut(name):
    sequence = QKeySequence.fromString(name, QKeySequence.PortableText)
    if sequence.count() != 1:
        raise ValueError('Pressione uma única combinação de teclas.')
    chord = sequence[0]
    key = chord & ~int(Qt.KeyboardModifierMask)
    modifiers = sum(flag for qt, flag in ((Qt.AltModifier, 1), (Qt.ControlModifier, 2),
                    (Qt.ShiftModifier, 4), (Qt.MetaModifier, 8)) if chord & qt)
    if chord & Qt.KeypadModifier:
        if Qt.Key_0 <= key <= Qt.Key_9:
            return modifiers, 0x60 + key - Qt.Key_0
        raise ValueError('Escolha outra tecla do teclado numérico.')
    if Qt.Key_F1 <= key <= Qt.Key_F24:
        return modifiers, 0x70 + key - Qt.Key_F1
    if not modifiers:
        raise ValueError('Combine a tecla com Ctrl, Alt, Shift ou Windows.')
    if key in SPECIAL_KEYS:
        return modifiers, SPECIAL_KEYS[key]
    if Qt.Key_A <= key <= Qt.Key_Z or Qt.Key_0 <= key <= Qt.Key_9:
        return modifiers, key
    if 0 < key < 0xffff and sys.platform == 'win32':
        code = ctypes.windll.user32.VkKeyScanW(key) & 0xffff
        if code != 0xffff:
            shift_state = code >> 8
            for mask, flag in ((1, 4), (2, 2), (4, 1)):
                if shift_state & mask:
                    modifiers |= flag
            return modifiers, code & 0xff
    raise ValueError('Essa tecla não está disponível para atalhos globais.')


class GlobalShortcut(QObject):
    activated = pyqtSignal()

    def __init__(self, callback, name=SHORTCUT):
        super().__init__()
        self.activated.connect(callback, Qt.QueuedConnection)
        self.registered = False
        self.name = name
        self.modifiers, self.key = windows_shortcut(name)
        self.thread = None
        if sys.platform == 'win32' and QApplication.platformName() == 'windows':
            self.user32 = ctypes.windll.user32
            self.ready = Event()
            self.thread = Thread(target=self.listen, name='Windows keyboard shortcut', daemon=True)
            self.thread.start()
            self.ready.wait()

    def listen(self):
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        message = wintypes.MSG()
        try:
            self.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
            self.registered = bool(self.user32.RegisterHotKey(None, 1, 0x4000 | self.modifiers, self.key))
        finally:
            self.ready.set()
        if not self.registered:
            return
        try:
            while self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == 0x0312 and message.wParam == 1:
                    self.activated.emit()
        finally:
            self.user32.UnregisterHotKey(None, 1)
            self.registered = False

    def unregister(self):
        if self.registered:
            self.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)
            self.thread.join(timeout=1)


def startup_command():
    if getattr(sys, 'frozen', False):
        return list2cmdline([sys.executable, '--background'])
    launcher = Path(sys.executable)
    pythonw = launcher.with_name('pythonw.exe')
    return list2cmdline([str(pythonw if pythonw.is_file() else launcher),
                         str(Path(sys.argv[0]).resolve()), '--background'])


def set_startup(enabled):
    settings = QSettings(RUN_KEY, QSettings.NativeFormat)
    if enabled:
        settings.setValue(APP_NAME, startup_command())
    else:
        settings.remove(APP_NAME)
    settings.sync()
    return settings.status() == QSettings.NoError


class Desktop(QObject):
    update_progress = pyqtSignal(str, int)
    update_result = pyqtSignal(object, str)

    def __init__(self, app, create_window, icon):
        super().__init__()
        self.app = app
        self.create_window = create_window
        self.window = None
        self.server = QLocalServer(app)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.socket_name = f'{APP_NAME}-{getuser()}'
        lock_path = Path(QStandardPaths.writableLocation(QStandardPaths.TempLocation)) / f'{self.socket_name}.lock'
        self.lock = QLockFile(str(lock_path))
        self.lock.setStaleLockTime(0)
        self.icon = icon
        self.tray = None
        self.settings = QSettings('GabrielDePocos', APP_NAME)
        self.ready_update = None
        self.restart = None
        self.checking = False
        self.update_dialog = None
        self.update_progress.connect(self.show_update_progress, Qt.QueuedConnection)
        self.update_result.connect(self.update_finished, Qt.QueuedConnection)

    def start(self, background):
        if not self.lock.tryLock():
            if not background:
                self.notify_existing()
            return False
        QLocalServer.removeServer(self.socket_name)
        if not self.server.listen(self.socket_name):
            raise RuntimeError('Não foi possível iniciar o canal local do aplicativo.')
        self.server.newConnection.connect(self.accept_connection)
        preferred = self.settings.value('hotkey', SHORTCUT)
        try:
            self.shortcut = GlobalShortcut(self.hotkey_pressed, preferred)
        except ValueError:
            self.shortcut = GlobalShortcut(self.hotkey_pressed)
        self.editing_shortcut = False
        self.app.aboutToQuit.connect(lambda: self.shortcut.unregister())

        if QSystemTrayIcon.isSystemTrayAvailable():
            self.create_tray()
            self.app.setQuitOnLastWindowClosed(False)
            if getattr(sys, 'frozen', False) and not self.settings.contains('startupConfigured'):
                self.toggle_startup(True)
        if not background or self.tray is None:
            self.open_window()
        return True

    def notify_existing(self):
        for _ in range(8):
            existing = QLocalSocket()
            existing.connectToServer(self.socket_name)
            if existing.state() == QLocalSocket.ConnectedState or existing.waitForConnected(100):
                existing.write(b'open')
                existing.flush()
                if existing.bytesToWrite():
                    existing.waitForBytesWritten(150)
                existing.disconnectFromServer()
                return
            sleep(.1)

    def accept_connection(self):
        connection = self.server.nextPendingConnection()
        if connection is None:
            return
        connection.disconnected.connect(connection.deleteLater)

        def read():
            if bytes(connection.readAll()) == b'open':
                self.open_window()
            connection.disconnectFromServer()

        connection.readyRead.connect(read)
        if connection.bytesAvailable():
            read()
        elif connection.state() == QLocalSocket.UnconnectedState:
            connection.deleteLater()

    def create_tray(self):
        self.tray = QSystemTrayIcon(self.icon, self.app)
        self.refresh_tooltip()
        self.menu = QMenu()
        self.menu.addAction('Abrir DePoços Downloader', self.open_window)
        self.menu.addAction('Configurar atalho…', self.configure_shortcut)
        if sys.platform == 'win32':
            self.startup = self.menu.addAction('Iniciar com o Windows')
            self.startup.setCheckable(True)
            settings = QSettings(RUN_KEY, QSettings.NativeFormat)
            self.startup.setChecked(settings.contains(APP_NAME))
            self.startup.triggered.connect(self.toggle_startup)
        if getattr(sys, 'frozen', False):
            self.update_action = self.menu.addAction('Verificar atualizações…', self.manual_update)
        self.menu.addSeparator()
        self.menu.addAction('Sair', self.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

    def toggle_startup(self, enabled):
        if not set_startup(enabled):
            self.startup.setChecked(not enabled)
            self.tray.showMessage('DePoços Downloader', 'Falha ao alterar a inicialização com o Windows.')
        else:
            self.startup.setChecked(enabled)
            self.settings.setValue('startupConfigured', True)

    def refresh_tooltip(self):
        hint = self.shortcut.name if self.shortcut.registered else 'Atalho indisponível'
        self.tray.setToolTip(f'DePoços Downloader · {hint}')

    def configure_shortcut(self):
        self.open_window()
        dialog = QDialog(self.window)
        dialog.setWindowTitle('Atalho global')
        dialog.setStyleSheet('QDialog { background: #282132; }')
        layout = QFormLayout(dialog)
        editor = QKeySequenceEdit(QKeySequence(self.shortcut.name))
        layout.addRow('Pressione o atalho', editor)
        reset = QPushButton('Usar Alt+O')
        reset.clicked.connect(lambda: editor.setKeySequence(QKeySequence(SHORTCUT)))
        layout.addRow('', reset)
        message = QLabel('' if self.shortcut.registered else 'Atalho indisponível. Escolha outra combinação.')
        layout.addRow(message)
        buttons = QDialogButtonBox()
        buttons.addButton('Salvar', QDialogButtonBox.AcceptRole)
        buttons.addButton('Cancelar', QDialogButtonBox.RejectRole)
        layout.addRow(buttons)

        def save():
            name = editor.keySequence().toString(QKeySequence.PortableText)
            if not self.shortcut.registered or name != self.shortcut.name:
                try:
                    candidate = GlobalShortcut(self.hotkey_pressed, name)
                except ValueError as exc:
                    message.setText(str(exc))
                    return
                if not candidate.registered:
                    message.setText('Combinação indisponível no Windows. Tente outra.')
                    return
                self.shortcut.unregister()
                self.shortcut = candidate
            self.settings.setValue('hotkey', name)
            self.update_shortcut_label()
            dialog.accept()

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        self.editing_shortcut = True
        try:
            editor.setFocus()
            dialog.exec_()
        finally:
            self.editing_shortcut = False
            dialog.deleteLater()

    def update_shortcut_label(self):
        if self.tray:
            self.refresh_tooltip()
        if self.window:
            label = self.shortcut.name
            if not self.shortcut.registered:
                label += ' · indisponível'
            self.window.shortcut_btn.setText(label)

    def hotkey_pressed(self):
        if self.editing_shortcut:
            return
        self.open_window()
        if self.window.worker is None:
            self.window.downloads_btn.setChecked(False)
            self.window.url_input.setFocus()
            text = QApplication.clipboard().text().strip()
            try:
                if any(char.isspace() for char in text):
                    return
                link = validate_url(text)
            except ValueError:
                return
            self.window.url_input.setText(link)

    def show_update_dialog(self):
        if self.update_dialog is None:
            dialog = self.update_dialog = QDialog()
            dialog.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
            dialog.setAttribute(Qt.WA_TranslucentBackground)
            dialog.setWindowTitle('Atualizações · DePoços Downloader')
            dialog.setWindowIcon(self.icon)
            dialog.setStyleSheet(STYLE)
            dialog.setMinimumWidth(380)
            outer = QVBoxLayout(dialog)
            outer.setContentsMargins(0, 0, 0, 0)
            shell = QFrame()
            shell.setObjectName('shell')
            outer.addWidget(shell)
            layout = QVBoxLayout(shell)
            layout.setContentsMargins(20, 16, 20, 16)
            layout.setSpacing(12)

            header = QHBoxLayout()
            mark = QLabel()
            mark.setPixmap(self.icon.pixmap(26, 26))
            header.addWidget(mark)
            title = QLabel('Atualizações')
            title.setObjectName('brand')
            title.mousePressEvent = self.drag_update_window
            header.addWidget(title, 1)
            layout.addLayout(header)

            panel = QFrame()
            panel.setObjectName('surface')
            body = QVBoxLayout(panel)
            body.setContentsMargins(14, 12, 14, 12)
            self.update_message = QLabel()
            self.update_message.setTextFormat(Qt.PlainText)
            self.update_message.setWordWrap(True)
            self.update_message.setTextInteractionFlags(Qt.TextSelectableByMouse)
            body.addWidget(self.update_message)
            self.update_bar = QProgressBar()
            self.update_bar.setAccessibleName('Progresso da atualização')
            self.update_bar.setTextVisible(False)
            self.update_bar.setFixedHeight(6)
            body.addWidget(self.update_bar)
            layout.addWidget(panel)
            actions = QHBoxLayout()
            actions.addStretch()
            actions.addWidget(button('Fechar', dialog.hide))
            self.update_command = button('Reiniciar agora', self.manual_update, 'primary')
            actions.addWidget(self.update_command)
            layout.addLayout(actions)
        self.update_dialog.showNormal()
        self.update_dialog.raise_()
        self.update_dialog.activateWindow()

    def drag_update_window(self, event):
        if event.button() == Qt.LeftButton:
            self.update_dialog.windowHandle().startSystemMove()

    def show_update_progress(self, text, percent):
        self.update_message.setText(f'{text} {percent}%' if percent >= 0 else text)
        self.update_bar.setRange(0, 100 if percent >= 0 or not motion_enabled() else 0)
        if percent >= 0:
            self.update_bar.setValue(percent)

    def manual_update(self):
        self.show_update_dialog()
        if self.ready_update:
            if self.window and self.window.worker:
                self.update_message.setText('Conclua a operação em andamento e clique em Reiniciar agora.')
            else:
                self.restart_updated()
            return
        if self.checking:
            return
        self.checking = True
        self.update_command.hide()
        self.update_bar.show()
        self.show_update_progress(f'Buscando atualizações para a versão {VERSION}…', -1)
        self.update_action.setText('Verificando atualizações…')
        def check():
            try:
                path = install_latest(update_root(), self.update_progress.emit)
                self.update_result.emit(path, '')
            except Exception as exc:
                self.update_result.emit(None, str(exc))
        Thread(target=check, daemon=True, name='Atualização').start()

    def update_finished(self, path, error):
        self.checking = False
        self.ready_update = path
        self.update_action.setText('Reiniciar para atualizar' if path else 'Verificar atualizações…')
        self.update_bar.hide()
        if path:
            self.update_message.setText(f'Versão {path.parent.name} pronta. Reinicie para aplicar a atualização.')
            self.update_command.setText('Reiniciar agora')
            self.update_command.show()
            self.restart_when_idle()
        elif error:
            self.update_message.setText(f'Não foi possível atualizar.\n{error}')
            self.update_command.setText('Tentar novamente')
            self.update_command.show()
        else:
            self.update_message.setText(f'Você já está usando a versão mais recente ({VERSION}).')

    def restart_when_idle(self):
        if self.update_dialog.isVisible() or (self.window and (self.window.worker or self.window.isVisible())):
            QTimer.singleShot(3000, self.restart_when_idle)
        else:
            self.restart_updated()

    def restart_updated(self):
        if self.ready_update:
            self.restart = [str(self.ready_update)]
            if not self.update_dialog.isVisible() and (not self.window or not self.window.isVisible()):
                self.restart.append('--background')
            self.app.quit()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.open_window()

    def open_window(self):
        if self.window is None:
            self.window = self.create_window(self.tray is not None)
            self.window.shortcut_btn.clicked.connect(self.configure_shortcut)
            self.update_shortcut_label()
        if self.window.isMinimized():
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def quit(self):
        if self.window and self.window.worker:
            self.window.stay_in_tray = False
            self.window.worker.finished.connect(self.app.quit)
            self.window.close()
        else:
            self.app.quit()
