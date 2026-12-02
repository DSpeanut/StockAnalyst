"""Seed rows for the concept_map table: which XBRL concepts feed each metric_key.

(concept, metric_key, statement, sign, unit, priority). Lowest priority wins when a filer uses more than one
concept for a metric; a metric a filer does not tag stays absent (no value rather than a guess).
sign = -1 for cash outflows that filers report as positive payments, so natural-direction math just adds.
"""
from __future__ import annotations

USD, PER_SHARE, SHARES = "USD", "USD/shares", "shares"
G = "us-gaap:"

CONCEPT_MAP: list[tuple[str, str, str, int, str, int]] = [
    # income statement
    (G + "Revenues", "revenue", "income", 1, USD, 1),
    (G + "RevenueFromContractWithCustomerExcludingAssessedTax", "revenue", "income", 1, USD, 2),
    (G + "RevenueFromContractWithCustomerIncludingAssessedTax", "revenue", "income", 1, USD, 3),
    (G + "SalesRevenueNet", "revenue", "income", 1, USD, 4),
    (G + "CostOfRevenue", "cost_of_revenue", "income", 1, USD, 1),
    (G + "CostOfGoodsAndServicesSold", "cost_of_revenue", "income", 1, USD, 2),
    (G + "GrossProfit", "gross_profit", "income", 1, USD, 1),
    (G + "ResearchAndDevelopmentExpense", "research_and_development", "income", 1, USD, 1),
    (G + "SellingGeneralAndAdministrativeExpense", "sga", "income", 1, USD, 1),
    (G + "OperatingExpenses", "operating_expenses", "income", 1, USD, 1),
    (G + "OperatingIncomeLoss", "operating_income", "income", 1, USD, 1),
    (G + "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
     "pretax_income", "income", 1, USD, 1),
    (G + "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
     "pretax_income", "income", 1, USD, 2),
    (G + "IncomeTaxExpenseBenefit", "income_tax", "income", 1, USD, 1),
    (G + "NetIncomeLoss", "net_income", "income", 1, USD, 1),
    (G + "ProfitLoss", "net_income", "income", 1, USD, 2),
    (G + "EarningsPerShareBasic", "eps_basic", "income", 1, PER_SHARE, 1),
    (G + "EarningsPerShareDiluted", "eps_diluted", "income", 1, PER_SHARE, 1),
    (G + "WeightedAverageNumberOfSharesOutstandingBasic", "shares_basic", "income", 1, SHARES, 1),
    (G + "WeightedAverageNumberOfDilutedSharesOutstanding", "shares_diluted", "income", 1, SHARES, 1),
    (G + "CommonStockDividendsPerShareDeclared", "dividends_per_share", "income", 1, PER_SHARE, 1),
    # balance sheet
    (G + "CashAndCashEquivalentsAtCarryingValue", "cash", "balance", 1, USD, 1),
    (G + "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "cash", "balance", 1, USD, 2),
    (G + "MarketableSecuritiesCurrent", "marketable_securities", "balance", 1, USD, 1),
    (G + "AccountsReceivableNetCurrent", "accounts_receivable", "balance", 1, USD, 1),
    (G + "InventoryNet", "inventory", "balance", 1, USD, 1),
    (G + "AssetsCurrent", "total_current_assets", "balance", 1, USD, 1),
    (G + "Assets", "total_assets", "balance", 1, USD, 1),
    (G + "LiabilitiesCurrent", "total_current_liabilities", "balance", 1, USD, 1),
    (G + "Liabilities", "total_liabilities", "balance", 1, USD, 1),
    (G + "LongTermDebtNoncurrent", "long_term_debt", "balance", 1, USD, 1),
    (G + "LongTermDebt", "long_term_debt", "balance", 1, USD, 2),
    (G + "DebtCurrent", "current_debt", "balance", 1, USD, 1),
    (G + "LongTermDebtCurrent", "current_debt", "balance", 1, USD, 2),
    (G + "StockholdersEquity", "shareholders_equity", "balance", 1, USD, 1),
    (G + "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
     "shareholders_equity", "balance", 1, USD, 2),
    # cash flow (year-to-date in the filings)
    (G + "NetCashProvidedByUsedInOperatingActivities", "operating_cash_flow", "cashflow", 1, USD, 1),
    (G + "PaymentsToAcquirePropertyPlantAndEquipment", "capex", "cashflow", -1, USD, 1),
    (G + "PaymentsToAcquireProductiveAssets", "capex", "cashflow", -1, USD, 2),
    (G + "PaymentsForRepurchaseOfCommonStock", "share_repurchases", "cashflow", -1, USD, 1),
    (G + "PaymentsOfDividends", "dividends_paid", "cashflow", -1, USD, 1),
    (G + "PaymentsOfDividendsCommonStock", "dividends_paid", "cashflow", -1, USD, 2),
    (G + "DepreciationDepletionAndAmortization", "depreciation_amortization", "cashflow", 1, USD, 1),
    (G + "ShareBasedCompensation", "stock_based_comp", "cashflow", 1, USD, 1),
]
