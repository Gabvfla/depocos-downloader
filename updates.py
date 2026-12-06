"""Fetch stable Windows packages from the project's GitHub releases."""
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZipFile

VERSION = '1.6.1'
REPO = 'Gabvfla/depocos-downloader'
API = f'https://api.github.com/repos/{REPO}/releases/latest'
EXE = 'DePocosDownloader.exe'


def version_tuple(version):
    if not isinstance(version, str) or not re.fullmatch(r'\d{1,5}\.\d{1,5}\.\d{1,5}', version):
        raise ValueError('Versão inválida.')
    return tuple(map(int, version.split('.')))


def update_root():
    return Path(os.environ['LOCALAPPDATA']) / 'DePocosDownloader' / 'updates'


def newer_install(root):
    try:
        version = (root / 'active.txt').read_text().strip()
        if version_tuple(version) > version_tuple(VERSION):
            executable = root / version / EXE
            if executable.is_file():
                return executable
    except (OSError, ValueError):
        pass
    return None


def latest_package():
    request = Request(API, headers={'Accept': 'application/vnd.github+json',
                                    'User-Agent': f'DePocosDownloader/{VERSION}'})
    with urlopen(request, timeout=20) as response:
        release = json.loads(response.read(1024 * 1024))
    tag = release['tag_name']
    version = tag.removeprefix('v')
    if release['draft'] or release['prerelease'] or version_tuple(version) <= version_tuple(VERSION):
        return None
    name = f'DePocosDownloader-v{version}-windows-x64.zip'
    url = f'https://github.com/{REPO}/releases/download/v{version}/{name}'
    for asset in release['assets']:
        if asset['name'] == name and asset['browser_download_url'] == url:
            digest = asset.get('digest') or ''
            if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest) or not 0 < asset['size'] <= 512 * 1024**2:
                raise ValueError('Não foi possível verificar o pacote da release.')
            return version, url, digest[7:], asset['size']
    raise ValueError('A release ainda não tem um pacote para Windows x64.')


def unpack(package, destination):
    with ZipFile(package) as archive:
        if sum(item.file_size for item in archive.infolist()) > 2 * 1024**3:
            raise ValueError('Pacote maior que o esperado.')
        for item in archive.infolist():
            parts = item.filename.rstrip('/').split('/')
            if parts[0] != 'DePocosDownloader' or any(
                not part or part in ('.', '..') or part.endswith((' ', '.')) or
                any(c in part for c in '\\:<>|"*?') or PureWindowsPath(part).is_reserved()
                for part in parts
            ):
                raise ValueError('Caminho inválido no pacote.')
            target = destination.joinpath(*parts[1:])
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output)
    for file in (EXE, '_internal/ffmpeg.exe', '_internal/ffprobe.exe'):
        if not (destination / file).is_file():
            raise ValueError('Pacote incompleto.')


def install_latest(root, report=None):
    package = latest_package()
    if not package:
        return None
    version, url, expected, size = package
    root.mkdir(parents=True, exist_ok=True)
    final = root / version
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)
        if not final.exists():
            if report:
                report(f'Baixando versão {version}…', 0)
            digest = hashlib.sha256()
            total = 0
            with urlopen(url, timeout=45) as response, (stage / 'release.zip').open('wb') as output:
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > size:
                        raise ValueError('Tamanho de download incorreto.')
                    digest.update(chunk)
                    output.write(chunk)
                    if report:
                        report(f'Baixando versão {version}…', total * 100 // size)
            if total != size or digest.hexdigest() != expected:
                raise ValueError('Falha na verificação do download.')
            if report:
                report(f'Preparando versão {version}…', -1)
            unpack(stage / 'release.zip', stage / 'app')
            subprocess.run([str(stage / 'app' / EXE), '--verify-update', version],
                           check=True, timeout=45)
            (stage / 'app').rename(final)
        else:
            subprocess.run([str(final / EXE), '--verify-update', version], check=True, timeout=45)
        marker = stage / 'active.txt'
        marker.write_text(version)
        marker.replace(root / 'active.txt')
    return final / EXE
