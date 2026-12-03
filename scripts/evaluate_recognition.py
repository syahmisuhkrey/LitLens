"""
Offline evaluation for FYP Objective 3 (recognition accuracy + latency).

1. Put your bookshelf photos in a folder, e.g. test_images/
2. Create truth.json listing the real titles per photo:
     {"shelf1.jpg": ["The Hobbit", "Dune"], "shelf2.jpg": ["Sapiens"]}
3. Run from the project root:
     python -m scripts.evaluate_recognition test_images truth.json

Reports Precision, Recall, F1, Character Error Rate (CER) and p95 latency.
"""
import asyncio
import json
import math
import sys
import time
from pathlib import Path

from backend.app.images import prepare_image
from backend.app.openlibrary import normalize, similarity
from backend.app.router import extract_books


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


async def main(img_dir: str, truth_path: str):
    truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))
    tp = fp = fn = 0
    edit_total = char_total = 0
    latencies = []
    provider = "?"
    for name, titles in truth.items():
        jpeg = prepare_image(Path(img_dir, name).read_bytes())
        t = time.perf_counter()
        items, provider = await extract_books(jpeg)
        latencies.append(time.perf_counter() - t)
        remaining = list(titles)
        for it in items:
            best = max(remaining, key=lambda x: similarity(it["title"], x), default=None)
            if best and similarity(it["title"], best) >= 0.6:
                tp += 1
                remaining.remove(best)
                a, b = normalize(it["title"]), normalize(best)
                edit_total += levenshtein(a, b)
                char_total += max(1, len(b))
            else:
                fp += 1
        fn += len(remaining)
        print(f"{name}: detected {len(items)}, missed {len(remaining)}")

    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
    lat = sorted(latencies)
    p95 = lat[max(0, math.ceil(0.95 * len(lat)) - 1)] if lat else 0
    print(f"\nProvider: {provider}")
    print(f"Precision: {precision:.3f}  Recall: {recall:.3f}  F1: {f1:.3f}")
    print(f"CER (matched titles): {edit_total / char_total:.3f}" if char_total else "CER: n/a")
    print(f"Recognition latency p95: {p95:.2f}s over {len(lat)} runs")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: python -m scripts.evaluate_recognition <image_folder> <truth.json>")
    asyncio.run(main(sys.argv[1], sys.argv[2]))
