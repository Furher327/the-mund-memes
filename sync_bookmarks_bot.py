# ... existing code ...
def extract_tweets_from_graphql(payload: dict) -> tuple[list, str | None]:
    """Walk the Bookmarks GraphQL response and pull out tweet objects + next bottom cursor."""
    results = []
    next_cursor = None
    instructions = (
        payload.get("data", {})
        .get("bookmark_timeline_v2", {})
        .get("timeline", {})
        .get("instructions", [])
    )
    for inst in instructions:
        for entry in inst.get("entries", []):
            entry_id = str(entry.get("entryId", ""))
            content = entry.get("content", {})
            if entry_id.startswith("cursor-bottom") or content.get("cursorType") == "Bottom":
                next_cursor = content.get("value")
                continue
            item_content = content.get("itemContent", {})
            tweet_result = item_content.get("tweet_results", {}).get("result", {})
            if tweet_result.get("__typename") == "TweetWithVisibilityResults":
                tweet_result = tweet_result.get("tweet", {})
            if tweet_result and "legacy" in tweet_result:
                results.append(tweet_result)
    return results, next_cursor
# ... existing code ...
    print("[Info] Fetching ALL bookmarks directly from X (paginating through every page)...")
    all_tweets = []
    cursor = None
    seen_cursors = set()
    page = 1

    while True:
        if cursor:
            variables["cursor"] = cursor
        else:
            variables.pop("cursor", None)

        url = f"{BOOKMARKS_URL}?variables={urllib.parse.quote(json.dumps(variables, separators=(',', ':')))}"
        resp = requests.get(url, headers=headers, cookies=cookies, timeout=30)
        if resp.status_code != 200:
            print(f"[Error] X returned HTTP {resp.status_code} on page {page}: {resp.text[:300]}")
            break

        try:
            tweets, next_cursor = extract_tweets_from_graphql(resp.json())
        except Exception as err:
            print(f"[Error] Could not parse X response on page {page}: {err}")
            break

        if not tweets:
            print(f"[Info] Page {page} returned 0 tweets. Reached end of bookmarks.")
            break

        all_tweets.extend(tweets)
        print(f"[Info] Page {page}: fetched {len(tweets)} bookmark(s) (total fetched: {len(all_tweets)})")

        if not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor
        page += 1
        import time
        time.sleep(1.0)

    existing = load_existing_memes()
    existing_ids = {item.get("id") for item in existing}
    new_items = []
    for t in all_tweets:
        meme = map_tweet_to_meme(t)
        if meme["id"] not in existing_ids:
            new_items.append(meme)
            existing_ids.add(meme["id"])

    if not new_items:
        print(f"[Info] Found {len(all_tweets)} total bookmark(s), 0 new. memes.json is up to date.")
        return

    updated = new_items + existing
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(updated, f, indent=2, ensure_ascii=False)
    print(f"[Success] Added {len(new_items)} new meme(s) to {OUTPUT_FILE}! (Total in vault: {len(updated)})")


if __name__ == "__main__":
    sync_bookmarks()
