# Changelog

이 프로젝트의 주요 변경 사항을 기록합니다.
형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/)를 따르고, 버전은 [Semantic Versioning](https://semver.org/lang/ko/)을 씁니다.

## [1.0.1] - 2026-12-29

### Fixed
- 파일명과 규칙 패턴을 모두 NFC로 맞춰, macOS에서 자모가 분리된(NFD) 이름의 파일도 규칙과 맞춘다.
- `연락처:`처럼 항목명만 있고 값이 빈 칸을 공란으로 알린다. HWPX 표는 오른쪽 칸과 아래 칸을, 본문은 같은 줄과 다음 줄을 본다. 값인지 확실하지 않으면 `직접 확인` 주의로 알린다.
- 주민등록번호를 가린 값의 끝 3자리와, 블라인드·서명란 등의 문맥에 잘려 들어간 번호 조각이 화면과 JSON에 보이던 문제 수정. 이제 가린 뒤에 자르고 뒷자리는 한 자리도 표시하지 않는다.

### Added
- 블라인드 구간에서 `서울시립대`처럼 `대`로 끝나는 학교 약칭을 치명으로 알린다.
- 규칙 키 `blind.non_school_names`: `시민대학`·`노인대학`·`평생대학`처럼 학교가 아닌 명칭은 치명 대신 `확인 필요` 주의로 알린다.

### 한계
- `고대`·`연대`·`중대`처럼 일반 낱말과 같은 약칭은 알리지 않는다. 목록에 없는 약칭은 바로 뒤에 학과나 졸업 같은 표현이 있을 때만 `확인 필요` 주의로 알린다.
- 콜론 없이 항목명만 있는 본문(표가 아닌 글)의 빈칸은 찾지 못한다.
- 검증은 가상 자료로만 했다.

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
