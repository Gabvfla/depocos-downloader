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
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import QActionGroup, QApplication, QMenu, QSystemTrayIcon
from downloader import validate_url
from updates import VERSION, install_latest, update_root


SHORTCUT = 'Alt+O'
SHORTCUTS = {SHORTCUT: (1, 'O'), 'Alt+K': (1, 'K'), 'Ctrl+Alt+K': (3, 'K')}
RUN_KEY = r'HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run'
APP_NAME = 'DePocosDownloader'


class GlobalShortcut(QObject):
    activated = pyqtSignal()

    def __init__(self, callback, name=SHORTCUT):
        super().__init__()
        self.activated.connect(callback, Qt.QueuedConnection)
        self.registered = False
        self.name = name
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
            modifiers, key = SHORTCUTS[self.name]
            self.registered = bool(self.user32.RegisterHotKey(None, 1, 0x4000 | modifiers, ord(key)))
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
        self.manual_check = False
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
        for name in dict.fromkeys([preferred, *SHORTCUTS]):
            if name in SHORTCUTS:
                self.shortcut = GlobalShortcut(self.hotkey_pressed, name)
                if self.shortcut.registered:
                    break
        self.app.aboutToQuit.connect(lambda: self.shortcut.unregister())

        if QSystemTrayIcon.isSystemTrayAvailable():
            self.create_tray()
            self.app.setQuitOnLastWindowClosed(False)
            if getattr(sys, 'frozen', False):
                if not self.settings.contains('startupConfigured'):
                    self.toggle_startup(True)
                self.update_timer = QTimer(self)
                self.update_timer.timeout.connect(self.check_updates)
                self.update_timer.start(12 * 60 * 60 * 1000)
                QTimer.singleShot(5000, self.check_updates)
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
        shortcuts = self.menu.addMenu('Atalho global')
        self.shortcuts_group = QActionGroup(shortcuts)
        for name in SHORTCUTS:
            action = shortcuts.addAction(name)
            self.shortcuts_group.addAction(action)
            action.setCheckable(True)
            action.setChecked(self.shortcut.registered and self.shortcut.name == name)
            action.triggered.connect(lambda checked, key=name: self.choose_shortcut(key))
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

    def choose_shortcut(self, name):
        if self.shortcut.registered and self.shortcut.name == name:
            return
        candidate = GlobalShortcut(self.hotkey_pressed, name)
        if candidate.registered:
            self.shortcut.unregister()
            self.shortcut = candidate
            self.settings.setValue('hotkey', name)
        else:
            self.tray.showMessage(APP_NAME, f'{name} já está em uso.')
        for action in self.shortcuts_group.actions():
            action.setChecked(self.shortcut.registered and action.text() == self.shortcut.name)
        self.refresh_tooltip()

    def hotkey_pressed(self):
        if self.window and self.window.isActiveWindow() and self.window.isVisible() and self.tray:
            self.window.close()
            return
        self.open_window()
        if self.window.worker is None:
            text = QApplication.clipboard().text().strip()
            try:
                if any(char.isspace() for char in text):
                    return
                link = validate_url(text)
            except ValueError:
                return
            self.window.url_input.setText(link)
            self.window.url_input.setFocus()

    def manual_update(self):
        if self.ready_update:
            if self.window and self.window.worker:
                self.tray.showMessage(APP_NAME, 'A atualização aguarda o fim da operação.')
            else:
                self.restart_updated()
        else:
            self.manual_check = True
            self.check_updates()

    def check_updates(self):
        if self.checking or self.ready_update:
            return
        self.checking = True
        self.update_action.setText('Verificando atualizações…')
        def check():
            try:
                path = install_latest(update_root())
                self.update_result.emit(path, '')
            except Exception as exc:
                self.update_result.emit(None, str(exc))
        Thread(target=check, daemon=True, name='Atualização').start()

    def update_finished(self, path, error):
        self.checking = False
        self.ready_update = path
        self.update_action.setText('Reiniciar para atualizar' if path else 'Verificar atualizações…')
        if path:
            self.tray.showMessage(APP_NAME, 'Atualização pronta. Ela será aplicada ao recolher a janela.')
            self.restart_when_idle()
        elif self.manual_check:
            self.tray.showMessage(APP_NAME, error or f'A versão {VERSION} está atualizada.')
        self.manual_check = False

    def restart_when_idle(self):
        if self.window and (self.window.worker or self.window.isVisible()):
            QTimer.singleShot(3000, self.restart_when_idle)
        else:
            self.restart_updated()

    def restart_updated(self):
        if self.ready_update:
            self.restart = [str(self.ready_update)]
            if not self.window or not self.window.isVisible():
                self.restart.append('--background')
            self.app.quit()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.open_window()

    def open_window(self):
        if self.window is None:
            self.window = self.create_window(self.tray is not None)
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
