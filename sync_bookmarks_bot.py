import json
import os
import re
import sys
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
MAX_PAGES = 20  # Safety cap so pagination never loops forever

# Standard X web Bearer token (publicly embedded in x.com web client)
X_BEARER_TOKEN = (
    "Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
    "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)

# BookmarkTimeline GraphQL endpoint ID (can be overridden via GitHub Secret/env var)
BOOKMARKS_QUERY_ID = os.getenv("X_BOOKMARKS_QUERY_ID", "tmd4ifV8RHltGBjMhsj-jw")
BOOKMARKS_URL = f"https://x.com/i/api/graphql/{BOOKMARKS_QUERY_ID}/Bookmarks"

GRAPHQL_FEATURES = {
    "graphql_timeline_v2_bookmark_timeline": True,
    "rweb_tipjar_consumption_enabled": True,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_phone_label_enabled": False,
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "communities_web_enable_tweet_community_results_enabled": True,
    "c9s_tweet_anatomy_moderator_badge_enabled": True,
    "articles_preview_enabled": True,
    "responsive_web_edit_tweet_api_enabled": True,
    "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
    "view_counts_everywhere_api_enabled": True,
    "longform_notetweets_consumption_enabled": True,
    "responsive_web_twitter_article_tweet_consumption_enabled": True,
    "tweet_awards_web_tipping_enabled": False,
    "freedom_of_speech_not_reach_fetch_enabled": True,
    "standardized_nudges_misinfo": True,
    "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
    "rweb_video_timestamps_enabled": True,
    "longform_notetweets_rich_text_read_enabled": True,
    "longform_notetweets_inline_media_enabled": True,
    "responsive_web_enhance_cards_enabled": False,
}


def log(msg: str) -> None:
    print(f"[sync-bot] {msg}", flush=True)


# ---------------------------------------------------------------------------
# Cookies & Auth
# ---------------------------------------------------------------------------
def load_cookies(path: Path) -> dict[str, str]:
    """Load cookies.json supporting list-of-dicts (Cookie-Editor) or flat dict formats."""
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
        log(f"ERROR: cookies.json is not valid JSON: {exc}")
        sys.exit(1)

    cookies: dict[str, str] = {}
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "name" in item and "value" in item:
                cookies[str(item["name"])] = str(item["value"])
    elif isinstance(data, dict):
        cookies = {str(k): str(v) for k, v in data.items()}
    else:
        log(f"ERROR: Unexpected JSON structure in cookies.json: {type(data).__name__}")
        sys.exit(1)

    log(f"Loaded {len(cookies)} cookies from {path}.")
    return cookies


def build_session(cookies: dict[str, str]) -> requests.Session:
    ct0 = cookies.get("ct0")
    auth_token = cookies.get("auth_token")

    if not auth_token or not ct0:
        log(
            f"ERROR: Missing required cookie(s). "
            f"auth_token present: {bool(auth_token)}, ct0 present: {bool(ct0)}"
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


# ---------------------------------------------------------------------------
# Tweet Mapping
# ---------------------------------------------------------------------------
def map_tweet_to_meme(tweet_result: dict[str, Any]) -> dict[str, Any] | None:
    """Convert a raw X GraphQL tweet object into our meme schema."""
    if not isinstance(tweet_result, dict):
        return None

    # Unwrap visibility-wrapped main tweets
    if tweet_result.get("__typename") == "TweetWithVisibilityResults":
        tweet_result = tweet_result.get("tweet", {}) or {}

    legacy = tweet_result.get("legacy", {}) or {}
    rest_id = str(tweet_result.get("rest_id") or legacy.get("id_str") or "").strip()
    if not rest_id:
        return None

    # 1. Author handle
    user_result = tweet_result.get("core", {}).get("user_results", {}).get("result", {}) or {}
    screen_name = (
        user_result.get("core", {}).get("screen_name")
        or user_result.get("legacy", {}).get("screen_name")
        or DEFAULT_HANDLE.lstrip("@")
    )
    handle = f"@{screen_name}"

    # 2. Caption (Note Tweets -> full_text -> Quote Tweet)
    note_text = (
        tweet_result.get("note_tweet", {})
        .get("note_tweet_results", {})
        .get("result", {})
        .get("text", "")
    )
    quoted_result = tweet_result.get("quoted_status_result", {}).get("result", {}) or {}
    if quoted_result.get("__typename") == "TweetWithVisibilityResults":
        quoted_result = quoted_result.get("tweet", {}) or {}
    quoted_legacy = quoted_result.get("legacy", {}) or {}

    raw_text = note_text or legacy.get("full_text") or quoted_legacy.get("full_text") or ""
    clean_text = re.sub(r"https://t\.co/\S+$", "", raw_text).strip()

    # 3. Media URL (image or video thumbnail)
    def find_media_url(leg: dict[str, Any]) -> str | None:
        media_list = (
            leg.get("extended_entities", {}).get("media")
            or leg.get("entities", {}).get("media")
            or []
        )
        for m in media_list:
            url = m.get("media_url_https") or m.get("media_url")
            if url:
                return url
        return None

    image_url = find_media_url(legacy) or find_media_url(quoted_legacy)

    # 4. Timestamp & metadata
    created_at = legacy.get("created_at", "")
    time_label = created_at[4:16].strip() if len(created_at) >= 16 else "Synced"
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
        "likes": int(legacy.get("favorite_count") or 0),
        "theme": theme,
        "imageUrl": image_url,
        "xUrl": f"https://x.com/{screen_name}/status/{rest_id}",
    }


# ---------------------------------------------------------------------------
# Fetching & Pagination
# ---------------------------------------------------------------------------
def fetch_bookmarks_page(session: requests.Session, cursor: str | None = None) -> dict[str, Any]:
    variables: dict[str, Any] = {
        "count": 20,
        "includePromotedContent": False,
    }
    if cursor:
        variables["cursor"] = cursor

    url = (
        f"{BOOKMARKS_URL}"
        f"?variables={quote(json.dumps(variables))}"
        f"&features={quote(json.dumps(GRAPHQL_FEATURES))}"
    )

    resp = session.get(url, timeout=30)
    if resp.status_code != 200:
        log(f"ERROR: X API returned HTTP {resp.status_code}: {resp.text[:300]}")
        sys.exit(1)

    return resp.json()


def parse_timeline_page(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    instructions = (
        payload.get("data", {})
        .get("bookmark_timeline_v2", {})
        .get("timeline", {})
        .get("instructions", [])
    )

    memes: list[dict[str, Any]] = []
    next_cursor: str | None = None

    for instr in instructions:
        if instr.get("type") != "TimelineAddEntries":
            continue
        for entry in instr.get("entries", []):
            entry_id = str(entry.get("entryId", ""))
            content = entry.get("content", {}) or {}

            if entry_id.startswith("cursor-bottom-"):
                next_cursor = content.get("value")
                continue

            item_content = content.get("itemContent", {}) or {}
            tweet_result = item_content.get("tweet_results", {}).get("result", {})
            meme = map_tweet_to_meme(tweet_result)
            if meme:
                memes.append(meme)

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


def main() -> None:
    log("Starting X bookmarks sync...")
    cookies = load_cookies(COOKIES_FILE)
    session = build_session(cookies)

    fetched: list[dict[str, Any]] = []
    cursor: str | None = None

    for page in range(1, MAX_PAGES + 1):
        log(f"Fetching page {page}...")
        payload = fetch_bookmarks_page(session, cursor)
        page_memes, next_cursor = parse_timeline_page(payload)
        log(f"Page {page}: parsed {len(page_memes)} tweet(s).")

        if not page_memes:
            break

        fetched.extend(page_memes)

        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor

    existing = load_existing_memes(OUTPUT_FILE)
    existing_ids = {str(item.get("id")) for item in existing if item.get("id")}

    new_items = [m for m in fetched if m["id"] not in existing_ids]
    merged = new_items + existing

    OUTPUT_FILE.write_text(
        json.dumps(merged, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    with_images = sum(1 for m in merged if m.get("imageUrl"))
    log(
        f"Done! Added {len(new_items)} new meme(s). "
        f"Total saved: {len(merged)} ({with_images} with image URLs)."
    )


if __name__ == "__main__":
    main()
