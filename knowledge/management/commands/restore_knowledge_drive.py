from datetime import date
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials
from requests import RequestException

from core.models import Classification


class Command(BaseCommand):
    help = "Restore the explicitly listed Google Drive PDFs into the deployment."

    def handle(self, *args, **options):
        try:
            manifest = json.loads(os.environ["KNOWLEDGE_DRIVE_MANIFEST"])
            key = json.loads(os.environ["KNOWLEDGE_DRIVE_SERVICE_ACCOUNT_JSON"])
            if not isinstance(manifest, list) or not manifest:
                raise ValueError("Manifest is empty or invalid.")
            files = []
            for entry in manifest:
                file_id, name = entry["id"], entry["name"]
                if not re.fullmatch(r"[a-zA-Z0-9_-]{10,90}", file_id):
                    raise ValueError("Invalid Drive file ID.")
                if not name.lower().endswith(".pdf") or re.search(r'[/\\]', name):
                    raise ValueError("Invalid PDF filename.")
                files.append((file_id, name, date.fromisoformat(entry["published"])))
            credentials = Credentials.from_service_account_info(
                key, scopes=["https://www.googleapis.com/auth/drive.readonly"],
            )
        except (GoogleAuthError, KeyError, TypeError, ValueError):
            raise CommandError("Check the Drive manifest and service account settings.") from None

        with AuthorizedSession(credentials) as session, TemporaryDirectory() as directory:
            for file_id, name, published in files:
                path = Path(directory) / name
                try:
                    with session.get(
                        f"https://www.googleapis.com/drive/v3/files/{file_id}",
                        params={"alt": "media", "supportsAllDrives": "true"},
                        stream=True, timeout=(10, 90),
                    ) as response, path.open("wb") as stream:
                        response.raise_for_status()
                        for chunk in response.iter_content(chunk_size=1024 * 1024):
                            stream.write(chunk)
                except (GoogleAuthError, RequestException, OSError):
                    raise CommandError(f"Could not download {name}. Check Drive read access.") from None
                call_command("import_knowledge_pdfs", path, published=published,
                             classification=Classification.RESTRICTED, drive_id=file_id)
