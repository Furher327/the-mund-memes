# ... existing code ...
def map_tweet_to_meme(tweet_result: dict) -> dict:
    """Convert a raw X GraphQL tweet object (BookmarkTimeline format) into our meme schema."""
    legacy = tweet_result.get("legacy", {}) or {}
    rest_id = str(tweet_result.get("rest_id") or legacy.get("id_str") or "")

    # 1. Extract real author handle (supports both new X `core.screen_name` and legacy `legacy.screen_name`)
    user_result = tweet_result.get("core", {}).get("user_results", {}).get("result", {}) or {}
    screen_name = (
        user_result.get("core", {}).get("screen_name")
        or user_result.get("legacy", {}).get("screen_name")
        or DEFAULT_HANDLE.lstrip("@")
    )
    handle = f"@{screen_name}"

    # 2. Extract real caption (supports long Note Tweets, standard full_text, and Quote Tweets)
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
    # Strip trailing t.co media links for a cleaner caption
    import re
    clean_text = re.sub(r"https://t\.co/\S+$", "", raw_text).strip()

    # 3. Extract real image / video thumbnail (check main tweet first, then quoted tweet)
    def find_media_url(leg: dict) -> str | None:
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

    # 4. Build readable timestamp & title
    created_at = legacy.get("created_at", "")
    time_label = created_at[4:16].strip() if len(created_at) >= 16 else "Synced"
    title_preview = (clean_text[:45] + "…") if len(clean_text) > 45 else (clean_text or f"Post by {handle}")

    themes = ["crimson", "gold", "obsidian"]
    theme = themes[hash(rest_id) % len(themes)] if rest_id else "crimson"

    return {
        "id": f"x_{rest_id}" if rest_id else f"x_{hash(clean_text)}",
        "title": title_preview,
        "caption": clean_text,
        "topTag": "AUTO-SYNCED FROM X",
        "handle": handle,
        "time": time_label,
        "category": "Relatable",
        "views": 0,
        "likes": int(legacy.get("favorite_count") or 0),
        "theme": theme,
        "imageUrl": image_url,
        "xUrl": f"https://x.com/{screen_name}/status/{rest_id}" if rest_id else "https://x.com",
    }
# ... existing code ...
