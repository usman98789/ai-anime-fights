"""Upload finished MP4s to an existing Google Drive folder with user OAuth."""

import hashlib
import os
from pathlib import Path
import re


def _drive_files():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    default = Path.home() / ".config" / "ai-anime-fights" / "drive-token.json"
    cache = Path(os.environ.get("DRIVE_TOKEN_FILE", default)).expanduser()
    if token := os.environ.get("DRIVE_ACCESS_TOKEN"):
        credentials = Credentials(token=token)
    elif cache.is_file():
        # The Google client refreshes expired access tokens automatically.
        credentials = Credentials.from_authorized_user_file(str(cache))
    elif secret := os.environ.get("DRIVE_CLIENT_SECRET_FILE"):
        from google_auth_oauthlib.flow import InstalledAppFlow

        # The chosen folder can predate this app, so drive.file may not see it.
        flow = InstalledAppFlow.from_client_secrets_file(
            str(Path(secret).expanduser()), ["https://www.googleapis.com/auth/drive"]
        )
        credentials = flow.run_local_server(host="127.0.0.1", port=0, prompt="consent")
        cache.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with os.fdopen(os.open(cache, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            f.write(credentials.to_json())
    else:
        raise RuntimeError(
            "Set DRIVE_CLIENT_SECRET_FILE for first-time sign-in, "
            "DRIVE_TOKEN_FILE for saved credentials or DRIVE_ACCESS_TOKEN."
        )
    return build("drive", "v3", credentials=credentials, cache_discovery=False).files()


def _media(stream):
    from googleapiclient.http import MediaIoBaseUpload

    return MediaIoBaseUpload(stream, mimetype="video/mp4", chunksize=8 * 1024**2, resumable=True)


class DriveFolder:
    def __init__(self, folder_id: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", folder_id):
            raise ValueError("Provide a Google Drive folder ID, not a URL.")
        self.folder_id = folder_id
        self.files = _drive_files()
        folder = self.files.get(
            fileId=folder_id, fields="trashed,capabilities(canAddChildren)", supportsAllDrives=True
        ).execute(num_retries=3)
        if folder.get("trashed") or not folder.get("capabilities", {}).get("canAddChildren"):
            raise RuntimeError("Google Drive destination must be a writable, active folder.")

    def _entries(self, name=None):
        query = f"'{self.folder_id}' in parents and trashed=false"
        if name is not None:
            escaped = name.replace("\\", "\\\\").replace("'", "\\'")
            query += f" and name='{escaped}'"
        token = None
        while True:
            page = self.files.list(
                q=query, pageToken=token, pageSize=100, supportsAllDrives=True,
                includeItemsFromAllDrives=True, fields="nextPageToken,incompleteSearch,files(id,name)"
            ).execute(num_retries=3)
            if page.get("incompleteSearch"):
                raise RuntimeError("Drive returned an incomplete file listing. Retry the batch.")
            yield from page.get("files", [])
            token = page.get("nextPageToken")
            if not token:
                break

    def names(self) -> set[str]:
        return {item["name"] for item in self._entries()}

    def upload(self, path: Path) -> str:
        """Reuse a matching file on retry. Never replace another edit."""
        if path.suffix.lower() != ".mp4" or not path.stat().st_size:
            raise ValueError("Expected a non-empty MP4.")
        existing = list(self._entries(path.name))
        if len(existing) > 1:
            raise RuntimeError(f"Multiple files named {path.name} already exist in Drive.")
        with path.open("rb") as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024**2), b""):
                digest.update(block)
            size = stream.tell()
            if existing:
                file_id = existing[0]["id"]
            else:
                stream.seek(0)
                request = self.files.create(
                    body={"name": path.name, "parents": [self.folder_id]},
                    media_body=_media(stream), fields="id", supportsAllDrives=True
                )
                result = None
                while result is None:
                    _, result = request.next_chunk(num_retries=3)
                file_id = result["id"]
        item = self.files.get(
            fileId=file_id, fields="name,parents,size,sha256Checksum,webViewLink,trashed",
            supportsAllDrives=True
        ).execute(num_retries=3)
        if (item.get("trashed") or item.get("name") != path.name
                or self.folder_id not in item.get("parents", [])
                or int(item.get("size", -1)) != size
                or item.get("sha256Checksum", digest.hexdigest()) != digest.hexdigest()):
            raise RuntimeError(f"Could not verify {path.name} on Drive. Local file retained.")
        return item.get("webViewLink") or file_id
