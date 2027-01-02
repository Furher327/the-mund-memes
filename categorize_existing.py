import json
import os
import re
import time
from pathlib import Path
from google import genai

MEMES_FILE = Path("memes.json")
CATEGORIES = ["Dark", "Family Friendly", "Brain rot", "School", "Nationality", "Other"]
BATCH_SIZE = 25

api_key = os.getenv("GEMINI_API_KEY", "").strip()
if not api_key:
    raise SystemExit("ERROR: GEMINI_API_KEY secret is missing.")

client = genai.Client(api_key=api_key)

def normalize_category(raw: str) -> str:
    cleaned = str(raw or "").strip().lower()
    for cat in CATEGORIES:
        if cat.lower() == cleaned or cat.lower() in cleaned:
            return cat
    return "Other"

def classify_batch(items: list[dict]) -> dict[str, str]:
    payload = [
        {"id": m["id"], "caption": str(m.get("caption") or "").strip()[:300]}
        for m in items
    ]
    prompt = (
        f"Classify each meme below into EXACTLY ONE of these categories: "
        f"{', '.join(CATEGORIES)}.\n"
        f"Return ONLY a valid JSON object mapping each meme's id to its exact category name. "
        f"No markdown, no extra text.\n\n"
        f"{json.dumps(payload, ensure_ascii=False)}"
    )
    try:
        interaction = client.interactions.create(
            model="gemini-4-hydrogen",
            input=prompt,
        )
        raw = (interaction.output_text or "").strip()
        # Strip accidental markdown code fences if present
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {str(k): normalize_category(v) for k, v in parsed.items()}
    except Exception as exc:
        print(f"Batch API error: {exc}")
    return {}

def main() -> None:
    if not MEMES_FILE.exists():
        raise SystemExit("ERROR: memes.json not found.")

    memes = json.loads(MEMES_FILE.read_text(encoding="utf-8"))
    pending = [m for m in memes if str(m.get("category") or "") not in CATEGORIES]
    total_pending = len(pending)

    if total_pending == 0:
        print("All memes are already categorized!")
        return

    print(f"Categorizing {total_pending} meme(s) in batches of {BATCH_SIZE}...")
    updated = 0

    for start in range(0, total_pending, BATCH_SIZE):
        batch = pending[start : start + BATCH_SIZE]
        results = classify_batch(batch)

        for meme in batch:
            meme["category"] = results.get(str(meme.get("id")), "Other")
            updated += 1

        # Save progress after every batch
        MEMES_FILE.write_text(
            json.dumps(memes, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"[{updated}/{total_pending}] Saved batch.")
        time.sleep(1.0)

    print(f"Done! Categorized {updated} meme(s).")

if __name__ == "__main__":
    main()
