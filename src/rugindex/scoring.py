"""Turns features into the 0-100 risk index.

Rules (from the design doc, with the v0.1 review fixes):
- every feature -> indicator 0..100
- score = weighted average over KNOWN features only ("missing is not zero")
- floors: a dangerous capability sets a minimum score so it can't be averaged away
- confidence = available weight / total weight
"""

from rugindex.config import Config, FeatureSpec
from rugindex.models import Contribution, Feature, ScoreResult


def indicator(spec: FeatureSpec, value) -> float | None:
    """Map a feature value onto 0 (safe) .. 100 (risky)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return 100.0 if value else 0.0
    if isinstance(value, (list, tuple, set)):
        return 100.0 if value else 0.0
    if spec.safe is not None and spec.risky is not None and spec.safe != spec.risky:
        position = (value - spec.safe) / (spec.risky - spec.safe)  # 0 at safe end, 1 at risky end
        return round(100 * min(1.0, max(0.0, position)), 2)
    raise ValueError(f"No indicator mapping for feature '{spec.name}' with value {value!r}")


def band_for(score: float, config: Config) -> str:
    if score >= config.high_band:
        return "high"
    if score >= config.medium_band:
        return "medium"
    return "low"


def score_features(mint: str, features: list[Feature], config: Config) -> ScoreResult:
    by_name = {f.name: f for f in features}
    known_weight = sum(
        spec.weight for name, spec in config.features.items() if by_name.get(name) and by_name[name].value is not None
    )

    contributions, missing = [], []
    weighted_sum = 0.0
    for name, spec in config.features.items():
        feature = by_name.get(name)
        value = feature.value if feature else None
        ind = indicator(spec, value)
        if ind is None:
            missing.append(name)
            contributions.append(Contribution(name, None, None, spec.weight, None, feature.detail if feature else ""))
            continue
        share = spec.weight / known_weight
        weighted_sum += ind * share
        contributions.append(Contribution(name, value, ind, spec.weight, round(ind * share, 2), feature.detail))

    confidence = round(known_weight / config.total_weight, 3) if config.total_weight else 0.0
    if known_weight == 0:
        return ScoreResult(
            mint, 0.0, None, "unknown", 0.0, missing=missing, contributions=contributions,
            config_version=config.version,
        )

    raw = round(weighted_sum, 2)
    final, floors_applied = raw, []
    for floor in config.floors:
        feature = by_name.get(floor.feature)
        if feature and floor.triggered_by(feature.value):
            floors_applied.append(floor.reason)
            final = max(final, floor.min_score)

    result = ScoreResult(
        mint=mint,
        score=round(final, 2),
        raw_score=raw,
        band=band_for(final, config),
        confidence=confidence,
        floors_applied=floors_applied,
        missing=missing,
        contributions=contributions,
        config_version=config.version,
    )

    if mint in config.allowlist:
        # Regulated stablecoins keep mint/freeze authority for legal reasons - don't flag them.
        result.allowlisted_as = config.allowlist[mint]
        result.score = 0.0
        result.band = "allowlisted"
    return result
