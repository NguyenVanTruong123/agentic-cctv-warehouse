"""
Module graph.py:
Xay dung Do thi Trang thai LangGraph (StateGraph) theo mo hinh ReAct.
Tich hop co che Du phong (Fallback Mechanism):
  - Uu tien 1: Google Gemini (gemini-1.5-flash)
  - Du phong: DeepSeek (deepseek-chat qua OpenAI API compatible)
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Dam bao import duoc package src
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Bat UTF-8 cho console Windows
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# Load bien moi truong tu file .env
load_dotenv(PROJECT_ROOT / ".env")

from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode

from src.agent.state import AgentState
from src.agent.tools import ALL_TOOLS, IS_ADMIN
from src.agent.prompts import get_system_prompt


def init_models(tools=ALL_TOOLS):
    """Khoi tao ca 2 mo hinh: Google Gemini (chinh) va DeepSeek (du phong)."""
    google_key = os.getenv("GOOGLE_API_KEY", "")
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "")

    primary_model = None
    if google_key:
        try:
            primary_model = ChatGoogleGenerativeAI(
                model="gemini-2.5-flash",
                google_api_key=google_key,
                temperature=0.1,
                max_retries=0
            )
        except Exception as e:
            print(f"[WARN] Khong the khoi tao Gemini: {e}")

    fallback_model = None
    if deepseek_key and deepseek_key.strip() != "your_deepseek_api_key_here":
        try:
            fallback_model = ChatOpenAI(
                api_key=deepseek_key.strip(),
                base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                model="deepseek-chat",
                temperature=0.1,
                max_retries=1
            )
            print("[INFO] Da san sang mo hinh du phong DeepSeek Chat")
        except Exception as e:
            print(f"[WARN] Khong the khoi tao DeepSeek: {e}")

    if tools:
        primary_model = primary_model.bind_tools(tools) if primary_model else None
        fallback_model = fallback_model.bind_tools(tools) if fallback_model else None
    return primary_model, fallback_model


PRIMARY_MODEL, FALLBACK_MODEL = init_models()


def sanitize_messages(messages: list) -> list:
    """
    Chuan hoa va lam sach danh sach tin nhan de tuong thich 100% voi ca OpenAI/DeepSeek va Gemini:
    1. Loai bo moi ToolMessage mo coi (dung dau danh sach hoac khong di kem AIMessage co tool_calls phia truoc).
    2. Dam bao moi tool_call trong AIMessage deu co ToolMessage phan hoi tuong ung. Neu thieu, loai bo tool_calls do.
    3. Tranh triet de loi 400 'Messages with role tool must be a response to a preceding message with tool_calls'.
    """
    if not messages:
        return []

    cleaned = []
    i = 0
    while i < len(messages):
        msg = messages[i]
        msg_type = getattr(msg, "type", None) or msg.__class__.__name__

        # Truong hop 1: Tin nhan ket qua Tool (ToolMessage)
        if msg_type in ["tool", "ToolMessage"]:
            if not cleaned:
                i += 1
                continue
            prev_msg = cleaned[-1]
            prev_tool_calls = getattr(prev_msg, "tool_calls", None) or []
            tool_call_id = getattr(msg, "tool_call_id", None)
            
            # Kiem tra co khop id voi mot tool_call nao o prev_msg khong
            has_matching_call = any(tc.get("id") == tool_call_id for tc in prev_tool_calls)
            if has_matching_call:
                cleaned.append(msg)
            i += 1
            continue

        # Truong hop 2: Tin nhan AI yeu cau goi Tool (AIMessage with tool_calls)
        elif hasattr(msg, "tool_calls") and msg.tool_calls:
            expected_ids = {tc.get("id") for tc in msg.tool_calls if tc.get("id")}
            actual_tool_msgs = []
            j = i + 1
            while j < len(messages):
                next_msg = messages[j]
                next_type = getattr(next_msg, "type", None) or next_msg.__class__.__name__
                if next_type in ["tool", "ToolMessage"]:
                    actual_tool_msgs.append(next_msg)
                    j += 1
                else:
                    break

            found_ids = {getattr(tm, "tool_call_id", None) for tm in actual_tool_msgs}
            
            # Neu day la tin nhan cuoi cung (dang trong luong xu ly goi Tool hien tai), giu nguyen
            if j >= len(messages) and not actual_tool_msgs:
                cleaned.append(msg)
            elif expected_ids and expected_ids.issubset(found_ids):
                # Day du ToolMessage hop le
                cleaned.append(msg)
                cleaned.extend(actual_tool_msgs)
                i = j
                continue
            else:
                # Thieu ToolMessage hoac bi cat ngang, chuyen doi thanh tin nhan text thong thuong de tranh loi
                msg_copy = AIMessage(
                    content=msg.content or "Tôi đã kiểm tra dữ liệu.",
                    tool_calls=[]
                )
                cleaned.append(msg_copy)
                i += 1
                continue

        else:
            cleaned.append(msg)

        i += 1

    return cleaned


def agent_node(state: AgentState):
    """
    Node Agent: LLM doc hoi thoai va quyet dinh tra loi hoac goi Tool.
    Tu dong chuyen sang DeepSeek ngay tuc khac khi Gemini gap bat ky loi nao (429 Quota, 503, ...).
    """
    active_cam = state.get("active_camera", None)
    system_prompt = get_system_prompt(active_camera=active_cam)

    # Chen System Message vao dau va lam sach danh sach tin nhan de dam bao chuan OpenAPI/DeepSeek
    raw_messages = [SystemMessage(content=system_prompt)] + list(state["messages"])
    messages = sanitize_messages(raw_messages)

    response = None
    if PRIMARY_MODEL is not None:
        try:
            response = PRIMARY_MODEL.invoke(messages)
        except BaseException as e:
            print(f"\n[FALLBACK TỰ ĐỘNG] Google Gemini lỗi ({type(e).__name__}: {e})")
            print("  -> Chuyển hướng sang DeepSeek Chat xử lý tiếp...\n")
            if FALLBACK_MODEL is not None:
                # Dam bao messages gui sang DeepSeek sach 100%
                clean_messages = sanitize_messages(messages)
                response = FALLBACK_MODEL.invoke(clean_messages)
            else:
                raise e
    elif FALLBACK_MODEL is not None:
        clean_messages = sanitize_messages(messages)
        response = FALLBACK_MODEL.invoke(clean_messages)
    else:
        raise RuntimeError("Khong co mo hinh LLM nao kha dung!")

    return {"messages": [response]}


def should_continue(state: AgentState):
    """Ham dieu huong: Neu co tool_calls thi sang Node 'tools', nguoc lai ket thuc."""
    last_message = state["messages"][-1]
    if hasattr(last_message, "tool_calls") and len(last_message.tool_calls) > 0:
        return "tools"
    return END


def create_agent_graph():
    """Xay dung va bien dich Do thi LangGraph."""
    workflow = StateGraph(AgentState)

    # 1. Them cac Node
    workflow.add_node("agent", agent_node)
    workflow.add_node("tools", ToolNode(tools=ALL_TOOLS))

    # 2. Them cac Canh noi luong
    workflow.add_edge(START, "agent")
    workflow.add_conditional_edges(
        "agent",
        should_continue,
        {
            "tools": "tools",
            END: END
        }
    )
    workflow.add_edge("tools", "agent")  # Vong lap quay lai agent sau khi tool chay xong

    # 3. Bien dich do thi
    app = workflow.compile()
    return app


# Khoi tao san ung dung do thi
agent_app = create_agent_graph()


def chat_with_agent(user_message: str, history: list = None, active_camera: str = "CAM-03"):
    """Ham giao tiep nhanh voi Agent tu code Python hoac API."""
    messages = sanitize_messages(list(history)) if history else []
    messages.append(HumanMessage(content=user_message))

    initial_state = {
        "messages": messages,
        "active_camera": active_camera
    }

    # Gioi han so buoc de chong lap vo tan (du cho vai luot goi tool lien tiep)
    final_state = agent_app.invoke(initial_state, config={"recursion_limit": 12})
    final_reply = final_state["messages"][-1].content
    if isinstance(final_reply, list):
        final_reply = "".join(
            b.get("text", "") if isinstance(b, dict) else str(b)
            for b in final_reply
        )
    return final_reply, final_state["messages"]


if __name__ == "__main__":
    print("\n" + "=" * 70)
    print("🤖 CHATBOT GIAM SAT AN TOAN NHA KHO (LANGGRAPH REACT AGENT)")
    print(" - Model chinh: Google Gemini (gemini-2.5-flash)")
    print(" - Co che Du phong: DeepSeek Chat (deepseek-chat)")
    print(" - Go 'exit' hoac 'quit' de thoat.")
    print("=" * 70 + "\n")

    IS_ADMIN.set(True)   # chay truc tiep tren may chu = nguoi quan tri
    chat_history = []
    default_camera = "CAM-03"

    while True:
        try:
            user_input = input("👤 Ban: ").strip()
            if not user_input:
                continue
            if user_input.lower() in ["exit", "quit", "q"]:
                print("👋 Tam biet anh!")
                break

            print("⏳ [AI dang suy luan & tra cuu Database...] ")
            reply, chat_history = chat_with_agent(
                user_message=user_input,
                history=chat_history,
                active_camera=default_camera
            )
            print(f"\n🤖 Agent:\n{reply}\n")
            print("-" * 70)

        except KeyboardInterrupt:
            print("\n👋 Da dung chuong trinh.")
            break
        except Exception as e:
            print(f"\n❌ [LOI HE THONG]: {e}\n")
