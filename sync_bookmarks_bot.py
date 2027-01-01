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
MAX_PAGES = 20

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

    # Handle
    user_result = tweet_result.get("core", {}).get("user_results", {}).get("result", {}) or {}
    screen_name = (
        user_result.get("core", {}).get("screen_name")
        or user_result.get("legacy", {}).get("screen_name")
        or DEFAULT_HANDLE.lstrip("@")
    )
    handle = f"@{screen_name}"

    # Caption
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

    # Media URL (main tweet first, then quoted tweet)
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


def fetch_bookmarks_page(session: requests.Session, cursor: str | None = None) -> dict[str, Any]:
    variables: dict[str, Any] = {
        "count": 20,
        "cursor": cursor,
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

    url = f"{BOOKMARKS_URL}?variables={quote(json.dumps(variables))}"

    resp = session.get(url, timeout=30)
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
    log(f"Found {len(instructions)} timeline instruction(s).")

    # Debug: show what the instruction looks like
    for i, instr in enumerate(instructions):
        entries = instr.get("entries", []) if isinstance(instr, dict) else []
        log(f"Instruction {i}: type={instr.get('type')}, entries={len(entries)}")
        if entries:
            first = entries[0]
            log(f"Sample entryId={first.get('entryId')}, content keys={list((first.get('content') or {}).keys())}")

    memes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    next_cursor: str | None = None

    def extract_from_node(obj: Any) -> None:
        nonlocal next_cursor
        if isinstance(obj, dict):
            # Capture bottom cursor for pagination
            entry_id = str(obj.get("entryId", ""))
            if entry_id.startswith("cursor-bottom-"):
                val = (obj.get("content") or {}).get("value")
                if val:
                    next_cursor = val

            # Match any tweet object containing tweet_results
            if "tweet_results" in obj and isinstance(obj["tweet_results"], dict):
                result = obj["tweet_results"].get("result")
                meme = map_tweet_to_meme(result)
                if meme and meme["id"] not in seen_ids:
                    seen_ids.add(meme["id"])
                    memes.append(meme)
                    return

            for v in obj.values():
                extract_from_node(v)
        elif isinstance(obj, list):
            for item in obj:
                extract_from_node(item)

    extract_from_node(instructions)
    return memes, next_cursor
            for v in obj.values():
                extract_from_node(v)
        elif isinstance(obj, list):
            for item in obj:
                extract_from_node(item)

    extract_from_node(instructions)
    return memes, next_cursor

        instructions = find_instructions(data)

    log(f"Found {len(instructions)} timeline instruction(s).")

    memes: list[dict[str, Any]] = []
    next_cursor: str | None = None

    for instr in instructions:
        if not isinstance(instr, dict):
            continue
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
    log(f"Using query ID: {BOOKMARKS_QUERY_ID[:6]}... (len={len(BOOKMARKS_QUERY_ID)})")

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
        f"Total saved in {OUTPUT_FILE}: {len(merged)} ({with_images} with image URLs)."
    )


if __name__ == "__main__":
    main()
