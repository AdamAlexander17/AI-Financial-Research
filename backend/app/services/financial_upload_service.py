# 1. Imports
import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import Session

from app.models.financial_upload import FinancialUpload
from app.models.user import User
from app.repositories import company_repository, financial_upload_repository
from app.services import company_service, screener_excel_service
from app.services.financial_merge_service import (
    MAX_SALES_DIFFERENCE_PCT,
    pick_check,
    sales_by_year,
)
from app.services.screener_excel_service import ScreenerExcelError

# 2. Limits and names
#    A real export is about 50 KB, so 2 MB is more than enough.
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILENAME_CHARS = 255
SOURCE = "Screener Excel (uploaded)"


# 3. What the upload route sends back
@dataclass
class UploadResult:
    ticker: str
    upload: FinancialUpload
    years: int
    first_period_end: date
    last_period_end: date
    warnings: list[str]


# 4. Compare the sales in the file with the market data we already have.
#    This catches a file of the wrong company. It only warns: the user decides.
#    "label" names the number in the message: "Sales", or "Net profit" for a bank.
def cross_check(
    file_sales: dict[date, Decimal], market_sales: dict[date, Decimal], label: str = "Sales"
) -> list[str]:
    # 4a. the years that both sources have
    common = sorted(set(file_sales) & set(market_sales))
    if not common:
        return ["The file could not be checked against market data: no year in common."]

    # 4b. one warning for every year that is too far apart
    warnings = []
    for period_end in common:
        market = market_sales[period_end]
        if market <= 0:
            continue
        difference = abs(file_sales[period_end] - market) / market * 100
        if difference > MAX_SALES_DIFFERENCE_PCT:
            warnings.append(
                f"{label} for the year ended {period_end}: {difference:.1f}% away from "
                "market data. Check that the file belongs to this company."
            )
    return warnings


# 5. Our own error: this user may not replace or delete this upload
class UploadPermissionError(Exception):
    pass


#    Same rule as for documents: only the person who uploaded it, or an admin
def check_may_change(upload: FinancialUpload | None, user: User) -> None:
    # nothing uploaded yet: every member of the organization may upload
    if upload is None:
        return
    if upload.uploaded_by != user.id and user.role != "admin":
        raise UploadPermissionError(
            "Only the person who uploaded this file or an admin can change it"
        )


# 6. Read an uploaded Screener export and save its numbers for the user's organization
def upload_screener_excel(
    db: Session, user: User, ticker: str, filename: str, data: bytes
) -> UploadResult:
    # 6a. size checks first: they cost nothing
    if not data:
        raise ScreenerExcelError("The file is empty")
    if len(data) > MAX_FILE_BYTES:
        raise ScreenerExcelError("The file is too large")

    # 6b. read the file before any outside call: a bad file stops here
    parsed = screener_excel_service.read_screener_excel(data)
    values = screener_excel_service.to_financial_values(parsed)
    file_sales = sales_by_year(values)
    if not file_sales:
        raise ScreenerExcelError("The file has no yearly sales numbers")

    # 6c. the ticker must be a real company (this also refreshes the market data)
    #     raises CompanyNotFoundError or MarketDataError
    company = company_service.get_company(db, ticker)

    # 6d. an upload that is already there may only be replaced by its owner or an admin
    existing = financial_upload_repository.get_upload(db, user.organization_id, company.id)
    check_may_change(existing, user)

    # 6e. compare with the market data: on sales, or on net profit when the market
    #     data has no sales number (banks)
    market_records = company_repository.get_financial_records(db, company.id)

    #     market statements in another currency than the file (the file is in the
    #     currency of the share price): their numbers are converted at the average
    #     exchange rate of each year first (see company_service 5f). The rates are
    #     fetched here once and saved with the upload.
    rates = None
    if company_service.statements_in_other_currency(db, company):
        year_ends = sorted({record.period_end for record in market_records})
        rates = company_service.average_rates(db, company, year_ends, fetch=True)

    if rates is not None and not rates:
        # no rate of any year: the file cannot be compared, and we say so
        warnings = [company_service.file_not_checked_note(company)]
    else:
        label, file_values, market_values = pick_check(values, market_records, rates)
        warnings = cross_check(file_values, market_values, label)
        if warnings and rates is not None:
            warnings.append(company_service.converted_for_check_note(company))

    #     and the layout of the file itself: an untested template version or missing rows
    warnings = warnings + screener_excel_service.layout_warnings(parsed)

    #     and what was done with empty Borrowings and Interest cells
    #     (saved as zero when the file proves it, otherwise left out)
    warnings = warnings + screener_excel_service.empty_cell_notes(parsed)

    # 6f. save: the name of the file only, never a path, and not longer than the column
    safe_name = Path(filename or "upload.xlsx").name[:MAX_FILENAME_CHARS]
    upload = financial_upload_repository.save_upload(
        db,
        organization_id=user.organization_id,
        company_id=company.id,
        uploaded_by=user.id,
        filename=safe_name,
        file_hash=hashlib.sha256(data).hexdigest(),
        company_name_in_file=parsed.company_name[:255],
        source=SOURCE,
        # the yearly numbers and the quarters go into the same table; the quarters
        # carry their own statement name, so they can be told apart when read back
        values=values + screener_excel_service.to_quarterly_values(parsed),
    )
    db.commit()

    return UploadResult(
        ticker=company.ticker,
        upload=upload,
        years=len(file_sales),
        first_period_end=min(file_sales),
        last_period_end=max(file_sales),
        warnings=warnings,
    )


# 7. Delete the organization's upload for one company. True when something was deleted.
def delete_upload(db: Session, user: User, ticker: str) -> bool:
    # no outside call here: we only look in our own database
    company = company_repository.get_company_by_ticker(db, ticker.strip().upper())
    if company is None:
        return False
    # only the owner or an admin may delete it
    existing = financial_upload_repository.get_upload(db, user.organization_id, company.id)
    check_may_change(existing, user)

    deleted = financial_upload_repository.delete_upload(db, user.organization_id, company.id)
    db.commit()
    return deleted
