"""가상 제출 문서 생성기 (테스트 전용).

모든 인적사항은 가상 값이다(홍길동, 900101-1234567 등). 실제 원서·원본은 사용하지 않는다.
PDF는 설치된 Microsoft Edge의 headless 인쇄로 만든다(추가 패키지 설치 없음).
"""
from __future__ import annotations

import html
import os
import stat
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parent / "_virtual"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"


def write_hwpx(path: Path, lines: list[str]):
    paras = "".join(
        f'<hp:p><hp:run><hp:t>{html.escape(l)}</hp:t></hp:run></hp:p>' for l in lines)
    section = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="{HP}">{paras}</hs:sec>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/hwp+zip")
        z.writestr("Contents/section0.xml", section, compress_type=zipfile.ZIP_DEFLATED)


def write_pdf(path: Path, lines: list[str]):
    edge = next((p for p in EDGE_CANDIDATES if Path(p).exists()), None)
    if not edge:
        raise RuntimeError("Microsoft Edge를 찾지 못해 가상 PDF를 만들 수 없습니다")
    body = "".join(f"<p>{html.escape(l)}</p>" for l in lines)
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "doc.html"
        src.write_text(f'<!doctype html><meta charset="utf-8"><body style="font-family:Malgun Gothic">{body}</body>',
                       encoding="utf-8")
        tmp_pdf = Path(td) / "out.pdf"
        subprocess.run([edge, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        f"--user-data-dir={Path(td) / 'profile'}",
                        f"--print-to-pdf={tmp_pdf}", src.as_uri()],
                       check=True, capture_output=True, timeout=90)
        shutil.copy(tmp_pdf, path)


GOOD = {
    "01_응시원서.hwpx": ["응 시 원 서", "응시분야 : 학예연구 (가상)", "성명 : 홍길동",
                       "생년월일 : 19**. **. **", "주민등록번호 : 900101-1******",
                       "연락처 : 010-0000-0000", "위와 같이 응시합니다.",
                       "2026년 12월 10일", "지원자 : 홍길동 (서명)"],
    "02_자기소개서.pdf": ["자기소개서", "1. 지원동기", "문화유산을 시민과 잇는 일을 하고 싶습니다.",
                       "2. 직무역량", "박물관 교육 프로그램 운영 경험이 있습니다."],
    "03_졸업증명서.pdf": ["졸업증명서", "성명 홍길동", "위 사람은 학위를 취득하였음을 증명함",
                        "발급일 : 2026. 12. 01."],
    "04_경력증명서.pdf": ["경력증명서", "성명 홍길동", "근무기간 2024.03.01 ~ 2026.02.28",
                        "발급일자 : 2026년 11월 20일"],
}

BAD = {
    # 연락처 누락, 서명란 성명·날짜 미기재, 주민번호·생년월일 노출
    "01_응시원서.hwpx": ["응 시 원 서", "응시분야 : 학예연구 (가상)", "성명 : 홍길동",
                       "생년월일 : 1990. 1. 1.", "주민등록번호 : 900101-1234567",
                       "위와 같이 응시합니다.", "2026년    월    일", "지원자 :            (서명)"],
    # 학교명·출신지·가족 블라인드 위반, 문항2 누락
    "02_자기소개서.pdf": ["자기소개서", "1. 지원동기", "가상대학교 사학과에서 공부하며",
                       "고향인 부여의 유적을 보고 자랐고 아버지의 권유로 지원했습니다."],
    # 발급일 유효기간 초과(기준일 12/15, 유효 90일)
    "03_졸업증명서.pdf": ["졸업증명서", "성명 홍길동", "발급일 : 2026. 06. 01."],
    # 경력증명서 없음, 파일명 규칙 위반, 허용되지 않은 확장자
    "사진 (최종).bmp": None,
}


def write_scan(path: Path, lines: list[str]):
    """글자 없이 그림만 든 '스캔본'을 만든다(.pdf 또는 이미지). 약간 기울여 실제 스캔처럼."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(r"C:\Windows\Fonts\malgun.ttf", 40)
    im = Image.new("RGB", (1400, 120 + 100 * len(lines)), "white")
    d = ImageDraw.Draw(im)
    for i, line in enumerate(lines):
        d.text((60, 40 + i * 100), line, fill="black", font=font)
    im = im.rotate(0.6, fillcolor="white")
    if path.suffix.lower() == ".pdf":
        im.save(path, "PDF", resolution=150)
    else:
        im.save(path)


# 스캔본 세트: 주민번호 노출 + 발급일 경과(PDF 스캔), 이미지 파일 1장
SCAN = {
    "03_졸업증명서_스캔.pdf": ["졸업증명서", "주민등록번호 900101-1234567", "발급일 : 2026. 06. 01."],
    "04_경력증명서_사진.png": ["경력증명서", "발급일 : 2026. 12. 01."],
}


def build(name: str, spec: dict):
    d = OUT / name
    if d.exists():
        # 테스트가 만든 가상 폴더만 지운다. Drive 동기화가 폴더에 읽기 전용 속성을 붙이면 rmdir이 막히므로 해제 후 재시도.
        def _clear_readonly(func, path, _exc):
            os.chmod(path, stat.S_IWRITE)
            func(path)
        shutil.rmtree(d, onexc=_clear_readonly)
    d.mkdir(parents=True)
    for fname, lines in spec.items():
        p = d / fname
        if lines is None:
            p.write_bytes(b"BM" + b"\0" * 64)  # 형식 점검용 더미
        elif name == "scan":
            write_scan(p, lines)
        elif p.suffix == ".hwpx":
            write_hwpx(p, lines)
        else:
            write_pdf(p, lines)
    return d


if __name__ == "__main__":
    print(build("good", GOOD))
    print(build("bad", BAD))
