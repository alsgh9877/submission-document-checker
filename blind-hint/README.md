# Blind Hint Checker

South Korea's blind hiring rules for public-sector jobs require applicants to hide information such as their hometown, school, and family background so reviewers judge only job-related ability. Even without naming a school or hometown directly, a sentence can leak those clues indirectly, and that leak can disqualify an applicant.

This new module finds sentences that indirectly reveal hometown or school, explains why, and suggests a rewrite direction. It is rule-first and offline by default; the optional AI second pass is off unless the user turns it on and consents, identifiers are redacted before any send, and the screen shows which model would receive what.

Track: AI + Cybersecurity

## Existing vs new

| Part | Status | Note |
|---|---|---|
| submission-document-checker (HWPX/PDF checks, masking, rules JSON) | Existing | Last commit 2026-12-19, `07cec49` |
| Indirect hometown/school hint detection | New | `src/blind_hint.py` |
| Input/result demo screens | New | `src/app.py`, `src/index.html` |
| Rule-only vs rule+AI comparison harness | New | `src/evaluate.py` |
| Identifier redaction before optional AI | New | `redact()` in `src/blind_hint.py` |

## Run the demo

```bash
cd src
python3 app.py
# open http://127.0.0.1:8765
```

## Test

```bash
python3 -B -m unittest discover -s tests -v
```

## Evaluate on a frozen set

```bash
cd src
python3 evaluate.py ../data/frozen-40.jsonl
```

The frozen set is prepared separately (20 violating + 20 clean synthetic sentences) and is not shown to the implementer before the run. Raw TP/FP/FN/TN counts are reported as-is, including poor results.

## Privacy

- No real applications or personal data.
- Input is not stored by the demo server.
- AI is off by default. When enabled, only redacted text is sent, and the model and payload type are shown on screen.
- No extra charges: only an already-available free API may be configured.

## Evaluation results (2026-12-27)

Frozen synthetic set: 40 sentences (20 violating + 20 clean), `data/frozen-40.jsonl`.
Rules were not tuned on this set.

| Method | TP | FP | FN | TN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|---|
| Rule only | 7 | 0 | 13 | 20 | 1.000 | 0.350 | 0.5185 |

The optional AI second pass was run for real on 2026-12-27 with Voyage AI
`rerank-2.5-lite`, scoring each redacted sentence against a blind-hiring hint
description (2,092 tokens). It is used as a review-priority ranking, not a
tuned binary classifier: violating sentences scored 0.360 on average vs 0.262
for clean sentences, AUC 0.995, and the 10 highest-scored sentences were all
violating. Raw scores are in `data/ai-scores.json`; see
`docs/ai-run-2026-12-27.md`. No threshold was fitted to this set, so we do not
report a rule+AI F1.
