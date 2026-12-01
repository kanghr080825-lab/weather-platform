"""Restore immutable selected weights on an ephemeral GitHub runner."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import requests
from selected_rain_runtime import configuration, load_package

HERE = Path(__file__).resolve().parent
PREFIX = 'https://github.com/kanghr080825-lab/weather-platform/releases/download/'
MAX_BYTES = 20 * 1024**2


def install(config=None, install_torch=True):
    config = config or configuration()
    if not config['enabled']:
        print('Selected rain inactive; existing runtime retained.')
        return
    asset = config['asset']
    if not asset['url'].startswith(PREFIX):
        raise ValueError('Selected weights must be an authorized repository release')
    raw = io.BytesIO()
    with requests.get(asset['url'], stream=True, timeout=(20, 120)) as response:
        response.raise_for_status()
        for chunk in response.iter_content(1024*1024):
            raw.write(chunk)
            if raw.tell() > MAX_BYTES:
                raise ValueError('Selected package exceeds size cap')
    content = raw.getvalue()
    if hashlib.sha256(content).hexdigest() != asset['sha256']:
        raise ValueError('Selected release checksum mismatch')
    root = (HERE/config['package_directory']).resolve()
    if not root.is_relative_to(HERE):
        raise ValueError('Selected package destination outside runtime')
    with zipfile.ZipFile(io.BytesIO(content)) as zipped:
        members = zipped.infolist()
        if sum(v.file_size for v in members) > MAX_BYTES:
            raise ValueError('Selected package expanded size exceeds cap')
        for member in members:
            name = Path(member.filename)
            if name.name != member.filename or member.is_dir():
                raise ValueError('Selected package must contain flat regular files')
        root.mkdir(exist_ok=True)
        for member in members:
            (root/member.filename).write_bytes(zipped.read(member))
    manifest, _ = load_package(config)
    if install_torch:
        subprocess.run([sys.executable, '-m', 'pip', 'install',
                        'torch==2.15.0', '--index-url', 'https://download.pytorch.org/whl/cpu'], check=True)
    print('Verified selected rain package:', manifest['version'])


if __name__ == '__main__':
    install()
