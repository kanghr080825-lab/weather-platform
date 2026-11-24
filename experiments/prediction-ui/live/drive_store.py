# BEGIN: jeraldinekr-max scoped weather Drive storage
import datetime as dt
import io
import json
import os
import pathlib
import re
import uuid


class DriveStore:
    def __init__(self, config, credentials=None):
        raw = os.environ.get('GOOGLE_DRIVE_CREDENTIALS_JSON', '').strip()
        if credentials is None and not raw:
            raise RuntimeError('GitHub Secret GOOGLE_DRIVE_CREDENTIALS_JSON is not configured')
        from google.auth.transport.requests import AuthorizedSession
        if credentials is None:
            import google.auth
            info = json.loads(raw)
            if info.get('type') not in ['authorized_user', 'service_account']:
                raise ValueError('Only approved user OAuth or service account credentials are supported')
            credentials, _ = google.auth.load_credentials_from_dict(info, scopes=['https://www.googleapis.com/auth/drive'])
        self.http = AuthorizedSession(credentials)
        self.config = config
        self.allowed = {value for name, value in config.items() if name.endswith('_folder_id')}
        if not self.allowed or not all(re.fullmatch(r'[A-Za-z0-9_-]+', value) for value in self.allowed):
            raise ValueError('Invalid weather storage folder identifiers')

    def _request(self, method, path, **kwargs):
        host = 'https://www.googleapis.com/'
        response = self.http.request(method, host+path, timeout=90, **kwargs)
        if not response.ok:
            raise RuntimeError('Google Drive HTTP '+str(response.status_code))
        return response

    def list(self, folder):
        if folder not in self.allowed:
            raise ValueError('Folder outside configured weather workspace')
        files, token = [], None
        while True:
            params = {'q': f"'{folder}' in parents and trashed=false", 'pageSize': 1000,
                      'fields': 'nextPageToken,files(id,name,parents,createdTime,appProperties,size)', 'supportsAllDrives': 'true', 'includeItemsFromAllDrives': 'true'}
            if token:
                params['pageToken'] = token
            data = self._request('GET', 'drive/v3/files', params=params).json()
            files.extend(data.get('files', [])); token = data.get('nextPageToken')
            if not token:
                return files

    def find(self, folder, name):
        found = [f for f in self.list(folder) if f['name'] == name]
        if len(found) > 1:
            raise RuntimeError('Ambiguous duplicate weather file '+name)
        return found[0] if found else None

    def read(self, folder, name, limit=64*1024**2):
        found = self.find(folder, name)
        if found is None:
            return None
        if int(found.get('size', 0)) > limit:
            raise RuntimeError('Weather file exceeds configured size cap')
        response = self._request('GET', 'drive/v3/files/'+found['id'], params={'alt': 'media', 'supportsAllDrives': 'true'}, stream=True)
        out = io.BytesIO()
        for chunk in response.iter_content(1024*1024):
            out.write(chunk)
            if out.tell() > limit:
                raise RuntimeError('Weather file exceeds configured size cap')
        return out.getvalue()

    def write(self, folder, name, content, mime='application/octet-stream', replace=False, kind='managed'):
        if folder not in self.allowed:
            raise ValueError('Folder outside configured weather workspace')
        existing = self.find(folder, name)
        if existing and not replace:
            raise RuntimeError('Refusing to overwrite immutable weather file '+name)
        metadata = {'name': name, 'appProperties': {'weather_pipeline': 'plan1', 'kind': kind}}
        if not existing:
            metadata['parents'] = [folder]
        boundary = 'weather-'+uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'.encode()+json.dumps(metadata).encode()+
                f'\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n'.encode()+content+f'\r\n--{boundary}--\r\n'.encode())
        path = 'upload/drive/v3/files'+('/'+existing['id'] if existing else '')
        data = self._request('PATCH' if existing else 'POST', path,
            params={'uploadType': 'multipart', 'supportsAllDrives': 'true', 'fields': 'id,name,webViewLink'},
            headers={'Content-Type': 'multipart/related; boundary='+boundary}, data=body).json()
        return data

    def expire_raw(self, now=None):
        """Trash only raw files created by this pipeline, inside the verified dedicated raw folder."""
        now = now or dt.datetime.now(dt.timezone.utc)
        folder = self.config['raw_folder_id']
        count = 0
        for item in self.list(folder):
            props = item.get('appProperties', {})
            if props.get('weather_pipeline') != 'plan1' or props.get('kind') != 'raw24h':
                continue
            created = dt.datetime.fromisoformat(item['createdTime'].replace('Z', '+00:00'))
            if now-created >= dt.timedelta(hours=self.config.get('raw_retention_hours', 24)):
                self._request('PATCH', 'drive/v3/files/'+item['id'], params={'supportsAllDrives': 'true'}, json={'trashed': True})
                count += 1
        return count
# END: jeraldinekr-max scoped weather Drive storage
