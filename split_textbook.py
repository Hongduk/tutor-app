"""
split_textbook.py — chop a whole-textbook PDF into per-unit (단원별) PDFs.

HOW TO USE
  1) Open the textbook PDF in any viewer and look at the 목차.
     Note the page each 단원 STARTS on — use the PDF viewer's page counter,
     not the printed page number. (If the book has a cover + 목차, printed
     "1쪽" might be PDF page 7. Go by what the viewer shows.)
  2) Fill in SOURCE_PDF, OUTPUT_DIR, and UNITS below.
     A unit's end page is just the next unit's start page minus 1.
  3) Run it:   python split_textbook.py
  4) After it runs, MOVE the original whole-textbook PDF OUT of the subject
     folder (or delete it), so the app doesn't also list the whole book as a
     selectable "unit".
"""

import os
from pypdf import PdfReader, PdfWriter

# ===== EDIT THIS SECTION FOR EACH TEXTBOOK ===========================
SOURCE_PDF = "textbooks/기술가정/4단원_기술의 혁신과 발명.pdf"      # the whole-textbook PDF
OUTPUT_DIR = "textbooks/기술가정"                    # where the unit PDFs are saved

# (단원 이름, 시작쪽, 끝쪽) — pages are 1-indexed and inclusive.
UNITS = [
    ("10.기술과 사회", 3, 10),
    ("11.기술 혁신과 표준화, 적정 기술", 11, 20),
    ("12.기술적 문제 해결", 21, 32),
    ("13.발명과 문제 해결", 33, 42),
    ("14.지식재산권의 이해와 보호", 43, 50)
    ]
# =====================================================================


def split():
    reader = PdfReader(SOURCE_PDF)
    total = len(reader.pages)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print(f"원본: {SOURCE_PDF}  (전체 {total}쪽)\n")

    for name, start, end in UNITS:
        start = max(1, start)
        end = min(total, end)
        if start > end:
            print(f"  ⚠️ {name}: 쪽 범위가 이상해 ({start}-{end}) — 건너뜀")
            continue
        writer = PdfWriter()
        for i in range(start - 1, end):           # 1-indexed inclusive
            writer.add_page(reader.pages[i])
        out_path = os.path.join(OUTPUT_DIR, f"{name}.pdf")
        with open(out_path, "wb") as f:
            writer.write(f)
        print(f"  ✓ {out_path}  ({end - start + 1}쪽)")

    print("\n완료! 이제 원본 전체 PDF는 폴더 밖으로 옮기거나 삭제해줘.")


if __name__ == "__main__":
    split()
