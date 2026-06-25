"""
load_parsed.py — 저장된 단원 JSON을 Claude API content 블록 배열로 변환.

앱(app.py)이 이 모듈을 import해서 사용함.
PDF를 직접 보내던 방식을 이걸로 교체하면,
텍스트·표는 텍스트 블록으로, 그림·차트는 실제 이미지 블록으로
읽는 순서대로 Claude 컨텍스트에 들어간다.
"""

import base64
import glob
import json
import os


def list_parsed_units(subject_dir: str) -> dict[str, str]:
    """과목 폴더 안 parsed/*.json 목록 반환. {단원명: json경로}"""
    parsed_dir = os.path.join(subject_dir, "parsed")
    if not os.path.isdir(parsed_dir):
        return {}
    return {
        os.path.splitext(os.path.basename(p))[0]: p
        for p in sorted(glob.glob(os.path.join(parsed_dir, "*.json")))
    }


def load_units_as_blocks(json_paths: list[str], cache: bool = True) -> list[dict]:
    """
    하나 이상의 단원 JSON을 읽어서 Claude content 블록 배열을 만든다.

    반환값 구조 (읽는 순서대로):
      [
        {"type": "text",  "text": "<p>...</p><table>...</table>"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "..."}},
        ...
      ]

    마지막 텍스트 블록에 cache_control을 붙여 Claude가 전체를 캐시하게 한다.
    텍스트 연속 블록은 하나로 합쳐서 블록 수를 줄인다(API block limit 배려).
    """
    blocks: list[dict] = []
    pending_text: list[str] = []   # 연속 텍스트를 모았다가 한 번에 flush

    def flush_text():
        if pending_text:
            combined = "\n".join(pending_text)
            blocks.append({"type": "text", "text": combined})
            pending_text.clear()

    for json_path in json_paths:
        with open(json_path, encoding="utf-8") as f:
            data = json.load(f)

        unit_header = f"\n\n===== 단원: {data.get('unit', '')} =====\n"
        pending_text.append(unit_header)

        for el in data.get("elements", []):
            cat = el.get("category", "")
            b64 = el.get("image_b64")
            text = el.get("text") or ""

            if b64:
                # 진짜 base64 이미지가 있으면 이미지 블록
                flush_text()
                blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": b64,
                    },
                })
            elif text and text.strip():
                # alt 텍스트 또는 일반 텍스트 — 텍스트 블록으로
                pending_text.append(text)

    flush_text()

    # 마지막 텍스트 블록(또는 존재하는 마지막 블록)에 1시간 캐시 붙이기
    if blocks and cache:
        last_text_idx = None
        for i in range(len(blocks) - 1, -1, -1):
            if blocks[i]["type"] == "text":
                last_text_idx = i
                break
        if last_text_idx is not None:
            blocks[last_text_idx]["cache_control"] = {"type": "ephemeral", "ttl": "1h"}

    return blocks


def estimate_size(blocks: list[dict]) -> tuple[int, int]:
    """블록 배열의 대략적인 텍스트 문자 수와 이미지 개수를 반환."""
    text_chars = sum(len(b.get("text", "")) for b in blocks if b["type"] == "text")
    image_count = sum(1 for b in blocks if b["type"] == "image")
    return text_chars, image_count
