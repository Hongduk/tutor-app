"""
parse_upstage.py — Upstage Document Parse로 스캔본 단원 PDF를 재파싱해서
                   단원별 JSON으로 저장하는 일회성 변환 스크립트.

사용법:
  1) .env에 UPSTAGE_API_KEY=up-... 추가 (ANTHROPIC_API_KEY 아래에)
  2) SUBJECTS 딕셔너리에서 재파싱할 과목·단원 파일 경로를 지정
  3) uv run parse_upstage.py
  4) textbooks/<과목>/parsed/ 폴더에 <단원명>.json 이 생성됨

국어는 텍스트 PDF라 재파싱 불필요 — 이 스크립트 대상에서 제외.
대상: 과학, 도덕, 기술가정, 사회 (스캔본 4과목)

저장 형식 (단원.json):
{
  "source": "과학/1단원_물질의구성.pdf",
  "subject": "과학",
  "unit": "1단원_물질의구성",
  "elements": [
    {
      "id": 0,
      "category": "paragraph",   # paragraph/heading/list/table/figure/chart 등
      "text": "...",              # 텍스트 요소는 여기에 HTML 텍스트
      "image_b64": null           # figure/chart는 여기에 base64 문자열
    },
    ...
  ]
}
"""

import json
import os
import time

import httpx
from dotenv import load_dotenv

load_dotenv()
UPSTAGE_API_KEY = os.environ.get("UPSTAGE_API_KEY", "")
if not UPSTAGE_API_KEY:
    raise SystemExit("❌ .env에 UPSTAGE_API_KEY 가 없어. 추가해줘.")

API_URL = "https://api.upstage.ai/v1/document-digitization"

# ---------------------------------------------------------------------------
# 포함할 카테고리 (header/footer/footnote 제외 → 쪽번호·머리글·각주 자동 제거)
# ---------------------------------------------------------------------------
INCLUDE = {"paragraph", "heading1", "list", "table", "figure", "chart", "caption", "equation", "index"}
EXCLUDE = {"header", "footer", "footnote"}

# ---------------------------------------------------------------------------
# 재파싱할 과목·단원 목록 — 네 폴더 구조에 맞게 수정해줘
# ---------------------------------------------------------------------------
SUBJECTS = {
    "과학":    "textbooks/과학",
    "도덕":    "textbooks/도덕",
    "기술가정": "textbooks/기술가정",
    "사회":    "textbooks/사회",
}


def parse_pdf(pdf_path: str) -> list:
    """Upstage Document Parse API 호출 → elements 리스트 반환."""
    with open(pdf_path, "rb") as f:
        resp = httpx.post(
            API_URL,
            headers={"Authorization": f"Bearer {UPSTAGE_API_KEY}"},
            data={
                "model": "document-parse",
                "ocr": "force",                            # 스캔본: 전체 OCR
                "output_formats": "['html']",
                "base64_encoding": "['figure', 'chart']",  # 작은따옴표 — Upstage 공식 형식
            },
            files={"document": (os.path.basename(pdf_path), f, "application/pdf")},
            timeout=300,
        )
    resp.raise_for_status()
    return resp.json().get("elements", [])


def convert_elements(raw_elements: list) -> list:
    """API 응답 elements → 앱이 쓰는 간결한 형식으로 변환."""
    out = []
    for el in raw_elements:
        cat = el.get("category", "").lower()
        if cat in EXCLUDE:
            continue
        if cat not in INCLUDE:
            continue

        content = el.get("content", {})

        if cat in ("figure", "chart"):
            # base64 이미지를 받으려 했으나 Upstage API가 alt 텍스트로 반환함.
            # alt 텍스트에 그림 안의 OCR 내용이 담겨 있어 — 이걸 텍스트 블록으로 활용.
            content = el.get("content", {})
            b64 = content.get("base64", "")
            # alt 텍스트: HTML img 태그의 alt 속성에서 추출
            html_str = content.get("html", "")
            import re as _re
            alt_match = _re.search(r"""alt=["']([^"']*)["']""", html_str, _re.DOTALL)
            alt = alt_match.group(1).strip() if alt_match else content.get("text", "").strip()

            if b64:
                out.append({"id": el["id"], "category": cat, "text": None, "image_b64": b64})
            elif alt:
                # 그림 설명을 텍스트 블록으로 — Claude가 충분히 읽을 수 있음
                out.append({"id": el["id"], "category": cat,
                            "text": f"[그림/차트 내용]\n{alt}", "image_b64": None})
            # alt도 없으면 좌표뿐이라 버림
        else:
            html_text = content.get("html") or content.get("text") or ""
            if html_text.strip():
                out.append({"id": el["id"], "category": cat, "text": html_text, "image_b64": None})
    return out


def process_subject(subject: str, folder: str):
    pdfs = sorted(f for f in os.listdir(folder) if f.endswith(".pdf"))
    if not pdfs:
        print(f"  ⚠️  {folder} 에 PDF 없음 — 건너뜀")
        return

    out_dir = os.path.join(folder, "parsed")
    os.makedirs(out_dir, exist_ok=True)

    for pdf_name in pdfs:
        unit = os.path.splitext(pdf_name)[0]
        out_path = os.path.join(out_dir, f"{unit}.json")

        if os.path.exists(out_path):
            print(f"  ✓ 이미 존재 — 건너뜀: {out_path}")
            continue

        pdf_path = os.path.join(folder, pdf_name)
        print(f"  ⏳ 파싱 중: {pdf_path} …", end=" ", flush=True)
        try:
            raw = parse_pdf(pdf_path)
            elements = convert_elements(raw)
            data = {
                "source": f"{subject}/{pdf_name}",
                "subject": subject,
                "unit": unit,
                "elements": elements,
            }
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            n_img = sum(1 for e in elements if e["image_b64"])
            n_txt = sum(1 for e in elements if e["text"])
            print(f"완료 (텍스트 블록: {n_txt}, 이미지 블록: {n_img}) → {out_path}")
        except Exception as e:
            print(f"\n  ❌ 에러: {e}")

        time.sleep(1)   # API rate-limit 여유


def main():
    print("=== Upstage 재파싱 시작 ===\n")
    for subject, folder in SUBJECTS.items():
        if not os.path.isdir(folder):
            print(f"[{subject}] 폴더 없음 — 건너뜀: {folder}")
            continue
        print(f"[{subject}]")
        process_subject(subject, folder)
        print()
    print("=== 완료 ===")
    print("각 과목 폴더 안 parsed/ 에 단원별 .json 이 생성됐어.")
    print("이제 앱에서 PDF 대신 이 JSON을 불러올 거야.")


if __name__ == "__main__":
    main()
