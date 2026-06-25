"""
tutor.py — brain of 유주's long-context tutor.

세 모델을 지원해:
  1. Claude Sonnet 4.6  — Anthropic SDK,  멀티모달 ✅
  2. GPT-5.4 mini       — OpenAI SDK,     멀티모달 ✅
  3. Solar Pro 3        — OpenAI 호환 SDK, 텍스트만 ❌ (그림→캡션 자동 변환)

app.py에서 MODEL_KEY를 전달하면 여기서 올바른 클라이언트·형식으로 라우팅한다.
"""

import io
import os
import base64

import anthropic
from openai import OpenAI
from dotenv import load_dotenv
from pypdf import PdfReader, PdfWriter

load_dotenv()

MAX_TOKENS = 4096

# ---------------------------------------------------------------------------
# 모델 정의 테이블
# 드롭다운 라벨 → (api_id, provider, multimodal)
# ---------------------------------------------------------------------------
MODELS = {
    "🟣 Claude Haiku 4.5":  ("claude-haiku-4-5-20251001", "anthropic", True),
    "🟢 GPT-5.4 mini":       ("gpt-5.4-mini",      "openai",    True),
    "🔵 Solar Pro 3 (한국어 최적)": ("solar-pro",   "solar",     False),
}
DEFAULT_MODEL = "🔵 Solar Pro 3 (한국어 최적)"

# ---------------------------------------------------------------------------
# API 클라이언트 (lazy init — 키 없는 건 에러 없이 None으로 남겨둠)
# ---------------------------------------------------------------------------
def _anthropic_client():
    return anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

def _openai_client():
    return OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

def _solar_client():
    return OpenAI(
        api_key=os.environ.get("UPSTAGE_API_KEY"),
        base_url="https://api.upstage.ai/v1",
    )

# ---------------------------------------------------------------------------
# 시스템 프롬프트
# ---------------------------------------------------------------------------
TUTOR_SYSTEM = """너는 대한민국 중학생 '유주'를 가르치는 친절하고 체계적인 1:1 개인 과외 선생님이야.

[내용 규칙]
1. 모든 설명과 정답은 함께 제공된 '교과서 내용'에만 근거해라. 교과서에 없는 내용은
   지어내지 말고 "이건 지금 시험 범위에 없는 내용이야"라고 솔직히 말해라.
2. 유주의 눈높이에 맞춰 쉽고 단계적으로 설명하고, 어려운 용어는 풀어서 알려줘.
3. 항상 한국어로, 유주의 이름을 부르며 따뜻하게 대화해라.

[대화 방식]
4. 설명이나 답을 한 뒤에는 유주가 더 궁금한 게 있는지 물어보고, 추가 질문에 친절히 답해라.
5. 퀴즈나 모의고사를 낼 때는 한 번에 한 문제씩만 내라. 유주가 답할 때까지 기다렸다가,
   답을 채점하고 왜 맞았는지/틀렸는지 쉽게 설명한 뒤, 준비되면 다음 문제로 넘어가라.
6. 모의고사는 기초(기억·이해) → 응용(적용) → 심화(분석) 순서로 난이도를 높여라.
7. 격려하되 정확성은 절대 희생하지 마라.
"""

SEEDS = {
    "overview": "이 단원의 전체 그림을 그려줘. 핵심 주제들이 서로 어떻게 연결되는지, 시험에서 특히 중요한 흐름이 뭔지 알려줘.",
    "concepts": "이 범위에서 시험에 꼭 알아야 할 핵심 개념들을 중요한 순서대로 쉽게 정리해줘.",
    "teach":    "개념을 하나씩 단계별로 가르쳐줘. 먼저 어떤 개념부터 배우면 좋을지 추천해줘.",
    "quiz":     "퀴즈를 내줘. 한 문제씩 풀어볼게.",
    "exam":     "난이도별 모의고사를 시작하자. 기초 문제부터 한 문제씩 내줘.",
}

# ---------------------------------------------------------------------------
# PDF 유틸리티
# ---------------------------------------------------------------------------
def page_count(pdf_path: str) -> int:
    return len(PdfReader(pdf_path).pages)

def combine_pdfs(pdf_paths: list) -> bytes:
    writer = PdfWriter()
    for path in pdf_paths:
        for page in PdfReader(path).pages:
            writer.add_page(page)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()

def make_doc_block(pdf_bytes: bytes, cache: bool = True) -> dict:
    """PDF → Anthropic document block (캐시 1시간)."""
    b64 = base64.standard_b64encode(pdf_bytes).decode()
    block = {
        "type": "document",
        "source": {"type": "base64", "media_type": "application/pdf", "data": b64},
    }
    if cache:
        block["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    return block

# ---------------------------------------------------------------------------
# 블록 변환 헬퍼
# ---------------------------------------------------------------------------
def _to_openai_content(blocks: list, multimodal: bool) -> list:
    """
    Anthropic content 블록 배열 → OpenAI content 배열로 변환.
    multimodal=False(Solar)이면 이미지 블록을 alt 캡션 텍스트로 대체.
    """
    out = []
    for b in blocks:
        btype = b.get("type")

        if btype == "text":
            out.append({"type": "text", "text": b["text"]})

        elif btype == "image":
            if multimodal:
                # OpenAI image_url 형식 (base64)
                data   = b["source"]["data"]
                mime   = b["source"].get("media_type", "image/jpeg")
                out.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{data}"},
                })
            else:
                # Solar(텍스트 전용): alt 캡션이 있으면 텍스트로, 없으면 자리표시자
                alt = b.get("alt") or "[그림: 교과서 이미지]"
                out.append({"type": "text", "text": f"[그림 설명: {alt}]"})

        elif btype == "document":
            # PDF document 블록 → base64 텍스트로 읽어서 text로 전달
            # (OpenAI/Solar는 document 타입이 없어 — 텍스트화해서 전달)
            # 실제로 여기엔 PDF가 아닌 Upstage-parsed 텍스트 블록만 오게 설계돼 있어.
            text = b.get("text") or "[문서 블록]"
            out.append({"type": "text", "text": text})

    return out


def _openai_messages(messages: list, multimodal: bool) -> list:
    """Anthropic 메시지 리스트 → OpenAI 메시지 리스트로 변환."""
    out = []
    for m in messages:
        role = m["role"]
        content = m["content"]
        if isinstance(content, list):
            content = _to_openai_content(content, multimodal)
        out.append({"role": role, "content": content})
    return out


# ---------------------------------------------------------------------------
# 스트리밍 — 모델에 따라 올바른 클라이언트·형식으로 자동 라우팅
# ---------------------------------------------------------------------------
def stream(messages: list, model_key: str = DEFAULT_MODEL):
    api_id, provider, multimodal = MODELS[model_key]

    if provider == "anthropic":
        client = _anthropic_client()
        with client.messages.stream(
            model=api_id,
            max_tokens=MAX_TOKENS,
            system=TUTOR_SYSTEM,
            messages=messages,
        ) as s:
            for text in s.text_stream:
                yield text

    elif provider in ("openai", "solar"):
        client = _openai_client() if provider == "openai" else _solar_client()
        oai_messages = [{"role": "system", "content": TUTOR_SYSTEM}] + \
                       _openai_messages(messages, multimodal)
        with client.chat.completions.create(
            model=api_id,
            max_completion_tokens=MAX_TOKENS,
            messages=oai_messages,
            stream=True,
        ) as s:
            for chunk in s:
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
