import hashlib
from pathlib import Path
import sys
from unittest.mock import patch
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from updates import EXE, install_latest, newer_install


def fixture_package(tmp_path, extra=None):
    archive = tmp_path / 'fixture.zip'
    with ZipFile(archive, 'w') as output:
        for name in (EXE, '_internal/ffmpeg.exe', '_internal/ffprobe.exe'):
            output.writestr(f'DePocosDownloader/{name}', 'fixture')
        if extra:
            output.writestr(extra, 'invalid')
    return ('9.0.0', archive.as_uri(), hashlib.sha256(archive.read_bytes()).hexdigest(),
            archive.stat().st_size)


def test_activate_only_after_new_executable_passes(tmp_path):
    root = tmp_path / 'installed'
    package = fixture_package(tmp_path)
    with patch('updates.latest_package', return_value=package), patch('updates.subprocess.run') as verify:
        verify.side_effect = OSError('launch failed')
        with pytest.raises(OSError):
            install_latest(root)
        assert newer_install(root) is None
        verify.side_effect = None
        assert install_latest(root) == newer_install(root) == root / '9.0.0' / EXE


@pytest.mark.parametrize('failure', ['checksum', 'traversal'])
def test_invalid_package_never_activates(tmp_path, failure):
    root = tmp_path / 'installed'
    package = fixture_package(tmp_path, 'DePocosDownloader/../escape' if failure == 'traversal' else None)
    if failure == 'checksum':
        package = (*package[:2], '0' * 64, package[3])
    with patch('updates.latest_package', return_value=package), pytest.raises(ValueError):
        install_latest(root)
    assert newer_install(root) is None
