# Tests for drawing a chart as a PNG picture.
# Small made-up charts (test data) only. A picture is checked by its size and by the
# colours of its dots: where a column must stand, and where none may stand.
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from PIL import Image

from app.services import chart_image_service
from app.services.chart_image_service import DPI, HEIGHT_INCHES, PLOT_AREA, WIDTH_INCHES

BLUE = (0x25, 0x7D, 0xE0)
ORANGE = (0xF4, 0x72, 0x30)
YEARS = ["FY2023", "FY2024", "FY2025", "FY2026"]


# 1. Helpers: made-up charts (test data)
def column_chart(values: list, labels: list | None = None) -> dict:
    return {
        "key": "revenue", "title": "Revenue (test data)", "kind": "columns", "unit": "INR crore",
        "labels": labels or YEARS,
        "series": [{"name": "Revenue", "slot": 0, "values": values}],
    }


def line_chart(first: list | None, second: list | None) -> dict:
    series = []
    if first is not None:
        series.append({"name": "EBITDA margin", "slot": 0, "values": first})
    if second is not None:
        series.append({"name": "Net margin", "slot": 1, "values": second})
    return {
        "key": "margins", "title": "Margins (test data)", "kind": "lines", "unit": "%",
        "labels": YEARS, "series": series,
    }


# 2. Helpers: look at the dots of a picture
def open_picture(data: bytes) -> Image.Image:
    return Image.open(BytesIO(data)).convert("RGB")


#    how many dots of the picture have exactly this colour
def count_colour(picture: Image.Image, colour: tuple) -> int:
    for count, dot in picture.getcolors(picture.width * picture.height):
        if dot == colour:
            return count
    return 0


#    the dot column in the middle of the slot of one year (columns only)
def slot_middle(place: int, slots: int) -> int:
    width = WIDTH_INCHES * DPI
    return round(width * (PLOT_AREA[0] + PLOT_AREA[2] * (place + 0.5) / slots))


#    the rows (from the top) of the dots of one colour in one dot column
def rows_with_colour(picture: Image.Image, x: int, colour: tuple) -> list[int]:
    return [y for y in range(picture.height) if picture.getpixel((x, y)) == colour]


#    The sizes of a picture in dots, and the rows where the plot starts and ends
PICTURE_WIDTH = round(WIDTH_INCHES * DPI)
PICTURE_HEIGHT = round(HEIGHT_INCHES * DPI)
PLOT_TOP = round(PICTURE_HEIGHT * (1 - PLOT_AREA[1] - PLOT_AREA[3]))
PLOT_BOTTOM = round(PICTURE_HEIGHT * (1 - PLOT_AREA[1]))


#    how many dots in a part of the picture are at least this dark.
#    A box is (left, top, right, bottom). The written values and the title are
#    nearly black (darkest 70); the unit and the labels of the axes are grey (140);
#    the grid is much lighter than both.
def count_dark(picture: Image.Image, box: tuple, darkest: int = 70) -> int:
    part = picture.crop(box)
    return sum(count for count, dot in part.getcolors(part.width * part.height) if max(dot) < darkest)


def count_colour_in(picture: Image.Image, box: tuple, colour: tuple) -> int:
    return count_colour(picture.crop(box), colour)


#    the part of the plot that belongs to one year (columns only)
def slot_box(place: int, slots: int) -> tuple:
    left = round(PICTURE_WIDTH * (PLOT_AREA[0] + PLOT_AREA[2] * place / slots))
    right = round(PICTURE_WIDTH * (PLOT_AREA[0] + PLOT_AREA[2] * (place + 1) / slots))
    return left, PLOT_TOP, right, PLOT_BOTTOM


#    the dot column of one year in a chart of lines. A chart of lines keeps room on
#    the right for the values, so its years stand closer together than its width says.
def line_x(place: float, years: int) -> int:
    plot_width = WIDTH_INCHES * 72 * PLOT_AREA[2]
    room = chart_image_service.END_LABEL_ROOM
    slots = years + room * years / (plot_width - room)
    return round(PICTURE_WIDTH * (PLOT_AREA[0] + PLOT_AREA[2] * (place + 0.5) / slots))


# 3. A chart is a PNG picture of the size the PDF lays it out for
def test_a_chart_is_a_png_of_the_fixed_size():
    data = chart_image_service.draw_chart(column_chart(["100", "150", "120", "180"]))

    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    picture = open_picture(data)
    assert picture.size == (round(WIDTH_INCHES * DPI), round(HEIGHT_INCHES * DPI))
    # the background is white
    assert picture.getpixel((2, 2)) == (255, 255, 255)


# 4. Every year with a number gets a column in the colour of the first slot
def test_every_year_with_a_number_gets_a_column():
    picture = open_picture(chart_image_service.draw_chart(column_chart(["100", "150", "120", "180"])))

    for place in range(4):
        assert rows_with_colour(picture, slot_middle(place, 4), BLUE)
    assert count_colour(picture, ORANGE) == 0


# 5. A year without a number gets no column: a gap is never drawn as zero or as a bar
def test_a_year_without_a_number_gets_no_column():
    picture = open_picture(chart_image_service.draw_chart(column_chart(["100", None, "120", "180"])))

    assert rows_with_colour(picture, slot_middle(0, 4), BLUE)
    assert rows_with_colour(picture, slot_middle(1, 4), BLUE) == []
    assert rows_with_colour(picture, slot_middle(2, 4), BLUE)


# 6. A higher number gives a higher column, and all columns stand on the same line
def test_a_higher_number_gives_a_higher_column():
    picture = open_picture(chart_image_service.draw_chart(column_chart(["100", "200", "50", "400"])))

    rows = [rows_with_colour(picture, slot_middle(place, 4), BLUE) for place in range(4)]
    heights = [len(one) for one in rows]
    assert heights[3] > heights[1] > heights[0] > heights[2]
    # twice the number, twice the height. The soft edge of a column is not counted
    # as blue, so a little is allowed.
    assert heights[1] / heights[0] == pytest.approx(2, rel=0.04)
    assert heights[3] / heights[0] == pytest.approx(4, rel=0.04)
    # the foot of every column is on the same row: the zero line
    feet = {max(one) for one in rows}
    assert max(feet) - min(feet) <= 1


# 7. A loss is drawn below the zero line, a profit above it
def test_a_loss_is_drawn_below_the_zero_line():
    picture = open_picture(chart_image_service.draw_chart(column_chart(["100", "-50", "100", "100"])))

    profit = rows_with_colour(picture, slot_middle(0, 4), BLUE)
    loss = rows_with_colour(picture, slot_middle(1, 4), BLUE)
    # rows are counted from the top: the loss starts where the profit ends
    assert min(loss) >= max(profit) - 1
    assert len(profit) / len(loss) == pytest.approx(2, rel=0.06)


# 8. A series keeps the colour of its slot when the other series is not there
def test_a_series_keeps_the_colour_of_its_slot():
    both = open_picture(chart_image_service.draw_chart(
        line_chart(["10", "12", "11", "14"], ["5", "6", "4", "7"])
    ))
    second_only = open_picture(chart_image_service.draw_chart(line_chart(None, ["5", "6", "4", "7"])))

    assert count_colour(both, BLUE) > 0
    assert count_colour(both, ORANGE) > 0
    assert count_colour(second_only, ORANGE) > 0
    assert count_colour(second_only, BLUE) == 0


# 9. A line with a gap is drawn, and it has less ink than the whole line
def test_a_line_with_a_gap_is_drawn():
    whole = open_picture(chart_image_service.draw_chart(line_chart(["10", "12", "11", "14"], None)))
    broken = open_picture(chart_image_service.draw_chart(line_chart(["10", None, "11", "14"], None)))

    assert 0 < count_colour(broken, BLUE) < count_colour(whole, BLUE)


# 10. The same chart gives the same picture every time
def test_the_same_chart_gives_the_same_picture():
    chart = line_chart(["10", "12", "11", "14"], ["5", "6", "4", "7"])

    assert chart_image_service.draw_chart(chart) == chart_image_service.draw_chart(chart)


# 11. Several requests at once: every one gets the right picture
def test_charts_drawn_at_the_same_time_do_not_mix():
    columns = column_chart(["100", "150", "120", "180"])
    lines = line_chart(["10", "12", "11", "14"], ["5", "6", "4", "7"])
    alone = [chart_image_service.draw_chart(columns), chart_image_service.draw_chart(lines)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        together = list(pool.map(chart_image_service.draw_chart, [columns, lines] * 4))

    assert together == alone * 4


# 12. Nothing to draw gives None, never a picture of nothing and never a crash
@pytest.mark.parametrize(
    "chart",
    [
        # no number at all
        column_chart([None, None, None, None]),
        # text where a number should be counts as missing
        column_chart(["abc", "", "NaN", "Infinity"]),
        # no series
        {"kind": "lines", "labels": YEARS, "series": []},
        # a kind of chart we do not draw
        {**column_chart(["1", "2", "3", "4"]), "kind": "pie"},
        # a series that does not have one value for every year
        column_chart(["1", "2", "3"]),
        # a slot that has no colour
        {**line_chart(["1", "2", "3", "4"], None), "series": [{"name": "x", "slot": 2, "values": ["1", "2", "3", "4"]}]},
        {**line_chart(["1", "2", "3", "4"], None), "series": [{"name": "x", "slot": -1, "values": ["1", "2", "3", "4"]}]},
        # columns are drawn for one series only
        {**line_chart(["1", "2", "3", "4"], ["4", "3", "2", "1"]), "kind": "columns"},
        {},
    ],
)
def test_nothing_to_draw_gives_none(chart):
    assert chart_image_service.draw_chart(chart) is None


# 13. Odd but real data is drawn: all zeros, one number, very large and very small numbers
@pytest.mark.parametrize(
    "values",
    [
        ["0", "0", "0", "0"],
        [None, None, "5", None],
        ["162990.5", "178650.25", "1999999.99", "2500000"],
        ["0.01", "0.02", "-0.01", "0.03"],
        ["-5", "-10", "-2", "-8"],
    ],
)
def test_odd_numbers_are_still_drawn(values):
    assert chart_image_service.draw_chart(column_chart(values))[:4] == b"\x89PNG"
    assert chart_image_service.draw_chart(line_chart(values, None))[:4] == b"\x89PNG"


# 14. Ten years fit as well as two
def test_many_years_and_few_years_are_drawn():
    ten = [f"FY{year}" for year in range(2017, 2027)]
    values = [str(100 + 10 * place) for place in range(10)]

    picture = open_picture(chart_image_service.draw_chart(column_chart(values, ten)))
    for place in range(10):
        assert rows_with_colour(picture, slot_middle(place, 10), BLUE)

    two = chart_image_service.draw_chart(column_chart(["1", "2"], ["FY2025", "FY2026"]))
    assert two[:4] == b"\x89PNG"


# 15. A saved value becomes a number; what is not a number is a gap
def test_to_number():
    assert chart_image_service.to_number("12.5") == 12.5
    assert chart_image_service.to_number("-73.45") == -73.45
    assert chart_image_service.to_number("0.00") == 0.0
    assert chart_image_service.to_number(7) == 7.0
    assert chart_image_service.to_number(None) is None
    assert chart_image_service.to_number("abc") is None
    assert chart_image_service.to_number("") is None
    assert chart_image_service.to_number("NaN") is None
    assert chart_image_service.to_number("Infinity") is None
    assert chart_image_service.to_number("-Infinity") is None


# 16. The numbers on the axis: in full below 10,000, short from there on
def test_axis_number():
    number = chart_image_service.axis_number

    assert number(0, 3000) == "0"
    assert number(0, 180000) == "0"
    assert number(2500, 3000) == "2,500"
    assert number(0.5, 1) == "0.5"
    assert number(-6, 12) == "-6"
    assert number(9000, 9999) == "9,000"
    assert number(10000, 10000) == "10K"
    assert number(60000, 180000) == "60K"
    assert number(2500, 12000) == "2.5K"
    assert number(1500000, 2000000) == "1.5M"
    assert number(500000, 2000000) == "0.5M"


# 17. The value written on a chart
def test_value_label():
    label = chart_image_service.value_label

    assert label(12.5, "%") == "12.50%"
    assert label(-4.2, "%") == "-4.20%"
    assert label(250.0, "%") == "250.00%"
    # a large amount is rounded to a whole number, a small one keeps its decimals
    assert label(2611.59, "INR crore") == "2,612"
    assert label(178650.25, "INR crore") == "178,650"
    assert label(45.5, "INR crore") == "45.50"
    assert label(-80.25, "USD million") == "-80.25"
    assert label(-1500.4, "USD million") == "-1,500"


# 18. The labels of the years: written short when there are many, and only every
#     second one when they would touch; the newest year always keeps its label
def test_axis_labels():
    labels = chart_image_service.axis_labels
    six = [f"FY{year}" for year in range(2021, 2027)]
    ten = [f"FY{year}" for year in range(2017, 2027)]

    assert chart_image_service.short_label("FY2017") == "FY17"
    assert chart_image_service.short_label("2017") == "2017"
    assert chart_image_service.short_label("FY2017 (year ended 2017-03-31)") == "FY2017 (year ended 2017-03-31)"
    # up to six years: written in full
    assert labels(six, 40.0) == six
    # ten years with room: short, all of them
    assert labels(ten, 20.4) == ["FY17", "FY18", "FY19", "FY20", "FY21", "FY22", "FY23", "FY24", "FY25", "FY26"]
    # ten years without room: every second one, and the newest is there
    assert labels(ten, 17.0) == ["", "FY18", "", "FY20", "", "FY22", "", "FY24", "", "FY26"]
    # nine years without room: the newest is there as well
    assert labels(ten[1:], 17.0) == ["FY18", "", "FY20", "", "FY22", "", "FY24", "", "FY26"]


# 19. The axis always holds zero, and leaves room where the values are written
def test_axis_limits():
    limits = chart_image_service.axis_limits

    low, high = limits([100.0, 400.0])
    assert low == 0.0
    assert high > 400.0
    low, high = limits([-50.0, 100.0])
    assert low < -50.0
    assert high > 100.0
    low, high = limits([-10.0, -2.0])
    assert low < -10.0
    assert high == 0.0
    # every number is zero: a scale is still there
    assert limits([0.0, 0.0]) == (0.0, 1.0)


# 20. Two value labels at the end of two lines: written only when they do not touch
def test_labels_fit():
    fit = chart_image_service.labels_fit
    gap = chart_image_service.MIN_LABEL_GAP

    assert fit([]) is True
    assert fit([50.0]) is True
    assert fit([50.0, 50.0 + gap]) is True
    assert fit([50.0 + gap, 50.0]) is True
    assert fit([50.0, 50.0 + gap - 0.5]) is False
    assert fit([50.0, 50.0]) is False
    # three labels: one pair too close is enough
    assert fit([10.0, 40.0, 41.0]) is False


# 21. The value is written at the newest year that HAS a number.
#     A newest year without a number gets no column and no "0.00".
def test_the_value_is_written_at_the_newest_year_with_a_number():
    whole = open_picture(chart_image_service.draw_chart(column_chart(["100", "150", "120", "180"])))
    newest_missing = open_picture(chart_image_service.draw_chart(column_chart(["100", "150", "120", None])))

    # all four years: the value stands above the last column, and above no other
    assert count_dark(whole, slot_box(3, 4)) > 0
    for place in range(3):
        assert count_dark(whole, slot_box(place, 4)) == 0
    # the newest year is missing: the value stands above the third column,
    # and the place of the fourth year stays empty
    assert count_dark(newest_missing, slot_box(2, 4)) > 0
    assert count_dark(newest_missing, slot_box(3, 4)) == 0
    assert count_colour_in(newest_missing, slot_box(3, 4), BLUE) == 0


# 22. A loss has its value written below its column, not inside it
def test_the_value_of_a_loss_is_written_below_its_column():
    picture = open_picture(chart_image_service.draw_chart(column_chart(["100", "100", "100", "-50"])))

    left, top, right, bottom = slot_box(3, 4)
    loss = rows_with_colour(picture, slot_middle(3, 4), BLUE)
    # nothing is written above the zero line, and something below the end of the column
    assert count_dark(picture, (left, top, right, min(loss))) == 0
    assert count_dark(picture, (left, max(loss) + 1, right, bottom)) > 0


# 23. Two lines have a legend above the plot, in their two colours; one line has none
def test_only_a_chart_with_two_series_has_a_legend():
    both = open_picture(chart_image_service.draw_chart(
        line_chart(["10", "12", "11", "14"], ["5", "6", "4", "7"])
    ))
    one = open_picture(chart_image_service.draw_chart(line_chart(["10", "12", "11", "14"], None)))
    # the band between the unit and the plot: the legend stands there
    band = (0, PLOT_TOP - 45, PICTURE_WIDTH, PLOT_TOP - 2)

    assert count_colour_in(both, band, BLUE) > 0
    assert count_colour_in(both, band, ORANGE) > 0
    assert count_dark(both, band, darkest=140) > 0
    assert count_colour_in(one, band, BLUE) == 0
    assert count_dark(one, band, darkest=140) == 0


# 24. The values at the ends of two lines are written when there is room for both,
#     and neither is written when the two would run into each other
def test_end_values_are_left_out_when_they_would_touch():
    apart = open_picture(chart_image_service.draw_chart(
        line_chart(["10", "12", "11", "14"], ["5", "6", "4", "7"])
    ))
    close = open_picture(chart_image_service.draw_chart(
        line_chart(["10", "12", "11", "14"], ["5", "6", "4", "13.9"])
    ))
    # right of the last dots, inside the plot
    room = (line_x(3, 4) + 14, PLOT_TOP, PICTURE_WIDTH, PLOT_BOTTOM)

    assert count_dark(apart, room) > 0
    assert count_dark(close, room) == 0
    # the lines themselves are drawn in both pictures
    assert count_colour(close, BLUE) > 0
    assert count_colour(close, ORANGE) > 0


# 25. A chart says what it shows: its title and its unit are written above the plot
def test_the_title_and_the_unit_are_written():
    chart = column_chart(["100", "150", "120", "180"])
    named = open_picture(chart_image_service.draw_chart(chart))
    no_title = open_picture(chart_image_service.draw_chart({**chart, "title": ""}))
    no_unit = open_picture(chart_image_service.draw_chart({**chart, "unit": ""}))
    title_band = (0, 0, PICTURE_WIDTH, 62)
    unit_band = (0, 64, PICTURE_WIDTH, 98)

    assert count_dark(named, title_band) > 0
    assert count_dark(named, unit_band, darkest=140) > 0
    assert count_dark(no_title, title_band) == 0
    assert count_dark(no_unit, unit_band, darkest=140) == 0


# 26. Two years next to each other are joined by a line; a year without a number is
#     not: the line stops before it and starts again after it
def test_a_line_joins_only_years_that_have_a_number():
    whole = open_picture(chart_image_service.draw_chart(line_chart(["10", "12", "11", "14"], None)))
    broken = open_picture(chart_image_service.draw_chart(line_chart(["10", None, "11", "14"], None)))

    # halfway between two years there is no dot, only the line
    for place in (0.5, 1.5, 2.5):
        assert rows_with_colour(whole, line_x(place, 4), BLUE)
    assert rows_with_colour(broken, line_x(0.5, 4), BLUE) == []
    assert rows_with_colour(broken, line_x(1, 4), BLUE) == []
    assert rows_with_colour(broken, line_x(1.5, 4), BLUE) == []
    assert rows_with_colour(broken, line_x(2.5, 4), BLUE)
    # the years that have a number still have their dots
    assert rows_with_colour(broken, line_x(0, 4), BLUE)
    assert rows_with_colour(broken, line_x(2, 4), BLUE)


# 27. Columns follow their slot too: columns in the second slot are orange
def test_columns_take_the_colour_of_their_slot():
    chart = column_chart(["100", "150", "120", "180"])
    chart["series"][0]["slot"] = 1
    picture = open_picture(chart_image_service.draw_chart(chart))

    for place in range(4):
        assert rows_with_colour(picture, slot_middle(place, 4), ORANGE)
    assert count_colour(picture, BLUE) == 0


# 28. A column never fills its whole slot: it is narrow, and two columns stand apart.
#     With few years a column is at most 18 points wide; with many years it takes
#     its share of the slot.
@pytest.mark.parametrize("years", [4, 10])
def test_columns_are_narrow_and_stand_apart(years):
    labels = [f"FY{2027 - years + place}" for place in range(years)]
    values = [str(100 + 10 * place) for place in range(years)]
    picture = open_picture(chart_image_service.draw_chart(column_chart(values, labels)))

    # a row of dots a little above the zero line: every column crosses it
    row = max(rows_with_colour(picture, slot_middle(0, years), BLUE)) - 10
    one_point = DPI / 72  # dots in one point
    for place in range(years):
        left, top, right, bottom = slot_box(place, years)
        blue = [x for x in range(left, right) if picture.getpixel((x, row)) == BLUE]
        assert len(blue) > 0
        assert len(blue) <= chart_image_service.COLUMN_MAX_WIDTH * one_point + 1
        assert len(blue) <= (right - left) * chart_image_service.COLUMN_SHARE + 1
        # the edges of the slot are empty: there is room between two columns
        assert picture.getpixel((left, row)) != BLUE
        assert picture.getpixel((right - 1, row)) != BLUE
