import json
import os
import time
from pathlib import Path
from google import genai

MEMES_FILE = Path("memes.json")
CATEGORIES = ["Dark", "Family Friendly", "Brain rot", "School", "Nationality", "Other"]

api_key = os.getenv("GEMINI_API_KEY", "").strip()
if not api_key:
    raise SystemExit("ERROR: GEMINI_API_KEY secret is missing.")

client = genai.Client(api_key=api_key)

def classify_caption(caption: str) -> str:
    prompt = (
        f"Classify this meme caption into EXACTLY ONE of these categories: "
        f"{', '.join(CATEGORIES)}. "
        f"Reply with ONLY the exact category name and nothing else.\n\n"
        f"Caption: {caption or '(no caption)'}"
    )
    try:
        interaction = client.interactions.create(
            model="gemini-4-hydrogen",
            input=prompt,
        )
        raw = (interaction.output_text or "").strip()
        for cat in CATEGORIES:
            if cat.lower() == raw.lower() or cat.lower() in raw.lower():
                return cat
    except Exception as exc:
        print(f"API error: {exc}")
    return "Other"

def main() -> None:
    if not MEMES_FILE.exists():
        raise SystemExit("ERROR: memes.json not found.")

    memes = json.loads(MEMES_FILE.read_text(encoding="utf-8"))
    total = len(memes)
    updated = 0

    for i, meme in enumerate(memes, start=1):
        current = str(meme.get("category") or "")
        if current in CATEGORIES:
            continue

        caption = str(meme.get("caption") or "").strip()
        meme["category"] = classify_caption(caption)
        updated += 1

        if updated % 20 == 0 or i == total:
            MEMES_FILE.write_text(
                json.dumps(memes, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            print(f"[{i}/{total}] Saved progress ({updated} categorized).")

        time.sleep(0.5)

    print(f"Done! Categorized {updated} meme(s).")

if __name__ == "__main__":
    main()
