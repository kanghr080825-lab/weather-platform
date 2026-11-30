# BEGIN: jeraldinekr-max GitHub artifact state storage
"""Carry derived state and accepted models between trusted workflow runs."""
import hashlib
import io
import json
import os
import pathlib
import zipfile

import requests

HERE = pathlib.Path(__file__).resolve().parent
CHECKPOINT = 'weather-state-plan1'
WORKFLOWS = {'.github/workflows/observation-history-import.yml', '.github/workflows/prediction-history-import.yml', '.github/workflows/asos-year-backfill.yml', '.github/workflows/observation-sample.yml', '.github/workflows/sqlite-check.yml', '.github/workflows/weather-hourly-plan1.yml', '.github/workflows/lightning-current-test.yml'}
BRANCHES = {'main', 'codex/lightning-homepage-integration-20261124'}
MAX_BYTES = 128 * 1024**2


class GitHubStore:
    def __init__(self, config, root, restore=True):
        self.config = config
        self.root = pathlib.Path(root)
        self.state = self.root/'state'
        self.state.mkdir(parents=True, exist_ok=True)
        self.repo = os.environ.get('GITHUB_REPOSITORY', 'kanghr080825-lab/weather-platform')
        if self.repo != 'kanghr080825-lab/weather-platform':
            raise RuntimeError('Unexpected weather repository')
        self.token = os.environ.get('GITHUB_TOKEN') or os.environ.get('WEATHER_GITHUB_TOKEN', '')
        if restore:
            if not self.token:
                raise RuntimeError('GitHub Actions runtime token is required')
            self.restore()

    def api(self, path, binary=False, method='GET'):
        response = requests.request(method, 'https://api.github.com/repos/'+self.repo+'/'+path,
            headers={'Authorization': 'Bearer '+self.token, 'Accept': 'application/vnd.github+json',
                     'X-GitHub-Api-Version': '2022-11-28'}, timeout=90, stream=binary)
        if not response.ok:
            raise RuntimeError('GitHub storage HTTP '+str(response.status_code))
        if not binary:
            return response.json() if response.content else None
        output = io.BytesIO()
        for chunk in response.iter_content(1024*1024):
            output.write(chunk)
            if output.tell() > MAX_BYTES:
                raise RuntimeError('Weather checkpoint size limit exceeded')
        return output.getvalue()

    def trusted(self, artifact):
        run = artifact.get('workflow_run', {})
        if artifact.get('name') not in (CHECKPOINT, CHECKPOINT+'-final') or run.get('head_branch') not in BRANCHES:
            return False
        producer = self.api('actions/runs/'+str(run['id']))
        return (producer.get('path') in WORKFLOWS and producer.get('event') in ('schedule', 'workflow_dispatch', 'push')
                and producer.get('head_repository', {}).get('full_name') == self.repo)

    def artifacts(self):
        return [a for name in (CHECKPOINT, CHECKPOINT+'-final') for a in self.api('actions/artifacts?name='+name+'&per_page=100')['artifacts']]

    def restore(self):
        artifacts = sorted(self.artifacts(), key=lambda a: (a['created_at'], a['id']), reverse=True)
        candidates = [a for a in artifacts if not a.get('expired') and self.trusted(a)]
        if candidates:
            self.import_checkpoint(self.api('actions/artifacts/'+str(candidates[0]['id'])+'/zip', binary=True))
        elif any(self.trusted(a) for a in artifacts):
            raise RuntimeError('Saved weather state expired; restore a checkpoint before continuing')

    @staticmethod
    def valid_path(name):
        path = pathlib.PurePosixPath(name)
        return (len(path.parts) == 2 and path.parts[0] in ('models', 'review')
                and path.name not in ('.', '..') and '\\' not in name
                and not path.is_absolute())

    def import_checkpoint(self, raw, wrapped=False):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if not wrapped and archive.namelist() == ['checkpoint.zip']:
                if archive.getinfo('checkpoint.zip').file_size > MAX_BYTES:
                    raise RuntimeError('Weather checkpoint size limit exceeded')
                return self.import_checkpoint(archive.read('checkpoint.zip'), wrapped=True)
            infos = archive.infolist()
            if len({i.filename for i in infos}) != len(infos) or sum(i.file_size for i in infos) > MAX_BYTES:
                raise RuntimeError('Invalid weather checkpoint size or duplicate members')
            manifest = json.loads(archive.read('checkpoint.json'))
            if manifest.get('format') != 1 or set(manifest['files']) != {i.filename for i in infos}-{ 'checkpoint.json' }:
                raise RuntimeError('Invalid weather checkpoint manifest')
            verified = {}
            for name, expected in manifest['files'].items():
                if not self.valid_path(name):
                    raise RuntimeError('Invalid weather checkpoint path')
                content = archive.read(name)
                if hashlib.sha256(content).hexdigest() != expected:
                    raise RuntimeError('Weather checkpoint hash mismatch')
                verified[name] = content
            for name, content in verified.items():
                path = self.state/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)

    def export_checkpoint(self):
        output = self.root/'checkpoint.zip'
        # Keep the active model pair only; historical versions already have a prior checkpoint.
        pointer = self.read('models', 'current-models.json')
        active = json.loads(pointer)['archive_name'] if pointer else None
        files = {}
        for path in self.state.glob('*/*'):
            name = path.relative_to(self.state).as_posix()
            if path.is_file() and (path.parent.name != 'models' or path.name in (active, 'current-models.json')):
                files[name] = path.read_bytes()
        if sum(map(len, files.values())) > MAX_BYTES:
            raise RuntimeError('Weather checkpoint size limit exceeded')
        with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
            archive.writestr('checkpoint.json', json.dumps({'format': 1, 'files': {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}}))
        return output

    def initial_archive(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_STORED) as archive:
            for name in ['rain-observations.joblib', 'rain-radar-correction.joblib', 'model.joblib']:
                content = (HERE/name).read_bytes()
                if hashlib.sha256(content).hexdigest() != self.config['bundled_model_hashes'][name]:
                    raise RuntimeError('Bundled model hash mismatch')
                archive.writestr(name, content)
        return stream.getvalue()

    def read(self, folder, name, limit=64*1024**2):
        if folder == 'models' and name == 'plan1-initial-models.zip':
            return self.initial_archive()
        if folder == 'seed':
            if name not in self.config['seed_hashes']:
                raise ValueError('Unknown training seed')
            content = (HERE/'seeds'/name).read_bytes()
            if hashlib.sha256(content).hexdigest() != self.config['seed_hashes'][name]:
                raise RuntimeError('Training seed hash mismatch')
            return content
        if not self.valid_path(folder+'/'+name):
            raise ValueError('Invalid weather state path')
        path = self.state/folder/name
        if not path.exists():
            return None
        if path.stat().st_size > limit:
            raise RuntimeError('Weather file size limit exceeded')
        return path.read_bytes()

    def write(self, folder, name, content, mime=None, replace=False, kind=None):
        if folder == 'raw':
            path = self.root/'raw-archive.zip'
        else:
            if not self.valid_path(folder+'/'+name):
                raise ValueError('Invalid weather state path')
            path = self.state/folder/name
        if path.exists() and not replace:
            raise RuntimeError('Refusing to overwrite immutable weather state')
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix+'.tmp')
        temporary.write_bytes(content)
        temporary.replace(path)
        return {'name': name}

    def expire_raw(self):
        # GitHub upload-artifact retention-days: 1 enforces expiry outside the runner.
        return 0

    def cleanup(self):
        """Rotate only this pipeline's state snapshots, after a new upload is verified."""
        artifacts = sorted([a for a in self.artifacts() if not a.get('expired') and self.trusted(a)],
                           key=lambda a: a['created_at'], reverse=True)
        current_run = os.environ.get('GITHUB_RUN_ID')
        if not artifacts or str(artifacts[0]['workflow_run']['id']) != current_run:
            raise RuntimeError('New checkpoint upload not confirmed; keeping previous checkpoints')
        self.import_checkpoint(self.api('actions/artifacts/'+str(artifacts[0]['id'])+'/zip', binary=True))
        for old in artifacts[2:]:
            self.api('actions/artifacts/'+str(old['id']), method='DELETE')


if __name__ == '__main__':
    GitHubStore(json.loads((HERE/'storage-config.json').read_text()), os.environ.get('WEATHER_OUTPUT_ROOT', 'live-output'), restore=False).cleanup()
# END: jeraldinekr-max GitHub artifact state storage
