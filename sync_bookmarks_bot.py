import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
COOKIES_FILE = Path("cookies.json")
OUTPUT_FILE = Path("memes.json")
DEFAULT_HANDLE = "@Shreeansh"
MAX_PAGES = 200       # 200 pages x 20 tweets = up to 4,000 bookmarks
PAGE_DELAY_SEC = 1.5  # Pause between pages to avoid X rate limits

# Public X web Bearer token
X_BEARER_TOKEN = (
    "Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
    "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)

# Uses X_BOOKMARKS_QUERY_ID secret if set, otherwise falls back to your current live ID
BOOKMARKS_QUERY_ID = os.getenv("X_BOOKMARKS_QUERY_ID", "").strip() or "eeBBrB2i_geJHTeK61GYxQ"
BOOKMARKS_URL = f"https://x.com/i/api/graphql/{BOOKMARKS_QUERY_ID}/BookmarkTimeline"


def log(msg: str) -> None:
    print(f"[sync-bot] {msg}", flush=True)


def load_cookies(path: Path) -> dict[str, str]:
    if not path.exists():
        log(f"ERROR: {path} not found. Check your X_COOKIES GitHub Secret.")
        sys.exit(1)

    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        log("ERROR: cookies.json is empty. Check your X_COOKIES GitHub Secret.")
        sys.exit(1)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        log(f"ERROR: cookies.json is invalid JSON: {exc}")
        sys.exit(1)

    cookies: dict[str, str] = {}
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "name" in item and "value" in item:
                cookies[str(item["name"])] = str(item["value"])
    elif isinstance(data, dict):
        cookies = {str(k): str(v) for k, v in data.items()}
    else:
        log(f"ERROR: Unexpected cookies.json format: {type(data).__name__}")
        sys.exit(1)

    log(f"Loaded {len(cookies)} cookies from {path}.")
    return cookies


def build_session(cookies: dict[str, str]) -> requests.Session:
    ct0 = cookies.get("ct0")
    auth_token = cookies.get("auth_token")

    if not auth_token or not ct0:
        log(
            f"ERROR: Missing required cookie(s). "
            f"auth_token: {bool(auth_token)}, ct0: {bool(ct0)}"
        )
        sys.exit(1)

    session = requests.Session()
    session.cookies.update(cookies)
    session.headers.update(
        {
            "Authorization": X_BEARER_TOKEN,
            "x-csrf-token": ct0,
            "x-twitter-active-user": "yes",
            "x-twitter-auth-type": "OAuth2Session",
            "x-twitter-client-language": "en",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/130.0.0.0 Safari/537.36"
            ),
            "Referer": "https://x.com/i/bookmarks",
        }
    )
    return session


def map_tweet_to_meme(tweet_result: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(tweet_result, dict):
        return None

    # Unwrap visibility-wrapped tweets
    if tweet_result.get("__typename") == "TweetWithVisibilityResults":
        tweet_result = tweet_result.get("tweet", {}) or {}

    legacy = tweet_result.get("legacy", {}) or {}
    rest_id = str(tweet_result.get("rest_id") or legacy.get("id_str") or "").strip()
    if not rest_id:
        return None

    # 1. Handle
    user_result = tweet_result.get("core", {}).get("user_results", {}).get("result", {}) or {}
    screen_name = (
        user_result.get("core", {}).get("screen_name")
        or user_result.get("legacy", {}).get("screen_name")
        or DEFAULT_HANDLE.lstrip("@")
    )
    handle = f"@{screen_name}"

    # 2. Helper: recursively search for the first matching key's non-empty value
    def find_first(obj: Any, keys: tuple[str, ...]) -> Any:
        if isinstance(obj, dict):
            for k in keys:
                val = obj.get(k)
                if val not in (None, "", [], {}):
                    return val
            for v in obj.values():
                found = find_first(v, keys)
                if found not in (None, "", [], {}):
                    return found
        elif isinstance(obj, list):
            for item in obj:
                found = find_first(item, keys)
                if found not in (None, "", [], {}):
                    return found
        return None

    # 3. Helper: recursively find the first real meme/video thumbnail URL
    def find_image_url(obj: Any) -> str | None:
        preferred: list[str] = []
        fallback: list[str] = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                for k, val in node.items():
                    if isinstance(val, str) and "pbs.twimg.com" in val:
                        if "profile_images" in val or "profile_banners" in val:
                            continue
                        if any(
                            tag in val
                            for tag in (
                                "/media/",
                                "ext_tw_video_thumb",
                                "amplify_video_thumb",
                                "tweet_video_thumb",
                            )
                        ):
                            preferred.append(val)
                        elif k in (
                            "media_url_https",
                            "media_url",
                            "original_img_url",
                            "image_url",
                            "poster",
                            "thumbnail_image_url",
                            "url",
                        ):
                            fallback.append(val)
                    else:
                        walk(val)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(obj)
        return preferred[0] if preferred else (fallback[0] if fallback else None)

    # 4. Helper: recursively find the highest-bitrate MP4 video URL
    def find_video_url(obj: Any) -> str | None:
        mp4s: list[tuple[int, str]] = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                variants = node.get("variants")
                if isinstance(variants, list):
                    for v in variants:
                        if (
                            isinstance(v, dict)
                            and v.get("content_type") == "video/mp4"
                            and isinstance(v.get("url"), str)
                        ):
                            mp4s.append((int(v.get("bitrate") or 0), v["url"]))
                for val in node.values():
                    walk(val)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(obj)
        if not mp4s:
            return None
        mp4s.sort(key=lambda x: x[0], reverse=True)
        return mp4s[0][1]

    raw_text = str(find_first(tweet_result, ("full_text", "text")) or "")
    clean_text = re.sub(r"https://t\.co/\S+$", "", raw_text).strip()

    image_url = find_image_url(tweet_result)
    video_url = find_video_url(tweet_result)

    created_at = str(find_first(tweet_result, ("created_at",)) or "")
    time_label = created_at[4:16].strip() if len(created_at) >= 16 else "Synced"
    likes_val = find_first(tweet_result, ("favorite_count", "like_count")) or 0

    title_preview = (
        (clean_text[:45] + "…")
        if len(clean_text) > 45
        else (clean_text or f"Post by {handle}")
    )

    themes = ["gold", "obsidian"]
    theme = themes[hash(rest_id) % len(themes)]

    return {
        "id": f"x_{rest_id}",
        "title": title_preview,
        "caption": clean_text,
        "topTag": "AUTO-SYNCED FROM X",
        "handle": handle,
        "time": time_label,
        "category": "DIABOLICAL MEMES",
        "views": 0,
        "likes": int(likes_val) if str(likes_val).isdigit() else 0,
        "theme": theme,
        "imageUrl": image_url,
        "videoUrl": video_url,
        "xUrl": f"https://x.com/{screen_name}/status/{rest_id}",
    }


def fetch_bookmarks_page(session: requests.Session, cursor: str | None = None) -> dict[str, Any]:
    variables: dict[str, Any] = {
        "count": 20,
        "__relay_internal__pv__xclientsfeaturesappviewerisloggedinrelayprovider": True,
        "__relay_internal__pv__xclientsfeaturestweetcomponentssupplementaryframeenabledrelayprovider": False,
        "__relay_internal__pv__xclientsfeaturestranslationgroktranslatedpostenabledrelayprovider": True,
        "__relay_internal__pv__replydownvoteenabledrelayprovider": False,
        "__relay_internal__pv__xclientsfeaturestweetcomponentspostctapostctafetchenabledrelayprovider": True,
        "__relay_internal__pv__xclientsfeaturestweetcomponentsgrokanalyzepostrelayprovider": True,
        "__relay_internal__pv__xclientsfeaturestranslationnoteautotranslationenabledrelayprovider": True,
        "__relay_internal__pv__brandpartnerlabelenabledrelayprovider": False,
        "__relay_internal__pv__brandpartnerreviewenabledrelayprovider": False,
        "__relay_internal__pv__xclientsfeaturestweetcomponentsmediavideochaptersfetchenabledrelayprovider": False,
        "__relay_internal__pv__brandpartnertaggingenabledrelayprovider": False,
        "__relay_internal__pv__composerv2enabledrelayprovider": False,
        "__relay_internal__pv__xclientsfeaturestweetliveeventpostcontextliveeventpostcontextenabledrelayprovider": True,
        "__relay_internal__pv__xclientsfeaturestweetsportspostcontextenabledrelayprovider": True,
        "__relay_internal__pv__timelineuserbioautotranslationrelayprovider": True,
    }
    if cursor:
        variables["cursor"] = cursor

    url = f"{BOOKMARKS_URL}?variables={quote(json.dumps(variables))}"

    resp = session.get(url, timeout=30)
    if resp.status_code == 429:
        log("WARNING: Rate limited (HTTP 429). Saving what we have so far.")
        return {}
    if resp.status_code != 200:
        log(f"ERROR: X API returned HTTP {resp.status_code}: {resp.text[:300]}")
        sys.exit(1)

    return resp.json()


def parse_timeline_page(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    data = payload.get("data", {}) or {}
    instructions = (
        data.get("bookmark_timeline_v2", {}).get("timeline", {}).get("instructions", [])
        or []
    )

    memes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    next_cursor: str | None = None

    def extract_tweets(obj: Any) -> None:
        if isinstance(obj, dict):
            if "tweet_results" in obj and isinstance(obj["tweet_results"], dict):
                result = obj["tweet_results"].get("result")
                meme = map_tweet_to_meme(result)
                if meme and meme["id"] not in seen_ids:
                    seen_ids.add(meme["id"])
                    memes.append(meme)
                    return
            for v in obj.values():
                extract_tweets(v)
        elif isinstance(obj, list):
            for item in obj:
                extract_tweets(item)

    def find_cursors(obj: Any) -> None:
        nonlocal next_cursor
        if isinstance(obj, dict):
            entry_id = str(obj.get("entryId", ""))
            content = obj.get("content") if isinstance(obj.get("content"), dict) else {}

            if entry_id.startswith("cursor-bottom-"):
                val = content.get("value") or (content.get("itemContent") or {}).get("value")
                if val:
                    next_cursor = str(val)

            cursor_type = str(obj.get("cursor_type") or obj.get("cursorType") or "")
            if cursor_type in ("Bottom", "ShowMore", "ShowMoreThreads"):
                val = (
                    obj.get("value")
                    or content.get("value")
                    or (content.get("itemContent") or {}).get("value")
                )
                if val:
                    next_cursor = str(val)

            for v in obj.values():
                find_cursors(v)
        elif isinstance(obj, list):
            for item in obj:
                find_cursors(item)

    extract_tweets(instructions)
    find_cursors(payload)

    return memes, next_cursor


def load_existing_memes(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception as exc:
        log(f"WARNING: Could not parse existing {path} ({exc}); starting fresh.")
        return []


def save_merged(existing: list[dict[str, Any]], fetched: list[dict[str, Any]]) -> int:
    existing_ids = {str(item.get("id")) for item in existing if item.get("id")}
    new_items = [m for m in fetched if m["id"] not in existing_ids]
    merged = new_items + existing
    OUTPUT_FILE.write_text(
        json.dumps(merged, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return len(new_items)


def main() -> None:
    log("Starting X bookmarks sync...")
    log(f"Using query ID: {BOOKMARKS_QUERY_ID[:6]}... (len={len(BOOKMARKS_QUERY_ID)})")

    cookies = load_cookies(COOKIES_FILE)
    session = build_session(cookies)
    existing = load_existing_memes(OUTPUT_FILE)

    fetched: list[dict[str, Any]] = []
    seen_fetched: set[str] = set()
    cursor: str | None = None
    used_cursors: set[str] = set()

    for page in range(1, MAX_PAGES + 1):
        log(f"Fetching page {page}...")
        payload = fetch_bookmarks_page(session, cursor)
        if not payload:
            break

        page_memes, next_cursor = parse_timeline_page(payload)
        new_on_page = 0
        for m in page_memes:
            if m["id"] not in seen_fetched:
                seen_fetched.add(m["id"])
                fetched.append(m)
                new_on_page += 1

        log(
            f"Page {page}: parsed {len(page_memes)} tweet(s) "
            f"({new_on_page} unique). Next cursor found: {bool(next_cursor)}."
        )

        # Save progress after every page
        save_merged(existing, fetched)

        if not page_memes or new_on_page == 0:
            log("No new tweets on this page; reached the end of bookmarks.")
            break

        if not next_cursor or next_cursor in used_cursors:
            log("No further cursor; finished paginating.")
            break

        used_cursors.add(next_cursor)
        cursor = next_cursor
        time.sleep(PAGE_DELAY_SEC)

    added = save_merged(existing, fetched)
    final_data = load_existing_memes(OUTPUT_FILE)
    with_images = sum(1 for m in final_data if m.get("imageUrl"))
    with_videos = sum(1 for m in final_data if m.get("videoUrl"))
    log(
        f"Done! Added {added} new meme(s). "
        f"Total saved in {OUTPUT_FILE}: {len(final_data)} "
        f"({with_images} with image URLs, {with_videos} with video URLs)."
    )


if __name__ == "__main__":
    main()
