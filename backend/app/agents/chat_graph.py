# This file defines the chat graph for the application, which includes LLM and tool nodes.
# It provides functions to build and run the chat graph, handling the interaction between the LLM and tools.
# The graph ensures that the LLM and tools are called in a loop until a final answer is obtained or the maximum steps are reached.
from langgraph.errors import GraphRecursionError
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from sqlalchemy.orm import Session

from app.integrations import llm_client
from app.models.user import User
from app.services import llm_service
from app.tools.financial_tools import ALL_TOOLS
from app.tools.company_tools import build_company_tools
from app.tools.web_tools import build_web_tools
from app.tools.document_tools import build_document_tools
import threading

MAX_GRAPH_STEPS = 10


# One chat message may call the LLM at most this many times.
# 5 LLM calls + 4 tool rounds = 9 steps, which stays under MAX_GRAPH_STEPS.
MAX_LLM_CALLS = 5

# Added before the last LLM call: it must write the answer now
FINAL_ANSWER_NOTE = (
    "system",
    "You cannot call any more tools for this message. Write the final answer now, "
    "using only the tool results above. If something was not found, say so clearly.",
)



# 2. Build the graph: a loop between the llm node and the tools node
def build_chat_graph(db: Session, user: User):
    # 2a. Tools: calculation tools + company tools + web tools + document tools.
    #     The tools share one lock, because they share one database session.
    db_lock = threading.Lock()
    tools = (
        ALL_TOOLS
        + build_company_tools(db, user.organization_id, db_lock)
        + build_web_tools(db, user, db_lock)
        + build_document_tools(db, user, db_lock)
    )

    # 2b. LLM node: call the LLM with the messages and the tools
    calls = {"llm": 0}

    def llm_node(state: MessagesState):
        calls["llm"] += 1
        if calls["llm"] >= MAX_LLM_CALLS:
            # last allowed call: no tools are given, so the LLM has to answer
            messages = state["messages"] + [FINAL_ANSWER_NOTE]
            result = llm_service.call_llm(db, user, messages, purpose="chat")
        else:
            # normal call: the LLM may answer or ask for a tool
            result = llm_service.call_llm(
                db, user, state["messages"], purpose="chat", tools=tools
            )
        return {"messages": [result.message]}

    # 2c. Nodes and edges
    graph = StateGraph(MessagesState)
    graph.add_node("llm", llm_node)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "llm")
    graph.add_conditional_edges("llm", tools_condition)
    graph.add_edge("tools", "llm")
    return graph.compile()


# 3. Run the graph and return the text of the final answer
def run_chat_graph(db: Session, user: User, messages: list) -> str:
    graph = build_chat_graph(db, user)

    try:
        final_state = graph.invoke(
            {"messages": messages}, config={"recursion_limit": MAX_GRAPH_STEPS}
        )
    except GraphRecursionError as error:
        raise llm_client.LLMError() from error

    last_message = final_state["messages"][-1]
    return llm_client.extract_text(last_message.content)