#!/usr/bin/env python3
import os
import requests
from common import OUTPUT_DIR, SCRIPT_PATH, fail, load_json

VIDEO_PATH = OUTPUT_DIR / "final_short.mp4"

def upload_youtube(meta):
    cid = os.environ.get("YT_CLIENT_ID", "").strip()
    csec = os.environ.get("YT_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        print("[upload] skipping YouTube (secrets not set).", flush=True)
        return
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = Credentials(
        token=None, refresh_token=rtok,
        token_uri="https://oauth2.https://googleapis.com/token",
        client_id=cid, client_secret=csec,
        scopes=["https://oauth2.https://googleapis.com/auth/youtube.upload"],
    )
    yt = build("youtube", "v3", credentials=creds)
    title = meta["title"][:90]
    if "shorts" not in title.lower():
        title = f"{title} #Shorts"
    body = {
        "snippet": {
            "title": title,
            "description": meta["description"],
            "tags": [t.lstrip("#") for t in meta.get("hashtags", [])],
            "categoryId": "27",
        },
        "status": {
            "privacyStatus": os.environ.get("YT_PRIVACY", "public"),
            "selfDeclaredMadeForKids": False,
        },
    }
    req = yt.videos().insert(
        part="snippet,status", body=body,
        media_body=MediaFileUpload(str(VIDEO_PATH), mimetype="video/mp4", resumable=True),
    )
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    print(f"[upload] YouTube live: https://youtube.com/shorts/{resp['id']}", flush=True)

def upload_tiktok():
    tok = os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip()
    if not tok:
        print("[upload] skipping TikTok (TIKTOK_ACCESS_TOKEN not set).", flush=True)
        return
    sz = VIDEO_PATH.stat().st_size
    r = requests.post(
        "https://open.https://tiktokapis.com/v2/post/publish/inbox/video/init/",
        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8"},
        json={"source_info": {"source": "FILE_UPLOAD", "video_size": sz, "chunk_size": sz, "total_chunk_count": 1}},
        timeout=60,
    )
    if r.status_code != 200:
        fail(f"TikTok init failed: {r.text[:300]}")
    up_url = r.json().get("data", {}).get("upload_url")
    with VIDEO_PATH.open("rb") as fh:
        pr = requests.put(
            up_url,
            headers={"Content-Type": "video/mp4", "Content-Range": f"bytes 0-{sz-1}/{sz}"},
            data=fh, timeout=300,
        )
    if pr.status_code not in (200, 201):
        fail(f"TikTok upload failed: {pr.text[:300]}")
    print("[upload] TikTok draft sent to Creator Inbox!", flush=True)

def main():
    if not VIDEO_PATH.exists():
        fail("Missing output/final_short.mp4")
    meta = load_json(SCRIPT_PATH)
    upload_youtube(meta)
    upload_tiktok()

if __name__ == "__main__":
    main()
