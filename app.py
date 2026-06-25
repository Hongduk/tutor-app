"""
app.py — 유주의 기말고사 AI 선생님 (대화형).

국어(텍스트 PDF)는 PDF 직접 로드,
과학·도덕·기술가정·사회(스캔본)는 Upstage 파싱 JSON 로드.
두 경로 모두 같은 대화 인터페이스로 이어진다.

Run:
    uv run streamlit run app.py
"""

import glob
import os

import streamlit as st

import tutor
import load_parsed

TEXTBOOKS_DIR = "textbooks"

# 스캔본 과목 — parsed JSON 사용. 나머지(국어)는 PDF 직접.
PARSED_SUBJECTS = {"과학", "도덕", "기술가정", "사회"}

st.set_page_config(page_title="유주의 시험공부 도우미", page_icon="📚", layout="wide")

# ---- session state ----
st.session_state.setdefault("content_blocks", None)  # list of Claude content blocks
st.session_state.setdefault("scope_label", None)
st.session_state.setdefault("messages", [])
st.session_state.setdefault("model_key", tutor.DEFAULT_MODEL)  # 선택된 모델
ss = st.session_state


def msg_text(m):
    """대화 렌더링용: 첫 메시지 안의 교과서 블록을 제외하고 텍스트만 꺼냄."""
    if isinstance(m["content"], list):
        return next((c["text"] for c in m["content"] if c.get("type") == "text"), "")
    return m["content"]


def send(user_text: str):
    """유주의 발화를 대화에 추가. 첫 발화엔 교과서 블록을 함께 붙임."""
    if not ss.messages:
        # 첫 번째 user 턴: 교과서 블록들 + 발화 텍스트
        content = ss.content_blocks + [{"type": "text", "text": user_text}]
        ss.messages = [{"role": "user", "content": content}]
    else:
        ss.messages.append({"role": "user", "content": user_text})


# ---------------------------------------------------------------------------
# Sidebar — 과목 선택 + 단원 선택 + 로드
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("📚 공부 범위 선택")

    subject_dirs = sorted(
        d for d in glob.glob(os.path.join(TEXTBOOKS_DIR, "*")) if os.path.isdir(d)
    )
    subjects = {os.path.basename(d): d for d in subject_dirs}

    if not subjects:
        st.warning(f"'{TEXTBOOKS_DIR}/' 안에 과목 폴더를 만들고 단원 PDF를 넣어줘.")
    else:
        subject = st.selectbox("과목", list(subjects.keys()))
        subject_dir = subjects[subject]
        use_parsed = subject in PARSED_SUBJECTS

        # ----------------------------------------------------------------
        # 경로 A — 스캔본 과목: Upstage parsed JSON
        # ----------------------------------------------------------------
        if use_parsed:
            parsed_units = load_parsed.list_parsed_units(subject_dir)
            if not parsed_units:
                st.warning(
                    f"'{subject}' 파싱 결과가 없어. "
                    "`python parse_upstage.py` 를 먼저 실행해줘."
                )
                chosen_units = []
            else:
                chosen_units = st.multiselect(
                    "단원 선택 (시험 범위)", list(parsed_units.keys())
                )
                if chosen_units:
                    st.caption(f"선택한 단원 {len(chosen_units)}개 (Upstage 파싱)")

            if st.button("✅ 이 범위 불러오기", use_container_width=True,
                         disabled=not chosen_units):
                with st.spinner("파싱 결과 불러오는 중…"):
                    json_paths = [parsed_units[u] for u in chosen_units]
                    blocks = load_parsed.load_units_as_blocks(json_paths)
                _, img_count = load_parsed.estimate_size(blocks)
                txt_count = len([b for b in blocks if b["type"] == "text"])
                ss.content_blocks = blocks
                ss.scope_label = f"{subject} · {', '.join(chosen_units)}"
                ss.messages = []
                st.success(f"준비 완료! 텍스트: {txt_count}블록 · 이미지: {img_count}개")

        # ----------------------------------------------------------------
        # 경로 B — 텍스트 PDF 과목(국어): PDF 직접 로드
        # ----------------------------------------------------------------
        else:
            chapter_paths = sorted(glob.glob(os.path.join(subject_dir, "*.pdf")))
            chapters = {os.path.basename(p): p for p in chapter_paths}

            if not chapters:
                st.warning(f"'{subject}' 폴더 안에 PDF가 없어.")
                chosen = []
            else:
                chosen = st.multiselect("단원 선택 (시험 범위)", list(chapters.keys()))
                if chosen:
                    total = sum(tutor.page_count(chapters[c]) for c in chosen)
                    st.caption(f"선택한 단원 {len(chosen)}개 · 총 {total}쪽")

            if st.button("✅ 이 범위 불러오기", use_container_width=True,
                         disabled=not chosen):
                with st.spinner("교과서를 읽는 중…"):
                    total_pages = sum(tutor.page_count(chapters[c]) for c in chosen)
                    pdf_bytes = tutor.combine_pdfs([chapters[c] for c in chosen])
                    size_mb = len(pdf_bytes) / 1_000_000

                if total_pages > 100:
                    st.error(
                        f"총 {total_pages}쪽이야. 100쪽 한도를 넘어서 불러올 수 없어 "
                        "— 단원을 더 적게 골라줘."
                    )
                elif size_mb > 22:
                    st.error(
                        f"파일 용량이 약 {size_mb:.0f}MB라 한도(32MB)를 넘을 수 있어 "
                        "— 단원 수를 줄여줘."
                    )
                else:
                    doc_block = tutor.make_doc_block(pdf_bytes)
                    ss.content_blocks = [doc_block]
                    units = ", ".join(os.path.splitext(c)[0] for c in chosen)
                    ss.scope_label = f"{subject} · {units}"
                    ss.messages = []
                    st.success(f"준비 완료! ({total_pages}쪽 · 약 {size_mb:.0f}MB)")

    if ss.messages:
        st.divider()
        if st.button("🔄 대화 새로 시작", use_container_width=True):
            ss.messages = []
            st.rerun()

    # ── 모델 선택 드롭다운 ──────────────────────────────────────────────────
    st.divider()
    st.subheader("🤖 모델 선택")
    chosen_model = st.selectbox(
        "튜터 AI 모델",
        list(tutor.MODELS.keys()),
        index=list(tutor.MODELS.keys()).index(ss.model_key),
        help="Solar Pro 3는 텍스트 전용 — 그림 있는 과목(과학·기술가정)은 Claude/GPT 권장",
    )
    if chosen_model != ss.model_key:
        ss.model_key = chosen_model
        ss.messages = []           # 모델 바꾸면 대화 리셋 (형식이 달라서)
        st.info("모델이 바뀌어서 대화를 새로 시작할게.")

    _, provider, multimodal = tutor.MODELS[ss.model_key]
    if not multimodal:
        st.caption("⚠️ 텍스트 전용 모델 — 그림은 캡션 텍스트로 대체돼.")


# ---------------------------------------------------------------------------
# 메인 — 하나의 대화
# ---------------------------------------------------------------------------
st.title("📚 유주의 시험공부 튜터")

if not ss.content_blocks:
    st.info(
        "왼쪽에서 과목과 단원을 고르고 **이 범위 불러오기**를 누른 다음, "
        "아래 버튼으로 시작하거나 직접 질문해봐."
    )
    st.stop()

st.success(f"현재 범위: **{ss.scope_label}**")
st.caption("버튼으로 시작하고, 맨 아래 입력창에서 언제든 자유롭게 질문하거나 답을 적어줘.")

# 빠른 시작 버튼
clicked = None
buttons = [
    ("🗺️ 전체 그림", "overview"),
    ("🔑 핵심 개념", "concepts"),
    ("👩‍🏫 단계별 학습", "teach"),
    ("📝 퀴즈", "quiz"),
    ("🎯 모의고사", "exam"),
]
cols = st.columns(len(buttons))
for col, (label, key) in zip(cols, buttons):
    if col.button(label, use_container_width=True):
        clicked = tutor.SEEDS[key]

# 대화 렌더링 (교과서 블록은 숨김)
for m in ss.messages:
    with st.chat_message("user" if m["role"] == "user" else "assistant"):
        st.markdown(msg_text(m))

# 입력창 — 항상 열려있음 (질문 & 퀴즈 답변 모두)
typed = st.chat_input("궁금한 걸 물어보거나, 퀴즈 답을 적어줘")

user_text = typed or clicked
if user_text:
    with st.chat_message("user"):
        st.markdown(user_text)
    send(user_text)
    with st.chat_message("assistant"):
        reply = st.write_stream(tutor.stream(ss.messages, model_key=ss.model_key))
    ss.messages.append({"role": "assistant", "content": reply})
