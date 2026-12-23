import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import tempfile
import uuid

from dotenv import load_dotenv
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
import streamlit as st

from agents.agent import root_agent
from skills.security import security_check

APP_NAME = "ecocycle_ai"
USER_ID = "streamlit_user"


def _ensure_gemini_api_key() -> None:
    """Load GEMINI_API_KEY / GOOGLE_API_KEY from .env or st.secrets into os.environ."""
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")

    if not api_key:
        try:
            api_key = st.secrets.get("GEMINI_API_KEY") or st.secrets.get(
                "GOOGLE_API_KEY"
            )
        except Exception:
            api_key = None

    if api_key:
        os.environ.setdefault("GEMINI_API_KEY", str(api_key))
        os.environ.setdefault("GOOGLE_API_KEY", str(api_key))


async def _execute_adk_pipeline(image_path: str, user_note: str) -> dict:
    session_service = InMemorySessionService()
    session_id = str(uuid.uuid4())
    clean_note = user_note.strip() if user_note and user_note.strip() else "None provided"

    await session_service.create_session(
        app_name=APP_NAME,
        user_id=USER_ID,
        session_id=session_id,
        state={
            "image_path": image_path,
            "user_note": clean_note,
            "user_note_checked": False,
            "security_blocked": False,
        },
    )

    runner = Runner(
        agent=root_agent,
        app_name=APP_NAME,
        session_service=session_service,
    )

    trigger_message = types.Content(
        role="user",
        parts=[
            types.Part(
                text=(
                    f"Analyze the uploaded waste image at '{image_path}'. "
                    f"Condition note: {clean_note}"
                )
            )
        ],
    )

    trace: list[str] = []
    final_text = ""

    async for event in runner.run_async(
        user_id=USER_ID,
        session_id=session_id,
        new_message=trigger_message,
    ):
        author = getattr(event, "author", "system")
        if event.content and event.content.parts:
            text_parts = [p.text for p in event.content.parts if getattr(p, "text", None)]
            if text_parts:
                joined = "\n".join(text_parts).strip()
                trace.append(f"[{author}] {joined}")
                if event.is_final_response():
                    final_text = joined

    session = await session_service.get_session(
        app_name=APP_NAME,
        user_id=USER_ID,
        session_id=session_id,
    )
    state = session.state if session else {}

    recommendation = state.get("final_recommendation") or final_text
    return {
        "item": state.get("identified_item", "Unknown"),
        "knowledge": state.get("retrieved_knowledge", "NO_MATCH"),
        "recommendation": recommendation,
        "security_blocked": bool(state.get("security_blocked", False)),
        "security_block_reason": state.get("security_block_reason", ""),
        "trace": trace,
    }


def run_adk_pipeline(image_path: str, user_note: str) -> dict:
    """Run the async ADK Runner safely from Streamlit's synchronous execution thread."""
    try:
        asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                asyncio.run, _execute_adk_pipeline(image_path, user_note)
            ).result()
    except RuntimeError:
        return asyncio.run(_execute_adk_pipeline(image_path, user_note))


# ---------------------------------------------------
# INITIALIZE SECRETS & PAGE CONFIG
# ---------------------------------------------------
_ensure_gemini_api_key()

st.set_page_config(
    page_title="EcoCycle AI",
    page_icon="♻️",
    layout="wide",
)

# ---------------------------------------------------
# CUSTOM CSS
# ---------------------------------------------------
st.markdown(
    """
<style>
.main {
    padding-top: 1rem;
}
div[data-testid="stMetric"] {
    background-color: #f8f9fa;
    border-radius: 12px;
    padding: 15px;
    border: 1px solid #e6e6e6;
}
div.stButton>button {
    border-radius: 10px;
}
</style>
""",
    unsafe_allow_html=True,
)

# ---------------------------------------------------
# SIDEBAR
# ---------------------------------------------------
with st.sidebar:
    st.title("♻️ EcoCycle AI")
    st.markdown("### 🌍 About")
    st.write(
        """
EcoCycle AI uses a **Google ADK multi-agent pipeline**
(Vision → ChromaDB RAG → Reasoning) with text-rule security screening.
An optional classifier is included but has not been verified in this environment.
"""
    )

    st.markdown("---")
    st.markdown("### How it works")
    st.markdown(
        """
1. **Security Check**
2. **Image Identification**
3. **Recycling Guidance Lookup**
4. **Recycling Recommendation**
"""
    )

    st.markdown("---")
    st.success("🌱 Every recycled item makes a difference!")

# ---------------------------------------------------
# HERO
# ---------------------------------------------------
st.title("♻️ EcoCycle AI")
st.subheader("Know where it goes. Find ways to reuse it.")
st.write(
    """
Upload a waste image and EcoCycle AI will:

✅ Identify the waste item via Google ADK Vision Agent

♻️ Retrieve verified recycling rules from ChromaDB

🌱 Generate reuse ideas grounded in the knowledge base

🔒 Screen inputs and extracted text against prompt injection
"""
)

st.divider()

# ---------------------------------------------------
# USER NOTE
# ---------------------------------------------------
user_note = st.text_input(
    "💬 Optional condition note",
    placeholder="Example: The bottle still has some liquid inside.",
)

if user_note:
    check = security_check(user_note)
    if check.startswith("BLOCKED"):
        st.error(f"🚫 Unsafe content detected ({check}).")
        st.stop()
    st.success("🔒 Security check passed.")

# ---------------------------------------------------
# FILE UPLOAD
# ---------------------------------------------------
uploaded_file = st.file_uploader(
    "📷 Add an item photo",
    type=["jpg", "jpeg", "png"],
)

# ---------------------------------------------------
# MAIN
# ---------------------------------------------------
if uploaded_file:
    st.divider()

    suffix = os.path.splitext(uploaded_file.name)[1] or ".jpg"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(uploaded_file.read())
        image_path = tmp.name

    try:
        with st.spinner("🤖 Identifying the item and finding guidance..."):
            result = run_adk_pipeline(image_path, user_note)
    except Exception as e:
        txt = str(e).lower()
        if any(x in txt for x in ["429", "quota", "resource_exhausted"]):
            st.error("🚦 Gemini API quota exceeded.")
            st.info("Please wait a while and try again.")
        elif "blocked" in txt:
            st.error(f"🚫 Security guardrail blocked execution: {e}")
        else:
            st.error("⚠️ Something went wrong.")
            with st.expander("Technical Details"):
                st.code(str(e))
        st.stop()
    finally:
        if os.path.exists(image_path):
            os.unlink(image_path)

    if result["security_blocked"] or str(result["recommendation"]).startswith("BLOCKED"):
        st.error(
            f"🚫 Request halted by ADK security callback ({result['security_block_reason'] or 'unsafe content'})."
        )
        st.stop()

    col1, col2 = st.columns([1, 1])

    with col1:
        st.image(
            uploaded_file,
            caption="Uploaded Image",
            use_container_width=True,
        )

    with col2:
        st.metric("🧠 Identified item", result["item"])
        if str(result["item"]).startswith("NEEDS_CLARIFICATION:"):
            st.warning("Please answer the material question in the condition note and run the photo again.")
        elif result["knowledge"] == "NO_MATCH":
            st.warning(
                "No verified match found within the ChromaDB similarity threshold."
            )
        else:
            st.success("ADK multi-agent analysis completed successfully.")
            st.info("The recycling guidance below is grounded in ChromaDB.")

    st.divider()
    st.subheader("♻️ Your recommendation")

    with st.container(border=True):
        st.markdown(result["recommendation"])

    st.divider()

    with st.expander("📖 View guidance source"):
        st.code(result["knowledge"])

    with st.expander("🔎 View analysis details"):
        st.code("\n".join(result["trace"]) if result["trace"] else "No trace captured.")

    st.divider()
    st.success(
        "🌍 Great job! Proper sorting reduces landfill waste and protects the environment."
    )
else:
    st.info("👆 Upload a waste image to begin.")

st.divider()
st.caption(
    "Practical guidance for a lower-waste routine"
)

