# Signal Format Specification

Every signal produced by `TradeSignalGenerator` (`trademind.intelligence.signals`)
uses the standardized 22-field `StructuredTradeSignal` Pydantic schema:

- **Signal Types**: `LONG`, `SHORT`, `NO_TRADE`.
- **Core Fields**: `asset`, `exchange_or_provider`, `market_type`, `direction`, `trading_style`, `timeframe`, `data_timestamp`, `entry_price`, `entry_zone`, `stop_loss`, `take_profit_1`, `take_profit_2`, `take_profit_3`, `risk_reward`, `position_size`, `risk_amount`, `supporting_technical_evidence`, `supporting_news_evidence`, `market_conditions`, `invalidation_conditions`, `signal_expiry`, `confidence_assessment`, `data_limitations`.
- **Serialization**:
  - JSON: `signal.model_dump_json(indent=2)`
  - Markdown: `render_signal_markdown(signal)`
  - Layer 3 Execution Contract: `signal.to_core_signal()` (returns `None` for `NO_TRADE`).
