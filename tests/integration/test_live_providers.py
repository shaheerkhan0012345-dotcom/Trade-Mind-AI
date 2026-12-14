"""Opt-in live integration tests (skipped unless TRADEMIND_RUN_LIVE_TESTS=1)."""

from __future__ import annotations

import os

import pytest

from trademind.core.models import Timeframe
from trademind.intelligence.market_data import BinanceAdapter, CoinGeckoAdapter
from trademind.intelligence.news import OfficialRSSNewsAdapter

RUN_LIVE = os.getenv("TRADEMIND_RUN_LIVE_TESTS") == "1"


@pytest.mark.integration
@pytest.mark.skipif(not RUN_LIVE, reason="Set TRADEMIND_RUN_LIVE_TESTS=1 to run live API checks")
def test_live_public_endpoints_no_orders() -> None:
    binance = BinanceAdapter()
    try:
        health = binance.health_check()
        assert health.healthy is True
        bars = binance.fetch_ohlcv("BTCUSDT", Timeframe.H1, limit=5)
        assert len(bars) == 5
    finally:
        binance.close()

    cg = CoinGeckoAdapter()
    try:
        assert cg.health_check().healthy is True
    finally:
        cg.close()

    rss = OfficialRSSNewsAdapter()
    try:
        items = rss.fetch_feed("fed_monetary", limit=2)
        assert len(items) >= 1
    finally:
        rss.close()
