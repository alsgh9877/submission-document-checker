# Changelog

이 프로젝트의 주요 변경 사항을 기록합니다.
형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/)를 따르고, 버전은 [Semantic Versioning](https://semver.org/lang/ko/)을 씁니다.

## [1.0.0] - 2026-12-09

공개용 첫 배포.

### Added
- `LICENSE` (MIT), `requirements.txt`, `CHANGELOG.md`
- `README.en.md` (영문 요약), `docs/CONFIGURATION.md` (규칙 키 설명서)
- 공개용 사본에서 전체 테스트 재실행 (33개 통과)

### Removed
- `docs/install_audit_20261206.md` — 도구와 무관한 로컬 환경 점검 기록
- 기관명이 드러나는 공고별 규칙·사용법 문서 — `rules/example_forms.json`, `docs/example_workflow.md` 로 일반화

### Changed
- README를 외부 사용자 기준으로 재작성 (설치·규칙·검증 이력·한계·AI 협업 범위 명시)

## [0.2.0] - 2026-12-07

### Added
- `submit_tools.py` — 제출 서류 도구 모음
  - `checklist`: 규칙의 서류 순서로 누락·형식·버전 중복 보고 (`--with-presubmit` 로 1차 점검 결과 결합)
  - `rename-plan`: 제출용 파일명 제안, NFD 정규화·금지 문자·버전 표시 분리, `--copy-to` 는 복사만
  - `mask-verify`: 텍스트 층·이전 저장본·첨부 파일·문서 속성·EXIF·XMP·양식 필드 값·주석의 개인정보 누출 검증
  - `merge` / `split` / `compress`: PDF 병합·분할·압축. 암호 PDF와 전자서명 PDF는 거부
- 규칙 키 `ignore_regions`, `blind.region`, `files.name_template` 지원

### Changed
- XMP 메타데이터, 양식 필드 값(/V·/DV), 주석(/Contents·/T·/RC·팝업) 검사 추가
- 교차검증 지적사항 반영 (PTB-01~03)

### Tests
- 29개 → 33개

## [0.1.0] - 2026-12-06

### Added
- `presubmit_check.py` — 제출 전 점검기
  - 미기재·필수 항목·서명란·증빙·마스킹·블라인드·발급일·파일 규칙 점검
  - HWPX 문단 단위 텍스트 추출, PDF 텍스트 추출
  - Windows 내장 한국어 OCR (`ocr_win.ps1`) — 글자 없는 스캔 PDF·이미지
  - 규칙 JSON 기반 공고별 기준 적용, `--json` 결과 저장
  - 종료 코드 0/1/2
- `rules/virtual_test.json`, `rules/example_forms.json`
- 테스트 8개 (가상 인물 문서 생성기 포함)

### Changed
- 교차검증 I-03·M-02 반영
