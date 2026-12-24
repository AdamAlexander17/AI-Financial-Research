# Tests for the last part of the annual report feature:
# - the saved numbers go into the company summary (days payable, cash conversion cycle)
# - the profit before exceptional items is only kept when the page proves it
# - ROCE before exceptional items uses that printed profit
# The market data is FAKE (test data). No LLM and no search is called here.
from datetime import date
from decimal import Decimal

import pytest

from app.integrations import market_data_client
from app.integrations.market_data_client import FinancialValue
from app.repositories import annual_report_repository
from app.services import annual_report_service, company_service, ratio_service
from app.services.annual_report_service import CheckedValue, keep_proven_profit
from app.tools.company_tools import format_summary
from tests.test_annual_report_repository import make_owner
from tests.test_companies import fake_market

FY26 = date(2026, 3, 31)
FY25 = date(2025, 3, 31)


# 1. Market data of a sample company (test data): two years, no payables
@pytest.fixture
def sample_market(monkeypatch, fake_market):
    def values(ticker):
        return [
            FinancialValue("income", "revenue", FY26, Decimal("1000")),
            FinancialValue("income", "cost_of_goods_sold", FY26, Decimal("730")),
            FinancialValue("income", "pretax_income", FY26, Decimal("90")),
            FinancialValue("income", "interest_expense", FY26, Decimal("10")),
            FinancialValue("balance", "receivables", FY26, Decimal("100")),
            FinancialValue("balance", "inventory", FY26, Decimal("73")),
            FinancialValue("balance", "total_equity", FY26, Decimal("400")),
            FinancialValue("balance", "total_debt", FY26, Decimal("100")),
            FinancialValue("income", "revenue", FY25, Decimal("800")),
            FinancialValue("balance", "total_equity", FY25, Decimal("400")),
            FinancialValue("balance", "total_debt", FY25, Decimal("100")),
        ]

    monkeypatch.setattr(market_data_client, "get_financial_values", values)


# 2. Helper: save one annual report number for an owner
def save(db, owner, item: str, value: str, page_number: int = 201):
    annual_report_repository.save_value(
        db, organization_id=owner[0], company_id=owner[2], document_id=owner[3],
        created_by=owner[1], item=item, period_end=FY26, value=Decimal(value),
        page_number=page_number, quote=value, unit="rupees",
    )
    db.commit()


def newest_year(summary):
    return summary["years"][0]


# 3. Without annual report numbers the two ratios are "not available"
def test_days_payable_is_empty_without_the_annual_report(db_session, sample_market):
    owner = make_owner(db_session, "Org A")

    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])

    assert newest_year(summary).days_payable is None
    assert newest_year(summary).cash_conversion_cycle is None
    assert summary["financials"].annual_report_sources == []


# 4. With the payables of the annual report, days payable and the cycle are calculated
def test_annual_report_payables_give_days_payable(db_session, sample_market):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner, "payables", "73")

    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])
    year = newest_year(summary)

    # 73 / 730 * 365 = 36.5 days; debtors 36.5 + stock 36.5 - payables 36.5 = 36.5
    assert round(year.days_payable, 2) == Decimal("36.50")
    assert round(year.cash_conversion_cycle, 2) == Decimal("36.50")
    # the source names the page
    assert summary["financials"].annual_report_sources == [
        "payables (year ended 2026-03-31): Annual report (uploaded), page 201"
    ]


# 5. The numbers of one organization never show up for another one, or without one
def test_annual_report_numbers_stay_inside_the_organization(db_session, sample_market):
    first = make_owner(db_session, "Org A")
    second = make_owner(db_session, "Org B")
    save(db_session, first, "payables", "73")

    for organization_id in (second[0], None):
        summary = company_service.get_company_summary(db_session, "SAMPLE", organization_id)
        assert newest_year(summary).days_payable is None
        assert summary["financials"].annual_report_sources == []


# 6. After deleting the numbers the ratios are "not available" again
def test_deleting_the_numbers_empties_the_ratios_again(db_session, sample_market):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner, "payables", "73")

    annual_report_repository.delete_values(db_session, owner[0], owner[2])
    db_session.commit()

    summary = company_service.get_company_summary(db_session, "SAMPLE", owner[0])
    assert newest_year(summary).days_payable is None


# 7. ROCE before exceptional items uses the printed profit; the normal ROCE stays as it was
def test_roce_before_exceptional_items(db_session, sample_market):
    owner = make_owner(db_session, "Org A")

    before = company_service.get_company_summary(db_session, "SAMPLE", owner[0])
    # (90 + 10) / 500 = 20%
    assert round(newest_year(before).roce_pct, 2) == Decimal("20.00")
    assert newest_year(before).roce_before_exceptional_pct is None

    save(db_session, owner, "profit_before_exceptional", "115", page_number=202)
    after = company_service.get_company_summary(db_session, "SAMPLE", owner[0])

    assert round(newest_year(after).roce_pct, 2) == Decimal("20.00")
    # (115 + 10) / 500 = 25%
    assert round(newest_year(after).roce_before_exceptional_pct, 2) == Decimal("25.00")


# 8. The chat tool text names the page and the second ROCE
def test_tool_text_shows_the_source_and_the_second_roce(db_session, sample_market):
    owner = make_owner(db_session, "Org A")
    save(db_session, owner, "profit_before_exceptional", "115", page_number=202)

    text = format_summary(company_service.get_company_summary(db_session, "SAMPLE", owner[0]))

    assert "Source: profit_before_exceptional (year ended 2026-03-31): Annual report (uploaded), page 202" in text
    assert "ROCE before exceptional items 25" in text


# 9. A lender never gets the second ROCE
def test_second_roce_is_hidden_for_lenders():
    assert "roce_before_exceptional_pct" in ratio_service.NOT_FOR_LENDERS


# 10. Helper: one checked number in lakhs
def checked(item: str, printed: str) -> CheckedValue:
    return CheckedValue(
        item=item, period_end=FY26, value=Decimal(printed) * 100000,
        page_number=202, quote=printed, unit="lakhs",
    )


def items_of(values):
    return sorted(value.item for value in values)


# 11. The exceptional item was a cost: before - exceptional = after. Proven, so it stays.
#     These are the real lines of one annual report: 33,163.82 - 1,187.74 = 31,976.08
def test_profit_is_kept_when_the_item_was_a_cost():
    values = [
        checked("profit_before_exceptional", "33163.82"),
        checked("exceptional_items", "1187.74"),
        checked("profit_before_tax", "31976.08"),
    ]
    assert "profit_before_exceptional" in items_of(keep_proven_profit(values))


# 12. The exceptional item was a gain: before + exceptional = after. Also proven.
def test_profit_is_kept_when_the_item_was_a_gain():
    values = [
        checked("profit_before_exceptional", "1000.00"),
        checked("exceptional_items", "50.00"),
        checked("profit_before_tax", "1050.00"),
    ]
    assert "profit_before_exceptional" in items_of(keep_proven_profit(values))


# 13. A rounding difference of one in the last printed digit is allowed
def test_profit_is_kept_with_a_rounding_difference():
    values = [
        checked("profit_before_exceptional", "1000.00"),
        checked("exceptional_items", "50.00"),
        checked("profit_before_tax", "950.01"),
    ]
    assert "profit_before_exceptional" in items_of(keep_proven_profit(values))


# 14. The three numbers do not fit: the profit is taken out, the others stay
def test_profit_is_dropped_when_the_numbers_do_not_fit():
    values = [
        checked("profit_before_exceptional", "1000.00"),
        checked("exceptional_items", "50.00"),
        checked("profit_before_tax", "900.00"),
    ]
    assert items_of(keep_proven_profit(values)) == ["exceptional_items", "profit_before_tax"]


# 15. One of the three is missing: nothing is proven, so the profit is taken out
def test_profit_is_dropped_when_a_number_is_missing():
    without_after = [
        checked("profit_before_exceptional", "1000.00"),
        checked("exceptional_items", "50.00"),
    ]
    assert items_of(keep_proven_profit(without_after)) == ["exceptional_items"]

    without_exceptional = [
        checked("profit_before_exceptional", "1000.00"),
        checked("profit_before_tax", "1000.00"),
    ]
    assert items_of(keep_proven_profit(without_exceptional)) == ["profit_before_tax"]


# 16. The line "Profit before exceptional items" can not be taken for the exceptional item
def test_exceptional_item_line_can_not_be_the_profit_line():
    wanted = annual_report_service.PROFIT_AND_LOSS.items["exceptional_items"]
    assert "before" in wanted.must_not_have


# ---------------------------------------------------------------------------
# The year before: read by code from the same checked lines
# ---------------------------------------------------------------------------
from tests.test_annual_report_service import SAMPLE_PAGE, sample_reading

#     total assets we already know for both years, in rupees (test data)
BOTH_YEARS = {FY26: Decimal("16483000000"), FY25: Decimal("15247465000")}


def read_sample_page(known):
    return annual_report_service.check_reading(
        annual_report_service.BALANCE_SHEET, sample_reading(), SAMPLE_PAGE, 201, known
    )


def value_of(values, item, period_end):
    for value in values:
        if value.item == item and value.period_end == period_end:
            return value
    return None


# 17. When the anchor of the year before matches, the second column is read too
def test_previous_year_is_read_when_its_anchor_matches():
    result = read_sample_page(BOTH_YEARS)

    assert result.accepted is True
    acceptances = value_of(result.values, "supplier_acceptances", FY25)
    # 21,767.27 lakhs, the second column of the same line
    assert acceptances.value == Decimal("2176727000")
    assert acceptances.quote == "21,767.27"
    assert acceptances.page_number == 201
    # the newest year is still there
    assert value_of(result.values, "supplier_acceptances", FY26).value == Decimal("1378305000")


# 18. Without a known anchor for the year before, only the newest year is read
def test_previous_year_is_not_read_without_a_known_anchor():
    result = read_sample_page({FY26: BOTH_YEARS[FY26]})

    assert result.accepted is True
    assert {value.period_end for value in result.values} == {FY26}


# 19. The anchor of the year before does not match: the column is not proven, not read
def test_previous_year_is_not_read_when_its_anchor_does_not_match():
    result = read_sample_page({FY26: BOTH_YEARS[FY26], FY25: Decimal("9999000000")})

    assert result.accepted is True
    assert {value.period_end for value in result.values} == {FY26}


# 20. Totals are added year by year, never across years
def test_totals_are_added_per_year():
    reading = sample_reading(numbers=[
        {"item": "trade_payables_small", "quote": "1,369.83",
         "line": "- Total outstanding dues of micro and small enterprises | 21 | 1,369.83 | 640.39"},
        {"item": "trade_payables_other", "quote": "19,808.89",
         "line": "- Total outstanding dues other than micro and small enterprises | 21 | 19,808.89 | 6,640.00"},
    ])
    result = annual_report_service.check_reading(
        annual_report_service.BALANCE_SHEET, reading, SAMPLE_PAGE, 201, BOTH_YEARS
    )
    values = annual_report_service.add_totals(result.values)

    # FY26: 1,369.83 + 19,808.89 lakhs; FY25: 640.39 + 6,640.00 lakhs
    assert value_of(values, "payables", FY26).value == Decimal("2117872000")
    assert value_of(values, "payables", FY25).value == Decimal("728039000")
    assert value_of(values, "payables", FY25).quote == "640.39 + 6,640.00"


# 21. The profit proof is done per year: one year can pass while the other fails
def test_profit_proof_is_per_year():
    def one(item, printed, period_end):
        return CheckedValue(
            item=item, period_end=period_end, value=Decimal(printed) * 100000,
            page_number=202, quote=printed, unit="lakhs",
        )

    values = [
        one("profit_before_exceptional", "1000.00", FY26),
        one("exceptional_items", "50.00", FY26),
        one("profit_before_tax", "950.00", FY26),
        # the year before does not fit
        one("profit_before_exceptional", "800.00", FY25),
        one("exceptional_items", "50.00", FY25),
        one("profit_before_tax", "700.00", FY25),
    ]
    kept = keep_proven_profit(values)

    assert value_of(kept, "profit_before_exceptional", FY26) is not None
    assert value_of(kept, "profit_before_exceptional", FY25) is None


# ---------------------------------------------------------------------------
# The debt note names supplier's acceptances when the annual report proves it
# ---------------------------------------------------------------------------
from dataclasses import dataclass

from app.services import financial_merge_service


@dataclass
class SampleValue:
    item: str
    period_end: date
    value: Decimal
    page_number: int = 201


def debt(value: str):
    return [SampleValue("total_debt", FY26, Decimal(value))]


# 22. market debt + acceptances = file debt: the note says so, with the page
def test_debt_note_names_the_acceptances_when_they_explain_the_gap():
    annual = [SampleValue("supplier_acceptances", FY26, Decimal("1378300000"))]

    notes = financial_merge_service.debt_notes(debt("1497400000"), debt("119100000"), annual)

    assert len(notes) == 1
    assert "annual report (page 201)" in notes[0]
    assert "supplier's acceptances of 137.83 crore" in notes[0]
    assert "11.91 + 137.83 = 149.74 crore" in notes[0]


# 23. The numbers do not add up, or the acceptances are of another year: the general note stays
def test_debt_note_stays_general_when_the_acceptances_do_not_explain_it():
    wrong_amount = [SampleValue("supplier_acceptances", FY26, Decimal("500000000"))]
    other_year = [SampleValue("supplier_acceptances", FY25, Decimal("1378300000"))]

    for annual in (wrong_amount, other_year, []):
        notes = financial_merge_service.debt_notes(debt("1497400000"), debt("119100000"), annual)
        assert len(notes) == 1
        assert "acceptances" not in notes[0]
        assert "define debt differently" in notes[0]
