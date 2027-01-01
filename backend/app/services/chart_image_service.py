# This file draws one chart of a report as a PNG picture, for the PDF.
# It gets the chart as plain data (see report_chart_service.py): a title, the years
# and the numbers. It only draws. It never calculates or changes a number.

# 1. Imports
import re
import threading
from decimal import Decimal, InvalidOperation
from io import BytesIO

from matplotlib.figure import Figure
from matplotlib.patches import PathPatch
from matplotlib.path import Path
from matplotlib.ticker import FuncFormatter, MaxNLocator
from matplotlib.transforms import IdentityTransform

# 2. The size of one picture. Two of them stand side by side on an A4 page.
#    The picture has many more dots than a screen needs, so it stays sharp in print.
WIDTH_INCHES = 3.5
HEIGHT_INCHES = 2.35
DPI = 220

#    The part of the picture that holds the plot, as shares of the picture:
#    left, bottom, width, height. It is the same for every chart, so charts side by
#    side line up. The title, the unit and the legend stand above it.
PLOT_AREA = [0.13, 0.12, 0.81, 0.60]

# 3. The colours. One set for all charts, so a report looks like one piece.
SURFACE = "#ffffff"        # the background
INK = "#191919"            # title and values
INK_SECONDARY = "#666666"  # unit, legend, labels of the axes
GRID = "#e7e7e7"
BASELINE = "#c2c2c2"
#    The colours of the series, in fixed order: blue, then orange. A series takes the
#    colour of its slot, so it keeps its colour when another series is left out.
#    The pair was checked for readers who do not see colours well (it passes). Orange is
#    light on a white page: that is why a chart also has a legend, and the report a table.
SERIES_COLOURS = ["#257de0", "#f47230"]

# 4. The sizes of the marks, in points (1 point = 1/72 inch)
LINE_WIDTH = 1.5
MARKER_SIZE = 7.0
MARKER_RING = 1.5       # a ring in the background colour keeps a dot apart from a line
COLUMN_MAX_WIDTH = 18.0  # a column never fills its whole slot
COLUMN_SHARE = 0.62      # the share of its slot that a column takes
COLUMN_RADIUS = 3.0      # the rounded corners at the top of a column
TITLE_SIZE = 9.0
TEXT_SIZE = 7.0
AXIS_TEXT_SIZE = 6.5
#    two value labels at the end of two lines need this much room, or neither is written
MIN_LABEL_GAP = 9.0
#    room right of the last point of a line, for its value
END_LABEL_ROOM = 30.0

#    With more years than this, a year is written short: FY17 and not FY2017
MAX_LONG_LABELS = 6
#    The width of one letter of an axis label, as a share of the size of the text,
#    and the room two labels need between them (in points). Both only decide whether
#    every year gets a label or every second one.
LETTER_WIDTH = 0.62
LABEL_GAP = 3.0

#    matplotlib is not made for many threads at once; the server has several.
#    So one chart is drawn at a time.
DRAW_LOCK = threading.Lock()


# 5. One saved value back to a number. None stays None: it is a gap in the chart.
def to_number(text) -> float | None:
    if text is None:
        return None
    try:
        number = Decimal(str(text))
    except InvalidOperation:
        return None
    # "NaN" and "Infinity" are not numbers we can draw
    if not number.is_finite():
        return None
    return float(number)


# 6. A year label that fits under a narrow column: "FY2017" becomes "FY17"
def short_label(label: str) -> str:
    if re.fullmatch(r"FY\d{4}", label):
        return "FY" + label[-2:]
    return label


#    The labels under the plot. When they would touch, only every second year is
#    written, counted back from the newest year, so the newest always has its label.
def axis_labels(labels: list[str], slot_width: float) -> list[str]:
    names = labels
    if len(labels) > MAX_LONG_LABELS:
        names = [short_label(label) for label in labels]
    longest = max(len(name) for name in names)
    if longest * AXIS_TEXT_SIZE * LETTER_WIDTH + LABEL_GAP <= slot_width:
        return names
    newest = len(names) - 1
    return [name if (newest - place) % 2 == 0 else "" for place, name in enumerate(names)]


# 7. A number on the axis. Below 10,000 it is written in full (2,500); an axis that
#    reaches 10,000 is written short (10K, 20K), and one that reaches a million 1M, 2M.
def axis_number(value: float, top: float) -> str:
    if value == 0:
        return "0"
    if top >= 1_000_000:
        return f"{value / 1_000_000:g}M"
    if top >= 10_000:
        return f"{value / 1_000:g}K"
    return f"{value:,.10g}"


# 8. The value written on a chart. The exact number is in the table of the report;
#    here a large amount is rounded to a whole number so that it fits above a column.
def value_label(value: float, unit: str) -> str:
    if unit == "%":
        return f"{value:.2f}%"
    if abs(value) >= 100:
        return f"{value:,.0f}"
    return f"{value:,.2f}"


# 9. The lowest and the highest number of the axis.
#    The axis always holds zero, so the height of a column and the place of a line
#    can be read honestly. Room is left at the end where the values stand.
def axis_limits(numbers: list[float]) -> tuple[float, float]:
    low = min(0.0, min(numbers))
    high = max(0.0, max(numbers))
    span = high - low
    # every number is zero: any scale will do
    if span == 0:
        return 0.0, 1.0
    if high > 0:
        high += span * 0.16
    if low < 0:
        low -= span * 0.16
    return low, high


# 10. Draw one column: square on the baseline, rounded at its data end.
#     It is drawn in the dots of the picture, so the corners stay round.
def add_column(ax, position: float, value: float, width: float, colour: str) -> None:
    scale = ax.figure.dpi / 72  # dots per point
    half = width * scale / 2
    centre, base = ax.transData.transform((position, 0))
    tip = ax.transData.transform((position, value))[1]
    radius = min(COLUMN_RADIUS * scale, half, abs(tip - base))
    # the corners are rounded away from the baseline: up for a profit, down for a loss
    inner = tip - radius if tip >= base else tip + radius
    left = centre - half
    right = centre + half
    path = Path(
        [
            (left, base), (left, inner), (left, tip), (left + radius, tip),
            (right - radius, tip), (right, tip), (right, inner), (right, base), (left, base),
        ],
        [
            Path.MOVETO, Path.LINETO, Path.CURVE3, Path.CURVE3,
            Path.LINETO, Path.CURVE3, Path.CURVE3, Path.LINETO, Path.CLOSEPOLY,
        ],
    )
    patch = PathPatch(path, transform=IdentityTransform(), facecolor=colour, edgecolor="none")
    ax.figure.add_artist(patch)


# 11. Columns: one column for every year that has a number
def draw_columns(ax, series: list[dict], unit: str, slot_width: float) -> None:
    # a chart of columns has one series (see YEARLY_CHARTS); more would need a group
    first = series[0]
    colour = SERIES_COLOURS[first["slot"]]
    width = min(COLUMN_MAX_WIDTH, slot_width * COLUMN_SHARE)
    last = None
    for position, value in enumerate(first["numbers"]):
        if value is None:
            continue
        add_column(ax, position, value, width, colour)
        last = (position, value)

    # the newest value is written at its column; the other values are in the table
    position, value = last
    above = value >= 0
    ax.annotate(
        value_label(value, unit), (position, value),
        xytext=(0, 3 if above else -3), textcoords="offset points",
        ha="center", va="bottom" if above else "top",
        fontsize=TEXT_SIZE, color=INK,
    )


#     Do the value labels at the ends of the lines fit? heights are the places of the
#     labels from the bottom of the picture, in points. Two labels that touch are worse
#     than none: then no label is written, and the table of the report has the numbers.
def labels_fit(heights: list[float]) -> bool:
    ordered = sorted(heights)
    for lower, upper in zip(ordered, ordered[1:]):
        if upper - lower < MIN_LABEL_GAP:
            return False
    return True


# 12. Lines: one line for every series. A year without a number breaks the line.
def draw_lines(ax, series: list[dict], unit: str) -> None:
    ends = []
    for one in series:
        colour = SERIES_COLOURS[one["slot"]]
        heights = [float("nan") if value is None else value for value in one["numbers"]]
        ax.plot(
            range(len(heights)), heights,
            color=colour, linewidth=LINE_WIDTH, label=one["name"],
            marker="o", markersize=MARKER_SIZE,
            markeredgecolor=SURFACE, markeredgewidth=MARKER_RING,
            solid_capstyle="round", solid_joinstyle="round",
        )
        # the newest value of this series, for the label at the end of the line
        for position in range(len(one["numbers"]) - 1, -1, -1):
            if one["numbers"][position] is not None:
                ends.append((position, one["numbers"][position]))
                break

    # the value at the end of every line, but only when the labels do not run into each other
    scale = ax.figure.dpi / 72
    heights = [ax.transData.transform((0, value))[1] / scale for position, value in ends]
    if not labels_fit(heights):
        return
    for position, value in ends:
        ax.annotate(
            value_label(value, unit), (position, value),
            xytext=(6, 0), textcoords="offset points",
            ha="left", va="center", fontsize=TEXT_SIZE, color=INK,
        )


# 13. Draw one chart. Returns the PNG picture, or None when there is nothing to draw:
#     no number at all, a kind of chart we do not know, or a series without a colour.
def draw_chart(chart: dict) -> bytes | None:
    # 13a. the numbers of every series
    labels = list(chart.get("labels") or [])
    series = []
    numbers = []
    for one in chart.get("series") or []:
        values = [to_number(value) for value in one.get("values") or []]
        slot = one.get("slot", 0)
        # a series must have one value for every year, and a colour for its slot
        if len(values) != len(labels) or not 0 <= slot < len(SERIES_COLOURS):
            return None
        series.append({"name": str(one.get("name", "")), "slot": slot, "numbers": values})
        numbers += [value for value in values if value is not None]
    kind = chart.get("kind")
    if not numbers or kind not in ("columns", "lines"):
        return None
    # columns are drawn for one series only; a second one would be lost without a word
    if kind == "columns" and len(series) != 1:
        return None
    unit = str(chart.get("unit", ""))

    with DRAW_LOCK:
        # 13b. the empty picture, with the title and the unit above the plot
        figure = Figure(figsize=(WIDTH_INCHES, HEIGHT_INCHES), dpi=DPI, facecolor=SURFACE)
        figure.text(0.035, 0.955, str(chart.get("title", "")), fontsize=TITLE_SIZE,
                    fontweight="bold", color=INK, va="top", ha="left")
        figure.text(0.035, 0.865, unit, fontsize=TEXT_SIZE, color=INK_SECONDARY,
                    va="top", ha="left")
        ax = figure.add_axes(PLOT_AREA)
        ax.set_facecolor(SURFACE)

        # 13c. the scales. A chart of lines leaves room on the right for the values.
        plot_width = WIDTH_INCHES * 72 * PLOT_AREA[2]
        slots = float(len(labels))
        if kind == "lines":
            slots += END_LABEL_ROOM * len(labels) / (plot_width - END_LABEL_ROOM)
        ax.set_xlim(-0.5, slots - 0.5)
        low, high = axis_limits(numbers)
        ax.set_ylim(low, high)

        # 13d. the axes: thin grey lines that stay in the background
        for side in ("top", "right", "left", "bottom"):
            ax.spines[side].set_visible(False)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda value, place: axis_number(value, high)))
        ax.grid(axis="y", color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.axhline(0, color=BASELINE, linewidth=0.8)
        ax.tick_params(axis="both", length=0, labelsize=AXIS_TEXT_SIZE, labelcolor=INK_SECONDARY)
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(axis_labels(labels, plot_width / slots))

        # 13e. the marks
        if kind == "columns":
            draw_columns(ax, series, unit, plot_width / slots)
        else:
            draw_lines(ax, series, unit)

        # 13f. the legend, when there is more than one series to tell apart
        if len(series) > 1:
            ax.legend(
                loc="lower left", bbox_to_anchor=(-0.02, 1.0), ncol=len(series),
                frameon=False, fontsize=TEXT_SIZE, labelcolor=INK_SECONDARY,
                handlelength=1.5, handletextpad=0.5, columnspacing=1.4, borderaxespad=0.2,
            )

        # 13g. the picture as PNG bytes, in the same number of dots it was laid out for
        buffer = BytesIO()
        figure.savefig(buffer, format="png", dpi=DPI, facecolor=SURFACE)
        return buffer.getvalue()
