# 예제 작업 흐름 — 통합 서식형 공고

이 문서는 특정 기관의 공고를 인용하지 않고, **여러 서식이 한 파일에 묶인 통합 서식형 공고**를 가정해 점검 순서를 정리한 예제입니다.
실제 공고에 적용할 때는 공고문과 붙임 서식의 문구를 그대로 규칙 파일에 옮겨야 합니다.

가정:

- 붙임 파일 하나에 서식 1~8이 이어서 들어 있음
- 자기소개서(서식 3)만 블라인드 대상
- 접수증과 반환청구서는 기관 기입 또는 해당자만 제출
- 증빙은 학위증명서 또는 경력증명서 1종

규칙 파일 예시는 `rules/example_forms.json` 입니다.

```powershell
# 0) 준비
pip install -r requirements.txt
```

## 1. 내용 점검 — 누락·서명·블라인드·주민번호

```powershell
python presubmit_check.py "제출폴더" --rules rules\example_forms.json --json "다른폴더\점검결과.json"
```

- 종료 코드: `0` 치명 없음 · `1` 치명 있음 · `2` 실행 오류
- 스캔 PDF와 사진은 Windows 내장 OCR로 함께 읽습니다. 빠르게 볼 때만 `--no-ocr` 을 붙입니다.
- 기관이 발급한 증명서에 「서명 없음」 주의가 뜨는 것은 정상입니다.

## 2. 서류 목록·누락 — `checklist`

```powershell
python submit_tools.py checklist "제출폴더" --rules rules\example_forms.json --with-presubmit --md "다른폴더\서류점검.md"
```

- 필수 증빙이 없으면 종료 코드 1을 돌려줍니다.
- 규칙의 `documents` 에 없는 파일은 「목록에 없는 파일」로 표시됩니다. 목록에 넣을지 판단하세요.

## 3. 파일명 정리 — `rename-plan`

```powershell
python submit_tools.py rename-plan "제출폴더" --rules rules\example_forms.json --name 홍길동 --copy-to "다른폴더\정리본"
```

- 원본 이름은 바뀌지 않습니다. `--copy-to` 폴더에 복사본만 만듭니다.
- 파일명 규칙이 공고에 없으면 기본 형식 `{순번}_{서류}_{이름}` 을 씁니다.
- 블라인드 채용이면 파일명에 학교명을 넣지 마세요.

## 4. 가림본 검증 — `mask-verify`

```powershell
python submit_tools.py mask-verify "가림본폴더" --targets rrn
```

- **원본 폴더가 아니라, 가린 뒤 PDF로 다시 만든 사본 폴더**에만 사용합니다.
- 주민번호 외에 연락처까지 검사하려면 `--targets rrn,phone` 처럼 추가합니다. 다만 응시원서는 연락처 기재가 정상이므로 대상을 좁히세요.
- 검은 상자로 덮기만 하고 글자가 남은 경우, 이전 저장본, 첨부 파일, 문서 속성, 양식 필드 값, 주석까지 검사합니다.
- 누출이 나오면 인쇄 기능으로 PDF를 새로 만들어 이미지로 굳힌 뒤 다시 검사합니다.

## 5. 전자서명 보호

- `merge`, `split`, `compress` 는 **전자서명 PDF** 와 암호 PDF를 처리하지 않고 거부합니다.
- 정부24 등에서 발급받은 전자문서 증명서는 합치거나 압축하지 말고 원본 그대로 제출하세요.
- `mask-verify` 는 전자서명 PDF를 「서명됨」으로 표시만 하고 검사는 계속합니다.

## 6. 제출 직전 사람 확인

규칙의 `manual_checks` 에 적은 항목은 기계가 판정하지 않습니다. 보고서 끝에 그대로 출력되니 직접 확인하세요.

- 자필 서명·날인 실물
- 사진 부착
- 인쇄 화질, 누락 페이지
- 공고문의 제출 기한·방법·도착 시각

## 규칙을 새 공고에 맞출 때

1. 공고문과 붙임 서식을 읽고 제출 목록·서식 번호를 확인합니다.
2. `attachments`(또는 `documents`)에 제출 순서대로 적습니다.
3. 서식별 필수 기재 항목을 `required_items` 로 옮깁니다.
4. 블라인드 대상 파일과 금지어를 `blind` 에 적습니다. 여러 서식이 한 파일에 있으면 `blind.region` 으로 구간을 한정합니다.
5. 공고문의 용량·파일명·발급일 기준을 `files`, `certificates` 에 적습니다.
6. 점검을 한 번 돌려 오탐이 있으면 규칙을 고칩니다. 규칙 키 설명은 [CONFIGURATION.md](CONFIGURATION.md) 참고.
