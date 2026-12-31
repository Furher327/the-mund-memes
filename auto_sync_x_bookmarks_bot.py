"""
The Mund Memes (themundmemes.org) - Automated X Bookmarks Sync Bot
-----------------------------------------------------------------
Uses `twikit` (free, no paid X API needed) to fetch bookmarks from
@ShreeanshM74571 and write them directly into `memes.json`.

Setup (run once):
    pip install twikit
    Save your X cookies as `cookies.json` (using a browser extension
    like "Cookie-Editor" while logged into X as @ShreeanshM74571).

Run manually or via GitHub Actions every 30 minutes:
    python sync_bookmarks_bot.py
"""

import asyncio
import json
import os
from datetime import datetime
from twikit import Client

# Configuration
COOKIES_FILE = "cookies.json"
OUTPUT_FILE = "memes.json"
DEFAULT_HANDLE = "@ShreeanshM74571"
MAX_BOOKMARKS = 40  # Number of recent bookmarks to pull per run


def load_existing_memes() -> list:
    """Load existing memes.json so we don't duplicate or wipe old entries."""
    if not os.path.exists(OUTPUT_FILE):
        return []
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError) as err:
        print(f"[Warn] Could not read {OUTPUT_FILE}: {err}")
        return []


def extract_image_url(tweet) -> str | None:
    """Grab the first photo/media URL from a tweet if one exists."""
    try:
        media_list = getattr(tweet, "media", None) or []
        for m in media_list:
            url = getattr(m, "media_url", None) or getattr(m, "url", None)
            if url:
                return url
    except Exception:
        pass
    return None


def map_tweet_to_meme(tweet) -> dict:
    """Convert a twikit Tweet object into The Mund Memes JSON format."""
    user = getattr(tweet, "user", None)
    screen_name = getattr(user, "screen_name", "ShreeanshM74571")
    author_name = getattr(user, "name", screen_name)
    text = (getattr(tweet, "text", "") or "").strip()
    tweet_id = str(getattr(tweet, "id", int(datetime.now().timestamp())))

    return {
        "id": f"x_{tweet_id}",
        "title": f"Saved by {author_name}" if author_name else DEFAULT_HANDLE,
        "caption": text,
        "topTag": "AUTO-SYNCED FROM X",
        "handle": f"@{screen_name}",
        "time": datetime.now().strftime("%b %d, %H:%M"),
        "category": "Relatable",
        "views": 0,
        "likes": 0,
        "theme": "crimson",
        "imageUrl": extract_image_url(tweet),
        "xUrl": f"https://x.com/{screen_name}/status/{tweet_id}",
    }


async def sync_bookmarks():
    """Authenticate with cookies, fetch bookmarks, and update memes.json."""
    if not os.path.exists(COOKIES_FILE):
        print(
            f"[Error] '{COOKIES_FILE}' not found. Export your X cookies "
            "as JSON and save them to cookies.json first."
        )
        return

    client = Client("en-US")
    try:
        client.load_cookies(COOKIES_FILE)
        print(f"[Info] Fetching latest {MAX_BOOKMARKS} bookmarks...")
        bookmarks = await client.get_bookmarks(count=MAX_BOOKMARKS)
    except Exception as err:
        print(f"[Error] Failed to fetch bookmarks from X: {err}")
        return

    existing = load_existing_memes()
    existing_ids = {item.get("id") for item in existing}

    new_items = []
    for tweet in bookmarks:
        meme = map_tweet_to_meme(tweet)
        if meme["id"] not in existing_ids:
            new_items.append(meme)
            existing_ids.add(meme["id"])

    if not new_items:
        print("[Info] No new bookmarks found. memes.json is already up to date.")
        return

    # Put newest bookmarks at the top
    updated = new_items + existing
    try:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(updated, f, indent=2, ensure_ascii=False)
        print(f"[Success] Added {len(new_items)} new meme(s) to {OUTPUT_FILE}!")
    except OSError as err:
        print(f"[Error] Could not write {OUTPUT_FILE}: {err}")


if __name__ == "__main__":
    asyncio.run(sync_bookmarks())