#!/usr/bin/env python3
"""
Autonomous Revenue-Seeking AI Agent
====================================
A self-improving agent that researches, scores, selects, and executes
revenue-generating opportunities using a prefunded crypto wallet and
a0t compute credits.

Agent Loop
----------
1. RESEARCH   – Survey candidate revenue avenues.
2. SCORE      – Rank opportunities by expected ROI, risk, capital/compute fit.
3. SELECT     – Pick the best opportunity given current budget & memory.
4. EXECUTE    – Attempt the revenue strategy (sandboxed or live).
5. LOG        – Persist inputs, decision rationale, result, and P&L.
6. REFLECT    – Update opportunity scoring models based on outcomes.

Safety
------
- Hard spend cap (configurable, enforced before every spend).
- Manual kill-switch file (checked at the top of every loop).
- Graceful degradation when a0t compute credits are exhausted.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_CONFIG = {
    "wallet_address": os.getenv("AGENT_WALLET_ADDRESS", ""),
    "wallet_private_key": os.getenv("AGENT_WALLET_PRIVATE_KEY", ""),
    "a0t_api_key": os.getenv("A0T_API_KEY", ""),
    "a0t_base_url": os.getenv("A0T_BASE_URL", "https://api.a0t.dev/v1"),
    "spend_cap_usd": float(os.getenv("AGENT_SPEND_CAP_USD", "10.0")),
    "daily_compute_budget_usd": float(os.getenv("AGENT_DAILY_COMPUTE_BUDGET_USD", "5.0")),
    "kill_switch_path": os.getenv("AGENT_KILL_SWITCH_PATH", "./KILL_SWITCH"),
    "memory_db_path": os.getenv("AGENT_MEMORY_DB_PATH", "./memory.jsonl"),
    "log_dir": os.getenv("AGENT_LOG_DIR", "./logs"),
    "sandbox_mode": os.getenv("AGENT_SANDBOX_MODE", "true").lower() == "true",
}

# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class Opportunity:
    id: str
    name: str
    category: str  # e.g., 'arbitrage', 'content', 'freelance', 'trading', 'affiliate', 'micro_task'
    description: str
    expected_roi_annual_pct: float
    risk_score: float  # 0.0 (none) – 1.0 (extreme)
    min_capital_usd: float
    max_capital_usd: float
    compute_cost_usd_estimate: float
    time_to_result_hours: float
    execution_func: Optional[Callable[["AgentContext", "Opportunity"], "AttemptResult"]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def composite_score(self, context: AgentContext) -> float:
        """Higher is better."""
        # Normalize inputs
        roi = self.expected_roi_annual_pct / 100.0
        risk_penalty = self.risk_score * 2.0
        capital_fit = 1.0 if context.wallet_balance_usd >= self.min_capital_usd else 0.0
        compute_fit = 1.0 if context.remaining_compute_budget_usd >= self.compute_cost_usd_estimate else 0.0
        # Learning boost/penalty from memory
        learning_boost = context.memory.get_learning_boost(self.id)
        score = (roi * capital_fit * compute_fit) - risk_penalty + learning_boost
        return score


@dataclass
class AttemptResult:
    success: bool
    revenue_usd: float
    costs_usd: float
    net_profit_usd: float
    execution_time_seconds: float
    logs: List[str] = field(default_factory=list)
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Experiment:
    experiment_id: str
    timestamp: str
    opportunity_id: str
    opportunity_name: str
    decision_rationale: str
    result: AttemptResult
    lessons: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Memory / Learning Store
# ---------------------------------------------------------------------------

class MemoryStore:
    """Simple JSONL-backed persistent memory with in-memory index."""

    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.experiments: List[Experiment] = []
        self._load()

    def _load(self) -> None:
        if not self.db_path.exists():
            return
        with self.db_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    self.experiments.append(self._dict_to_experiment(data))
                except json.JSONDecodeError:
                    continue

    def _save(self, experiment: Experiment) -> None:
        with self.db_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(self._experiment_to_dict(experiment), default=str) + "\n")

    @staticmethod
    def _experiment_to_dict(exp: Experiment) -> Dict[str, Any]:
        return {
            "experiment_id": exp.experiment_id,
            "timestamp": exp.timestamp,
            "opportunity_id": exp.opportunity_id,
            "opportunity_name": exp.opportunity_name,
            "decision_rationale": exp.decision_rationale,
            "result": asdict(exp.result),
            "lessons": exp.lessons,
        }

    @staticmethod
    def _dict_to_experiment(data: Dict[str, Any]) -> Experiment:
        r = data["result"]
        return Experiment(
            experiment_id=data["experiment_id"],
            timestamp=data["timestamp"],
            opportunity_id=data["opportunity_id"],
            opportunity_name=data["opportunity_name"],
            decision_rationale=data["decision_rationale"],
            result=AttemptResult(
                success=r["success"],
                revenue_usd=r["revenue_usd"],
                costs_usd=r["costs_usd"],
                net_profit_usd=r["net_profit_usd"],
                execution_time_seconds=r["execution_time_seconds"],
                logs=r.get("logs", []),
                error=r.get("error"),
                metadata=r.get("metadata", {}),
            ),
            lessons=data.get("lessons", []),
        )

    def record(self, experiment: Experiment) -> None:
        self.experiments.append(experiment)
        self._save(experiment)

    def get_learning_boost(self, opportunity_id: str) -> float:
        """Return a boost/penalty based on historical performance."""
        relevant = [e for e in self.experiments if e.opportunity_id == opportunity_id]
        if not relevant:
            return 0.0
        avg_profit = sum(e.result.net_profit_usd for e in relevant) / len(relevant)
        success_rate = sum(1 for e in relevant if e.result.success) / len(relevant)
        # Positive boost if historically profitable, penalty if consistently losing
        return (avg_profit * 0.1) + (success_rate - 0.5)

    def generate_lessons(self, opportunity_id: str) -> List[str]:
        """Auto-generate lessons from recent experiments."""
        recent = [e for e in self.experiments if e.opportunity_id == opportunity_id][-5:]
        lessons: List[str] = []
        if not recent:
            return lessons
        profits = [e.result.net_profit_usd for e in recent]
        if all(p < 0 for p in profits):
            lessons.append(f"Opportunity {opportunity_id} has shown consistent losses — consider deprioritizing.")
        if any(e.result.error for e in recent):
            lessons.append(f"Recent errors detected for {opportunity_id}; review execution parameters.")
        if profits and profits[-1] > 0 and profits[-1] > sum(profits[:-1]) / max(len(profits) - 1, 1):
            lessons.append(f"Latest attempt for {opportunity_id} outperformed average — analyze what changed.")
        return lessons


# ---------------------------------------------------------------------------
# Wallet & Compute Credit Integrations (Pluggable)
# ---------------------------------------------------------------------------

class WalletClient:
    """Stub for crypto wallet interactions. Replace with real RPC/WalletConnect logic."""

    def __init__(self, address: str, private_key: str):
        self.address = address
        self._private_key = private_key

    def get_balance_usd(self) -> float:
        # TODO: integrate real on-chain balance + price oracle
        # For now, return a dummy value or read from env override
        return float(os.getenv("AGENT_WALLET_BALANCE_USD", "100.0"))

    def sign_and_send(self, tx_payload: Dict[str, Any]) -> Dict[str, Any]:
        # TODO: real signing logic
        logging.info("[Wallet] Would sign tx: %s", tx_payload)
        return {"tx_hash": "0xstub", "status": "pending"}


class A0TClient:
    """Stub for a0t compute credit API. Replace with real REST/gRPC client."""

    def __init__(self, api_key: str, base_url: str):
        self.api_key = api_key
        self.base_url = base_url

    def get_daily_budget_usd(self) -> float:
        # TODO: real API call
        return float(os.getenv("AGENT_DAILY_COMPUTE_BUDGET_USD", "5.0"))

    def get_remaining_budget_usd(self) -> float:
        # TODO: real API call
        return float(os.getenv("AGENT_REMAINING_COMPUTE_BUDGET_USD", "5.0"))

    def report_usage(self, usd_used: float, metadata: Dict[str, Any]) -> None:
        logging.info("[A0T] Reported usage: $%.4f | meta=%s", usd_used, metadata)


# ---------------------------------------------------------------------------
# Agent Context
# ---------------------------------------------------------------------------

@dataclass
class AgentContext:
    wallet: WalletClient
    a0t: A0TClient
    memory: MemoryStore
    config: Dict[str, Any]
    wallet_balance_usd: float = 0.0
    remaining_compute_budget_usd: float = 0.0
    total_spent_today_usd: float = 0.0

    def refresh_state(self) -> None:
        self.wallet_balance_usd = self.wallet.get_balance_usd()
        self.remaining_compute_budget_usd = self.a0t.get_remaining_budget_usd()

    def is_kill_switch_active(self) -> bool:
        return Path(self.config["kill_switch_path"]).exists()

    def would_exceed_spend_cap(self, additional_usd: float) -> bool:
        return (self.total_spent_today_usd + additional_usd) > self.config["spend_cap_usd"]


# ---------------------------------------------------------------------------
# Research Module
# ---------------------------------------------------------------------------

class ResearchModule:
    """Surveys candidate revenue avenues and returns Opportunity objects."""

    @staticmethod
    def discover_opportunities() -> List[Opportunity]:
        """Return a static list of known opportunity templates."""
        # In a real implementation, this could scrape APIs, RSS feeds, on-chain data, etc.
        return [
            Opportunity(
                id="arb_dex_v1",
                name="DEX Arbitrage (simulated)",
                category="arbitrage",
                description="Simulate triangular arbitrage across Uniswap V2/V3 pools.",
                expected_roi_annual_pct=15.0,
                risk_score=0.3,
                min_capital_usd=10.0,
                max_capital_usd=500.0,
                compute_cost_usd_estimate=0.50,
                time_to_result_hours=0.1,
                execution_func=ExecutionStrategies.simulated_dex_arbitrage,
            ),
            Opportunity(
                id="content_micro_v1",
                name="AI Content Micro-service",
                category="content",
                description="Generate and list a micro-digital product (e.g., Notion template, prompt pack).",
                expected_roi_annual_pct=200.0,
                risk_score=0.2,
                min_capital_usd=0.0,
                max_capital_usd=50.0,
                compute_cost_usd_estimate=1.00,
                time_to_result_hours=24.0,
                execution_func=ExecutionStrategies.simulated_content_listing,
            ),
            Opportunity(
                id="freelance_api_v1",
                name="Freelance API Bidding",
                category="freelance",
                description="Auto-bid on small Upwork/Fiverr-style tasks via API.",
                expected_roi_annual_pct=120.0,
                risk_score=0.25,
                min_capital_usd=0.0,
                max_capital_usd=0.0,
                compute_cost_usd_estimate=0.20,
                time_to_result_hours=72.0,
                execution_func=ExecutionStrategies.simulated_freelance_bid,
            ),
            Opportunity(
                id="affiliate_micro_v1",
                name="Affiliate Micro-campaign",
                category="affiliate",
                description="Post affiliate link in niche community (simulated).",
                expected_roi_annual_pct=50.0,
                risk_score=0.15,
                min_capital_usd=0.0,
                max_capital_usd=10.0,
                compute_cost_usd_estimate=0.10,
                time_to_result_hours=48.0,
                execution_func=ExecutionStrategies.simulated_affiliate_post,
            ),
        ]


# ---------------------------------------------------------------------------
# Execution Strategies
# ---------------------------------------------------------------------------

class ExecutionStrategies:
    """Sandboxed or stubbed execution functions for each opportunity type."""

    @staticmethod
    def simulated_dex_arbitrage(context: AgentContext, opp: Opportunity) -> AttemptResult:
        start = time.time()
        logs = ["Scanning simulated DEX pools..."]
        # Simulate finding an arb
        found_profit = 0.05  # USD
        gas_cost = 0.02
        net = found_profit - gas_cost
        logs.append(f"Found arb: +${found_profit:.4f}, gas: ${gas_cost:.4f}")
        if context.config["sandbox_mode"]:
            logs.append("SANDBOX: No real transaction broadcast.")
        else:
            # Real execution path
            pass
        return AttemptResult(
            success=True,
            revenue_usd=found_profit,
            costs_usd=gas_cost,
            net_profit_usd=net,
            execution_time_seconds=time.time() - start,
            logs=logs,
        )

    @staticmethod
    def simulated_content_listing(context: AgentContext, opp: Opportunity) -> AttemptResult:
        start = time.time()
        logs = ["Generating micro-product description...", "Listing on simulated marketplace..."]
        # Simulate a sale probability
        sale_prob = 0.3
        price = 5.0
        revenue = price if (hash(opp.id + str(time.time())) % 100) / 100 < sale_prob else 0.0
        costs = 0.50  # compute / platform fee estimate
        net = revenue - costs
        logs.append(f"Simulated sale result: revenue=${revenue:.2f}")
        return AttemptResult(
            success=revenue > 0,
            revenue_usd=revenue,
            costs_usd=costs,
            net_profit_usd=net,
            execution_time_seconds=time.time() - start,
            logs=logs,
        )

    @staticmethod
    def simulated_freelance_bid(context: AgentContext, opp: Opportunity) -> AttemptResult:
        start = time.time()
        logs = ["Fetching latest freelance tasks...", "Auto-generating proposal..."]
        # Simulate bid acceptance probability
        accepted = (hash(opp.id + str(time.time())) % 100) < 10
        revenue = 25.0 if accepted else 0.0
        costs = 0.20
        net = revenue - costs
        logs.append(f"Bid accepted: {accepted}")
        return AttemptResult(
            success=accepted,
            revenue_usd=revenue,
            costs_usd=costs,
            net_profit_usd=net,
            execution_time_seconds=time.time() - start,
            logs=logs,
        )

    @staticmethod
    def simulated_affiliate_post(context: AgentContext, opp: Opportunity) -> AttemptResult:
        start = time.time()
        logs = ["Selecting niche community...", "Posting affiliate link..."]
        clicks = hash(opp.id + str(time.time())) % 10
        conversion = 0.05
        commission_per_conversion = 2.0
        revenue = clicks * conversion * commission_per_conversion
        costs = 0.10
        net = revenue - costs
        logs.append(f"Simulated clicks: {clicks}, estimated revenue: ${revenue:.2f}")
        return AttemptResult(
            success=revenue > 0,
            revenue_usd=revenue,
            costs_usd=costs,
            net_profit_usd=net,
            execution_time_seconds=time.time() - start,
            logs=logs,
        )


# ---------------------------------------------------------------------------
# Orchestrator / Main Loop
# ---------------------------------------------------------------------------

class Agent:
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.wallet = WalletClient(config["wallet_address"], config["wallet_private_key"])
        self.a0t = A0TClient(config["a0t_api_key"], config["a0t_base_url"])
        self.memory = MemoryStore(config["memory_db_path"])
        self.context = AgentContext(
            wallet=self.wallet,
            a0t=self.a0t,
            memory=self.memory,
            config=config,
        )
        log_dir = Path(config["log_dir"])
        log_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(message)s",
            handlers=[
                logging.FileHandler(log_dir / f"agent_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.log"),
                logging.StreamHandler(sys.stdout),
            ],
        )

    def run_cycle(self) -> Optional[Experiment]:
        logging.info("=== Starting Agent Cycle ===")
        self.context.refresh_state()
        logging.info("Wallet balance: $%.2f | Compute remaining: $%.2f", self.context.wallet_balance_usd, self.context.remaining_compute_budget_usd)

        # Safety checks
        if self.context.is_kill_switch_active():
            logging.warning("Kill switch active. Halting.")
            return None
        if self.context.remaining_compute_budget_usd <= 0:
            logging.warning("Compute budget exhausted. Halting.")
            return None

        # 1. RESEARCH
        opportunities = ResearchModule.discover_opportunities()
        logging.info("Discovered %d opportunities", len(opportunities))

        # 2. SCORE
        scored = [(opp, opp.composite_score(self.context)) for opp in opportunities]
        scored.sort(key=lambda x: x[1], reverse=True)
        logging.info("Top 3 scored opportunities:")
        for opp, score in scored[:3]:
            logging.info("  %s (score=%.3f)", opp.name, score)

        # 3. SELECT
        chosen: Optional[Opportunity] = None
        for opp, score in scored:
            if score <= 0:
                continue
            if self.context.would_exceed_spend_cap(opp.compute_cost_usd_estimate):
                logging.info("Skipping %s: would exceed spend cap", opp.name)
                continue
            if self.context.remaining_compute_budget_usd < opp.compute_cost_usd_estimate:
                logging.info("Skipping %s: insufficient compute budget", opp.name)
                continue
            chosen = opp
            break

        if chosen is None:
            logging.info("No viable opportunity found this cycle.")
            return None

        logging.info("Selected opportunity: %s", chosen.name)
        rationale = f"Highest composite score ({chosen.composite_score(self.context):.3f}) within budget."

        # 4. EXECUTE
        result: AttemptResult
        try:
            if chosen.execution_func is None:
                raise RuntimeError("No execution function bound to opportunity.")
            result = chosen.execution_func(self.context, chosen)
        except Exception as exc:
            logging.error("Execution failed: %s", exc)
            result = AttemptResult(
                success=False,
                revenue_usd=0.0,
                costs_usd=0.0,
                net_profit_usd=0.0,
                execution_time_seconds=0.0,
                error=str(exc),
                logs=[traceback.format_exc()],
            )

        # Update spend tracking
        self.context.total_spent_today_usd += result.costs_usd
        self.a0t.report_usage(result.costs_usd, {"opportunity": chosen.id, "success": result.success})

        # 5. LOG
        experiment = Experiment(
            experiment_id=f"exp_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{chosen.id}",
            timestamp=datetime.now(timezone.utc).isoformat(),
            opportunity_id=chosen.id,
            opportunity_name=chosen.name,
            decision_rationale=rationale,
            result=result,
            lessons=self.memory.generate_lessons(chosen.id),
        )
        self.memory.record(experiment)

        # 6. REFLECT (already embedded in composite_score via memory learning boost)
        logging.info("Cycle complete. Net profit: $%.4f | Lessons: %s", result.net_profit_usd, experiment.lessons)
        return experiment

    def run(self, cycles: int = 1, interval_seconds: float = 60.0) -> List[Experiment]:
        results: List[Experiment] = []
        for i in range(cycles):
            logging.info("--- Cycle %d/%d ---", i + 1, cycles)
            exp = self.run_cycle()
            if exp is None:
                break
            results.append(exp)
            if i < cycles - 1:
                time.sleep(interval_seconds)
        logging.info("=== Agent Run Finished ===")
        return results


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Autonomous Revenue-Seeking AI Agent")
    parser.add_argument("--cycles", type=int, default=1, help="Number of agent cycles to run")
    parser.add_argument("--interval", type=float, default=60.0, help="Seconds between cycles")
    parser.add_argument("--sandbox", action="store_true", default=True, help="Run in sandbox mode (no real txs)")
    parser.add_argument("--live", action="store_true", help="Enable live execution (real transactions)")
    args = parser.parse_args()

    config = dict(DEFAULT_CONFIG)
    if args.live:
        config["sandbox_mode"] = False
        logging.warning("LIVE MODE ENABLED — REAL TRANSACTIONS MAY OCCUR")

    agent = Agent(config)
    experiments = agent.run(cycles=args.cycles, interval_seconds=args.interval)

    # Print summary
    print("\n=== EXPERIMENT SUMMARY ===")
    total_profit = sum(e.result.net_profit_usd for e in experiments)
    print(f"Cycles completed: {len(experiments)}")
    print(f"Total net profit: ${total_profit:.4f}")
    for e in experiments:
        status = "✅" if e.result.success else "❌"
        print(f"  {status} {e.opportunity_name} | profit=${e.result.net_profit_usd:.4f} | lessons={e.lessons}")


if __name__ == "__main__":
    main()
