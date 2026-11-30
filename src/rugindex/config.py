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
    low: float | None = None  # for percentage features: indicator 0 at/below this
    high: float | None = None  # ... and 100 at/above this


@dataclass
class Floor:
    feature: str
    min_score: float
    reason: str


@dataclass
class Config:
    features: dict[str, FeatureSpec]
    floors: list[Floor]
    medium_band: float
    high_band: float
    allowlist: dict[str, str] = field(default_factory=dict)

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
            low=spec.get("low"),
            high=spec.get("high"),
        )
        for name, spec in raw["features"].items()
    }
    floors = [Floor(f["feature"], float(f["min_score"]), f["reason"]) for f in raw.get("floors", [])]

    return Config(
        features=features,
        floors=floors,
        medium_band=float(raw["bands"]["medium"]),
        high_band=float(raw["bands"]["high"]),
        allowlist=dict(raw.get("allowlist", {})),
    )
