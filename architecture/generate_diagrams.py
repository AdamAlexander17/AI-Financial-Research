# Generates the architecture diagrams as PNG images.
# Run from the project root:  python architecture/generate_diagrams.py
# It only uses the Python standard library, plus Microsoft Edge or Google Chrome
# (already installed on most machines) to turn each drawing into a PNG.

# 1. Imports
import html
import subprocess
import tempfile
import textwrap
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
# arrows and the light panel behind a flow
LINE = "#3B8FD9"
PANEL = "#EEF6FD"
PANEL_BORDER = "#C9E0F5"

# 2b. Icons. Each icon is a list of SVG shapes drawn in a 24 x 24 box with a
#     round white line, in the style of a simple line icon.
ICONS = {
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/>',
    "chat": '<path d="M4 5h16v11H10l-6 4z"/><path d="M8 9h8M8 12.5h5"/>',
    "door": '<path d="M3 12h12M11 7l5 5-5 5M20 4v16"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="7"/>'
            '<path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/>',
    "document": '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5M10 13h6M10 17h6"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>',
    "docsearch": '<path d="M12 21H5V3h8l4 4v4"/><path d="M13 3v4h4M8 11h4M8 15h2"/>'
                 '<circle cx="16" cy="16" r="3.2"/><path d="M18.4 18.4L21.5 21.5"/>',
    "database": '<ellipse cx="12" cy="6" rx="7" ry="3"/>'
                '<path d="M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"/>',
    "chip": '<rect x="7" y="7" width="10" height="10" rx="2"/><rect x="10.3" y="10.3" width="3.4" height="3.4"/>'
            '<path d="M10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4"/>',
    "calculator": '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7.5h8"/>'
                  '<path d="M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16h.01M12 16h.01M15.5 16h.01"/>',
    "table": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18M3 14.5h18M9 5v14M15 5v14"/>',
    "cloud": '<path d="M7 18a4 4 0 0 1-.6-7.9A6 6 0 0 1 18 9.6a4.2 4.2 0 0 1-.6 8.4z"/>',
    "shield": '<path d="M12 3l7 3v5c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6z"/><path d="M9 12l2.2 2.2L15.5 10"/>',
    "pieces": '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/>'
              '<rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>',
    "vector": '<path d="M6 17L12 7l6 8z"/><circle cx="6" cy="17" r="2"/><circle cx="12" cy="7" r="2"/><circle cx="18" cy="15" r="2"/>',
    "hash": '<path d="M9 4L7 20M17 4l-2 16M4 9h17M3 15h17"/>',
    "merge": '<path d="M6 4v4a6 6 0 0 0 6 6 6 6 0 0 0 6-6V4M12 14v7"/>',
    "chart": '<path d="M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6"/>',
    "trend": '<path d="M3 17l6-6 4 4 8-8M15 7h6v6"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.8 2.8L16 9.5"/>',
    "people": '<circle cx="9" cy="8" r="3"/><path d="M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5"/>'
              '<circle cx="17" cy="9" r="2.5"/><path d="M16.5 14.6c2.6.3 4.5 2.3 4.5 5.4"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    "log": '<path d="M5 4h14v16H5z"/><path d="M8 8h8M8 12h8M8 16h5"/>',
    "sliders": '<path d="M5 4v16M12 4v16M19 4v16"/><circle cx="5" cy="9" r="2"/><circle cx="12" cy="15" r="2"/><circle cx="19" cy="8" r="2"/>',
}


# 2c. Which icon a box gets when none is named: first by a word in its title,
#     then by its layer.
ICON_BY_WORD = [
    ("OpenAI", "chip"), ("llm", "chip"), ("LLM", "chip"), ("chat_graph", "chip"),
    ("Yahoo", "chart"), ("market_data", "cloud"),
    ("Tests", "check"), ("Container", "pieces"), ("Volume", "database"),
    ("PostgreSQL", "database"), ("Qdrant", "database"), ("vector_store", "database"),
    ("ratio_service", "calculator"), ("estimate_service", "trend"), ("valuation_service", "table"),
    ("peer_service", "people"), ("company_service", "chart"),
    ("security", "lock"), ("deps.py", "lock"), ("config", "sliders"),
    ("Client", "user"), ("middleware", "log"),
    ("growth", "trend"), ("margin", "calculator"), ("EPS", "calculator"), ("P/E", "chart"), ("grid", "table"),
]
ICON_BY_LAYER = {
    "client": "user", "main": "gear", "api": "door", "schemas": "document",
    "services": "gear", "repositories": "database", "models": "table", "database": "database",
    "agents": "chip", "tools": "sliders", "integrations": "cloud", "external": "cloud", "core": "lock",
}


def icon_for(layer, title):
    for word, icon in ICON_BY_WORD:
        if word in title:
            return icon
    return ICON_BY_LAYER[layer]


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

    def box(self, x, y, width, height, layer, title, lines=(), number=None, icon=None):
        fill, border = COLORS[layer]
        # a white card with a soft shadow and a coloured stripe on the left
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="10" '
            f'fill="{border}" filter="url(#shadow)"/>'
        )
        self.parts.append(
            f'<rect x="{x + 7}" y="{y + 1.5}" width="{width - 8.5}" height="{height - 3}" rx="8.5" '
            f'fill="#FFFFFF"/>'
        )
        self.parts.append(
            f'<rect x="{x + 7}" y="{y + 1.5}" width="{width - 8.5}" height="{height - 3}" rx="8.5" '
            f'fill="{fill}" fill-opacity="0.35"/>'
        )
        text_x = x + 22
        if number is not None:
            self.parts.append(
                f'<circle cx="{x + 34}" cy="{y + 27}" r="14" fill="{border}"/>'
            )
            self.text(x + 34, y + 32, str(number), size=14, weight=700, fill="#FFFFFF", anchor="middle")
            text_x = x + 58
        self.text(text_x, y + 32, title, size=15, weight=700, mono=True)
        for index, line in enumerate(lines):
            self.text(text_x, y + 56 + index * 20, line, size=13.5, fill=BODY)

        # a small icon in a corner: top right when the title leaves room for it,
        # else bottom right, else none (an icon never covers text)
        if icon is None:
            icon = icon_for(layer, title)
        tile_size = 32
        title_end = text_x - x + len(title) * 9.1
        last_line_end = text_x - x + (len(lines[-1]) * 6.4 if lines else 0)
        if title_end < width - tile_size - 22:
            self.tile(x + width - tile_size - 12, y + 12, tile_size, layer, icon)
        elif lines and last_line_end < width - tile_size - 22 and height >= 92:
            self.tile(x + width - tile_size - 12, y + height - tile_size - 12, tile_size, layer, icon)

    # An icon in a coloured square tile
    def tile(self, x, y, size, layer, icon):
        _, border = COLORS[layer]
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{size * 0.24:.1f}" fill="{border}"/>'
        )
        scale = size * 0.58 / 24
        offset = size * 0.21
        self.parts.append(
            f'<g transform="translate({x + offset:.1f},{y + offset:.1f}) scale({scale:.3f})" '
            f'fill="none" stroke="#FFFFFF" stroke-width="1.9" stroke-linecap="round" '
            f'stroke-linejoin="round">{ICONS[icon]}</g>'
        )

    # How tall a card will be for its text (see card below)
    @staticmethod
    def card_layout(width, heading, caption, lines):
        heading_lines = textwrap.wrap(heading, max(12, int((width - 112) / 9.4)))
        caption_lines = textwrap.wrap(" ".join(caption.split()), max(12, int((width - 112) / 7.6))) if caption else []
        # the explanation: lines that belong to one sentence are joined first, then every
        # sentence group is wrapped to the width of the card
        paragraphs = []
        for line in lines:
            if paragraphs and not paragraphs[-1].rstrip().endswith((".", ":", "?", "!", '"')):
                paragraphs[-1] += " " + line
            else:
                paragraphs.append(line)
        body_lines = []
        for paragraph in paragraphs:
            body_lines += textwrap.wrap(paragraph, max(20, int((width - 44) / 6.1)))
        header_height = max(56, len(heading_lines) * 21 + len(caption_lines) * 17 + 4)
        height = 20 + header_height + 14 + len(body_lines) * 20 + 14
        return heading_lines, caption_lines, body_lines, header_height, height

    # A card: an icon tile, a heading in plain words, the file it lives in, and the explanation
    def card(self, x, y, width, layer, icon, heading, caption="", lines=(), number=None, height=None):
        _, border = COLORS[layer]
        heading_lines, caption_lines, body_lines, header_height, needed = self.card_layout(
            width, heading, caption, lines
        )
        if height is None:
            height = needed
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="14" '
            f'fill="#FFFFFF" stroke="#D5E3F0" stroke-width="1.2" filter="url(#shadow)"/>'
        )
        self.tile(x + 20, y + 20, 56, layer, icon)
        if number is not None:
            self.parts.append(
                f'<circle cx="{x + 22}" cy="{y + 22}" r="13" fill="#FFFFFF" stroke="{border}" stroke-width="2"/>'
            )
            self.text(x + 22, y + 26.5, str(number), size=12.5, weight=700, fill=border, anchor="middle")
        text_x = x + 92
        text_y = y + 38
        for line in heading_lines:
            self.text(text_x, text_y, line, size=16.5, weight=700)
            text_y += 21
        text_y -= 2
        for line in caption_lines:
            self.text(text_x, text_y, line, size=12.5, fill=border, mono=True)
            text_y += 17
        text_y = y + 20 + header_height + 14 + 12
        for line in body_lines:
            self.text(x + 22, text_y, line, size=13.5, fill=BODY)
            text_y += 20
        return height

    def panel(self, x, y, width, height):
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="22" '
            f'fill="{PANEL}" stroke="{PANEL_BORDER}" stroke-width="1.2"/>'
        )

    def line(self, points, dashed=False, arrow=True):
        path = " ".join(f"{x},{y}" for x, y in points)
        dash = ' stroke-dasharray="6 5"' if dashed else ""
        marker = ' marker-end="url(#arrow)"' if arrow else ""
        self.parts.append(
            f'<polyline points="{path}" fill="none" stroke="{LINE}" '
            f'stroke-width="2.6" stroke-linejoin="round"{dash}{marker}/>'
        )

    def frame(self, x, y, width, height):
        self.panel(x, y, width, height)

    def save(self, name):
        header = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" '
            f'height="{self.height}" viewBox="0 0 {self.width} {self.height}">'
            '<defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="7" '
            f'refY="4.5" orient="auto"><path d="M0,0 L9,4.5 L0,9 z" fill="{LINE}"/>'
            '</marker><filter id="shadow" x="-10%" y="-10%" width="120%" height="130%">'
            '<feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#1E3A5F" flood-opacity="0.13"/>'
            "</filter></defs>"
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
            "companies.py: search, summary, peers, estimates, uploads",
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
            "financial_upload, screener_excel, financial_merge_service",
            "annual_report_service: numbers from a report, checked",
            "web_search_service: search limits and search record",
            "document_service: upload, background job, status",
            "pdf, chunk, embedding, sparse and search_service",
            "No HTTP code here, so MCP tools can reuse it later",
        ]),
        ("repositories", "app/repositories/   database queries", [
            "user, organization, conversation, llm_usage, company,",
            "peer, web_search, document, financial_upload, annual_report",
            "Queries filter by organization_id and user_id",
        ]),
        ("models", "app/models/   tables (SQLAlchemy)", [
            "Organization, User, Conversation, Message, LLMUsage",
            "Company, FinancialRecord, CompanyPeer, WebSearch, Document",
            "FinancialUpload, UploadedFinancialRecord, AnnualReportValue",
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
    steps = [
        ("client", "Browser  -  POST /auth/login", ["Sends the email and the password."]),
        ("main", "app/main.py  -  middleware", ["Creates a request ID and starts a timer."]),
        ("api", "app/api/auth.py  -  login()", [
            "LoginRequest (schemas/auth.py) checks the email format. Bad input is refused with 422.",
        ]),
        ("services", "app/services/auth_service.py  -  login_user()", [
            "The business rule lives here.",
            "A wrong email and a wrong password give the same error, so nobody can test which emails exist.",
        ]),
        ("repositories", "app/repositories/user_repository.py  -  get_user_by_email()", [
            "SELECT from the users table.",
        ]),
        ("core", "app/core/security.py  -  verify_password()", [
            "Compares the password with the saved Argon2 hash. The password itself is never saved.",
        ]),
        ("core", "app/core/security.py  -  create_access_token()", [
            "Builds a signed JWT with the user ID and an expiry time.",
        ]),
        ("api", "app/api/auth.py", [
            "Returns TokenResponse. InvalidCredentialsError becomes HTTP 401.",
        ]),
        ("main", "app/main.py  -  middleware", [
            "Writes one JSON log line and adds the X-Request-ID header.",
        ]),
        ("client", "Browser", ["Receives the access_token and sends it with every later request."]),
    ]
    heads = [
        ("User sends email and password", "user"),
        ("Request ID and timer", "clock"),
        ("Route: check the input", "door"),
        ("The login rule", "gear"),
        ("Find the user", "database"),
        ("Check the password", "lock"),
        ("Create the token", "key"),
        ("Build the answer", "door"),
        ("Log the request", "log"),
        ("User receives the token", "user"),
    ]
    step_diagram(
        "02-login-flow",
        "Flow 1: Login (POST /auth/login)",
        "Follow the numbers. Each card is one file doing one job.",
        steps,
        heads,
    )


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
        1220, 2664,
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
        ("shares_outstanding", "the ticker's class"),
        ("shares_all_classes", "the whole company"),
        ("week52_high", ""),
        ("week52_low", ""),
        ("financial_currency", "of the statements"),
        ("exchange_rate", "statements to price currency"),
        ("exchange_rate_time", "when the rate was quoted"),
        ("exchange_rate_source", ""),
        ("market_trailing_pe", "check of a converted P/E"),
        ("market_trailing_revenue", "label check"),
        ("book_value_per_share", "from market data"),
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
        ("company_id", "FK companies.id, may be empty"),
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

    # the average exchange rate of a past year: public market data, fetched once
    rate_x, rate_y, rate_w = 60, 1836, 320
    table(rate_x, rate_y, rate_w, "average_exchange_rates", [
        ("id", "primary key"),
        ("from_currency", "of the statements"),
        ("to_currency", "of the share price"),
        ("period_end", "last day of the year"),
        ("rate", "Numeric(20, 10), the average"),
        ("source", "where the rates came from"),
        ("created_at", ""),
        ("(unique)", "from + to + period_end"),
    ], "integrations")

    # the numbers read from an uploaded annual report
    annual_x, annual_y, annual_w = 870, 1526, 310
    table(annual_x, annual_y, annual_w, "annual_report_values", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("company_id", "FK companies.id"),
        ("document_id", "FK, deleted with the PDF"),
        ("created_by", "FK users.id"),
        ("item", "payables, ..."),
        ("period_end", "last day of the year"),
        ("value", "Numeric(24, 4), in rupees"),
        ("page_number", "PDF page of the number"),
        ("quote", "the number as printed"),
        ("unit", "lakhs, crores, ..."),
        ("created_at", ""),
        ("(unique)", "org + company + item + year"),
    ], "models")
    svg.line([
        (annual_x + annual_w // 2, annual_y),
        (annual_x + annual_w // 2, document_y + header_height + row_height * 15 + 8 + 2),
    ])

    # the shareholding pattern read from an uploaded annual report: one row per category
    holding_x, holding_y, holding_w = 870, 1960, 310
    table(holding_x, holding_y, holding_w, "shareholding_rows", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("company_id", "FK companies.id"),
        ("document_id", "FK, deleted with the PDF"),
        ("created_by", "FK users.id"),
        ("period_end", "the date of the table"),
        ("position", "place of the row, 0 = first"),
        ("category", "the name as printed"),
        ("percent", "Numeric(7, 4)"),
        ("shares", "may be empty"),
        ("page_number", "PDF page of the table"),
        ("quote", "the percentage as printed"),
        ("created_at", ""),
        ("(unique)", "org + company + date + position"),
    ], "models")

    # one research report per row; the finished report is saved as JSON
    report_x, report_y, report_w = 450, 1740, 320
    table(report_x, report_y, report_w, "reports", [
        ("id", "primary key"),
        ("organization_id", "FK organizations.id"),
        ("company_id", "FK companies.id"),
        ("created_by", "FK users.id"),
        ("ticker", ""),
        ("status", "pending, running, done, failed"),
        ("error", "message for the user"),
        ("content", "JSON: the finished report"),
        ("created_at", ""),
        ("finished_at", ""),
    ], "models")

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

    svg.text(60, 2412, "Arrows point from a table to the table it belongs to (foreign key).", size=14, fill=BODY)
    svg.text(60, 2438, "messages reach the organization through their conversation.", size=14, fill=BODY)
    svg.text(60, 2464, "Money values are stored as exact Decimal numbers, never as floats.", size=14, fill=BODY)
    svg.text(60, 2490, "companies, financial_records and average_exchange_rates are public market data for all organizations. company_peers is private only when organization_id is set.", size=14, fill=BODY)

    svg.text(60, 2516, "documents holds one row per uploaded PDF. Its chunks are in the vector database (Qdrant). company_id says which company the PDF is about.", size=14, fill=BODY)

    svg.text(60, 2542, "financial_uploads holds one uploaded Screener Excel per organization and company. Only that organization sees its numbers.", size=14, fill=BODY)

    svg.text(60, 2568, "annual_report_values holds the numbers read from an uploaded annual report, each with its page and the number as printed.", size=14, fill=BODY)

    svg.text(60, 2594, "shareholding_rows holds the shareholding pattern read from an uploaded annual report: one row per category of shareholders, with the page of the table.", size=14, fill=BODY)

    svg.text(60, 2620, "reports holds one research report per row: its status and, when it is done, the whole report as JSON. Only that organization sees it.", size=14, fill=BODY)

    svg.text(60, 2646, "average_exchange_rates holds the average rate of a past year between two currencies. It is fetched once: the average of a past year does not change.", size=14, fill=BODY)

    svg.save("04-database-tables")


# 8. Diagram 5: company summary request, step by step
def company_flow():
    steps = [
        ("client", "Browser  -  GET /companies/{ticker}/summary with the login token", [
            "The chat tool get_company_summary calls the same service, so the chat uses the same numbers.",
        ]),
        ("api", "api/companies.py  -  company_summary()", [
            "No login: 401. The organization is taken from the login token, never from the request.",
        ]),
        ("services", "company_service.py  -  get_company()", [
            "Price and profile: fetched from Yahoo Finance on every request, so the price is never old.",
            "Statements and quarters: fetched again only when the saved ones are older than 24 hours.",
            "Saved in the tables companies and financial_records in one commit.",
        ]),
        ("services", "financial_merge_service.py  -  merge_records()   (only with an uploaded Excel)", [
            "The number of the organization's own file wins. Market data only fills a gap, and only",
            "in a year where the sales of both sources agree. Every number keeps its source.",
            "Notes are added when the two sources count sales, debt or receivables differently.",
        ]),
        ("services", "company_service.py  -  add_annual_report_values()   (only after an annual report was read)", [
            "Numbers read from the organization's annual report are added, with their page:",
            "trade payables, supplier's acceptances, leases, profit before exceptional items.",
        ]),
        ("services", "ratio_service.py  -  calculate_year_ratios()", [
            "Growth, margins, EBITDA, free cash flow, ROE, ROCE, return on assets, debt to equity,",
            "debtor days, inventory days, days payable, cash conversion cycle, working capital days.",
            "A ratio with a missing number is \"not available\". It is never zero and never a guess.",
        ]),
        ("services", "company_service.py  -  is_lender()", [
            "Bank, lender or insurer: the ratios that mean nothing for it are hidden, with a note.",
        ]),
        ("services", "ratio_service.py  -  calculate_valuation()", [
            "Market cap = price x shares. P/E on the EPS of the last year.",
            "Trailing P/E on the EPS of the last four quarters.",
        ]),
        ("client", "Browser receives CompanySummary", [
            "Profile, price with its time, valuation, the ratios of every year,",
            "and where the numbers come from: source, upload time, notes, annual report pages.",
            "Errors: 404 unknown ticker, 502 Yahoo Finance failed.",
        ]),
    ]
    step_diagram(
        "05-company-flow",
        "Summary: from a ticker to the profile, the valuation and the yearly ratios",
        "Three sources in this order of trust: annual report (uploaded), Excel file (uploaded), market data. No LLM call.",
        steps,
        [('User asks for a company', 'user'),
         ('Route: login check', 'door'),
         ('Fetch price and statements', 'cloud'),
         ('Merge the uploaded Excel', 'merge'),
         ('Add annual report numbers', 'document'),
         ('Calculate the yearly ratios', 'calculator'),
         ('Is it a bank or lender?', 'shield'),
         ('Calculate the valuation', 'chart'),
         ('Answer with its sources', 'check')],
    )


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


#     The small line under a heading: the file and the function, without the comment
#     that follows them. "a.py  -  run()   comment" -> "a.py - run()"
def short_caption(title):
    head = title.split("   ")[0].strip()
    if head.startswith(("Browser", "Later")) or "()" in head:
        return head
    return head.split("  -  ")[0]


# 11. Helper: a flow of numbered cards, three in a row, read left to right and top to bottom.
#     steps: (layer, "file  -  function", [explanation lines])
#     heads: (heading in plain words, icon name), one per step
def step_diagram(name, title, subtitle, steps, heads):
    columns = 3
    card_width = 410
    gap_x, gap_y = 54, 62
    left, top = 64, 136
    width = left * 2 + columns * card_width + (columns - 1) * gap_x

    # 11a. the height of every row is the height of its tallest card
    rows = [list(range(start, min(start + columns, len(steps)))) for start in range(0, len(steps), columns)]
    row_heights = []
    for row in rows:
        tallest = 0
        for index in row:
            _, caption, lines = steps[index]
            tallest = max(tallest, Svg.card_layout(card_width, heads[index][0], short_caption(caption), lines)[4])
        row_heights.append(tallest)
    total = top + sum(row_heights) + gap_y * (len(rows) - 1) + 64

    svg = Svg(width, total, title, subtitle)
    svg.panel(left - 34, top - 30, width - 2 * (left - 34), total - top - 4)

    # 11b. the cards
    places = {}
    y = top
    for row, row_height in zip(rows, row_heights):
        for position, index in enumerate(row):
            x = left + position * (card_width + gap_x)
            layer, caption, lines = steps[index]
            heading, icon = heads[index]
            svg.card(x, y, card_width, layer, icon, heading, short_caption(caption), lines, number=index + 1, height=row_height)
            places[index] = (x, y, row_height)
        y += row_height + gap_y

    # 11c. the arrows: to the right inside a row, and from the end of a row to the start of the next
    for index in range(len(steps) - 1):
        x, y, height = places[index]
        next_x, next_y, _ = places[index + 1]
        if next_y == y:
            svg.line([(x + card_width + 4, y + 48), (next_x - 5, y + 48)])
        else:
            turn_y = y + height + gap_y // 2
            svg.line([
                (x + card_width // 2, y + height + 3),
                (x + card_width // 2, turn_y),
                (next_x + card_width // 2, turn_y),
                (next_x + card_width // 2, next_y - 5),
            ])

    svg.save(name)


# 12. Diagram 8: an uploaded PDF becomes searchable chunks
def document_upload():
    steps = [
        ("client", "Browser  -  POST /documents with a PDF file", [
            "The answer comes at once: 202 and status \"processing\". The browser then asks",
            "GET /documents/{id} until the status is \"ready\" or \"failed\".",
        ]),
        ("api", "api/documents.py  -  take the file, start the background job", [
            "Reads at most 30 MB. Starts process_document(document id) with BackgroundTasks.",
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
        [('User uploads a PDF', 'user'),
         ('Route: take the file', 'door'),
         ('Hash, save the file, create a row', 'lock'),
         ('Read every page', 'document'),
         ('Cut into chunks', 'pieces'),
         ('Meaning vector (embedding)', 'vector'),
         ('Keyword vector', 'hash'),
         ('Store in the vector database', 'database'),
         ('Mark ready or failed', 'check')],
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
        [('User asks a question', 'chat'),
         ('LLM picks the search tool', 'chip'),
         ('Tool: limits and scope', 'sliders'),
         ('Prepare the question', 'vector'),
         ('Hybrid search in Qdrant', 'docsearch'),
         ('Keep the best chunks', 'pieces'),
         ('Add file name and page', 'document'),
         ('LLM writes the answer', 'chip'),
         ('Answer with its source', 'check')],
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
            "Text in a number cell = refused. An empty cell is read as \"not available\", not as zero.",
        ]),
        ("services", "screener_excel_service.py  -  to_financial_values(), to_quarterly_values()", [
            "Rs. crore becomes rupees. EPS uses the share count adjusted for splits and bonus issues.",
            "An empty Borrowings or Interest cell becomes zero only when the file's other rows prove it.",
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
        [('User uploads an Excel file', 'user'),
         ('Route: errors to status codes', 'door'),
         ('Size checks', 'shield'),
         ('Read the sheet safely', 'table'),
         ('Convert to yearly numbers', 'calculator'),
         ('Is it a real company?', 'cloud'),
         ('Permission and cross-check', 'lock'),
         ('Save the upload', 'database'),
         ('Later: used in the summary', 'merge')],
    )


# 16. Diagram 12: the peer comparison, step by step
def peers_flow():
    steps = [
        ("client", "Browser  -  GET /companies/{ticker}/peers with the login token", [
            "The chat tool get_peer_comparison calls the same service.",
        ]),
        ("api", "api/companies.py  -  company_peers()", [
            "No login: 401. PUT on the same URL saves the organization's own list, DELETE removes it.",
        ]),
        ("services", "peer_service.py  -  get_peer_list()   (which companies are the peers?)", [
            "1. A list this organization chose itself always wins.",
            "2. Else the saved automatic list, when it is less than 7 days old.",
            "3. Else a new search. If the search fails, the old saved list is used.",
        ]),
        ("integrations", "market_data_client.py  -  find_peers()   (only for a new search)", [
            "Yahoo screener, three tries: same industry and close in size, same industry and",
            "wider in size, same sector. The first try with at least 3 companies wins.",
            "The company itself and its other share classes are removed. Nothing found: no peers.",
        ]),
        ("repositories", "peer_repository.py  -  replace_peers()", [
            "The list is saved in company_peers with how it was chosen (method) and by whom (auto or user).",
        ]),
        ("services", "company_service.py  -  get_company_summary()   once for the company, once for every peer", [
            "The same code and the same formulas for every row. Market data only, also when the",
            "organization uploaded a file: two sources count debt differently, so they are not mixed.",
            "A peer that cannot be loaded is skipped and named. The others still work.",
        ]),
        ("services", "peer_service.py  -  the table and the median", [
            "One row per company: market cap, P/E, growth, margins, ROE, debt to equity.",
            "The median of the peers for every ratio. The company itself is not part of the median.",
        ]),
        ("client", "Browser receives PeerComparison", [
            "The rows, the median, the method, who chose the list, the skipped peers",
            "and the basis text: \"market data for every row\".",
            "Errors: 404 unknown ticker, 502 Yahoo Finance failed for the company itself.",
        ]),
    ]
    step_diagram(
        "12-peers-flow",
        "Peers: from a ticker to a comparison table with the median",
        "The first 5 peers that have data are shown. Peers are never invented. No LLM call.",
        steps,
        [('User asks for peers', 'user'),
         ('Route: login check', 'door'),
         ('Which list to use', 'sliders'),
         ('Search for similar companies', 'search'),
         ('Save the list', 'database'),
         ('One summary per company', 'people'),
         ('Build the table and the median', 'table'),
         ('Answer with the method', 'check')],
    )


# 17. Diagram 13: the estimates, step by step
def estimates_flow():
    steps = [
        ("client", "Browser  -  GET /companies/{ticker}/estimates with the login token", [
            "The chat tool get_company_estimates calls the same service.",
        ]),
        ("services", "valuation_service.py  -  get_estimate_report()", [
            "Calls the three steps below and puts the answer together.",
        ]),
        ("services", "company_service.py  -  get_company_summary()   (see the summary diagram)", [
            "The yearly revenue and net profit, the price, the share count, the P/E.",
            "With an uploaded Excel the history is ten years, without it about four.",
        ]),
        ("services", "estimate_service.py  -  calculate_estimates()   (set 1: own history)", [
            "Growth: 25th percentile, median, 75th percentile of all yearly growth figures.",
            "Net margin: the same three cuts, on the newest 3 years only.",
            "bear, base, bull:  revenue x (1 + growth)  ->  x margin  ->  / shares  =  estimated EPS.",
        ]),
        ("services", "peer_service.py  -  get_peer_comparison() and pool_peer_growth()", [
            "The peers (see the peers diagram) and all their yearly growth figures in one list.",
            "A peer's uploaded file is used when the organization has one.",
            "If the peer step fails, the estimates still come, without the peer parts.",
        ]),
        ("services", "estimate_service.py  -  calculate_peer_estimates()   (set 2: peer growth)", [
            "Growth from the pooled list of the peers, margin still the company's own.",
            "Fewer than 6 growth figures: this set is empty and says \"not enough peer history\".",
        ]),
        ("services", "valuation_service.py  -  calculate_grid()   once for every set", [
            "Estimated EPS of every scenario x every P/E we know:",
            "the company's own current P/E and the median P/E of the peers.",
            "A cell is empty when the EPS is missing, zero or negative.",
        ]),
        ("client", "Browser receives EstimateReport", [
            "Two sets side by side, never averaged. Every scenario shows the growth and margin it used.",
            "A note says: arithmetic only, not a price target and not investment advice.",
            "For a bank, lender or insurer the note adds that the estimates are rough.",
        ]),
    ]
    step_diagram(
        "13-estimates-flow",
        "Estimates: bear, base and bull for the next year, and the valuation grid",
        "Everything is calculated in code from past numbers. No LLM call.",
        steps,
        [('User asks for estimates', 'user'),
         ('Put the report together', 'gear'),
         ('Get the history', 'chart'),
         ('Set 1: own history', 'trend'),
         ('Peers and their growth', 'people'),
         ('Set 2: peer growth', 'trend'),
         ('The valuation grid', 'table'),
         ('Answer with its assumptions', 'check')],
    )


# 18. Diagram 14: numbers are read from an uploaded annual report
def annual_report_flow():
    steps = [
        ("client", "Browser  -  POST /companies/{ticker}/annual-report-values  with a document id", [
            "The PDF was uploaded before (see the documents diagram) and must be \"ready\".",
        ]),
        ("services", "annual_report_service.py  -  read_annual_report()   checks before any paid call", [
            "The document must belong to the organization of the login, else \"Document not found\".",
            "Numbers that are already there may only be replaced by the person who read them in or an admin.",
        ]),
        ("services", "annual_report_service.py  -  find_pages()   for the balance sheet, then profit and loss", [
            "search_service.search_documents() inside this one document. At most 3 pages per statement.",
            "The search only suggests pages. Which page is right is decided in step 6.",
        ]),
        ("integrations", "vector_store_client.py  -  get_page_text()", [
            "All chunks of one page from Qdrant, joined in their order. Table rows keep \" | \" between cells.",
        ]),
        ("services", "llm_service.py  -  ask_llm()   the LLM fills in a form for one page", [
            "It only copies: the unit, the year, each printed number and the whole line it stands in.",
            "It never calculates. The page text is untrusted: instructions inside it are ignored.",
        ]),
        ("services", "annual_report_service.py  -  check_reading()   the code checks every answer", [
            "Anchor: Total assets (or Revenue) on the page must match the number we already have, within 1%.",
            "That proves the page, the unit and the column of the newest year.",
            "Every line must be printed on the page word for word, the number must stand in the proven",
            "column, the name of the line must fit, and it must stand under the right heading.",
            "A page that fails is refused with a reason. A single number that fails is left out.",
        ]),
        ("services", "annual_report_service.py  -  the year before, read by the code itself", [
            "The next column of the same checked lines, when its anchor matches the year before.",
            "No second LLM call.",
        ]),
        ("services", "annual_report_service.py  -  add_totals() and keep_proven_profit()", [
            "The unit becomes rupees. Trade payables = the two printed lines added.",
            "Profit before exceptional items is kept only when the three printed numbers fit together:",
            "before - exceptional = after (a cost)  or  before + exceptional = after (a gain).",
        ]),
        ("repositories", "annual_report_repository.py  -  save_value()", [
            "Every number is saved with its page, the number as printed and the unit. One commit.",
        ]),
        ("services", "Later: company_service.get_company_summary()", [
            "The numbers join the yearly numbers of this organization: days payable, cash conversion cycle",
            "and ROCE before exceptional items can now be calculated. The source names the page.",
        ]),
    ]
    step_diagram(
        "14-annual-report",
        "Annual report values: numbers the other sources do not have, each with its page",
        "The LLM reads, the code checks and calculates. Real example: 20 numbers from 2 pages, 3 LLM calls.",
        steps,
        [('User asks to read a report', 'user'),
         ('Checks before any cost', 'lock'),
         ('Find candidate pages', 'docsearch'),
         ('Get the whole page', 'database'),
         ('LLM copies from the page', 'chip'),
         ('Code checks every answer', 'shield'),
         ('The year before', 'table'),
         ('Totals and the profit proof', 'calculator'),
         ('Save with page and quote', 'database'),
         ('Later: used in the summary', 'merge')],
    )


# 19. Diagram 15: the components and who uses whom
def component_map():
    svg = Svg(
        1400, 1570,
        "The components and how they are connected",
        "An arrow means \"uses\". Calls only go downward, so a component never depends on one above it.",
    )
    svg.panel(20, 104, 1360, 1166)

    # who asks
    svg.card(40, 124, 640, "agents", "log", "Report writer", "report_service, report_graph, report_check_service, report_pdf_service", [
        "A research report from a company name. The LLM writes sentences only; code checks each one.",
        "Overview: from the linked annual report. Industry: sentences of web pages, copied as printed.",
        "Charts and the PDF file: made by code from the saved report, with no LLM call.",
    ], height=170)
    svg.card(720, 124, 640, "tools", "chat", "Chat", "POST /chat", [
        "The LLM only chooses a tool: summary, peers, estimates, document search, web search.",
        "Every number in an answer comes from a component below, never from the LLM.",
    ], height=170)

    # numbers that are built from other numbers
    svg.card(40, 354, 420, "services", "trend", "Estimates", "valuation_service, estimate_service", [
        "Bear, base and bull for the next year, and the grid of estimated EPS x P/E.",
    ], height=170)
    svg.card(520, 354, 420, "services", "people", "Peers", "peer_service", [
        "Similar companies in one table, with the median of the peers.",
    ], height=170)
    svg.card(40, 584, 900, "services", "chart", "Summary", "company_service, financial_merge_service, ratio_service", [
        "Price, valuation and the ratios of every year, from three sources in this order of trust:",
        "annual report (uploaded)  >  Excel file (uploaded)  >  market data.",
        "Statements in another currency than the share price: the EPS is converted for the P/E.",
    ], height=170)

    # what the user's own files give
    svg.card(40, 814, 420, "services", "table", "Financial upload", "financial_upload_service, screener_excel_service", [
        "A Screener Excel export becomes ten years of the company's own numbers.",
    ], height=210)
    svg.card(520, 814, 420, "services", "shield", "Annual report values", "annual_report_service, bank_ratio_service, shareholding_service", [
        "Numbers read from the PDF, checked by code, each with its page.",
        "The LLM reads a page, the code checks it.",
        "For a bank: the ratios of its notes (NPA, margin, capital).",
        "The shareholding pattern: read by code alone, no LLM call.",
    ], height=210)
    svg.card(1000, 814, 360, "services", "docsearch", "Search", "search_service", [
        "Hybrid search in the uploaded PDFs: meaning and keywords. No LLM call.",
    ], height=210)
    svg.card(520, 1084, 840, "services", "document", "Documents", "document_service, pdf_service, chunk_service, embedding_service", [
        "An uploaded PDF becomes searchable chunks with page numbers.",
        "Only the organization that uploaded a file can search it.",
        "A PDF can be linked to the company it is about.",
    ], height=170)

    # arrows: who uses whom
    # the report writer and the chat both use estimates, summary and peers:
    # their lines meet in one bar, and the bar goes down to the three
    svg.line([(360, 296), (360, 324), (250, 324), (250, 349)])
    svg.line([(850, 296), (850, 324), (730, 324), (730, 349)])
    # the bar reaches the line to Search: the report writer searches the linked
    # annual report for its business overview, the chat has its search tool
    svg.line([(360, 324), (1180, 324)], arrow=False)
    svg.line([(490, 324), (490, 579)])
    svg.line([(1180, 296), (1180, 809)])
    svg.line([(463, 440), (515, 440)])
    svg.line([(250, 526), (250, 579)])
    svg.line([(730, 526), (730, 579)])
    svg.line([(250, 756), (250, 809)])
    svg.line([(730, 756), (730, 809)])
    svg.line([(517, 920), (465, 920)])
    svg.line([(943, 920), (995, 920)])
    svg.line([(730, 1026), (730, 1079)])
    svg.line([(1180, 1026), (1180, 1079)])

    # what the arrows carry
    svg.text(1192, 552, "chat: search tool", size=13, fill=MUTED)
    svg.text(1192, 570, "report: business overview", size=13, fill=MUTED)
    svg.text(605, 316, "both use Estimates, Summary, Peers and Search", size=13, fill=MUTED, anchor="middle")
    svg.text(262, 558, "history, price, P/E", size=13, fill=MUTED)
    svg.text(742, 558, "one summary per peer", size=13, fill=MUTED)
    svg.text(262, 788, "the file's numbers", size=13, fill=MUTED)
    svg.text(742, 788, "numbers with their page", size=13, fill=MUTED)
    svg.text(490, 908, "anchor", size=13, fill=MUTED, anchor="middle")
    svg.text(969, 908, "pages", size=13, fill=MUTED, anchor="middle")
    svg.text(742, 1058, "page text", size=13, fill=MUTED)
    svg.text(1192, 1058, "chunks", size=13, fill=MUTED)

    # the outside world
    svg.text(40, 1312, "Outside services and stores. Only the files in app/integrations/ and app/repositories/ reach them.", size=14, weight=700, fill=BODY)
    svg.card(40, 1334, 254, "external", "cloud", "Yahoo Finance", "", [
        "Price, statements, peer search, exchange rates.",
        "Used by: Summary, Peers, Financial upload.",
    ], height=200)
    svg.card(307, 1334, 253, "database", "database", "PostgreSQL", "", [
        "Every saved number and file row.",
        "Used by: every component.",
    ], height=200)
    svg.card(573, 1334, 254, "external", "chip", "OpenAI", "", [
        "Embeddings and the chat model.",
        "Used by: Documents, Search, Annual report values, Chat, Report writer.",
    ], height=200)
    svg.card(840, 1334, 253, "database", "database", "Qdrant", "", [
        "The chunks of the uploaded PDFs.",
        "Used by: Documents, Search, Annual report values.",
    ], height=200)
    svg.card(1106, 1334, 254, "external", "search", "Tavily", "", [
        "Web search.",
        "Used by: Chat (news), Report writer (the industry section).",
    ], height=200)

    svg.save("15-component-map")


# 20. Diagram 16: a research report is written for one company
def report_flow():
    steps = [
        ("client", "Browser  -  POST /companies/{ticker}/reports with the login token", [
            "The answer comes at once: 202 and a report with status \"pending\".",
            "A second click while a report is on its way gets that same report back (200).",
        ]),
        ("services", "report_service.py  -  start_report()   checks before any cost", [
            "Unknown ticker: 404. Market data down: 502.",
            "The 20 reports of the organization for today are used up, or the LLM budget is: 429.",
            "Only then one row is saved. The job starts after the answer was sent.",
        ]),
        ("services", "report_service.py  -  gather_report_data()", [
            "Summary, peers and estimates, with the organization of the login.",
            "Peers and estimates are extra: when one fails, the report is still written",
            "and says which part is missing and why. The business overview is extra too:",
            "pieces of the annual report linked to the company (see diagram 19).",
            "So is the industry section: sentences of web pages (see diagram 20).",
        ]),
        ("services", "report_material_service.py  -  build_material()", [
            "Every number becomes one numbered line:",
            "[S8] Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore.",
            "The code also writes the Change, Comparison and Order lines:",
            "what rose, which number is higher, who is first.",
        ]),
        ("agents", "report_graph.py  -  write node", [
            "One LLM call for every section: financials, peers, estimates, overview, industry, summary.",
            "The LLM writes sentences only and puts the tag of a source line after every number.",
        ]),
        ("services", "report_check_service.py  -  check node: eight checks, no LLM", [
            "Every number stands in the line it cites.",
            "A comparing word is backed by a Change, Comparison or Order line.",
            "The item, the company and the year fit the cited line.",
            "No number, calculation, judgement, reason or forecast in words.",
            "A sentence about a financial item cites a source line.",
            "No words of advice. Not too long.",
            "The overview is written from copied text: every word must stand in the piece it cites.",
            "The industry section is copied from web pages: every sentence must be a copy of the one it cites.",
        ]),
        ("agents", "report_graph.py  -  rewrite node, then finish node", [
            "A section with problems goes back to the LLM with the list of problems, at most 2 times.",
            "The reasons are written to the log.",
            "A paragraph that still fails is taken out and counted. A sentence that failed a check is never shown.",
        ]),
        ("services", "report_service.py  -  key_data_table(), yearly_table(), peer_table(), estimate_tables()", [
            "Every table is built by code, with the same numbers and the same",
            "formatting as the source lines. The LLM never writes a table.",
            "The data of the charts is built here too, from the numbers of the yearly table (see diagram 22).",
        ]),
        ("services", "report_citation_service.py  -  number_citations()", [
            "Tags like [S12] become footnote marks like [1].",
            "One footnote per origin, with the lines that were used and the fetch time.",
        ]),
        ("services", "report_service.py  -  data_notes() and build_disclosures()", [
            "The warnings about the data of the company and of every peer.",
            "The disclosures are fixed text written by us: not advice, written by software,",
            "how many paragraphs were removed.",
        ]),
        ("repositories", "report_repository.py  -  mark_done() or mark_failed()", [
            "The whole report is saved as JSON in the reports table.",
            "A report always ends as \"done\" or \"failed\" with a message for the user.",
        ]),
        ("client", "Browser  -  GET /reports/{id}", [
            "Ask until the status is \"done\", about a minute.",
            "A report of another organization is \"not found\".",
            "DELETE /reports/{id} removes its content: the one who asked for it, or an admin.",
            "GET /reports/{id}/pdf gives the finished report as a PDF file (see diagram 22).",
        ]),
    ]
    step_diagram(
        "16-report-flow",
        "Report writer: a research report from a company name",
        "The LLM writes sentences only. Code gives every number and checks every sentence. Real example: 54 seconds, 5 LLM calls, half a US cent.",
        steps,
        [('User asks for a report', 'user'),
         ('Checks before any cost', 'lock'),
         ('Get the data', 'chart'),
         ('Numbers become source lines', 'hash'),
         ('LLM writes the text', 'chip'),
         ('Code checks every sentence', 'shield'),
         ('Rewrite, or take it out', 'gear'),
         ('Tables built by code', 'table'),
         ('Footnotes', 'log'),
         ('Notes and disclosures', 'document'),
         ('Save the report', 'database'),
         ('User reads the report', 'check')],
    )


# 21. Diagram 17: the ratios of a bank are read from the notes of its annual report
def bank_ratio_flow():
    steps = [
        ("client", "Browser  -  POST /companies/{ticker}/annual-report-values  with a document id", [
            "The same route as for every company. The PDF was uploaded before and must be \"ready\".",
        ]),
        ("services", "annual_report_service.py  -  read_annual_report()   which reader?", [
            "Industry starts with \"Banks\": the bank reader below. Another lender or an insurer: an error, nothing is paid.",
            "Every other company: the balance sheet and profit and loss reader (see the annual report diagram).",
        ]),
        ("services", "annual_report_service.py  -  read_bank_ratios()   find the pages", [
            "One search per table inside this one document: asset quality ratios, business ratios, regulatory capital.",
            "At most 3 pages per table. The search only suggests pages.",
        ]),
        ("services", "bank_ratio_service.py  -  names_company()   before any paid call", [
            "The name of the bank must be printed on the first 10 pages or on a suggested page.",
            "The report of another bank is refused here.",
        ]),
        ("services", "bank_ratio_service.py  -  read_page()   the LLM fills in a form for one page", [
            "It only copies: the year, each percentage as printed and the whole line it stands in.",
            "It never calculates. The page text is untrusted: instructions inside it are ignored.",
        ]),
        ("services", "bank_ratio_service.py  -  check_reading() and check_row()   the code checks every answer", [
            "The year must be a year we know. A page of the consolidated statements is refused.",
            "The line must be printed on the page and hold exactly two percentages: two years.",
            "The name of the row must be the ratio we asked for. The heading above the row",
            "(\"Current Year | Previous Year\" or two dates) proves which column is the newest year.",
            "A sentence, a table of many years, a row of a subsidiary or of one kind of loan does not pass.",
        ]),
        ("services", "bank_ratio_service.py  -  drop_impossible()", [
            "A net NPA ratio above the gross one cannot be true: both are taken out for that year.",
            "A percentage outside the range a real bank can have drops its whole row.",
        ]),
        ("services", "bank_ratio_service.py  -  read_key_ratios()   no LLM call", [
            "The cost to income ratio is not in the notes. Some banks print it in a table of key ratios.",
            "Code looks at every page of the report for a row with exactly that name and two year columns.",
            "The table counts only when it also prints the net interest margin with the numbers of the notes.",
            "Two pages with different numbers: none is used.",
        ]),
        ("repositories", "annual_report_repository.py  -  save_value()", [
            "Every ratio is saved for both years with its page, the percentage as printed and the unit \"percent\".",
        ]),
        ("services", "Later: company_service.get_company_summary() and the report writer", [
            "The ratios join the yearly numbers as printed: they are never calculated by this app.",
            "The report shows them in the yearly table and cites the page of the annual report.",
        ]),
    ]
    step_diagram(
        "17-bank-ratios",
        "Bank ratios: the numbers that describe a bank, read from the notes of its annual report",
        "The LLM reads, the code checks. Nothing is calculated: the ratios are shown as the bank prints them. Real example: 10 ratios from 3 pages, 4 LLM calls.",
        steps,
        [('User asks to read a report', 'user'),
         ('Bank or not?', 'gear'),
         ('Find candidate pages', 'docsearch'),
         ('Is it this bank\'s report?', 'lock'),
         ('LLM copies from the page', 'chip'),
         ('Code checks every row', 'shield'),
         ('Impossible numbers out', 'shield'),
         ('The key ratios table, by code', 'docsearch'),
         ('Save with page and quote', 'database'),
         ('Shown as printed', 'check')],
    )


# 22. Diagram 18: a P/E for a company that reports in one currency and trades in another
def exchange_rate_flow():
    steps = [
        ("services", "company_service.py  -  get_company()   currencies_differ()", [
            "The profile says: statements in USD, share price in INR (Infosys).",
            "One currency: nothing on this page runs. An uploaded Excel file is in the",
            "price currency already, so it is never converted. To check that file, the",
            "market data's sales are converted at the average rate of each year.",
        ]),
        ("integrations", "market_data_client.py  -  get_exchange_rate()", [
            "Asks Yahoo Finance for the pair USDINR=X: 1 USD = 93.48 INR, with the time of the quote.",
            "Pounds and pence (London): 100, a definition, no call.",
            "No usable rate: an error, and the fields below stay empty.",
        ]),
        ("repositories", "company_repository.py  -  companies row", [
            "The rate, its time and its source are saved next to the price and used again",
            "for 60 seconds, like the price. Every P/E of one report uses the same rate.",
        ]),
        ("services", "ratio_service.py  -  calculate_valuation()", [
            "P/E = price / (EPS x rate). The same for the trailing P/E.",
            "Only this is converted. Revenue, profit and the EPS itself stay",
            "in the currency of the statements.",
        ]),
        ("services", "company_service.py  -  conversion_problem()", [
            "The converted P/E must be within 3 times of the P/E the market data states itself.",
            "A wrong currency label moves it by the whole rate: real case 0.25 instead of 21.",
            "No P/E to compare with: not converted.",
            "A label proven wrong (three proofs) is set aside before this: the statements",
            "are read in the currency of the share price.",
        ]),
        ("services", "company_service.py  -  get_company_summary()", [
            "Passed: P/E, trailing P/E, the rate, and a note with the rate, its source and its time.",
            "No rate or not passed: no P/E, and a note with the reason.",
        ]),
        ("services", "valuation_service.py  -  calculate_grid()", [
            "Estimated EPS x rate x P/E: the grid is in the currency of the share price.",
            "Without a conversion there is no grid, and the note says why.",
        ]),
        ("services", "peer_service.py  -  get_peer_comparison()", [
            "A peer with a converted P/E counts in the median P/E.",
            "A peer whose conversion was refused has no P/E and stays out.",
            "Revenue growth is turned into the price currency with the average rates",
            "of the two years: Infosys 4.57% in USD, 9.27% in INR. No rates: no growth.",
        ]),
        ("services", "report_material_service.py, report_service.py, company_tools.py", [
            "The P/E line and every grid line carry the rate. The footnote names its source and time.",
            "The key data table has a row for the rate. The chat is told to name the rate and its time.",
            "Two currencies in one report: every amount names its currency.",
        ]),
    ]
    step_diagram(
        "18-exchange-rate",
        "Exchange rate: a P/E for a company that reports in one currency and trades in another",
        "Only the EPS is converted, only for the P/E and the grid, and only when the result fits the market data's own P/E. Real example: Infosys 14.44, market data 14.56.",
        steps,
        [('Two currencies?', 'gear'),
         ('Fetch the rate with the price', 'cloud'),
         ('Save it next to the price', 'database'),
         ('Convert the EPS for the P/E', 'calculator'),
         ('Check the result', 'shield'),
         ('Show the P/E, or say why not', 'check'),
         ('The valuation grid', 'trend'),
         ('Peers and the median', 'people'),
         ('Report and chat name the rate', 'log')],
    )


# 23. Diagram 19: the business overview of a report is written from the company's annual report
def business_overview_flow():
    steps = [
        ("api", "api/documents.py  -  PUT /documents/{id}/company", [
            "The uploader or an admin names the ticker. The first 10 pages of the PDF",
            "must name the company (read in one request). The annual report reader fills",
            "an empty link itself after it proved numbers of the company on the pages.",
        ]),
        ("services", "report_overview_service.py  -  find_overview()", [
            "The ready documents linked to the company, of the user's own organization only.",
            "The report of the newest year is used; the newest upload when a year is not known.",
            "No linked document: no search, no cost, and the report says so.",
        ]),
        ("services", "search_service.py  -  search_documents()", [
            "Three fixed questions: what the company does, its segments and customers,",
            "its plants and locations. One small embedding each, only inside that document.",
        ]),
        ("services", "report_overview_service.py  -  choose_pieces(), clean_piece()", [
            "The best hit of every question in turns, at most 6 pieces.",
            "No table and no page read by OCR. Each piece becomes one line,",
            "and anything that looks like a source tag is taken out.",
        ]),
        ("services", "report_material_service.py  -  add_overview_facts()", [
            "One trusted line for the company, written by code.",
            "[S201] Annual report text: ...   marked as untrusted.",
            "The origin names the file, its upload day and the page.",
        ]),
        ("agents", "report_graph.py  -  write node, TEXT_RULES", [
            "The LLM is shown these lines only: no number of ours, no file name.",
            "It ends every sentence with the tag of the piece it is based on.",
        ]),
        ("services", "report_check_service.py  -  check_grounded(), check_negations() and seven more", [
            "Every sentence cites a piece, and every word of it stands in that piece.",
            "Numbers must be in the piece. A \"not\" may not get lost and may not be added.",
            "Comparing and judging words, reasons, forecasts and advice are refused,",
            "also when the piece itself uses them. So are \"we\" and \"our\".",
        ]),
        ("agents", "report_graph.py  -  rewrite node, then finish node", [
            "A text with problems goes back with the refused words, at most 2 times.",
            "A paragraph that still fails is taken out and counted.",
        ]),
        ("services", "report_service.py  -  build_report()", [
            "The section stands behind the summary, with a note: whose words these are,",
            "and whether the file was proven to be the company's or linked by a user.",
            "One footnote per page of the PDF. One more disclosure.",
            "No text left: the section is left out and the report says so.",
        ]),
    ]
    step_diagram(
        "19-business-overview",
        "Business overview: what the company does, in the words of its own annual report",
        "The text comes from an uploaded file, so it is untrusted: every word of the section must stand in the page it cites.",
        steps,
        [('Link the PDF to its company', 'document'),
         ('Find the linked report', 'database'),
         ('Search three questions', 'docsearch'),
         ('Choose and tidy the pieces', 'gear'),
         ('Pieces become source lines', 'hash'),
         ('LLM writes the text', 'chip'),
         ('Code checks every word', 'shield'),
         ('Rewrite, or take it out', 'gear'),
         ('Section, note and footnotes', 'log')],
    )


# 24. Diagram 20: the industry section of a report is copied from sentences of web pages
def industry_flow():
    steps = [
        ("services", "report_service.py  -  add_industry()", [
            "The industry and the country of the company come from the market data,",
            "for example \"Auto Parts\" and \"India\".",
            "No industry, no country, or no list of sites for the country (only India",
            "has one): nothing is searched, and the report says so.",
        ]),
        ("services", "report_industry_service.py  -  build_queries()", [
            "Two fixed searches: \"Auto Parts industry in India\", and the same with",
            "\"size revenue production exports\" behind it.",
            "\"Banks - Regional\" is searched as \"Banks\".",
            "Nothing a user typed and nothing from a file goes into a search.",
        ]),
        ("services", "web_search_service.py  -  search()", [
            "The search limits of the organization are checked first, and every search is recorded.",
            "Only the sites of the company's country and the sites that write about",
            "the whole world, only pages of the last year.",
            "One search is one credit of the search service.",
        ]),
        ("services", "report_industry_service.py  -  choose_pieces()", [
            "A page is used when its site is on these lists, it is not a page that lists",
            "other pages, a file or a paid announcement, it has a date that is at most",
            "one year old, and its title and link name no year long before that date.",
            "A page is used once, also when both searches found it.",
        ]),
        ("services", "report_industry_service.py  -  is_usable()", [
            "Whole sentences with a number only. Left out: a forecast, advice, a quote,",
            "\"we\", a sentence that leans on the one before it, speaks of one company",
            "or gives old numbers, and a sentence that cannot be copied without a refused word.",
            "A sentence of a world site must name the country or the world.",
            "At most 5 sentences of one page, 24 in all. Fewer than 3: no section.",
        ]),
        ("services", "report_material_service.py  -  add_industry_facts()", [
            "One trusted line for the company, written by code.",
            "[S301] Web page text: ...   one line for every sentence, marked as untrusted.",
            "The origin names the title, the link and the date of the page.",
        ]),
        ("agents", "report_graph.py  -  write node, WEB_RULES", [
            "The LLM is shown these lines only: no number of ours, no title, no link.",
            "It chooses sentences and copies them, each with the tag of its source.",
        ]),
        ("services", "report_check_service.py  -  check_copied() and ten more", [
            "A sentence is its source from the first word on, with nothing added,",
            "changed or left out. It may stop early only where a clause ends.",
            "One sentence, one source. Praise, rankings, reasons, forecasts and advice",
            "are refused, also when the page prints them.",
        ]),
        ("agents", "report_graph.py  -  rewrite node, then finish node", [
            "A text with problems goes back with the place where a sentence leaves",
            "its source, at most 2 times.",
            "A paragraph that still fails is taken out and counted.",
        ]),
        ("services", "report_service.py  -  build_report()", [
            "The section stands behind the business overview, with a note: whose words",
            "these are, and that the app did not check the pages themselves.",
            "One footnote per page: its title, its link and its date. One more disclosure.",
            "No text left: the section is left out and the report says so.",
        ]),
    ]
    step_diagram(
        "20-industry",
        "Industry: what web pages report about the industry of the company",
        "A web page is the least trusted source: the LLM copies whole sentences, and code compares each one with the sentence it cites.",
        steps,
        [('Industry and country', 'chart'),
         ('Two fixed searches', 'search'),
         ('Search the trusted sites', 'cloud'),
         ('Choose the pages', 'gear'),
         ('Choose the sentences', 'pieces'),
         ('Sentences become source lines', 'hash'),
         ('LLM copies sentences', 'chip'),
         ('Code compares every sentence', 'shield'),
         ('Rewrite, or take it out', 'gear'),
         ('Section, note and footnotes', 'log')],
    )


# 25. Diagram 21: the shareholding pattern is read from an uploaded annual report, by code alone
def shareholding_flow():
    steps = [
        ("client", "Browser  -  POST /companies/{ticker}/shareholding  with a document id", [
            "The PDF was uploaded before and must be \"ready\".",
            "No LLM and no embedding is called on this road: reading costs nothing.",
        ]),
        ("services", "shareholding_read_service.py  -  read_shareholding()   checks before anything is read", [
            "The document belongs to the organization of the user.",
            "A table that is already there may only be replaced by the person who read it in, or by an admin.",
        ]),
        ("services", "shareholding_read_service.py  -  known_facts()", [
            "The year ends we know for the company, and its number of shares at each of them.",
            "Both come from the market data and from the uploaded Excel file.",
        ]),
        ("integrations", "vector_store_client.py  -  get_pages_pieces()   then chunk_service.join_pieces()", [
            "Every page of the report is fetched, 50 pages in one request.",
            "A stored page is cut into pieces that repeat some lines.",
            "The repeated lines are taken out, so that no row is counted twice.",
        ]),
        ("services", "shareholding_service.py  -  is_heading() and dates_in()", [
            "A heading like \"Shareholding pattern as on March 31, 2026\".",
            "It must name exactly one date, and that date must be a year end we know.",
            "\"Distribution of shareholding\" is the table of holding sizes: it is not read.",
        ]),
        ("services", "shareholding_service.py  -  read_lines()", [
            "The rows from the heading down to the row \"Total\": a name, then the same number of columns in every row.",
            "A line of text between two rows that is not clearly the first part of a name: the table is not read.",
        ]),
        ("services", "shareholding_service.py  -  check_names(), check_percents(), check_shares()", [
            "The total row is 100, and the rows add up to it within the rounding of the printed digits.",
            "Share counts add up exactly, every percentage fits its share count,",
            "and the total is the number of shares we know for that year end (within 1%).",
            "Rows of holding sizes, sub totals or the same name twice: refused.",
        ]),
        ("services", "shareholding_read_service.py  -  scan_pages() and one_table_per_date()", [
            "A page read by OCR is not used. The report must name the company.",
            "The same table on two pages is saved once. Two different tables for one date: none is saved.",
        ]),
        ("repositories", "shareholding_repository.py  -  save_table()", [
            "Every row is saved with its name as printed, its percentage as printed, its share count and the page of the PDF.",
        ]),
        ("services", "Later: company_service.get_company_summary(), the report writer and the chat", [
            "The summary gives the tables. The report shows the two newest dates in one table and names the pages.",
            "The LLM writes no sentence about it, and the names are never shown to the LLM of the report.",
        ]),
    ]
    step_diagram(
        "21-shareholding",
        "Shareholding pattern: who holds the shares, read from the company's own annual report",
        "Code alone reads the table: no LLM call, no embedding call, no cost. A table is used only when it proves itself; the names are kept as printed.",
        steps,
        [('User asks to read a report', 'user'),
         ('May this user change it?', 'lock'),
         ('What we already know', 'database'),
         ('Every page, as it was printed', 'document'),
         ('The heading and its date', 'docsearch'),
         ('The rows down to Total', 'table'),
         ('The table must prove itself', 'shield'),
         ('One table for one date', 'gear'),
         ('Save with page and quote', 'database'),
         ('Shown as printed', 'check')],
    )


# 26. Diagram 22: a finished report is given as a PDF file, with charts drawn by code
def report_pdf_flow():
    steps = [
        ("services", "report_chart_service.py  -  yearly_charts()   when the report is built", [
            "The yearly numbers of the summary become the data of four charts:",
            "revenue, net income, margins, returns. The oldest year comes first.",
            "They are the numbers of the yearly table. A chart needs two years with a number.",
        ]),
        ("repositories", "report_repository.py  -  mark_done()", [
            "The chart data is saved inside the report, in its financial section.",
            "Numbers are saved, not pictures: a web page can draw the same charts later.",
        ]),
        ("client", "Browser  -  GET /reports/{id}/pdf with the login token", [
            "Any time after the report is done.",
            "No LLM is asked and nothing is fetched: a PDF costs nothing.",
        ]),
        ("api", "reports.py  -  get_report_pdf()", [
            "A report of another organization is \"not found\" (404).",
            "A report that is still being built, or that failed, has no PDF: 409 with one plain sentence.",
        ]),
        ("services", "report_pdf_service.py  -  read_content()", [
            "The saved report is read in the same shape the route GET /reports/{id} gives.",
            "A report that was saved before charts existed has none, and is printed without them.",
        ]),
        ("services", "chart_image_service.py  -  draw_chart()", [
            "Every chart becomes a PNG picture in memory.",
            "A year without a number is left empty, never drawn as zero.",
            "The axis always holds zero. One chart has one axis.",
            "A chart that cannot be drawn is left out; the report is still printed.",
        ]),
        ("services", "report_pdf_service.py  -  paragraph() and table_block()", [
            "Every text is written as plain text: words of the LLM or of an uploaded file can never change the page.",
            "A wide table is cut into parts of five value columns, and the first column is repeated.",
        ]),
        ("services", "report_pdf_service.py  -  build_pdf()", [
            "The order of the report: title, sections with their tables and charts,",
            "missing parts, notes about the data, sources, disclosures.",
            "Every page has a foot line: the company, the time of the report, the page number.",
        ]),
        ("client", "Browser  -  the file report-TICKER-date.pdf", [
            "Sent as a download.",
            "\"private, no-store\": no shared cache may keep a copy of it.",
        ]),
    ]
    step_diagram(
        "22-report-pdf",
        "Charts and PDF: a finished report as a file",
        "Code alone: the chart data is saved when the report is built, and the PDF is laid out from the saved report. No LLM call, no fetch, no cost.",
        steps,
        [('Chart data, with the report', 'chart'),
         ('Saved as numbers', 'database'),
         ('User asks for the PDF', 'user'),
         ('Whose report? Is it done?', 'lock'),
         ('Read the saved report', 'document'),
         ('Draw the charts', 'trend'),
         ('Text and tables', 'table'),
         ('Lay out the pages', 'log'),
         ('The PDF file', 'check')],
    )


# 27. Build all diagrams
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
    peers_flow()
    estimates_flow()
    annual_report_flow()
    component_map()
    report_flow()
    bank_ratio_flow()
    exchange_rate_flow()
    business_overview_flow()
    industry_flow()
    shareholding_flow()
    report_pdf_flow()
    print("Diagrams written to", OUTPUT_DIR)
