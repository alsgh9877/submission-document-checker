# Personal Toolbox — Pre-submission Document Checker

A local CLI that catches **the mistakes that get applications rejected before review** in Korean public-sector hiring: blank signature fields, missing consent check boxes, blind-recruitment violations, unmasked resident registration numbers, missing or expired certificates, and file naming/format/size violations.

- For: applicants to museum, research, and public-institution positions that combine forms, certificates, and blind hiring
- Platform: Windows 10/11, Python 3.12
- Cost: none. No external transmission. Standard library + `pypdf`/`Pillow` only

> The rules and test documents are in Korean because the target hiring process is Korean. This English README is a summary.

## What it checks

| Area | Check |
|---|---|
| Blank fields | Empty consent/checkbox patterns defined in the rule file |
| Required items | Required keywords per form (name, contact, essay prompts) |
| Signature | Blank `Applicant: ____ (signature)` lines, blank dates |
| Attachments | Presence of required certificates (degree, career) |
| Masking | Trailing digits of resident numbers, partial masking, date-of-birth exposure. Reports show masked forms only |
| Blind hiring | School names and prohibited words (hometown, family) in designated files |
| Issue date | Certificates older than `valid_days` |
| Files | Allowed extensions, per-file/total size, name pattern, forbidden characters, empty files |
| Scans | Text-less PDFs and images are read with the built-in Windows Korean OCR (optional) |

A second command set handles PDF **merge / split / compress** and **irreversible-masking verification** (text layer, previous revisions, attachments, document metadata, XMP, form field values, annotations).

## Design principles

1. **Inputs are read-only.** Tests verify unchanged SHA-256 and modification time.
2. **Output stays outside the submission folder.**
3. **Rules are data, not code.** A new job posting means a new JSON file.
4. **Offline and free.** No API keys, no network calls.
5. **No silent failure.** Exit code `0` no critical issue / `1` critical issue / `2` execution error.

## Install

```powershell
pip install -r requirements.txt
```

Windows Korean OCR is optional and requires no extra Python package.

## Quick start

```powershell
python presubmit_check.py "submission_folder" --rules rules\virtual_test.json
python submit_tools.py checklist "submission_folder" --rules rules\virtual_test.json
python submit_tools.py rename-plan "submission_folder" --rules rules\virtual_test.json --name HongGilDong --copy-to "renamed"
python submit_tools.py mask-verify "masked_folder" --targets rrn
python submit_tools.py merge "merged.pdf" 01.pdf 02.pdf
```

`merge`/`split`/`compress` refuse encrypted PDFs and electronically signed PDFs so signatures are not invalidated.

## Tests

```powershell
python -B -m unittest discover -s tests -v
```

**33 tests pass** (2026-12-09, 34.4 s, no network). All test documents are generated for a fictional person; no real application data is included.

## Scope and honesty

This is a personal productivity tool, not a product. It was validated against the forms of **one** real job posting; generalization across postings is not proven. Legacy `.hwp` files are not parsed directly. OCR misreads, handwritten signatures, photo attachment, and print quality still require human review.

## How it was built

The author defined the problem, the checklist categories, the per-posting rule files, the test scenarios and expected results, and made the accept/reject decisions on cross-review findings. Python implementation and test code were written in collaboration with AI coding tools (Claude Code, Codex), with an independent AI (Antigravity) performing cross-review.

## Privacy

No real applications, resident registration numbers, or contact details are included. The tool never sends input files anywhere.

## License

MIT — see [LICENSE](LICENSE).
