"""
The Mund Memes (themundmemes.org) - Automated X Bookmarks Sync Bot
-----------------------------------------------------------------
Loads your X cookies (supports plain JSON or password-encrypted exports),
extracts `auth_token` and `ct0`, and fetches your latest @ShreeanshM74571
bookmarks directly from X's Bookmarks GraphQL endpoint into `memes.json`.
"""

import json
import os
import re
import urllib.parse
from datetime import datetime
import requests

# Configuration
COOKIES_FILE = "cookies.json"
COOKIES_PASSWORD = os.environ.get("COOKIES_PASSWORD", "")
OUTPUT_FILE = "memes.json"
MAX_BOOKMARKS = 40
DEFAULT_HANDLE = "@ShreeanshM74571"
X_BEARER_TOKEN = "Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"

# Live X BookmarkTimeline GraphQL endpoint (captured directly from Chrome DevTools)
BOOKMARKS_URL = "https://api.x.com/graphql/eeBBrB2i_geJHTeK61GYxQ/BookmarkTimeline"


def discover_bookmarks_url(headers: dict, cookies: dict) -> str:
    """Auto-discover X's current BookmarkTimeline (or Bookmarks) GraphQL queryId."""
    pages_to_check = ["https://x.com/i/bookmarks", "https://x.com/home"]
    op_names = ["BookmarkTimeline", "Bookmarks"]
    patterns = [
        (op, rf'queryId\s*:\s*["\']([a-zA-Z0-9_-]+)["\']\s*,\s*operationName\s*:\s*["\']{op}["\']')
        for op in op_names
    ] + [
        (op, rf'operationName\s*:\s*["\']{op}["\']\s*,\s*queryId\s*:\s*["\']([a-zA-Z0-9_-]+)["\']')
        for op in op_names
    ]
    seen_js = set()

    for page_url in pages_to_check:
        try:
            resp = requests.get(page_url, headers=headers, cookies=cookies, timeout=20)
            if resp.status_code != 200:
                continue
            js_urls = re.findall(
                r"https://abs\.twimg\.com/responsive-web/client-web(?:-legacy)?/[a-zA-Z0-9._-]+\.js",
                resp.text,
            )
            for js_url in js_urls:
                if js_url in seen_js:
                    continue
                seen_js.add(js_url)
                js_resp = requests.get(js_url, timeout=20)
                if js_resp.status_code != 200:
                    continue
                for op, pat in patterns:
                    match = re.search(pat, js_resp.text)
                    if match:
                        found_id = match.group(1)
                        print(f"[Info] Discovered live {op} queryId: {found_id}")
                        return f"https://x.com/i/api/graphql/{found_id}/{op}"
        except Exception as err:
            print(f"[Warn] Could not inspect {page_url}: {err}")

    print("[Warn] Could not auto-discover queryId; using fallback URL.")
    return BOOKMARKS_URL


def load_cookies_dict(cookies_path: str, password: str = "") -> dict:
    """Load plain or AES-encrypted cookies.json and return a {name: value} dict."""
    with open(cookies_path, "r", encoding="utf-8") as f:
        raw = f.read().strip()

    parsed = None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        pass

    if parsed is None:
        if not password:
            raise ValueError(
                "cookies.json is encrypted or invalid JSON, and COOKIES_PASSWORD is not set."
            )
        import base64
        import hashlib
        from Crypto.Cipher import AES
        from Crypto.Util.Padding import unpad

        encrypted = base64.b64decode(raw)
        if not encrypted.startswith(b"Salted__"):
            raise RuntimeError("Unsupported encrypted cookie format.")
        salt = encrypted[8:16]
        ciphertext = encrypted[16:]
        d = d_i = b""
        while len(d) < 48:
            d_i = hashlib.md5(d_i + password.encode("utf-8") + salt).digest()
            d += d_i
        key, iv = d[:32], d[32:48]
        cipher = AES.new(key, AES.MODE_CBC, iv)
        decrypted = unpad(cipher.decrypt(ciphertext), AES.block_size).decode("utf-8")
        parsed = json.loads(decrypted)

    # Normalize Cookie-Editor list format or plain dict format
    cookie_dict = {}
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict) and "name" in item and "value" in item:
                cookie_dict[item["name"]] = str(item["value"])
    elif isinstance(parsed, dict):
        cookie_dict = {k: str(v) for k, v in parsed.items()}

    return cookie_dict


def load_existing_memes() -> list:
    if not os.path.exists(OUTPUT_FILE):
        return []
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def extract_tweets_from_graphql(payload: dict) -> list:
    """Walk the Bookmarks GraphQL response and pull out tweet objects."""
    results = []
    instructions = (
        payload.get("data", {})
        .get("bookmark_timeline_v2", {})
        .get("timeline", {})
        .get("instructions", [])
    )
    for inst in instructions:
        for entry in inst.get("entries", []):
            content = entry.get("content", {})
            item_content = content.get("itemContent", {})
            tweet_result = item_content.get("tweet_results", {}).get("result", {})
            if tweet_result.get("__typename") == "TweetWithVisibilityResults":
                tweet_result = tweet_result.get("tweet", {})
            if tweet_result and "legacy" in tweet_result:
                results.append(tweet_result)
    return results


def map_tweet_to_meme(tweet_obj: dict) -> dict:
    legacy = tweet_obj.get("legacy", {})
    user_legacy = (
        tweet_obj.get("core", {})
        .get("user_results", {})
        .get("result", {})
        .get("legacy", {})
    )
    screen_name = user_legacy.get("screen_name", "ShreeanshM74571")
    author_name = user_legacy.get("name", screen_name)
    tweet_id = str(tweet_obj.get("rest_id") or legacy.get("id_str", int(datetime.now().timestamp())))
    text = (legacy.get("full_text") or "").strip()

    image_url = None
    media = legacy.get("extended_entities", {}).get("media") or legacy.get("entities", {}).get("media") or []
    if media:
        image_url = media[0].get("media_url_https") or media[0].get("media_url")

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
        "imageUrl": image_url,
        "xUrl": f"https://x.com/{screen_name}/status/{tweet_id}",
    }


def sync_bookmarks():
    if not os.path.exists(COOKIES_FILE):
        print(f"[Error] '{COOKIES_FILE}' not found.")
        return

    try:
        cookies = load_cookies_dict(COOKIES_FILE, COOKIES_PASSWORD)
    except Exception as err:
        print(f"[Error] Failed to load cookies: {err}")
        return

    auth_token = cookies.get("auth_token")
    ct0 = cookies.get("ct0")
    if not auth_token or not ct0:
        print("[Error] cookies.json is missing 'auth_token' or 'ct0'. Make sure you exported cookies while logged into x.com.")
        return

    variables = {
        "count": MAX_BOOKMARKS,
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

    url = f"{BOOKMARKS_URL}?variables={urllib.parse.quote(json.dumps(variables, separators=(',', ':')))}"
    headers = {
        "authorization": X_BEARER_TOKEN,
        "x-csrf-token": ct0,
        "x-twitter-auth-type": "OAuth2Session",
        "x-twitter-active-user": "yes",
        "origin": "https://x.com",
        "referer": "https://x.com/",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        ),
    }

    print(f"[Info] Fetching latest {MAX_BOOKMARKS} bookmarks directly from X...")
    resp = requests.get(url, headers=headers, cookies=cookies, timeout=30)
    if resp.status_code != 200:
        print(f"[Error] X returned HTTP {resp.status_code}: {resp.text[:300]}")
        return

    try:
        tweets = extract_tweets_from_graphql(resp.json())
    except Exception as err:
        print(f"[Error] Could not parse X response: {err}")
        return

    existing = load_existing_memes()
    existing_ids = {item.get("id") for item in existing}
    new_items = []
    for t in tweets:
        meme = map_tweet_to_meme(t)
        if meme["id"] not in existing_ids:
            new_items.append(meme)
            existing_ids.add(meme["id"])

    if not new_items:
        print(f"[Info] Found {len(tweets)} bookmark(s), 0 new. memes.json is up to date.")
        return

    updated = new_items + existing
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2, ensure_ascii=False)
    print(f"[Success] Added {len(new_items)} new meme(s) to {OUTPUT_FILE}!")


if __name__ == "__main__":
    sync_bookmarks()
