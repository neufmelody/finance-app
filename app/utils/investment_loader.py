"""
utils/investment_loader.py  —  DEPRECATED in Version 7.0
Kept only so old imports keep working. All Wealthsimple loading now lives in
utils/wealthsimple_loader.py (reads data/wealthsimple/*.csv exports).
"""

from utils.wealthsimple_loader import (  # noqa: F401
    compute_positions,
    get_contributions,
    get_dividends,
    get_security_transactions,
    load_investment_activities,
    portfolio_summary,
)

# v6 name kept for compatibility
get_buys_for_portfolio = get_security_transactions
