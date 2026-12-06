from pathlib import Path
import sys
import threading
from unittest.mock import patch

from PyQt5.QtCore import QSettings, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from DePocosDownloader import YouTubeDownloader

APP = QApplication.instance() or QApplication([])


def test_invalid_link_stays_idle():
    window = YouTubeDownloader()
    window.url_input.setText('not a link')
    window.download()
    assert window.worker is None
    assert window.download_btn.isEnabled()
    assert 'https://' in window.status.text()
    window.close()


def test_audio_disables_video_quality():
    window = YouTubeDownloader()
    window.kind.setCurrentIndex(1)
    assert not window.quality.isEnabled()
    window.kind.setCurrentIndex(0)
    assert window.quality.isEnabled()
    window.close()


def test_preview_is_async_and_close_waits_for_worker():
    entered, release = threading.Event(), threading.Event()
    def slow_extract(*args, **kwargs):
        entered.set()
        release.wait(3)
        return {'title': 'Test', 'duration': 19}
    window = YouTubeDownloader()
    window.show()
    window.url_input.setText('https://example.com/video')
    ticks = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(10)
    with patch('yt_dlp.YoutubeDL') as fake:
        fake.return_value.__enter__.return_value.extract_info.side_effect = slow_extract
        window.preview()
        try:
            for _ in range(100):
                QTest.qWait(10)
                if entered.is_set() and ticks:
                    break
            assert entered.is_set()
            assert ticks
            assert not window.download_btn.isEnabled()
            window.close()
            assert window.isVisible()
            assert window.worker.cancel_event.is_set()
        finally:
            release.set()
            for _ in range(100):
                QTest.qWait(10)
                if window.worker is None:
                    break
            timer.stop()
        assert window.worker is None
        assert not window.isVisible()


def test_tray_close_keeps_worker_running():
    entered, release = threading.Event(), threading.Event()

    def slow_extract(*args, **kwargs):
        entered.set()
        release.wait(3)
        return {'title': 'Test'}

    window = YouTubeDownloader(stay_in_tray=True)
    window.show()
    window.url_input.setText('https://example.com/video')
    with patch('yt_dlp.YoutubeDL') as fake:
        service = fake.return_value.__enter__.return_value
        service.extract_info.side_effect = slow_extract
        service.process_ie_result.return_value = {'title': 'Test'}
        window.preview()
        try:
            assert entered.wait(1)
            window.close()
            assert not window.isVisible()
            assert not window.worker.cancel_event.is_set()
        finally:
            release.set()
            for _ in range(100):
                QTest.qWait(10)
                if window.worker is None:
                    break
        assert window.worker is None
        window.show()
        assert window.media_title.text() == 'Test'
    window.stay_in_tray = False
    window.close()


def test_recent_downloads_prune_missing_and_track_removals(tmp_path):
    settings = QSettings(str(tmp_path / 'history.ini'), QSettings.IniFormat)
    paths = [tmp_path / f'video-{i}.mp4' for i in range(5)]
    for path in paths[1:]:
        path.touch()
    settings.setValue('recentFiles', [str(path) for path in paths])
    with patch('DePocosDownloader.QSettings', return_value=settings):
        window = YouTubeDownloader()
    window.show()
    window.downloads_btn.click()
    assert window.recent_files == [str(path) for path in paths[1:4]]
    paths[2].unlink()
    for _ in range(100):
        QTest.qWait(20)
        if str(paths[2]) not in window.recent_files:
            break
    remaining = [str(paths[1]), str(paths[3])]
    assert window.recent_files == remaining
    assert window.history_layout.count() == 2
    assert settings.value('recentFiles', type=list) == remaining
    window.close()


def test_manual_update_displays_status_and_can_retry(tmp_path):
    from PyQt5.QtGui import QIcon
    from PyQt5.QtWidgets import QAction
    from desktop import Desktop
    from updates import VERSION

    desktop = Desktop(APP, YouTubeDownloader, QIcon())
    desktop.update_action = QAction('Verificar atualizações…')
    desktop.update_action.triggered.connect(desktop.manual_update)
    release = threading.Event()

    def check(root, report):
        report('Baixando atualização…', 45)
        release.wait(2)
        raise OSError('Conexão interrompida')

    with patch('desktop.install_latest', side_effect=check) as install:
        desktop.update_action.trigger()
        assert desktop.update_dialog.isVisible()
        assert 'Buscando' in desktop.update_message.text()
        desktop.update_action.trigger()
        for _ in range(100):
            QTest.qWait(10)
            if desktop.update_bar.value() == 45:
                break
        assert desktop.update_bar.value() == 45
        release.set()
        for _ in range(100):
            QTest.qWait(10)
            if not desktop.checking:
                break
        install.assert_called_once()
    assert 'Conexão interrompida' in desktop.update_message.text()
    assert desktop.update_command.text() == 'Tentar novamente'
    with patch('desktop.install_latest', return_value=None):
        desktop.update_command.click()
        for _ in range(100):
            QTest.qWait(10)
            if not desktop.checking:
                break
    assert VERSION in desktop.update_message.text()
    assert desktop.update_command.isHidden()
    with patch.object(desktop, 'restart_when_idle'):
        desktop.update_finished(tmp_path / '9.0.0' / 'app.exe', '')
    assert '9.0.0' in desktop.update_message.text()
    assert desktop.update_command.text() == 'Reiniciar agora'
    desktop.update_dialog.close()
