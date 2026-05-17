"""
drive_to_sheet.py
=================

What this script does:

1.  Opens a browser, asks you to sign in to Google and grant Drive + Sheets
    access (only the first time -- a `token.json` is saved so subsequent runs
    are silent).
2.  Sets the given Google Drive folder's sharing to "Anyone with the link can
    view".
3.  Lists every audio/video file inside that folder (.mp3, .mp4, .wav, .m4a,
    .mov, .mkv, .webm, .flac, .ogg, .opus, .aac, .avi, .m4v).
4.  Writes [File Name, Drive Link] rows into the specified tab of the
    specified Google Sheet (clears the tab first, then writes a fresh
    header + rows).

----------------------------------------------------------------------------
ONE-TIME SETUP  (only needed before the very first run)
----------------------------------------------------------------------------
You need a `credentials.json` file from Google Cloud. This is what Google
requires to even start the browser-login flow.

  1. Go to https://console.cloud.google.com/  (sign in with the same Google
     account that owns the Drive folder + Google Sheet).
  2. Top bar -> create a new project (any name, e.g. "bfl-audio").
  3. Left menu -> "APIs & Services" -> "Library".
       - Search "Google Drive API"   -> Enable
       - Search "Google Sheets API"  -> Enable
  4. Left menu -> "APIs & Services" -> "OAuth consent screen".
       - User type: External -> Create.
       - App name: anything (e.g. bfl-audio). Support email: your email.
         Developer contact: your email. Save and continue through the rest
         (you can leave scopes empty here -- we request them in code).
       - On the "Test users" step add your own Google email.
  5. Left menu -> "APIs & Services" -> "Credentials".
       - "+ Create Credentials" -> "OAuth client ID".
       - Application type: "Desktop app".  Name: anything. Create.
       - Download the JSON, rename to `credentials.json`, drop it into THIS
         folder (next to drive_to_sheet.py).

That's it. You'll never need to repeat those steps.

----------------------------------------------------------------------------
USAGE
----------------------------------------------------------------------------
    py drive_to_sheet.py \
        --folder  "<drive folder id or full URL>" \
        --sheet   "<sheet id or full URL>" \
        --tab     "<tab/sheet name in the spreadsheet>"

Examples:
    py drive_to_sheet.py --folder 1AbCDeF... --sheet 1XyZ... --tab "Audio Links"
    py drive_to_sheet.py --folder https://drive.google.com/drive/folders/1AbCDeF... \
                         --sheet  https://docs.google.com/spreadsheets/d/1XyZ.../edit \
                         --tab    "Audio Links"

If you omit any of --folder / --sheet / --tab, the script will prompt you.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).parent
CREDENTIALS_FILE = SCRIPT_DIR / "credentials.json"
TOKEN_FILE = SCRIPT_DIR / "token.json"

SCOPES = [
    "https://www.googleapis.com/auth/drive",          # to change permissions + list files
    "https://www.googleapis.com/auth/spreadsheets",   # to write to the sheet
]

# Drive mimeTypes we treat as audio/video.  Keep broad so we don't miss anything.
MEDIA_MIME_PREFIXES = ("audio/", "video/")
# Some uploaders mis-tag files; also accept these explicit types/extensions:
MEDIA_EXT = {
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma",
    ".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi",
}


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def authenticate() -> Credentials:
    """Run the OAuth flow (or reuse a stored token) and return Credentials."""
    creds: Credentials | None = None

    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! Stored token unreadable ({exc}); re-authenticating.")
            creds = None

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except Exception as exc:  # noqa: BLE001
            print(f"  ! Refresh failed ({exc}); doing a fresh login.")

    if not CREDENTIALS_FILE.exists():
        sys.exit(
            f"\nMissing OAuth client file: {CREDENTIALS_FILE}\n"
            "Follow the 'ONE-TIME SETUP' instructions at the top of this script.\n"
        )

    print("Opening browser for Google sign-in...")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
    # run_local_server spins up a tiny local webserver, opens the browser,
    # captures the redirect, and returns once auth is done.
    creds = flow.run_local_server(port=0, prompt="consent")
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    print(f"  Saved auth token to {TOKEN_FILE.name}")
    return creds


# ---------------------------------------------------------------------------
# ID extraction helpers
# ---------------------------------------------------------------------------
def extract_folder_id(value: str) -> str:
    """Accept either a raw ID or any Drive folder URL and return the ID."""
    value = value.strip()
    m = re.search(r"/folders/([A-Za-z0-9_-]+)", value)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([A-Za-z0-9_-]+)", value)
    if m:
        return m.group(1)
    return value  # assume already an ID


def extract_sheet_id(value: str) -> str:
    """Accept either a raw ID or any Sheets URL and return the ID."""
    value = value.strip()
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", value)
    if m:
        return m.group(1)
    return value


# ---------------------------------------------------------------------------
# Drive operations
# ---------------------------------------------------------------------------
def make_folder_public(drive, folder_id: str) -> None:
    """Grant 'anyone with the link' viewer access to the folder."""
    print(f"Setting folder {folder_id} to 'Anyone with the link can view'...")
    try:
        drive.permissions().create(
            fileId=folder_id,
            body={"role": "reader", "type": "anyone"},
            fields="id",
            supportsAllDrives=True,
        ).execute()
        print("  Folder is now public (view-only).")
    except HttpError as exc:
        # If the permission already exists Google returns 400 -- treat as ok.
        if exc.resp.status in (400, 409):
            print(f"  Folder already shared ({exc.error_details if hasattr(exc, 'error_details') else exc.reason}).")
        else:
            raise


def list_media_files(drive, folder_id: str) -> list[dict]:
    """List every audio/video file directly inside the folder."""
    print(f"Listing files in folder {folder_id}...")
    files: list[dict] = []
    page_token: str | None = None
    query = f"'{folder_id}' in parents and trashed = false"

    while True:
        resp = drive.files().list(
            q=query,
            pageSize=1000,
            fields="nextPageToken, files(id, name, mimeType, webViewLink, size)",
            pageToken=page_token,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
            orderBy="name",
        ).execute()
        files.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    media = [
        f for f in files
        if any(f.get("mimeType", "").startswith(p) for p in MEDIA_MIME_PREFIXES)
        or Path(f.get("name", "")).suffix.lower() in MEDIA_EXT
    ]
    skipped = len(files) - len(media)
    print(f"  Found {len(files)} file(s); {len(media)} are audio/video, {skipped} skipped.")
    return media


def view_link(file: dict) -> str:
    """Build the canonical /view link (more reliable than webViewLink format)."""
    return f"https://drive.google.com/file/d/{file['id']}/view"


# ---------------------------------------------------------------------------
# Sheets operations
# ---------------------------------------------------------------------------
def ensure_tab(sheets, sheet_id: str, tab_name: str) -> int:
    """Return the gridId of the target tab, creating it if it doesn't exist."""
    meta = sheets.spreadsheets().get(spreadsheetId=sheet_id).execute()
    for s in meta["sheets"]:
        if s["properties"]["title"] == tab_name:
            return s["properties"]["sheetId"]

    print(f"  Tab '{tab_name}' not found; creating it.")
    resp = sheets.spreadsheets().batchUpdate(
        spreadsheetId=sheet_id,
        body={"requests": [{"addSheet": {"properties": {"title": tab_name}}}]},
    ).execute()
    return resp["replies"][0]["addSheet"]["properties"]["sheetId"]


def write_to_sheet(sheets, sheet_id: str, tab_name: str, rows: list[list[str]]) -> None:
    """Clear the target tab and write a fresh header + the given rows."""
    print(f"Writing {len(rows)} row(s) to tab '{tab_name}'...")
    ensure_tab(sheets, sheet_id, tab_name)

    # Wipe whatever was there.
    sheets.spreadsheets().values().clear(
        spreadsheetId=sheet_id,
        range=f"'{tab_name}'",
    ).execute()

    body = {"values": [["File Name", "Link"], *rows]}
    sheets.spreadsheets().values().update(
        spreadsheetId=sheet_id,
        range=f"'{tab_name}'!A1",
        valueInputOption="USER_ENTERED",  # so links become clickable
        body=body,
    ).execute()
    print("  Sheet updated.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Make a Drive folder public and dump its audio/video links into a Google Sheet tab.",
    )
    p.add_argument("--folder", help="Drive folder ID or URL")
    p.add_argument("--sheet",  help="Google Sheet ID or URL")
    p.add_argument("--tab",    help="Tab/sheet name to write into")
    return p.parse_args()


def prompt_if_missing(value: str | None, label: str) -> str:
    if value:
        return value
    while True:
        v = input(f"{label}: ").strip()
        if v:
            return v


def main() -> None:
    args = parse_args()
    folder_in = prompt_if_missing(args.folder, "Drive folder ID or URL")
    sheet_in  = prompt_if_missing(args.sheet,  "Google Sheet ID or URL")
    tab_name  = prompt_if_missing(args.tab,    "Tab name to write into")

    folder_id = extract_folder_id(folder_in)
    sheet_id  = extract_sheet_id(sheet_in)

    creds = authenticate()
    drive  = build("drive",  "v3", credentials=creds, cache_discovery=False)
    sheets = build("sheets", "v4", credentials=creds, cache_discovery=False)

    make_folder_public(drive, folder_id)
    files = list_media_files(drive, folder_id)
    if not files:
        sys.exit("No audio/video files found in the folder. Nothing to write.")

    rows = [[f["name"], view_link(f)] for f in files]
    write_to_sheet(sheets, sheet_id, tab_name, rows)

    print(f"\nDone. Wrote {len(rows)} link(s) to '{tab_name}' tab.")
    print(f"Sheet:  https://docs.google.com/spreadsheets/d/{sheet_id}/edit")
    print(f"Folder: https://drive.google.com/drive/folders/{folder_id}")


if __name__ == "__main__":
    main()
