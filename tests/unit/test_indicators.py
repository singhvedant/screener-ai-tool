"""Unit tests for screener_ai.indicators."""

from __future__ import annotations

import pytest

from screener_ai.indicators import (
    bollinger,
    compute_snapshot,
    ema,
    macd,
    rsi,
    sma,
    stochastic,
)
from screener_ai.models import PriceHistory


# --------------------------------------------------------------------------- #
# sma
# --------------------------------------------------------------------------- #


class TestSMA:
    def test_classic_example(self) -> None:
        values = list(range(1, 11))  # 1..10
        result = sma(values, 3)
        assert len(result) == len(values)
        # first two entries are None (not enough data)
        assert result[0] is None
        assert result[1] is None
        # sma(1,2,3) = 2, sma(2,3,4) = 3, ... sma(8,9,10) = 9
        assert result[2] == pytest.approx(2.0)
        assert result[3] == pytest.approx(3.0)
        assert result[-1] == pytest.approx(9.0)

    def test_period_one_returns_input(self) -> None:
        values = [1.0, 2.0, 3.0]
        assert sma(values, 1) == pytest.approx(values)

    def test_output_length_matches_input(self) -> None:
        values = [float(i) for i in range(20)]
        result = sma(values, 5)
        assert len(result) == len(values)


# --------------------------------------------------------------------------- #
# ema
# --------------------------------------------------------------------------- #


class TestEMA:
    def test_seed_is_sma_of_first_period(self) -> None:
        values = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        period = 3
        result = ema(values, period)
        assert len(result) == len(values)
        # first (period - 1) entries are None
        assert all(v is None for v in result[: period - 1])
        # the seed value (at index period - 1) equals SMA of first `period` values
        seed_expected = sum(values[:period]) / period
        assert result[period - 1] == pytest.approx(seed_expected)

    def test_ema_progresses_after_seed(self) -> None:
        values = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        result = ema(values, 3)
        # subsequent values should be computed (not None) and finite
        for v in result[3:]:
            assert v is not None
            assert isinstance(v, float)


# --------------------------------------------------------------------------- #
# rsi
# --------------------------------------------------------------------------- #


class TestRSI:
    def test_all_gains_approaches_100(self) -> None:
        # strictly increasing series -> RSI should approach 100
        values = [float(i) for i in range(1, 30)]
        result = rsi(values, period=14)
        assert len(result) == len(values)
        # last value should be very close to 100 (all gains, no losses)
        assert result[-1] is not None
        assert result[-1] > 95

    def test_leading_values_are_none(self) -> None:
        values = [float(i) for i in range(1, 30)]
        result = rsi(values, period=14)
        # first `period` entries should be None (not enough data to compute)
        assert all(v is None for v in result[:14])

    def test_rsi_bounded_0_100(self) -> None:
        values = [10, 9, 11, 10, 12, 11, 13, 12, 14, 13, 15, 14, 16, 15, 17, 16, 18]
        result = rsi([float(v) for v in values], period=14)
        for v in result:
            if v is not None:
                assert 0.0 <= v <= 100.0


# --------------------------------------------------------------------------- #
# macd
# --------------------------------------------------------------------------- #


class TestMACD:
    def test_output_lengths_match_input(self) -> None:
        values = [float(i) for i in range(1, 60)]
        macd_line, signal_line, hist = macd(values)
        assert len(macd_line) == len(values)
        assert len(signal_line) == len(values)
        assert len(hist) == len(values)

    def test_leading_values_none_padded(self) -> None:
        values = [float(i) for i in range(1, 60)]
        macd_line, signal_line, hist = macd(values, fast=12, slow=26, signal=9)
        # macd line requires at least `slow` values
        assert macd_line[0] is None
        # signal line requires even more data
        assert signal_line[0] is None
        assert hist[0] is None

    def test_macd_short_series_handles_gracefully(self) -> None:
        values = [float(i) for i in range(1, 5)]
        macd_line, signal_line, hist = macd(values)
        assert len(macd_line) == len(values)
        assert all(v is None for v in macd_line)


# --------------------------------------------------------------------------- #
# bollinger
# --------------------------------------------------------------------------- #


class TestBollinger:
    def test_output_lengths_match_input(self) -> None:
        values = [float(i) for i in range(1, 40)]
        upper, middle, lower = bollinger(values, period=20)
        assert len(upper) == len(values)
        assert len(middle) == len(values)
        assert len(lower) == len(values)

    def test_leading_values_none_padded(self) -> None:
        values = [float(i) for i in range(1, 40)]
        upper, middle, lower = bollinger(values, period=20)
        assert upper[0] is None
        assert middle[0] is None
        assert lower[0] is None
        # at index period-1, bands should be populated
        assert upper[19] is not None
        assert middle[19] is not None
        assert lower[19] is not None

    def test_upper_above_middle_above_lower(self) -> None:
        values = [float(10 + (i % 5)) for i in range(1, 40)]
        upper, middle, lower = bollinger(values, period=20)
        for u, m, l in zip(upper, middle, lower):
            if u is not None:
                assert u >= m >= l


# --------------------------------------------------------------------------- #
# stochastic
# --------------------------------------------------------------------------- #


class TestStochastic:
    def test_output_length_matches_input(self) -> None:
        values = [float(10 + (i % 7)) for i in range(1, 40)]
        result = stochastic(values, period=14, smooth=3)
        assert len(result) == len(values)

    def test_bounded_0_100(self) -> None:
        values = [float(10 + (i % 7)) for i in range(1, 40)]
        result = stochastic(values, period=14, smooth=3)
        for v in result:
            if v is not None:
                assert 0.0 <= v <= 100.0


# --------------------------------------------------------------------------- #
# compute_snapshot (real fixture data)
# --------------------------------------------------------------------------- #


class TestComputeSnapshot:
    def test_snapshot_basic_fields(self, price_history: PriceHistory) -> None:
        snapshot = compute_snapshot("RELIANCE", price_history)
        assert snapshot.symbol == "RELIANCE"
        assert snapshot.close == price_history.points[-1].close
        assert snapshot.as_of == price_history.points[-1].date

    def test_rsi14_in_range(self, price_history: PriceHistory) -> None:
        snapshot = compute_snapshot("RELIANCE", price_history)
        assert snapshot.rsi14 is not None
        assert 0.0 <= snapshot.rsi14 <= 100.0

    def test_signals_dict_has_expected_keys(self, price_history: PriceHistory) -> None:
        snapshot = compute_snapshot("RELIANCE", price_history)
        assert "rsi" in snapshot.signals
        assert "macd" in snapshot.signals
        assert "trend" in snapshot.signals
        assert all(isinstance(v, str) for v in snapshot.signals.values())

    def test_sma_and_ema_dicts_populated(self, price_history: PriceHistory) -> None:
        snapshot = compute_snapshot("RELIANCE", price_history)
        assert isinstance(snapshot.sma, dict)
        assert isinstance(snapshot.ema, dict)
        assert len(snapshot.sma) > 0
        assert len(snapshot.ema) > 0

    def test_macd_and_bollinger_dicts_populated(self, price_history: PriceHistory) -> None:
        snapshot = compute_snapshot("RELIANCE", price_history)
        assert set(snapshot.macd.keys()) >= {"macd", "signal", "histogram"}
        assert set(snapshot.bollinger.keys()) >= {"upper", "middle", "lower"}
