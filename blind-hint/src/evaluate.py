"""Compare rule-only vs rule+AI on a frozen labelled set.

Input JSONL: {"sentence": "...", "label": true/false}
The evaluator never tunes rules; it only reports raw counts and metrics.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from blind_hint import AIAdapter, check_sentence


def metrics(rows: list[tuple[bool, bool]]) -> dict:
    tp = sum(1 for y, p in rows if y and p)
    fp = sum(1 for y, p in rows if not y and p)
    fn = sum(1 for y, p in rows if y and not p)
    tn = sum(1 for y, p in rows if not y and not p)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--use-ai", action="store_true", help="also run the optional AI pass (default off)")
    args = ap.parse_args()
    rows = [json.loads(line) for line in Path(args.dataset).read_text(encoding="utf-8").splitlines() if line.strip()]
    rule_rows = [(bool(r["label"]), check_sentence(r["sentence"]) is not None) for r in rows]
    print(json.dumps({"n": len(rows), "rule_only": metrics(rule_rows)}, ensure_ascii=False, indent=2))
    if args.use_ai:
        adapter = AIAdapter()
        print(json.dumps({"ai_status": adapter.status(),
                          "note": "AI 비교는 모델 응답을 같은 라벨 형식으로 바꾼 뒤 별도 집계한다. 설정이 없으면 실행하지 않는다."},
                         ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
