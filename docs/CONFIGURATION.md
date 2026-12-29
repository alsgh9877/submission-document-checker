# 규칙 파일 설정

규칙 파일은 JSON 하나로 공고별 점검 기준을 담습니다.
예제는 [`rules/virtual_test.json`](../rules/virtual_test.json), 실제 적용 예는 [`rules/baekje_2026.json`](../rules/baekje_2026.json)을 보세요.

## 최상위 키

| 키 | 형식 | 설명 |
|---|---|---|
| `title` | 문자열 | 보고서 머리말에 표시할 공고 이름 |
| `reference_date` | `YYYY-MM-DD` | 발급일 유효기간 계산 기준일. 없으면 `--date`, 그것도 없으면 오늘 |
| `ocr` | 불리언 | 기본 `true`. `false` 면 이 규칙에서는 OCR을 쓰지 않음 |

## `files`

| 키 | 형식 | 설명 |
|---|---|---|
| `allowed_ext` | 문자열 배열 | 허용 확장자 (`.pdf`, `.hwpx` …) |
| `max_file_mb` | 숫자 또는 `null` | 파일 1개 최대 용량(MB). `null` 이면 검사 안 함 |
| `max_total_mb` | 숫자 또는 `null` | 전체 합계 최대 용량(MB) |
| `name_regex` | 정규식 또는 `null` | 파일명 규칙. 확장자를 뺀 이름에 적용 |
| `max_name_len` | 숫자 | 파일명 최대 길이(기본 100) |
| `forbidden_chars` | 문자열 | 금지 문자 집합(기본 `\/:*?"<>|`) |
| `name_template` | 문자열 | `rename-plan` 제안 형식. 기본 `{no:02d}_{doc}_{name}` |

## `documents` / `attachments`

제출 서류 목록입니다. `documents` 가 있으면 우선하고, 없으면 `attachments` 를 씁니다.

```json
{"name": "졸업증명서", "patterns": ["*졸업증명서*"], "required": true, "ext": [".pdf"]}
```

| 키 | 설명 |
|---|---|
| `name` | 보고서에 표시할 서류 이름 |
| `patterns` | 파일명 와일드카드. 생략하면 `*{name}*` |
| `required` | 기본 `true`. `false` 면 누락은 주의로만 표시 |
| `ext` | 이 서류에 허용할 확장자(선택) |

## `required_items`

| 키 | 설명 |
|---|---|
| `name` | 항목 이름 |
| `files` | 검사 대상 파일 패턴 |
| `keywords` | 이 중 하나라도 있어야 통과. 성명·연락처 같은 기재 항목은 값이 비어 있어도 알림 |
| `level` | `치명` 또는 `주의` (기본 `치명`) |

## `signature`

| 키 | 설명 |
|---|---|
| `files` | 서명란을 검사할 파일 패턴(기본 `*`) |
| `required` | 기본 `true` |
| `name_label` | 성명 라벨 정규식. 기본값은 성명·지원자·신청인·작성자 |

## `leftover_patterns`

```json
{"regex": "동의함\\(\\s*\\)", "level": "치명", "message": "동의 여부 미표시", "files": ["*"]}
```

찾으면 `level` 로 보고합니다. `files` 를 생략하면 전체 파일이 대상입니다.

## `masking`

| 키 | 설명 |
|---|---|
| `exempt_files` | 마스킹 검사에서 뺄 파일 패턴 |
| `birthdate` | 기본 `true`. 생년월일 노출 검사 여부 |
| `birthdate_fatal` | 기본 `true`. 생년월일 노출을 치명으로 볼지 |
| `birth_labels` | 생년월일 라벨 목록(기본 생년월일·생년·출생) |
| `extra_patterns` | 추가로 찾을 개인정보 정규식 |

> 생년월일 기재를 요구하는 서식이면 `birthdate` 를 `false` 로 둡니다.

## `blind`

| 키 | 설명 |
|---|---|
| `enabled` | 기본 `true` |
| `files` | 검사 대상 파일 패턴 |
| `region` | `{"start": 정규식, "end": 정규식}`. 여러 서식이 한 파일에 있을 때 구간 한정 |
| `detect_school_names` | 기본 `true`. 학교명과 `서울시립대` 같은 약칭 검출(치명). 목록에 없는 약칭은 `확인 필요` 주의 |
| `words` | 금지어 목록 (출신·고향·부모 직업 등) |
| `allow_words` | 예외 허용어. 알리지 않음 |
| `non_school_names` | `시민대학`처럼 학교가 아닌 명칭. 이 이름으로 끝나면 치명 대신 `확인 필요` 주의. 없으면 모두 치명 |

## `certificates`

| 키 | 설명 |
|---|---|
| `files` | 증명서 파일 패턴 |
| `valid_days` | 기준일 대비 허용 경과일. `null` 이면 발급일만 표시하고 판정하지 않음 |
| `issue_labels` | 발급일 라벨 목록(기본 발급일·발급일자·발행일·증명일·교부일) |

## `ignore_regions`

기관이 채우는 칸(접수증 등)이나 해당자만 제출하는 서식을 점검에서 뺍니다.

```json
{"start": "접\\s*수\\s*증", "end": "\\[서식\\s*2\\]"}
```

## `manual_checks`

문자열 배열. 기계가 판단할 수 없어 **사람이 직접 확인해야 하는 항목**을 보고서 끝에 출력합니다.

## 작성 순서

1. 공고 붙임 서식을 읽고 제출 목록·서식 번호를 확인합니다.
2. `documents`(또는 `attachments`)에 제출 순서대로 적습니다.
3. 서식별 필수 기재 항목을 `required_items` 에 옮깁니다.
4. 블라인드 대상 파일과 금지어를 `blind` 에 적습니다.
5. 공고 본문의 용량·파일명·발급일 기준을 `files`, `certificates` 에 적습니다.
6. `python presubmit_check.py <폴더> --rules <규칙>` 으로 확인하고, 오탐이면 규칙을 고칩니다.
