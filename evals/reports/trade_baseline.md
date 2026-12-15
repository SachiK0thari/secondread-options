# Trade baseline pilot (T3)

20 synthetic trades, each sent once as plain text to each model with no tools and no checks; a figure is right within 1% of the gold answer computed by `core/`. Spend: $0.33.

| Model | Trades with a wrong figure | Figures wrong | Unparseable replies |
|---|---|---|---|
| deepseek/deepseek-v4.1-flash | 1 / 20 | 2 / 134 | 0 |
| anthropic/claude-opus-5.5 | 0 / 20 | 0 / 134 | 0 |

Wrong figures by field:

| Field | deepseek/deepseek-v4.1-flash | anthropic/claude-opus-5.5 |
|---|---|---|
| max_loss | 1 | 0 |
| breakeven | 0 | 0 |
| capital | 0 | 0 |
| share_of_account_pct | 0 | 0 |
| loss_at_minus_20_pct | 1 | 0 |
| annualized_return_pct | 0 | 0 |
| basis_per_share | 0 | 0 |

Every wrong figure (model value vs gold):

- deepseek/deepseek-v4.1-flash · trade-11 (covered_call) · max_loss: -33135 vs 33135.0
- deepseek/deepseek-v4.1-flash · trade-11 (covered_call) · loss_at_minus_20_pct: -6255 vs 6255.0
