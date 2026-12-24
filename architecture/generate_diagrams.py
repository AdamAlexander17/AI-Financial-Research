# Generates the architecture diagrams as PNG images.
# Run from the project root:  python architecture/generate_diagrams.py
# It only uses the Python standard library, plus Microsoft Edge or Google Chrome
# (already installed on most machines) to turn each drawing into a PNG.

# 1. Imports
import html
import subprocess
import tempfile
import time
from pathlib import Path

OUTPUT_DIR = Path(__file__).resolve().parent / "images"

BROWSER_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
]


def find_browser():
    for path in BROWSER_PATHS:
        if Path(path).exists():
            return path
    raise RuntimeError("Edge or Chrome is needed to create the PNG images")

# 2. Colors: (fill, border) for each layer
COLORS = {
    "client": ("#F8FAFC", "#64748B"),
    "main": ("#E2E8F0", "#475569"),
    "api": ("#DBEAFE", "#2563EB"),
    "schemas": ("#E0F2FE", "#0284C7"),
    "services": ("#DCFCE7", "#16A34A"),
    "repositories": ("#FEF3C7", "#D97706"),
    "models": ("#EDE9FE", "#7C3AED"),
    "database": ("#F3E8FF", "#9333EA"),
    "agents": ("#CCFBF1", "#0D9488"),
    "tools": ("#FFEDD5", "#EA580C"),
    "integrations": ("#FCE7F3", "#DB2777"),
    "external": ("#FFE4E6", "#E11D48"),
    "core": ("#F1F5F9", "#475569"),
}
SANS = "Segoe UI, Arial, sans-serif"
MONO = "Consolas, Courier New, monospace"
INK = "#0F172A"
BODY = "#334155"
MUTED = "#64748B"
LINE = "#475569"


# 3. Small SVG helper
class Svg:
    def __init__(self, width, height, title, subtitle):
        self.width = width
        self.height = height
        self.parts = [
            f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
        ]
        self.text(40, 52, title, size=26, weight=700)
        self.text(40, 80, subtitle, size=15, fill=MUTED)

    def text(self, x, y, value, size=14, weight=400, fill=INK, anchor="start", mono=False):
        family = MONO if mono else SANS
        self.parts.append(
            f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">'
            f"{html.escape(value)}</text>"
        )

    def box(self, x, y, width, height, layer, title, lines=(), number=None):
        fill, border = COLORS[layer]
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="10" '
            f'fill="{fill}" stroke="{border}" stroke-width="2"/>'
        )
        text_x = x + 18
        if number is not None:
            self.parts.append(
                f'<circle cx="{x + 30}" cy="{y + 27}" r="14" fill="{border}"/>'
            )
            self.text(x + 30, y + 32, str(number), size=14, weight=700, fill="#FFFFFF", anchor="middle")
            text_x = x + 56
        self.text(text_x, y + 32, title, size=15, weight=700, mono=True)
        for index, line in enumerate(lines):
            self.text(text_x, y + 56 + index * 20, line, size=13.5, fill=BODY)

    def line(self, points, dashed=False, arrow=True):
        path = " ".join(f"{x},{y}" for x, y in points)
        dash = ' stroke-dasharray="6 5"' if dashed else ""
        marker = ' marker-end="url(#arrow)"' if arrow else ""
        self.parts.append(
            f'<polyline points="{path}" fill="none" stroke="{LINE}" '
            f'stroke-width="2"{dash}{marker}/>'
        )

    def frame(self, x, y, width, height):
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="14" '
            f'fill="#F0FDFA" stroke="#0D9488" stroke-width="2" stroke-dasharray="8 6"/>'
        )

    def save(self, name):
        header = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" '
            f'height="{self.height}" viewBox="0 0 {self.width} {self.height}">'
            '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="8" '
            'refY="5" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#475569"/>'
            "</marker></defs>"
        )
        content = header + "".join(self.parts) + "</svg>"

        # Draw to a temporary SVG file, then let the browser save it as a PNG
        OUTPUT_DIR.mkdir(exist_ok=True)
        png_path = OUTPUT_DIR / f"{name}.png"
        # Remove the old image first, so an old file can never look like a new one
        png_path.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory() as temp_dir:
            svg_path = Path(temp_dir) / f"{name}.svg"
            svg_path.write_text(content, encoding="utf-8")
            subprocess.run(
                [
                    find_browser(),
                    "--headless",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=2",
                    f"--window-size={self.width},{self.height}",
                    f"--screenshot={png_path}",
                    svg_path.as_uri(),
                ],
                capture_output=True,
                timeout=120,
            )
            # The browser can return before the image is fully written
            for _ in range(60):
                if png_path.exists():
                    break
                time.sleep(0.5)
        if not png_path.exists():
            raise RuntimeError(f"Could not create {png_path}")
        print("created", png_path.name)


def box_height(lines):
    if not lines:
        return 46
    return 52 + 20 * len(lines)


# 4. Diagram 1: folders and who calls whom
def architecture():
    center_x, center_w = 390, 520
    left_x, side_w = 40, 300
    right_x = 960
    gap = 34

    center = [
        ("client", "Client", ["Swagger UI at /docs today, React frontend later"]),
        ("main", "app/main.py", [
            "Creates the FastAPI app and registers the routers",
            "Middleware: request ID, request log, unhandled error -> 500",
        ]),
        ("api", "app/api/   routes (HTTP only)", [
            "auth.py: /auth/register, /auth/login, /auth/me",
            "chat.py: /chat",
            "companies.py: search, summary, peers, estimates",
            "documents.py: upload a PDF, list, status, delete",
            "deps.py: get_current_user (reads the JWT token)",
        ]),
        ("services", "app/services/   business rules", [
            "auth_service, chat_service, llm_service",
            "usage_service: cost calculation and budget cap",
            "financial_math_service: exact Decimal calculations",
            "company_service: fresh price, saved statements",
            "ratio_service: margins, growth, ROE, P/E in code",
            "peer_service, estimate_service, valuation_service",
            "web_search_service: search limits and search record",
            "document_service: upload, background job, status",
            "pdf, chunk, embedding, sparse and search_service",
            "No HTTP code here, so MCP tools can reuse it later",
        ]),
        ("repositories", "app/repositories/   database queries", [
            "user, organization, conversation, llm_usage, company,",
            "peer, web_search, document",
            "Queries filter by organization_id and user_id",
        ]),
        ("models", "app/models/   tables (SQLAlchemy)", [
            "Organization, User, Conversation, Message, LLMUsage",
            "Company, FinancialRecord, CompanyPeer, WebSearch, Document",
        ]),
        ("database", "PostgreSQL", [
            "Schema changes go through Alembic (backend/alembic/)",
        ]),
    ]

    positions = {}
    y = 110
    for layer, title, lines in center:
        height = box_height(lines)
        positions[layer] = (y, height)
        y += height + gap
    total_height = y + 30

    svg = Svg(
        1300, total_height,
        "AI Financial Research: Backend Architecture",
        "Each folder has one job. Calls only go downward: api -> services -> repositories -> models.",
    )

    for layer, title, lines in center:
        top, height = positions[layer]
        svg.box(center_x, top, center_w, height, layer, title, lines)

    middle = center_x + center_w // 2
    names = [layer for layer, _, _ in center]
    for upper, lower in zip(names, names[1:]):
        upper_top, upper_height = positions[upper]
        lower_top, _ = positions[lower]
        svg.line([(middle, upper_top + upper_height), (middle, lower_top - 2)])

    # left column: schemas and core
    api_top, api_height = positions["api"]
    svg.box(left_x, api_top, side_w, api_height, "schemas", "app/schemas/", [
        "Pydantic request and response shapes",
        "RegisterRequest, ChatRequest, ...",
        "Bad input is rejected here (422)",
    ])
    svg.line([(center_x, api_top + 56), (left_x + side_w + 2, api_top + 56)], dashed=True)

    services_top, _ = positions["services"]
    core_lines = [
        "config.py: settings from .env",
        "database.py: engine, session, get_db",
        "security.py: password hash, JWT",
        "logging.py: JSON log lines",
        "",
        "Used by every layer",
    ]
    svg.box(left_x, services_top, side_w, box_height(core_lines), "core", "app/core/", core_lines)

    # right column: agents, tools, integrations, OpenAI
    side_lines_height = box_height(["a", "b"])
    agents_top = services_top
    tools_top = agents_top + side_lines_height + 20
    integrations_top = tools_top + side_lines_height + 20
    openai_top = integrations_top + side_lines_height + gap

    svg.box(right_x, agents_top, side_w, side_lines_height, "agents", "app/agents/", [
        "chat_graph.py",
        "LangGraph loop: llm node <-> tools node",
    ])
    svg.box(right_x, tools_top, side_w, side_lines_height, "tools", "app/tools/", [
        "financial, company, web, document tools",
        "Functions the LLM is allowed to call",
    ])
    svg.box(right_x, integrations_top, side_w, side_lines_height, "integrations", "app/integrations/", [
        "llm, embedding, market_data, web_search,",
        "vector_store client: one file per service",
    ])
    svg.box(right_x, openai_top, side_w, box_height(["a"]), "external", "OpenAI, Yahoo, Tavily, Qdrant", [
        "Reached only from app/integrations/",
    ])

    right_middle = right_x + side_w // 2
    services_right = center_x + center_w
    svg.line([(services_right, agents_top + 40), (right_x - 2, agents_top + 40)])
    svg.line([(right_middle, agents_top + side_lines_height), (right_middle, tools_top - 2)])
    svg.line([
        (services_right, tools_top - 10),
        (935, tools_top - 10),
        (935, integrations_top + 46),
        (right_x - 2, integrations_top + 46),
    ])
    svg.line([(right_middle, integrations_top + side_lines_height), (right_middle, openai_top - 2)])

    svg.save("01-architecture")


# 5. Diagram 2: login request, step by step
def login_flow():
    x, width = 180, 640
    gap = 26
    steps = [
        ("client", "Client", ["POST /auth/login with email and password"]),
        ("main", "app/main.py   middleware", ["Creates a request ID and starts a timer"]),
        ("api", "app/api/auth.py   login()", [
            "LoginRequest (schemas/auth.py) checks the email format",
        ]),
        ("services", "app/services/auth_service.py   login_user()", [
            "The business rule lives here",
            "Wrong email and wrong password give the same error",
        ]),
        ("repositories", "app/repositories/user_repository.py", [
            "get_user_by_email(): SELECT from the users table",
        ]),
        ("core", "app/core/security.py   verify_password()", [
            "Compares the password with the saved Argon2 hash",
        ]),
        ("core", "app/core/security.py   create_access_token()", [
            "Builds a signed JWT with the user ID and expiry time",
        ]),
        ("api", "app/api/auth.py", [
            "Returns TokenResponse",
            "InvalidCredentialsError becomes HTTP 401",
        ]),
        ("main", "app/main.py   middleware", [
            "Writes one JSON log line, adds the X-Request-ID header",
        ]),
        ("client", "Client", ["Receives the access_token"]),
    ]

    tops = []
    y = 110
    for _, _, lines in steps:
        tops.append(y)
        y += box_height(lines) + gap

    svg = Svg(
        1000, y + 20,
        "Flow 1: Login (POST /auth/login)",
        "Read top to bottom. Each box is one file doing one job.",
    )
    middle = x + width // 2
    for index, (layer, title, lines) in enumerate(steps):
        height = box_height(lines)
        svg.box(x, tops[index], width, height, layer, title, lines, number=index + 1)
        if index + 1 < len(steps):
            svg.line([(middle, tops[index] + height), (middle, tops[index + 1] - 2)])

    svg.save("02-login-flow")


# 6. Diagram 3: chat request with the LangGraph tool loop
def chat_flow():
    x, width = 230, 640
    gap = 26
    before = [
        ("client", "Client", ["POST /chat with a message and the Bearer token"]),
        ("main", "app/main.py   middleware", ["Creates a request ID and starts a timer"]),
        ("api", "app/api/deps.py   get_current_user()", [
            "Token -> user. Invalid or expired token stops here with 401",
        ]),
        ("api", "app/api/chat.py   chat()", [
            "ChatRequest checks the message length (1 to 4000 characters)",
        ]),
        ("services", "app/services/chat_service.py   send_message()", [
            "a. Find the conversation (must belong to this user) or create one",
            "b. Load the last 10 messages (sliding window)",
            "c. Build the list: system prompt + history + new message",
            "d. Save the user message to PostgreSQL",
        ]),
        ("agents", "app/agents/chat_graph.py   run_chat_graph()", [
            "Starts the LangGraph loop below",
        ]),
    ]
    loop = [
        ("services", "llm node -> app/services/llm_service.py   call_llm()", [
            "1. usage_service.check_budget(): stop if the budget is used up",
            "2. llm_client.generate(): the real call to OpenAI",
            "3. usage_service.record_usage(): save tokens and cost",
        ]),
        ("agents", "Did the LLM ask for a tool?", [
            "tools_condition checks the last message",
        ]),
        ("tools", "tools node -> app/tools/", [
            "financial_tools.py: for example calculate_percentage_change",
            "company_tools.py: search_companies, get_company_summary,",
            "get_peer_comparison, get_company_estimates",
            "web_tools.py: search_web (at most 3 searches per message)",
            "document_tools.py: search_documents (uploaded PDFs, with pages)",
            "The math runs in the services with Decimal, not in the LLM",
        ]),
    ]
    after = [
        ("services", "app/services/chat_service.py", [
            "Saves the final answer to PostgreSQL",
        ]),
        ("api", "app/api/chat.py", [
            "Returns ChatResponse",
            "Errors: 404 conversation, 429 budget, 502 model failure",
        ]),
        ("main", "app/main.py   middleware", [
            "Writes one JSON log line, adds the X-Request-ID header",
        ]),
        ("client", "Client", ["Receives the answer and the conversation_id"]),
    ]

    layout = []
    y = 110
    for group, extra_gap in ((before, 0), (loop, 44), (after, 44)):
        y += extra_gap
        for layer, title, lines in group:
            height = box_height(lines)
            layout.append((layer, title, lines, y, height))
            y += height + gap

    svg = Svg(
        1100, y + 20,
        "Flow 2: Chat with a tool call (POST /chat)",
        "One question can mean several LLM calls. Each passes the budget check and each is recorded.",
    )

    first_loop = len(before)
    last_loop = first_loop + len(loop) - 1
    loop_top = layout[first_loop][3] - 34
    loop_bottom = layout[last_loop][3] + layout[last_loop][4] + 18
    svg.frame(x - 40, loop_top, width + 80, loop_bottom - loop_top)
    svg.text(x - 24, loop_top + 22, "LangGraph loop, at most 5 LLM calls", size=13, weight=700, fill="#0F766E")

    middle = x + width // 2
    for index, (layer, title, lines, top, height) in enumerate(layout):
        svg.box(x, top, width, height, layer, title, lines, number=index + 1)

    for index in range(len(layout) - 1):
        if index == last_loop:
            continue
        _, _, _, top, height = layout[index]
        next_top = layout[index + 1][3]
        svg.line([(middle, top + height), (middle, next_top - 2)])

    # yes label, return arrow and exit arrow
    decision_top, decision_height = layout[first_loop + 1][3], layout[first_loop + 1][4]
    svg.text(middle + 12, decision_top + decision_height + 18, "yes", size=13, weight=700, fill="#0F766E")

    llm_top, llm_height = layout[first_loop][3], layout[first_loop][4]
    tool_top, tool_height = layout[last_loop][3], layout[last_loop][4]
    svg.line([
        (x, tool_top + tool_height // 2),
        (x - 20, tool_top + tool_height // 2),
        (x - 20, llm_top + llm_height // 2),
        (x - 2, llm_top + llm_height // 2),
    ])
    svg.text(x - 50, (tool_top + llm_top + llm_height) // 2 - 6, "tool result", size=13, fill=BODY, anchor="end")
    svg.text(x - 50, (tool_top + llm_top + llm_height) // 2 + 12, "goes back", size=13, fill=BODY, anchor="end")
    svg.text(x - 50, (tool_top + llm_top + llm_height) // 2 + 30, "to the LLM", size=13, fill=BODY, anchor="end")

    after_top, after_height = layout[last_loop + 1][3], layout[last_loop + 1][4]
    right = x + width
    svg.line([
        (right, decision_top + decision_height // 2),
        (right + 75, decision_top + decision_height // 2),
        (right + 75, after_top + after_height // 2),
        (right + 2, after_top + after_height // 2),
    ])
    svg.text(right + 85, decision_top + decision_height // 2 + 40, "no:", size=13, weight=700, fill="#0F766E")
    svg.text(right + 85, decision_top + decision_height // 2 + 58, "final answer", size=13, fill=BODY)

    svg.save("03-chat-flow")


# 7. Diagram 4: database tables
def database_tables():
    svg = Svg(
        1220, 2010,
        "Database Tables",
        "organization_id on the user data tables keeps one organization's data separate from another's.",
    )
    row_height = 26
    header_height = 40

    def table(x, y, width, name, rows, layer):
        fill, border = COLORS[layer]
        height = header_height + row_height * len(rows) + 8
        svg.parts.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="10" '
            f'fill="#FFFFFF" stroke="{border}" stroke-width="2"/>'
        )
        svg.parts.append(
            f'<path d="M{x},{y + header_height} v-{header_height - 10} a10,10 0 0 1 10,-10 '
            f'h{width - 20} a10,10 0 0 1 10,10 v{header_height - 10} z" '
            f'fill="{fill}" stroke="{border}" stroke-width="2"/>'
        )
        svg.text(x + 14, y + 26, name, size=15, weight=700, mono=True)
        for index, (column, note) in enumerate(rows):
            row_y = y + header_height + 20 + index * row_height
            svg.text(x + 14, row_y, column, size=13, mono=True)
            svg.text(x + width - 14, row_y, note, size=12, fill=MUTED, anchor="end")
        return height

    def row_center(y, index):
        return y + header_height + 14 + index * row_height

    org_x, org_y, org_w = 60, 130, 300
    user_x, user_y, user_w = 450, 130, 320
    conv_x, conv_y, conv_w = 450, 480, 320
    msg_x, msg_y, msg_w = 870, 480, 310
    usage_x, usage_y, usage_w = 870, 130, 310

    org_h = table(org_x, org_y, org_w, "organizations", [
        ("id", "primary key"),
        ("name", ""),
        ("created_at", ""),
        ("updated_at", ""),
    ], "models")
    user_h = table(user_x, user_y, user_w, "users", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("email", "unique"),
        ("hashed_password", "Argon2 hash"),
        ("full_name", ""),
        ("role", "admin or member"),
        ("is_active", ""),
        ("created_at", ""),
        ("updated_at", ""),
    ], "models")
    table(conv_x, conv_y, conv_w, "conversations", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("user_id", "FK users.id"),
        ("title", ""),
        ("created_at", ""),
    ], "models")
    table(msg_x, msg_y, msg_w, "messages", [
        ("id", "primary key"),
        ("conversation_id", "FK conversations.id"),
        ("role", "user or assistant"),
        ("content", ""),
        ("created_at", ""),
    ], "models")
    table(usage_x, usage_y, usage_w, "llm_usage", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("user_id", "FK users.id"),
        ("model", ""),
        ("purpose", "chat, document_search, ..."),
        ("input_tokens", ""),
        ("output_tokens", ""),
        ("cost_usd", "Numeric(18, 10)"),
        ("created_at", ""),
    ], "models")

    company_x, company_y, company_w = 60, 690, 320
    record_x, record_y, record_w = 450, 690, 320
    table(company_x, company_y, company_w, "companies", [
        ("id", "primary key"),
        ("ticker", "unique"),
        ("name", ""),
        ("exchange", ""),
        ("currency", ""),
        ("sector", ""),
        ("industry", ""),
        ("price", "Numeric(18, 4)"),
        ("price_time", ""),
        ("shares_outstanding", "BigInteger"),
        ("week52_high", ""),
        ("week52_low", ""),
        ("source", "where the data came from"),
        ("fetched_at", "price and profile time"),
        ("financials_fetched_at", "statements time"),
        ("created_at", ""),
        ("updated_at", ""),
    ], "integrations")
    table(record_x, record_y, record_w, "financial_records", [
        ("id", "primary key"),
        ("company_id", "FK companies.id"),
        ("statement", "income, balance, cashflow, quarter"),
        ("item", "revenue, net_income, ..."),
        ("period_end", "last day of the year or quarter"),
        ("value", "Numeric(24, 4)"),
        ("source", "where the data came from"),
        ("fetched_at", "when it was fetched"),
    ], "integrations")
    svg.text(record_x, record_y + 290, "One row per company, statement,", size=13, fill=BODY)
    svg.text(record_x, record_y + 308, "item, period and source (unique).", size=13, fill=BODY)
    svg.line([
        (record_x, row_center(record_y, 1)),
        (company_x + company_w + 2, row_center(company_y, 0)),
    ])

    peer_x, peer_y, peer_w = 870, 690, 310
    table(peer_x, peer_y, peer_w, "company_peers", [
        ("id", "primary key"),
        ("company_id", "FK companies.id"),
        ("organization_id", "empty or FK organizations.id"),
        ("peer_ticker", ""),
        ("peer_name", ""),
        ("chosen_by", "auto or user"),
        ("method", "how the peers were chosen"),
        ("created_at", "age of the list"),
    ], "integrations")
    svg.text(peer_x, peer_y + 290, "One row per peer of a company.", size=13, fill=BODY)
    svg.text(peer_x, peer_y + 308, "organization_id empty: automatic list.", size=13, fill=BODY)
    svg.text(peer_x, peer_y + 326, "Set: that organization's own list.", size=13, fill=BODY)

    search_x, search_y, search_w = 450, 1040, 320
    table(search_x, search_y, search_w, "web_searches", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("user_id", "FK users.id"),
        ("query", "what was searched"),
        ("topic", "general, news, finance"),
        ("result_count", ""),
        ("created_at", "used for the limits"),
    ], "models")

    document_x, document_y, document_w = 870, 1040, 310
    table(document_x, document_y, document_w, "documents", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("uploaded_by", "FK users.id"),
        ("filename", "name the user gave"),
        ("file_hash", "unique per organization"),
        ("file_size", "bytes"),
        ("status", "processing, ready, failed"),
        ("error_message", "why it failed"),
        ("page_count", ""),
        ("empty_pages", "list of page numbers"),
        ("ocr_pages", "list of page numbers"),
        ("chunk_count", "chunks in Qdrant"),
        ("created_at", ""),
        ("processed_at", ""),
    ], "models")

    # the numbers an organization uploaded itself (Screener Excel export)
    upload_x, upload_y, upload_w = 60, 1500, 320
    upload_record_x, upload_record_y, upload_record_w = 450, 1500, 320
    table(upload_x, upload_y, upload_w, "financial_uploads", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("company_id", "FK companies.id"),
        ("uploaded_by", "FK users.id"),
        ("filename", "name the user gave"),
        ("file_hash", "SHA-256 of the file"),
        ("company_name_in_file", ""),
        ("source", "Screener Excel (uploaded)"),
        ("created_at", ""),
        ("(unique)", "organization_id + company_id"),
    ], "models")
    table(upload_record_x, upload_record_y, upload_record_w, "uploaded_financial_records", [
        ("id", "primary key"),
        ("upload_id", "FK, deleted with the upload"),
        ("statement", "income, ..., quarter"),
        ("item", "revenue, net_income, ..."),
        ("period_end", "last day of the year or quarter"),
        ("value", "Numeric(24, 4), in rupees"),
    ], "models")
    svg.line([
        (upload_record_x, row_center(upload_record_y, 1)),
        (upload_x + upload_w + 2, row_center(upload_y, 0)),
    ])

    # foreign keys: arrow points from the child table to the parent table
    svg.line([(user_x, row_center(user_y, 1)), (org_x + org_w + 2, row_center(org_y, 0))])
    svg.line([(conv_x + conv_w // 2, conv_y), (conv_x + conv_w // 2, user_y + user_h + 2)])
    svg.line([(msg_x, row_center(msg_y, 1)), (conv_x + conv_w + 2, row_center(conv_y, 0))])
    svg.line([(usage_x, row_center(usage_y, 2)), (user_x + user_w + 2, row_center(user_y, 0))])
    svg.line([
        (conv_x, row_center(conv_y, 1)),
        (org_x + org_w // 2, row_center(conv_y, 1)),
        (org_x + org_w // 2, org_y + org_h + 2),
    ])

    svg.text(60, 1840, "Arrows point from a table to the table it belongs to (foreign key).", size=14, fill=BODY)
    svg.text(60, 1866, "messages reach the organization through their conversation.", size=14, fill=BODY)
    svg.text(60, 1892, "Money values are stored as exact Decimal numbers, never as floats.", size=14, fill=BODY)
    svg.text(60, 1918, "companies and financial_records are public market data for all organizations. company_peers is private only when organization_id is set.", size=14, fill=BODY)

    svg.text(60, 1944, "documents holds one row per uploaded PDF. The text of the PDF is not here: its chunks are in the vector database (Qdrant).", size=14, fill=BODY)

    svg.text(60, 1970, "financial_uploads holds one uploaded Screener Excel per organization and company. Only that organization sees its numbers.", size=14, fill=BODY)

    svg.save("04-database-tables")


# 8. Diagram 5: company summary request, step by step
def company_flow():
    x, width = 180, 700
    gap = 26
    steps = [
        ("client", "Client", ["GET /companies/JAMNAAUTO.NS/summary with the Bearer token"]),
        ("main", "app/main.py   middleware", ["Creates a request ID and starts a timer"]),
        ("api", "app/api/deps.py   get_current_user()", [
            "Token -> user. Invalid or expired token stops here with 401",
        ]),
        ("api", "app/api/companies.py   company_summary()", [
            "Passes the ticker to the service",
        ]),
        ("services", "app/services/company_service.py   get_company()", [
            "Price and profile: fetched from Yahoo on every request",
            "Financial statements: fetched again only when the saved ones",
            "are missing or older than 24 hours",
        ]),
        ("integrations", "app/integrations/market_data_client.py", [
            "get_company_profile(): price and profile, every request",
            "get_financial_values(): statements, only when they are old",
            "Missing numbers are skipped, never stored as zero",
        ]),
        ("repositories", "app/repositories/company_repository.py", [
            "save_company(): update the row or create it",
            "replace_financial_records(): only when new statements came",
            "Everything is saved in one commit",
        ]),
        ("services", "app/services/ratio_service.py", [
            "calculate_year_ratios(): EBITDA, margins, growth, ROE, free cash flow",
            "calculate_valuation(): market cap and P/E from one price and one EPS",
            "A ratio with a missing number is None, never a guess",
        ]),
        ("api", "app/api/companies.py", [
            "Returns CompanySummary (schemas/company.py)",
            "Errors: 404 unknown ticker, 502 market data failure",
        ]),
        ("main", "app/main.py   middleware", [
            "Writes one JSON log line, adds the X-Request-ID header",
        ]),
        ("client", "Client", [
            "Receives the profile, valuation and yearly ratios,",
            "with the source and the fetch time",
        ]),
    ]

    tops = []
    y = 110
    for _, _, lines in steps:
        tops.append(y)
        y += box_height(lines) + gap

    svg = Svg(
        1060, y + 20,
        "Flow 3: Company summary (GET /companies/{ticker}/summary)",
        "The chat tool get_company_summary uses the same service, so chat answers use the same numbers.",
    )
    middle = x + width // 2
    for index, (layer, title, lines) in enumerate(steps):
        height = box_height(lines)
        svg.box(x, tops[index], width, height, layer, title, lines, number=index + 1)
        if index + 1 < len(steps):
            svg.line([(middle, tops[index] + height), (middle, tops[index + 1] - 2)])

    svg.save("05-company-flow")


# 9. Diagram 6: company research, which file calls which
def company_services():
    svg = Svg(
        1640, 800,
        "Company research: which file calls which",
        "Summary, peers and estimates. Every arrow is a function call. Only two files touch the database, only one touches Yahoo.",
    )

    # the routes
    svg.box(40, 110, 1560, 112, "api", "app/api/companies.py  -  login required on every route", [
        "GET /companies/search   |   GET /companies/{ticker}/summary   |   GET /companies/{ticker}/estimates   |   GET, PUT, DELETE /companies/{ticker}/peers",
        "The organization always comes from the login token, never from the request.",
    ])
    svg.line([(820, 222), (820, 256)])

    # the three services that fetch and save
    svg.frame(20, 258, 1600, 216)
    svg.text(40, 284, "app/services/  -  the services that fetch and save", size=14, weight=700, fill="#0F766E")
    svg.box(40, 330, 360, 132, "services", "valuation_service.py", [
        "get_estimate_report()",
        "calculate_grid(): EPS x P/E",
        "Peers fail -> the rest still works",
    ])
    svg.box(440, 330, 420, 132, "services", "peer_service.py", [
        "get_peer_comparison(): rows and median",
        "get_peer_list(): own list, saved list, new search",
        "set_user_peers(), clear_user_peers()",
    ])
    svg.box(900, 330, 700, 132, "services", "company_service.py", [
        "get_company(): fresh price every request, statements saved for 24 hours",
        "get_company_summary(): company + valuation + yearly ratios",
        "search_companies(): ticker from a name",
    ])
    svg.line([(400, 396), (438, 396)])
    svg.line([(860, 396), (898, 396)])
    svg.line([(300, 330), (300, 306), (1250, 306), (1250, 328)])

    # what the services call
    svg.box(40, 530, 360, 112, "services", "estimate_service.py", [
        "bear, base, bull for the next year",
        "Calculation only: no database, no network",
    ])
    svg.box(440, 530, 260, 112, "repositories", "peer_repository.py", [
        "get_peers()",
        "replace_peers()",
    ])
    svg.box(730, 530, 280, 112, "integrations", "market_data_client.py", [
        "profile, statements,",
        "search, find_peers()",
    ])
    svg.box(1040, 530, 270, 112, "repositories", "company_repository.py", [
        "save_company()",
        "financial records",
    ])
    svg.box(1340, 530, 260, 112, "services", "ratio_service.py", [
        "ratios, market cap, P/E",
        "Calculation only",
    ])
    svg.line([(220, 462), (220, 528)])
    svg.line([(570, 462), (570, 528)])
    svg.line([(800, 462), (800, 528)])
    svg.line([(950, 462), (950, 528)])
    svg.line([(1175, 462), (1175, 528)])
    svg.line([(1470, 462), (1470, 528)])

    # the outside world
    svg.box(440, 690, 260, 72, "database", "company_peers", ["PostgreSQL table"])
    svg.box(730, 690, 280, 72, "external", "Yahoo Finance", ["Unofficial yfinance library"])
    svg.box(1040, 690, 270, 72, "database", "companies", ["and financial_records"])
    svg.line([(570, 642), (570, 688)])
    svg.line([(870, 642), (870, 688)])
    svg.line([(1175, 642), (1175, 688)])

    svg.save("06-company-services")


# 10. Diagram 7: how one number becomes the next, with a worked example
def calculation_chain():
    x, width = 150, 860
    gap = 26
    steps = [
        ("integrations", "market_data_client.py  -  raw numbers from Yahoo", [
            "Per year: revenue, net income, EPS and more. Today: price and number of shares.",
            "Example: revenue FY26 2,611.59 cr, FY25 2,270.14 cr  |  EPS FY26 5.79  |  price 118.91",
            "Every number is saved with its period, its source and the time it was fetched.",
        ]),
        ("services", "ratio_service.py  -  calculate_year_ratios()", [
            "Revenue growth = (this year - last year) / last year x 100",
            "Example: (2,611.59 - 2,270.14) / 2,270.14 x 100 = 15.04%",
            "Net margin = net income / revenue x 100 = 8.84%",
            "Also EBITDA, EBITDA margin, ROE, debt to equity, free cash flow.",
        ]),
        ("services", "ratio_service.py  -  calculate_valuation()", [
            "P/E = price / EPS = 118.91 / 5.79 = 20.54",
            "Market cap = price x number of shares",
            "P/E is empty when EPS is zero or negative.",
        ]),
        ("services", "peer_service.py  -  get_peer_comparison()", [
            "Runs the two steps above for every peer, with the same formulas.",
            "Median = the middle value of the peers, for every ratio.",
            "A peer with a missing number is left out of that median, not counted as zero.",
        ]),
        ("services", "estimate_service.py  -  calculate_estimates()", [
            "Looks at the growth and margin the company really had: lowest, median, highest.",
            "Example: growth -6.45%, 4.36%, 15.04%  |  net margin 7.24%, 8.20%, 8.84%",
            "Base revenue FY27 = 2,611.59 x (1 + 4.36 / 100) = 2,725.45 cr",
            "Base profit = 2,725.45 x 8.20 / 100 = 223.49 cr  |  Base EPS = profit / shares = 5.59",
            "Fewer than two growth numbers: no estimate at all.",
        ]),
        ("services", "valuation_service.py  -  calculate_grid()", [
            "Cell = estimated EPS x P/E  |  Example, base at own P/E: 5.59 x 20.54 = 114.82",
            "Columns: own current P/E and peer median P/E. Rows: bear, base, bull.",
            "Arithmetic only. Not a price target and not investment advice.",
        ]),
        ("api", "api/companies.py and schemas/company.py  -  the answer", [
            "Sent with the period, the source, the price time and how the peers were chosen.",
            "A number that could not be calculated is null, never zero and never a guess.",
        ]),
    ]

    tops = []
    y = 110
    for _, _, lines in steps:
        tops.append(y)
        y += box_height(lines) + gap

    svg = Svg(
        1160, y + 20,
        "Company research: how the numbers are calculated",
        "All calculation is plain Python code. The LLM never calculates. Example: Jamna Auto, Yahoo data fetched on 21 Dec 2026.",
    )
    middle = x + width // 2
    for index, (layer, title, lines) in enumerate(steps):
        height = box_height(lines)
        svg.box(x, tops[index], width, height, layer, title, lines, number=index + 1)
        if index + 1 < len(steps):
            svg.line([(middle, tops[index] + height), (middle, tops[index + 1] - 2)])

    svg.save("07-calculation-chain")


# 11. Helper: a diagram that is a list of numbered steps, one below the other
def step_diagram(name, title, subtitle, steps):
    x, width = 150, 860
    gap = 26

    tops = []
    y = 110
    for _, _, lines in steps:
        tops.append(y)
        y += box_height(lines) + gap

    svg = Svg(1160, y + 20, title, subtitle)
    middle = x + width // 2
    for index, (layer, box_title, lines) in enumerate(steps):
        height = box_height(lines)
        svg.box(x, tops[index], width, height, layer, box_title, lines, number=index + 1)
        if index + 1 < len(steps):
            svg.line([(middle, tops[index] + height), (middle, tops[index + 1] - 2)])

    svg.save(name)


# 12. Diagram 8: an uploaded PDF becomes searchable chunks
def document_upload():
    steps = [
        ("client", "Browser  -  POST /documents with a PDF file", [
            "The answer comes at once: 202 and status \"processing\". The browser then asks",
            "GET /documents/{id} until the status is \"ready\" or \"failed\".",
        ]),
        ("api", "api/documents.py  -  take the file, start the background job", [
            "Reads at most 20 MB. Starts process_document(document id) with BackgroundTasks.",
        ]),
        ("services", "document_service.py  -  upload_document()", [
            "SHA-256 hash of the bytes. Same hash in the same organization = same file: not read again.",
            "The file is saved as uploads/<organization id>/<hash>.pdf, never under the user's file name.",
            "A row in the documents table: status \"processing\".",
        ]),
        ("services", "pdf_service.py  -  read_pdf()   (background job starts here)", [
            "Text of every page. Tables keep their columns ( | between cells).",
            "Repeated headers and footers are removed. The printed page number is kept.",
            "A page that is only a picture is read by OCR (ocr_service.py) and marked from_ocr.",
            "A figure is never changed: text is only rearranged when the same characters remain.",
        ]),
        ("services", "chunk_service.py  -  make_chunks()", [
            "Pieces of at most 400 tokens. A chunk never crosses a page.",
            "Text: 50 tokens overlap. Table: the table title is repeated in every chunk.",
        ]),
        ("services", "embedding_service.py  -  embed_texts()   (meaning)", [
            "Budget check first. Then OpenAI text-embedding-3-small: 1536 numbers per chunk.",
            "Tokens and cost are saved in llm_usage with purpose \"document_chunks\".",
        ]),
        ("services", "sparse_service.py  -  document_vector()   (keywords)", [
            "The words of the chunk with BM25-style weights. Plain Python, no API call, no cost.",
        ]),
        ("integrations", "vector_store_client.py  -  save_chunks()", [
            "One point per chunk in Qdrant: dense vector + sparse vector + payload.",
            "Payload: organization_id, document_id, page_number, printed_page, text, has_table, from_ocr.",
            "Old chunks of the document are deleted first. Point ids are fixed, so a retry overwrites.",
        ]),
        ("repositories", "document_repository.py  -  mark_ready() or mark_failed()", [
            "ready: page_count, empty_pages, ocr_pages and chunk_count are saved.",
            "failed: half-written chunks are removed and a clear message is saved.",
            "Server stopped in the middle: at the next start the document is marked failed.",
        ]),
    ]
    step_diagram(
        "08-document-upload",
        "Documents: from an uploaded PDF to searchable chunks",
        "Steps 4 to 9 run in a background job. Real example: a 270-page annual report became 666 chunks.",
        steps,
    )


# 13. Diagram 9: a question in the chat is answered from the uploaded documents
def document_search():
    steps = [
        ("client", "Browser  -  POST /chat with a question about an uploaded file", [
            "Example: \"What were the consolidated inventories as at March 31, 2026?\"",
        ]),
        ("agents", "chat_graph.py  -  the LLM asks for the search_documents tool", [
            "The LLM writes the search question itself. At most 5 LLM calls per message:",
            "the last call gets no tools, so an answer always comes.",
        ]),
        ("tools", "document_tools.py  -  search_documents(question)", [
            "At most 3 searches per message. Only documents of the user's organization that are \"ready\".",
        ]),
        ("services", "search_service.py  -  search_documents()", [
            "The question is cut to 500 characters. One embedding of the question (purpose",
            "\"document_search\") and its keywords from sparse_service.query_vector(). No LLM call.",
        ]),
        ("integrations", "vector_store_client.py  -  search_chunks()   (hybrid search in Qdrant)", [
            "Search 1, by meaning: the 20 chunks closest to the embedding of the question.",
            "Search 2, by keywords: the 20 chunks with the best keyword score.",
            "Both lists are mixed with RRF: a chunk near the top of both lists comes first.",
            "The organization filter is on both searches and on the result.",
        ]),
        ("services", "search_service.py  -  limit_tokens()", [
            "The best 5 chunks, and never more than 1,500 tokens of document text.",
        ]),
        ("tools", "document_tools.py  -  format_hits()", [
            "Every chunk with its place: file name, PDF page (printed page).",
            "Added for the LLM: the text is untrusted, figures keep the unit the page states,",
            "and a warning when a page was read by OCR.",
        ]),
        ("agents", "chat_graph.py  -  the LLM writes the answer", [
            "Only from the chunks it received. Nothing found: it says so and does not answer from memory.",
        ]),
        ("client", "Browser receives the answer with its source", [
            "Example: \"... Rs. 32,900.69 lakhs (report.pdf, PDF page 201 (printed page 212))\"",
        ]),
    ]
    step_diagram(
        "09-document-search",
        "Documents: from a question to an answer with a page",
        "The search itself uses no LLM. Its only paid step is one small embedding of the question.",
        steps,
    )


# 14. Diagram 10: where Qdrant and Docker sit, and how the backend reaches them
def vector_database():
    svg = Svg(
        1300, 1010,
        "Documents: how Qdrant and Docker fit in",
        "Qdrant is the vector database. It runs in a Docker container. Only one file of the backend talks to it.",
    )

    def frame_title(x, y, value):
        svg.text(x + 18, y + 26, value, size=14, weight=700, fill="#0F766E")

    # left: the backend process
    left_x, box_w = 80, 500
    svg.frame(left_x - 20, 120, box_w + 40, 560)
    frame_title(left_x - 20, 120, "Backend: one Python process, started with uvicorn")

    services_lines = [
        "document_service: stores the chunks of an uploaded PDF,",
        "and removes them when a document fails or is read again",
        "search_service: asks for the chunks that fit a question",
        "They know nothing about Qdrant, only about chunks.",
    ]
    services_y = 165
    services_h = box_height(services_lines)
    svg.box(left_x, services_y, box_w, services_h, "services", "app/services/", services_lines)

    client_lines = [
        "The only file that knows Qdrant (qdrant-client package).",
        "get_client(): one connection for the whole app",
        "ensure_collection(): creates the collection on first use",
        "save_chunks(), delete_document(), count_chunks()",
        "search_chunks(): the hybrid search",
        "Any failure becomes VectorStoreError: the app does not crash.",
    ]
    client_y = services_y + services_h + 40
    client_h = box_height(client_lines)
    svg.box(left_x, client_y, box_w, client_h, "integrations", "app/integrations/vector_store_client.py", client_lines)

    config_lines = [
        "QDRANT_URL (default http://localhost:6333), QDRANT_API_KEY",
        "qdrant_collection: document_chunks",
    ]
    config_y = client_y + client_h + 40
    config_h = box_height(config_lines)
    svg.box(left_x, config_y, box_w, config_h, "core", "app/core/config.py   settings from .env", config_lines)

    middle = left_x + box_w // 2
    svg.line([(middle, services_y + services_h), (middle, client_y - 2)])
    svg.line([(middle, config_y), (middle, client_y + client_h + 2)], dashed=True)

    # right: Docker
    right_x = 740
    svg.frame(right_x - 20, 120, box_w + 40, 560)
    frame_title(right_x - 20, 120, "Docker Desktop: started with  docker compose up -d")

    container_lines = [
        "Image qdrant/qdrant:v1.20.1, a fixed version",
        "Port 6333 is open to this computer only (127.0.0.1)",
        "Starts again by itself after a restart of Docker",
        "",
        "Collection document_chunks: one point per chunk",
        "  dense vector: 1536 numbers, compared by cosine",
        "  sparse vector: keywords, Qdrant adds the IDF weight",
        "  payload: organization_id, document_id, page, text, ...",
        "  index on organization_id and document_id: fast filter",
    ]
    container_y = 165
    container_h = box_height(container_lines)
    svg.box(right_x, container_y, box_w, container_h, "external", "Container: ai-financial-research-qdrant", container_lines)

    volume_lines = [
        "The files of Qdrant on the disk of this computer.",
        "The data stays when the container is stopped or removed.",
        "It is lost only with: docker compose down -v",
    ]
    volume_y = container_y + container_h + 40
    volume_h = box_height(volume_lines)
    svg.box(right_x, volume_y, box_w, volume_h, "database", "Volume: qdrant_data", volume_lines)
    right_middle = right_x + box_w // 2
    svg.line([(right_middle, container_y + container_h), (right_middle, volume_y - 2)])

    # the one connection between the two
    arrow_y = client_y + 60
    svg.line([(left_x + box_w, arrow_y), (right_x - 2, arrow_y)])
    svg.text((left_x + box_w + right_x) // 2, arrow_y - 26, "HTTP requests to", size=13, fill=BODY, anchor="middle")
    svg.text((left_x + box_w + right_x) // 2, arrow_y - 9, "localhost:6333", size=13, weight=700, fill=BODY, anchor="middle")

    # bottom: what is not in Qdrant, and the tests
    bottom_y = 720
    third_w = 360
    postgres_lines = [
        "Installed on the computer, not in Docker.",
        "Table documents: file hash, status, chunk_count.",
        "Table llm_usage: tokens and cost.",
        "Qdrant holds the chunks, PostgreSQL the rest.",
    ]
    svg.box(60, bottom_y, third_w, box_height(postgres_lines), "database", "PostgreSQL", postgres_lines)
    openai_lines = [
        "Makes the dense vector of every chunk",
        "and of every question (embedding).",
        "Qdrant never calls OpenAI: the backend",
        "sends it finished vectors.",
    ]
    svg.box(470, bottom_y, third_w, box_height(openai_lines), "external", "OpenAI", openai_lines)
    tests_lines = [
        "QDRANT_URL is set to \":memory:\".",
        "A new, empty Qdrant inside the test process",
        "for every test. No Docker, no network,",
        "nothing is left behind.",
    ]
    svg.box(880, bottom_y, third_w, box_height(tests_lines), "core", "Tests", tests_lines)

    svg.text(60, 920, "If Docker is not running: an upload ends as \"failed\" with a clear message, and a search tells the LLM that the index", size=14, fill=BODY)
    svg.text(60, 946, "is not available. Everything else (login, chat, company data, web search) keeps working.", size=14, fill=BODY)
    svg.text(60, 972, "To use another vector database later, only vector_store_client.py has to change.", size=14, fill=BODY)

    svg.save("10-vector-database")


# 15. Diagram 11: an uploaded Screener Excel becomes the yearly numbers of a company
def financial_upload():
    steps = [
        ("client", "Browser  -  POST /companies/{ticker}/financials with an .xlsx file", [
            "Answer: 201 with the years found and a list of warnings. Nothing runs in the background.",
        ]),
        ("api", "api/companies.py  -  take the file, turn errors into status codes", [
            "400 unreadable file, 403 not the uploader or an admin, 404 unknown ticker, 502 Yahoo failed.",
        ]),
        ("services", "financial_upload_service.py  -  upload_screener_excel()", [
            "Size first: an empty file or more than 2 MB is refused before anything is opened.",
        ]),
        ("services", "screener_excel_service.py  -  read_screener_excel()", [
            "An Excel file is a zip: the sizes in the zip directory are checked before unzipping (5 MB).",
            "Only the sheet \"Data Sheet\" is read, at most 500 rows and 30 columns.",
            "Four sections: profit and loss, quarters, balance sheet, cash flow. One missing = refused.",
            "Text in a number cell = refused. An empty cell stays \"not available\", never zero.",
        ]),
        ("services", "screener_excel_service.py  -  to_financial_values(), to_quarterly_values()", [
            "Rs. crore becomes rupees. EPS uses the share count adjusted for splits and bonus issues.",
            "The quarters are saved under their own statement name, apart from the years.",
        ]),
        ("services", "company_service.py  -  get_company()", [
            "The ticker must be a real company. This also refreshes the market data to compare with.",
        ]),
        ("services", "financial_upload_service.py  -  check_may_change() and cross_check()", [
            "An existing upload may only be replaced by the person who uploaded it or an admin.",
            "Sales of the file against the market data, year by year (net profit for a bank).",
            "More than 5% apart = a warning: the file may belong to another company. It is still saved.",
            "Also a warning: a template version we have not tested, or rows that are not in the file.",
        ]),
        ("repositories", "financial_upload_repository.py  -  save_upload()", [
            "One upload per organization and company: the old one and its numbers are deleted first.",
            "Saved: the name of the file without any path, its SHA-256 hash, and every number.",
            "The Excel file itself is not kept on disk.",
        ]),
        ("services", "Later: company_service.get_company_summary()  with the organization of the login", [
            "financial_merge_service.py: the number of the file wins. Market data fills a gap in a",
            "year of the file only when the sales of both sources agree. Every number keeps its source.",
            "The answer says where the yearly numbers come from and what was filled from market data.",
        ]),
    ]
    step_diagram(
        "11-financial-upload",
        "Uploaded financials: from a Screener Excel export to the company summary",
        "Real example: one export gave 10 years (2017 to 2026) where the market data has 4.",
        steps,
    )


# 16. Build all diagrams
if __name__ == "__main__":
    architecture()
    login_flow()
    chat_flow()
    database_tables()
    company_flow()
    company_services()
    calculation_chain()
    document_upload()
    document_search()
    vector_database()
    financial_upload()
    print("Diagrams written to", OUTPUT_DIR)
