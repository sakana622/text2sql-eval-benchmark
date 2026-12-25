"""Helper to parse and merge JSON objects pasted from LLM web chat batches into a single prediction file.

Usage:
  python3 merge_web_batches.py --inputs raw_b1.txt raw_b2.txt raw_b3.txt --out results/v1_preds.json
"""

from __future__ import annotations

import argparse
import json
import os
import re


def extract_json_object(text: str) -> dict:
    # Remove markdown fences if present
    cleaned = re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE).replace("```", "").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No valid JSON object found in input text.")
    return json.loads(cleaned[start : end + 1])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", nargs="+", required=True, help="Paths to raw text files containing JSON replies")
    parser.add_argument("--out", required=True, help="Output merged JSON path (e.g. results/v1_preds.json)")
    args = parser.parse_args()

    merged: dict[str, str] = {}
    for p in args.inputs:
        with open(p, "r", encoding="utf-8") as f:
            obj = extract_json_object(f.read())
        merged.update(obj)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    print(f"Merged {len(merged)} predictions into {args.out}")


if __name__ == "__main__":
    main()
