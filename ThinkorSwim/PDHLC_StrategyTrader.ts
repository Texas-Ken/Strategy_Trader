# =================================================================
# Previous Day High / Low / Close — persistent horizontal lines
# Strategy Trader S/R visualization v1
# Date: 2026-05-15
# Author: Ken + Claude AI
#
# Plots yesterday's high (cyan), low (magenta), and close (white)
# as horizontal lines extending across the entire current session.
# Used alongside the built-in PivotPoints study to compare classical
# pivots against actual previous-day reference levels.
#
# Inputs:
#   showHigh   - toggle PDH line (default yes)
#   showLow    - toggle PDL line (default yes)
#   showClose  - toggle PDC line (default yes)
#
# Hidden on daily charts (only useful on intraday timeframes).
# =================================================================

declare hide_on_daily;

input showHigh  = yes;
input showLow   = yes;
input showClose = yes;

def agg = AggregationPeriod.DAY;

plot PDH = high(period = agg)[1];
plot PDL = low(period  = agg)[1];
plot PDC = close(period= agg)[1];

PDH.SetPaintingStrategy(PaintingStrategy.HORIZONTAL);
PDH.SetDefaultColor(Color.CYAN);
PDH.SetLineWeight(2);
PDH.SetHiding(!showHigh);

PDL.SetPaintingStrategy(PaintingStrategy.HORIZONTAL);
PDL.SetDefaultColor(Color.MAGENTA);
PDL.SetLineWeight(2);
PDL.SetHiding(!showLow);

PDC.SetPaintingStrategy(PaintingStrategy.HORIZONTAL);
PDC.SetDefaultColor(Color.WHITE);
PDC.SetLineWeight(1);
PDC.SetHiding(!showClose);
