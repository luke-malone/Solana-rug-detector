"""Data classes passed between the pipeline stages.

raw RPC data -> Feature (calculated value) -> indicator (0-100) -> Contribution (indicator x weight)
"""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Feature:
    name: str
    value: Any  # None means "unknown" - it's left out of the score, never counted as 0
    detail: str = ""


@dataclass
class Contribution:
    feature: str
    value: Any
    indicator: float | None
    weight: float
    contribution: float | None  # indicator x normalised weight
    detail: str = ""


@dataclass
class ScoreResult:
    mint: str
    score: float  # final 0-100 index after floors
    raw_score: float | None  # weighted average before floors
    band: str  # low / medium / high / allowlisted / unknown
    confidence: float  # share of total weight that was available (0-1)
    floors_applied: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    contributions: list[Contribution] = field(default_factory=list)
    allowlisted_as: str | None = None
    context: dict[str, Any] = field(default_factory=dict)  # facts shown to the user but not scored
    config_version: str = ""

    def to_dict(self) -> dict:
        return asdict(self)
