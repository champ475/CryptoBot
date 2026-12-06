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
