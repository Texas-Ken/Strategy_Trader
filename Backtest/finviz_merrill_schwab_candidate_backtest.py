"""
Compatibility entry point for the Finviz + Merrill + Schwab candidate backtest.

The implementation currently lives in merrill_schwab_candidate_backtest.py
for continuity with the first draft, but this is the correct script name to
run for the three-source screening workflow.
"""

from merrill_schwab_candidate_backtest import main


if __name__ == "__main__":
    main()
