# Trading Knowledge Guide (Layer 1)

Layer 1 provides 25 researched Markdown modules under `knowledge/` and 3
deterministic rulebooks under `rules/`.

- **Index**: [knowledge/README.md](../knowledge/README.md)
- **Rulebooks**: `rules/analysis_rules.md`, `rules/signal_generation_rules.md`, `rules/risk_management_rules.md`
- **Programmatic Loader**: `trademind.knowledge.FileSystemKnowledgeRepository`

```python
from trademind.knowledge import FileSystemKnowledgeRepository

repo = FileSystemKnowledgeRepository()
print(repo.list_modules())  # ['01_financial_market_fundamentals', ..., '25_trading_regulations']
print(repo.list_rules())    # ['analysis_rules', 'risk_management_rules', 'signal_generation_rules']
```
