"""Typed settings loaded from config/settings.yaml, with secrets from .env."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Paths(BaseModel):
    db: str = "data/ctrader.db"
    log_dir: str = "logs"


class DerivedInterval(BaseModel):
    source: str
    rule: str


class DataSettings(BaseModel):
    exchange: str = "coindcx"
    native_intervals: list[str] = Field(default_factory=lambda: ["1h", "1d"])
    derived_intervals: dict[str, DerivedInterval] = Field(default_factory=dict)
    pairs: list[str] = Field(default_factory=list)
    request_limit: int = 1000
    min_request_interval_s: float = 0.25


class FundingSettings(BaseModel):
    """INR <-> USDT conversion on the I-USDT_INR market (INR in, USDT pairs, INR out)."""
    fee_pct: float = 0.50          # INR spot fee, Regular 1 (GST added from costs.gst_on_fee_pct)
    half_spread_bps: float = 16.0  # half of the ~32 bps book spread seen 2026-12-06


class CostSettings(BaseModel):
    fee_pct_by_quote: dict[str, float] = Field(default_factory=lambda: {"INR": 0.50, "USDT": 0.17})
    gst_on_fee_pct: float = 18.0
    taker_fee_pct: float = 0.17
    maker_fee_pct: float = 0.17
    slippage_bps: float = 5
    tds_sell_pct: float = 1.0
    tax_gain_pct: float = 30.0
    funding: FundingSettings = Field(default_factory=FundingSettings)


class BacktestSettings(BaseModel):
    initial_capital: float = 100000.0
    min_rebalance_weight: float = 0.01   # ignore weight changes smaller than this
    holdout_months: int = 12             # last N months withheld unless explicitly included
    reports_dir: str = "reports"


class ResearchSettings(BaseModel):
    """Thresholds mirroring docs/criteria.md. Change only with a dated entry in that file."""
    max_drawdown: float = -0.50          # post-tax drawdown must be no worse than this
    min_round_trips: int = 30
    wf_train_months: int = 24
    wf_test_months: int = 6
    wf_min_positive_share: float = 0.70
    stability_min_share: float = 0.70
    min_pairs_passing: int = 3
    benchmark_pair: str = "B-BTC_USDT"
    research_log: str = "docs/research_log.md"
    universe: list[str] = Field(default_factory=lambda: [
        "B-BTC_USDT", "B-ETH_USDT", "B-BNB_USDT", "B-XRP_USDT", "B-LTC_USDT", "B-ADA_USDT",
        "B-LINK_USDT", "B-SOL_USDT", "B-DOGE_USDT"])


class ScoringSettings(BaseModel):
    """Weights and scales of the 0-100 strategy score (docs/scoring.md). Weights sum to 1."""
    w_risk_adjusted: float = 0.30
    w_growth: float = 0.20
    w_drawdown: float = 0.20
    w_consistency: float = 0.15
    w_breadth: float = 0.15
    sharpe_scale: float = 0.50       # Sharpe edge over BTC that earns a full 100
    cagr_scale: float = 0.25         # CAGR edge over BTC that earns a full 100
    dd_best: float = -0.10           # drawdown at or better than this scores 100
    dd_worst: float = -0.80          # drawdown at or worse than this scores 0
    stress_slippage_mult: float = 2.0
    scoreboard: str = "docs/scoreboard.md"


class RiskSettings(BaseModel):
    """Limits enforced before every paper (later live) order."""
    max_position_pct: float = 100.0        # largest weight of any one pair
    max_total_exposure_pct: float = 100.0  # sum of weights
    daily_loss_limit_pct: float = 5.0      # equity down this much since the UTC day began: no buying
    max_drawdown_halt_pct: float = 40.0    # drawdown from peak that flattens everything and halts
    price_sanity_pct: float = 10.0         # skip trading if live price is this far from last close


class PaperSettings(BaseModel):
    run_id: str = "default"
    strategy: str = "buy_and_hold"
    params: dict = Field(default_factory=lambda: {"pair": "B-BTC_USDT"})
    pairs: list[str] = Field(default_factory=lambda: ["B-BTC_USDT"])
    interval: str = "1d"
    initial_inr: float = 100000.0
    usdt_inr_rate: float | None = None     # None: read the live I-USDT_INR book at init
    run_delay_s: int = 120                 # wait this long after a bar closes before acting
    heartbeat_grace_s: int = 7200          # alert if a due bar is this late
    poll_s: int = 30
    # Live mode: if set, fetch only the newest `live_window` closed candles each bar (no history
    # download) and give the strategy just that window. Needed for 1m runs.
    live_window: int | None = None
    risk: RiskSettings = Field(default_factory=RiskSettings)


class Secrets(BaseModel):
    coindcx_api_key: str = ""
    coindcx_api_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class Settings(BaseModel):
    paths: Paths = Field(default_factory=Paths)
    data: DataSettings = Field(default_factory=DataSettings)
    costs: CostSettings = Field(default_factory=CostSettings)
    backtest: BacktestSettings = Field(default_factory=BacktestSettings)
    research: ResearchSettings = Field(default_factory=ResearchSettings)
    scoring: ScoringSettings = Field(default_factory=ScoringSettings)
    paper: PaperSettings = Field(default_factory=PaperSettings)
    secrets: Secrets = Field(default_factory=Secrets, repr=False)

    @property
    def db_path(self) -> Path:
        return _abs(self.paths.db)

    @property
    def reports_dir(self) -> Path:
        return _abs(self.backtest.reports_dir)

    @property
    def research_log_path(self) -> Path:
        return _abs(self.research.research_log)

    @property
    def scoreboard_path(self) -> Path:
        return _abs(self.scoring.scoreboard)

    @property
    def log_dir(self) -> Path:
        return _abs(self.paths.log_dir)


def _abs(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else PROJECT_ROOT / path


@lru_cache(maxsize=1)
def load_settings(config_path: str | None = None) -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")
    path = Path(config_path) if config_path else PROJECT_ROOT / "config" / "settings.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    settings = Settings(**raw)
    settings.secrets = Secrets(
        coindcx_api_key=os.getenv("COINDCX_API_KEY", ""),
        coindcx_api_secret=os.getenv("COINDCX_API_SECRET", ""),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
    )
    return settings
