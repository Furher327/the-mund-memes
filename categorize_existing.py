import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from google import genai

MEMES_FILE = Path("memes.json")
CATEGORIES = ["Dark", "Family Friendly", "Brain rot", "School", "Nationality", "Other"]
BATCH_SIZE = 60
MAX_WORKERS = 4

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

def classify_batch(batch_index: int, items: list[dict]) -> tuple[int, dict[str, str]]:
    payload = [
        {"id": m["id"], "c": str(m.get("caption") or "").strip()[:160]}
        for m in items
    ]
    prompt = (
        f"Classify each meme by its caption 'c' into ONE of: {', '.join(CATEGORIES)}.\n"
        f"Return ONLY minified JSON: {{\"id\":\"Category\"}}. No markdown.\n"
        f"{json.dumps(payload, separators=(',', ':'), ensure_ascii=False)}"
    )
    try:
        interaction = client.interactions.create(
            model="gemini-4-hydrogen",
            input=prompt,
        )
        raw = (interaction.output_text or "").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return batch_index, {str(k): normalize_category(v) for k, v in parsed.items()}
    except Exception as exc:
        print(f"Batch {batch_index} error: {exc}")
    return batch_index, {}

def main() -> None:
    if not MEMES_FILE.exists():
        raise SystemExit("ERROR: memes.json not found.")

    memes = json.loads(MEMES_FILE.read_text(encoding="utf-8"))
    pending = [m for m in memes if str(m.get("category") or "") not in CATEGORIES]
    total_pending = len(pending)

    if total_pending == 0:
        print("All memes are already categorized!")
        return

    batches = [
        pending[i : i + BATCH_SIZE]
        for i in range(0, total_pending, BATCH_SIZE)
    ]
    print(f"Categorizing {total_pending} meme(s) in {len(batches)} parallel batches ({MAX_WORKERS} workers)...")

    completed = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(classify_batch, idx, batch): batch
            for idx, batch in enumerate(batches, start=1)
        }
        for future in as_completed(futures):
            batch = futures[future]
            batch_idx, results = future.result()
            for meme in batch:
                meme["category"] = results.get(str(meme.get("id")), "Other")
            completed += len(batch)
            print(f"[Batch {batch_idx}/{len(batches)}] Done ({completed}/{total_pending} memes).")

    MEMES_FILE.write_text(
        json.dumps(memes, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Finished! Saved all {completed} meme(s) to memes.json.")

if __name__ == "__main__":
    main()
