"""Loads config/weights.toml into simple dataclasses."""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "weights.toml"


@dataclass
class FeatureSpec:
    name: str
    category: str
    weight: float
    description: str = ""
    # For numeric features: indicator is 0 at `safe`, 100 at `risky`, linear in between.
    # `safe` can be above `risky` for "lower is worse" features like wallet age.
    safe: float | None = None
    risky: float | None = None


@dataclass
class Floor:
    feature: str
    min_score: float
    reason: str
    min_value: float | None = None  # numeric features: floor applies when value >= this

    def triggered_by(self, value) -> bool:
        if value is None:
            return False
        if self.min_value is None:
            return bool(value)  # True, or a non-empty list of risky extensions
        return value >= self.min_value


@dataclass
class Limits:
    """Budget controls so one token can't use up a free plan."""

    max_signature_pages: int = 20  # x1000 signatures when paging history on standard RPC
    max_launch_transactions: int = 150
    max_creator_transactions: int = 40
    launch_window_minutes: int = 15
    sniper_slots: int = 5
    max_rps: float = 8.0  # Helius free plan allows 10 requests/second
    score_cache_seconds: int = 120


@dataclass
class Config:
    features: dict[str, FeatureSpec]
    floors: list[Floor]
    medium_band: float
    high_band: float
    allowlist: dict[str, str] = field(default_factory=dict)
    limits: Limits = field(default_factory=Limits)
    version: str = "unversioned"

    @property
    def total_weight(self) -> float:
        return sum(spec.weight for spec in self.features.values())


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Config:
    with open(path, "rb") as file:
        raw = tomllib.load(file)

    features = {
        name: FeatureSpec(
            name=name,
            category=spec["category"],
            weight=float(spec["weight"]),
            description=spec.get("description", ""),
            safe=spec.get("safe"),
            risky=spec.get("risky"),
        )
        for name, spec in raw["features"].items()
    }
    floors = [
        Floor(f["feature"], float(f["min_score"]), f["reason"], f.get("min_value")) for f in raw.get("floors", [])
    ]

    return Config(
        features=features,
        floors=floors,
        medium_band=float(raw["bands"]["medium"]),
        high_band=float(raw["bands"]["high"]),
        allowlist=dict(raw.get("allowlist", {})),
        limits=Limits(**raw.get("limits", {})),
        version=raw.get("version", "unversioned"),
    )
