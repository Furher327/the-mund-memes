import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from google import genai

MEMES_FILE = Path("memes.json")
CATEGORIES = ["Dark", "Family Friendly", "Brain rot", "School", "Nationality", "Other"]
BATCH_SIZE = 40
MAX_WORKERS = 3
FORCE_RECATEGORIZE_OTHER = True  # Set to False after this run completes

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
    print(f"[Batch {batch_index}] Sending {len(items)} memes...", flush=True)
    start_t = time.time()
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
            model="gemini-3.5-flash-lite",
            input=prompt,
        )
        raw = (interaction.output_text or "").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        parsed = json.loads(raw)
        elapsed = round(time.time() - start_t, 1)
        if isinstance(parsed, dict):
            print(f"[Batch {batch_index}] OK in {elapsed}s", flush=True)
            return batch_index, {str(k): normalize_category(v) for k, v in parsed.items()}
        print(f"[Batch {batch_index}] Unexpected JSON shape in {elapsed}s", flush=True)
    except Exception as exc:
        elapsed = round(time.time() - start_t, 1)
        print(f"[Batch {batch_index}] ERROR after {elapsed}s: {exc}", flush=True)
    return batch_index, {}

def main() -> None:
    if not MEMES_FILE.exists():
        raise SystemExit("ERROR: memes.json not found.")

    memes = json.loads(MEMES_FILE.read_text(encoding="utf-8"))
    if FORCE_RECATEGORIZE_OTHER:
        pending = [
            m for m in memes
            if str(m.get("category") or "") not in CATEGORIES or m.get("category") == "Other"
        ]
    else:
        pending = [m for m in memes if str(m.get("category") or "") not in CATEGORIES]

    total_pending = len(pending)
    if total_pending == 0:
        print("All memes are already categorized!", flush=True)
        return

    batches = [
        pending[i : i + BATCH_SIZE]
        for i in range(0, total_pending, BATCH_SIZE)
    ]
    print(f"Starting: {total_pending} meme(s) in {len(batches)} batches ({MAX_WORKERS} workers)...", flush=True)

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
                if str(meme.get("id")) in results:
                    meme["category"] = results[str(meme.get("id"))]
            completed += len(batch)
            print(f"[Progress] {completed}/{total_pending} memes done.", flush=True)

    MEMES_FILE.write_text(
        json.dumps(memes, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Finished! Saved all {completed} meme(s) to memes.json.", flush=True)

if __name__ == "__main__":
    main()
