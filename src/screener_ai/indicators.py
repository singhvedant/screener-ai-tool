"""Pure-python technical indicator calculations.

All functions return lists aligned (None-padded) to the length of the input
``values`` list, except where noted. No numpy is required.
"""

from __future__ import annotations

import datetime as dt

from .models import (
    BollingerResult,
    IndicatorSeries,
    MACDResult,
    PriceHistory,
    TechnicalAnalysis,
    TechnicalSnapshot,
)


def sma(values: list[float], period: int) -> list[float | None]:
    """Simple moving average, ``None`` until ``period`` values are available."""
    n = len(values)
    out: list[float | None] = [None] * n
    if period <= 0 or n < period:
        return out
    window_sum = sum(values[:period])
    out[period - 1] = window_sum / period
    for i in range(period, n):
        window_sum += values[i] - values[i - period]
        out[i] = window_sum / period
    return out


def ema(values: list[float], period: int) -> list[float | None]:
    """Exponential moving average, seeded with the SMA of the first ``period`` values."""
    n = len(values)
    out: list[float | None] = [None] * n
    if period <= 0 or n < period:
        return out

    multiplier = 2.0 / (period + 1)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, n):
        prev = (values[i] - prev) * multiplier + prev
        out[i] = prev
    return out


def rsi(values: list[float], period: int = 14) -> list[float | None]:
    """Relative Strength Index using Wilder's smoothing."""
    n = len(values)
    out: list[float | None] = [None] * n
    if period <= 0 or n <= period:
        return out

    gains = []
    losses = []
    for i in range(1, n):
        change = values[i] - values[i - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    def _rsi_from_avgs(avg_gain: float, avg_loss: float) -> float:
        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = _rsi_from_avgs(avg_gain, avg_loss)

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i + 1] = _rsi_from_avgs(avg_gain, avg_loss)

    return out


def macd(
    values: list[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """MACD line, signal line, and histogram."""
    n = len(values)
    fast_ema = ema(values, fast)
    slow_ema = ema(values, slow)

    macd_line: list[float | None] = [None] * n
    for i in range(n):
        f = fast_ema[i]
        s = slow_ema[i]
        if f is not None and s is not None:
            macd_line[i] = f - s

    # Signal = EMA of the macd line, computed over the contiguous non-None
    # tail of macd_line.
    first_valid = next((i for i, v in enumerate(macd_line) if v is not None), None)
    signal_line: list[float | None] = [None] * n
    if first_valid is not None:
        macd_values = [v for v in macd_line[first_valid:] if v is not None]
        signal_ema = ema(macd_values, signal)
        for offset, val in enumerate(signal_ema):
            signal_line[first_valid + offset] = val

    histogram: list[float | None] = [None] * n
    for i in range(n):
        m = macd_line[i]
        s = signal_line[i]
        if m is not None and s is not None:
            histogram[i] = m - s

    return macd_line, signal_line, histogram


def bollinger(
    values: list[float], period: int = 20, num_std: float = 2.0
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Bollinger bands: upper, middle (SMA), lower."""
    n = len(values)
    middle = sma(values, period)
    upper: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n

    for i in range(n):
        mid = middle[i]
        if mid is None:
            continue
        window = values[i - period + 1 : i + 1]
        mean = mid
        variance = sum((x - mean) ** 2 for x in window) / period
        std = variance**0.5
        upper[i] = mid + num_std * std
        lower[i] = mid - num_std * std

    return upper, middle, lower


def stochastic(closes: list[float], period: int = 14, smooth: int = 3) -> list[float | None]:
    """Close-only stochastic %K, smoothed over ``smooth`` periods."""
    n = len(closes)
    raw_k: list[float | None] = [None] * n
    for i in range(n):
        if i < period - 1:
            continue
        window = closes[i - period + 1 : i + 1]
        lowest = min(window)
        highest = max(window)
        if highest == lowest:
            raw_k[i] = 50.0
        else:
            raw_k[i] = (closes[i] - lowest) / (highest - lowest) * 100.0

    if smooth <= 1:
        return raw_k

    out: list[float | None] = [None] * n
    for i in range(n):
        window = raw_k[i - smooth + 1 : i + 1] if i - smooth + 1 >= 0 else []
        if len(window) < smooth or any(v is None for v in window):
            continue
        out[i] = sum(v for v in window if v is not None) / smooth
    return out


_SMA_EMA_PERIODS = (20, 50, 100, 200)


def _close_series(history: PriceHistory) -> tuple[list[dt.date], list[float]]:
    dates = [p.date for p in history.points]
    closes = [p.close for p in history.points]
    return dates, closes


def compute_snapshot(symbol: str, history: PriceHistory) -> TechnicalSnapshot:
    """Compute the latest technical indicator values + simple signals."""
    dates, closes = _close_series(history)

    if not closes:
        return TechnicalSnapshot(
            symbol=symbol,
            as_of=dt.date.today(),
            close=0.0,
            sma={p: None for p in _SMA_EMA_PERIODS},
            ema={p: None for p in _SMA_EMA_PERIODS},
            rsi14=None,
            macd={"macd": None, "signal": None, "histogram": None},
            bollinger={"upper": None, "middle": None, "lower": None},
            signals={},
        )

    sma_values: dict[int, float | None] = {}
    ema_values: dict[int, float | None] = {}
    for period in _SMA_EMA_PERIODS:
        sma_series = sma(closes, period)
        ema_series = ema(closes, period)
        sma_values[period] = sma_series[-1] if len(closes) >= period else None
        ema_values[period] = ema_series[-1] if len(closes) >= period else None

    rsi_series = rsi(closes, 14)
    rsi_latest = rsi_series[-1]

    macd_line, signal_line, hist_line = macd(closes)
    macd_latest = macd_line[-1]
    signal_latest = signal_line[-1]
    hist_latest = hist_line[-1]

    bb_upper, bb_middle, bb_lower = bollinger(closes)
    bb_upper_latest = bb_upper[-1]
    bb_middle_latest = bb_middle[-1]
    bb_lower_latest = bb_lower[-1]

    close_latest = closes[-1]
    as_of = dates[-1]

    signals: dict[str, str] = {}

    # RSI signal
    if rsi_latest is None:
        signals["rsi"] = "unknown"
    elif rsi_latest > 70:
        signals["rsi"] = "overbought"
    elif rsi_latest < 30:
        signals["rsi"] = "oversold"
    else:
        signals["rsi"] = "neutral"

    # MACD signal
    if macd_latest is None or signal_latest is None:
        signals["macd"] = "unknown"
    else:
        prev_macd = macd_line[-2] if len(macd_line) >= 2 else None
        prev_signal = signal_line[-2] if len(signal_line) >= 2 else None
        if (
            prev_macd is not None
            and prev_signal is not None
            and macd_latest > signal_latest
            and prev_macd <= prev_signal
        ):
            signals["macd"] = "bullish_crossover"
        elif (
            prev_macd is not None
            and prev_signal is not None
            and macd_latest < signal_latest
            and prev_macd >= prev_signal
        ):
            signals["macd"] = "bearish_crossover"
        elif macd_latest > signal_latest:
            signals["macd"] = "bullish"
        elif macd_latest < signal_latest:
            signals["macd"] = "bearish"
        else:
            signals["macd"] = "neutral"

    # Trend signal vs SMA200 (fallback to provided dma200)
    sma200 = sma_values.get(200)
    if sma200 is None:
        last_point = history.points[-1]
        sma200 = last_point.dma200
    if sma200 is None:
        signals["trend"] = "unknown"
    elif close_latest > sma200:
        signals["trend"] = "above_dma200"
    else:
        signals["trend"] = "below_dma200"

    # Bollinger position signal
    if bb_upper_latest is None or bb_lower_latest is None:
        signals["bollinger"] = "unknown"
    elif close_latest > bb_upper_latest:
        signals["bollinger"] = "above_upper"
    elif close_latest < bb_lower_latest:
        signals["bollinger"] = "below_lower"
    else:
        signals["bollinger"] = "within_bands"

    return TechnicalSnapshot(
        symbol=symbol,
        as_of=as_of,
        close=close_latest,
        sma=sma_values,
        ema=ema_values,
        rsi14=rsi_latest,
        macd={"macd": macd_latest, "signal": signal_latest, "histogram": hist_latest},
        bollinger={"upper": bb_upper_latest, "middle": bb_middle_latest, "lower": bb_lower_latest},
        signals=signals,
    )


def compute_analysis(
    symbol: str, history: PriceHistory, include_series: bool = False
) -> TechnicalAnalysis:
    """Compute the technical snapshot, optionally with full indicator series."""
    snapshot = compute_snapshot(symbol, history)

    series: dict[str, IndicatorSeries] | None = None
    if include_series:
        dates, closes = _close_series(history)
        series = {}

        for period in _SMA_EMA_PERIODS:
            sma_series = sma(closes, period)
            series[f"sma{period}"] = IndicatorSeries(
                name="sma", params={"period": period}, dates=dates, values=sma_series
            )
            ema_series = ema(closes, period)
            series[f"ema{period}"] = IndicatorSeries(
                name="ema", params={"period": period}, dates=dates, values=ema_series
            )

        rsi_series = rsi(closes, 14)
        series["rsi14"] = IndicatorSeries(
            name="rsi", params={"period": 14}, dates=dates, values=rsi_series
        )

        macd_line, signal_line, hist_line = macd(closes)
        series["macd"] = IndicatorSeries(
            name="macd", params={"fast": 12, "slow": 26, "signal": 9}, dates=dates, values=macd_line
        )
        series["macd_signal"] = IndicatorSeries(
            name="macd_signal", params={"fast": 12, "slow": 26, "signal": 9}, dates=dates, values=signal_line
        )
        series["macd_histogram"] = IndicatorSeries(
            name="macd_histogram", params={"fast": 12, "slow": 26, "signal": 9}, dates=dates, values=hist_line
        )

        bb_upper, bb_middle, bb_lower = bollinger(closes)
        series["bb_upper"] = IndicatorSeries(
            name="bb_upper", params={"period": 20, "num_std": 2.0}, dates=dates, values=bb_upper
        )
        series["bb_middle"] = IndicatorSeries(
            name="bb_middle", params={"period": 20, "num_std": 2.0}, dates=dates, values=bb_middle
        )
        series["bb_lower"] = IndicatorSeries(
            name="bb_lower", params={"period": 20, "num_std": 2.0}, dates=dates, values=bb_lower
        )

        stoch_series = stochastic(closes)
        series["stochastic"] = IndicatorSeries(
            name="stochastic", params={"period": 14, "smooth": 3}, dates=dates, values=stoch_series
        )

    return TechnicalAnalysis(
        symbol=symbol,
        days=history.days,
        snapshot=snapshot,
        series=series,
    )


__all__ = [
    "sma",
    "ema",
    "rsi",
    "macd",
    "bollinger",
    "stochastic",
    "compute_snapshot",
    "compute_analysis",
    "MACDResult",
    "BollingerResult",
]
