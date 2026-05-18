# Autonomous Revenue-Seeking AI Agent

An autonomous agent that researches, scores, selects, and executes revenue-generating opportunities using a prefunded crypto wallet and daily-refilling a0t compute credits. It learns from every attempt and improves future decisions.

---

## Quick Start

```bash
# 1. Clone / enter the project directory
cd online-money-agent

# 2. Install dependencies (Python 3.10+)
pip install -r requirements.txt   # if you add external deps; core agent is stdlib-only

# 3. Configure environment variables
export AGENT_WALLET_ADDRESS="0xYourWalletAddress"
export AGENT_WALLET_PRIVATE_KEY="0xYourPrivateKey"
export A0T_API_KEY="your_a0t_api_key"
export AGENT_SPEND_CAP_USD="10.0"
export AGENT_DAILY_COMPUTE_BUDGET_USD="5.0"

# 4. Run a single sandbox cycle
python agent.py --cycles 1 --sandbox

# 5. Run multiple cycles
python agent.py --cycles 5 --interval 30 --sandbox
```

---

## Agent Loop

```
RESEARCH  →  SCORE  →  SELECT  →  EXECUTE  →  LOG  →  REFLECT
```

1. **Research** – Surveys candidate revenue avenues (arbitrage, content, freelance, affiliate, micro-tasks).
2. **Score** – Ranks opportunities by expected ROI, risk, capital/compute fit, and historical learning boost.
3. **Select** – Picks the highest-scoring viable opportunity that fits within wallet balance, spend cap, and compute budget.
4. **Execute** – Runs the opportunity's strategy function (sandboxed by default; use `--live` for real transactions).
5. **Log** – Persists experiment data (inputs, rationale, result, P&L) to `memory.jsonl`.
6. **Reflect** – Updates opportunity scoring on the next cycle based on historical net profit and success rate.

---

## Configuration

All settings are controlled via environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `AGENT_WALLET_ADDRESS` | `""` | Your crypto wallet public address |
| `AGENT_WALLET_PRIVATE_KEY` | `""` | Wallet private key (keep secret!) |
| `A0T_API_KEY` | `""` | a0t compute credit API key |
| `A0T_BASE_URL` | `https://api.a0t.dev/v1` | a0t API base URL |
| `AGENT_SPEND_CAP_USD` | `10.0` | Hard daily spend cap in USD |
| `AGENT_DAILY_COMPUTE_BUDGET_USD` | `5.0` | Daily a0t compute credit budget |
| `AGENT_KILL_SWITCH_PATH` | `./KILL_SWITCH` | Path to kill-switch file |
| `AGENT_MEMORY_DB_PATH` | `./memory.jsonl` | Persistent experiment log |
| `AGENT_LOG_DIR` | `./logs` | Structured log output directory |
| `AGENT_SANDBOX_MODE` | `true` | If `true`, no real transactions are broadcast |

Create a `.env` file or export variables before running.

---

## Safety Features

- **Hard Spend Cap** – Every cycle checks `total_spent_today + estimated_cost <= spend_cap`. If exceeded, the agent skips the opportunity.
- **Kill Switch** – Create the file specified by `AGENT_KILL_SWITCH_PATH` (default `./KILL_SWITCH`) to instantly halt the agent at the start of the next cycle.
- **Compute Budget Guard** – If a0t remaining budget drops to zero, the agent stops gracefully.
- **Sandbox Mode** – Default `--sandbox` prevents any real on-chain transactions or live API calls. Use `--live` only when you are ready to risk real capital.

---

## Learning & Memory

Experiments are stored as JSON lines in `memory.jsonl`. Each record contains:

- `experiment_id` – Unique identifier
- `timestamp` – ISO-8601 UTC timestamp
- `opportunity_id` – Which strategy was attempted
- `decision_rationale` – Why the agent chose it
- `result` – Success flag, revenue, costs, net profit, execution time, logs, error
- `lessons` – Auto-generated insights based on recent performance

On subsequent cycles, the `MemoryStore` computes a **learning boost** for each opportunity:

```
learning_boost = (average_net_profit * 0.1) + (success_rate - 0.5)
```

This boost is added to the opportunity's composite score, so profitable strategies are favored and losing ones are deprioritized automatically.

---

## Opportunities Included

| ID | Name | Category | Sandbox Behavior |
|----|------|----------|------------------|
| `arb_dex_v1` | DEX Arbitrage | arbitrage | Simulated pool scan + profit estimate |
| `content_micro_v1` | AI Content Micro-service | content | Simulated product listing + random sale |
| `freelance_api_v1` | Freelance API Bidding | freelance | Simulated bid + random acceptance |
| `affiliate_micro_v1` | Affiliate Micro-campaign | affiliate | Simulated post + click/conversion estimate |

To add a real opportunity, subclass `Opportunity` and bind a real `execution_func` that returns an `AttemptResult`.

---

## Extending the Agent

### Add a New Opportunity

```python
from agent import Opportunity, ExecutionStrategies, AttemptResult, AgentContext

def my_custom_strategy(context: AgentContext, opp: Opportunity) -> AttemptResult:
    # ... your revenue logic ...
    return AttemptResult(success=True, revenue_usd=1.0, costs_usd=0.1, net_profit_usd=0.9, execution_time_seconds=5.0)

my_opp = Opportunity(
    id="my_opp_v1",
    name="My Custom Strategy",
    category="custom",
    description="...",
    expected_roi_annual_pct=50.0,
    risk_score=0.1,
    min_capital_usd=0.0,
    max_capital_usd=100.0,
    compute_cost_usd_estimate=0.50,
    time_to_result_hours=1.0,
    execution_func=my_custom_strategy,
)
```

Then register it in `ResearchModule.discover_opportunities()`.

### Replace Wallet / a0t Clients

Edit `WalletClient` and `A0TClient` in `agent.py` to call real RPC endpoints, REST APIs, or SDKs. The stubs are clearly marked with `# TODO: integrate real ...`.

---

## Project Structure

```
.
├── agent.py          # Core agent, loop, memory, safety
├── README.md         # This file
├── requirements.txt  # Python dependencies (if any)
├── memory.jsonl      # Auto-generated experiment log
└── logs/             # Auto-generated structured logs
```

---

## License

MIT
