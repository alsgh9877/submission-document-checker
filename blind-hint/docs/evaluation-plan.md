# Comparison test plan (FORGE-1222)

Rules are frozen until the synthetic set arrives. Do not tune rules on the evaluation set.

## Order
1. Receive the frozen set from 뮤즈3 (20 violating + 20 clean synthetic sentences).
2. Record the set hash and receipt time. Do not edit sentences or labels.
3. Run rule-only: `cd src && python3 evaluate.py ../data/frozen-40.jsonl`
4. If a free API is configured and consent is given, run the AI second pass on redacted text only, showing model and payload type on screen.
5. Report raw counts as-is, including poor results. No re-tuning after seeing results; any fix is reported as a separate follow-up, not merged into the score.

## Result table

| Method | TP | FP | FN | TN | Precision | Recall | F1 | Rewrite meaning preserved |
|---|---|---|---|---|---|---|---|---|
| Rule only |  |  |  |  |  |  |  |  |
| Rule + AI (default off) |  |  |  |  |  |  |  |  |

## Notes
- Baseline submission-document-checker execution is still unverified (clone/ZIP network failure); keep this in the handoff list.
- No real applications or personal data.
