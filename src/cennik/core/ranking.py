"""Deterministic candidate validation and ranking, with no database dependencies."""
from collections.abc import Iterable
from decimal import Decimal

from cennik.core.interfaces import EvaluationContext, Strategy
from cennik.core.models import Opportunity, Run


def rank(opportunity: Opportunity, context: EvaluationContext) -> Opportunity:
    config = context.config
    profit = Decimal(opportunity.potential_profit_copper)
    profit_component = profit / (profit + config.ranking_profit_scale_copper)
    roi_component = min(Decimal(1), opportunity.roi_percent / config.ranking_roi_cap_percent)
    freshness = max(Decimal(0), 1 - Decimal(opportunity.data_age_seconds) / config.max_price_age_seconds)
    quality = {"limited": Decimal("0.4"), "moderate": Decimal("0.7"), "strong": Decimal(1)}[opportunity.confidence]
    penalty = 1 / (1 + config.ranking_risk_penalty * len(opportunity.risk_flags))
    price = context.prices.current.get(opportunity.item_id)
    liquidity = Decimal(1)
    # A modest tie-break proxy based on source-estimated sales / observed supply.
    # This is not a probability and missing liquidity gets no invented estimate.
    if price and price.quantity and price.sales_estimated_per_day is not None and "stale_sales_estimate" not in opportunity.risk_flags:
        proxy = min(Decimal(1), max(Decimal(0), price.sales_estimated_per_day) / price.quantity)
        liquidity += proxy / 10
    score = 100 * (profit_component * Decimal("0.45") + roi_component * Decimal("0.25") + freshness * Decimal("0.15") + quality * Decimal("0.15")) * penalty * liquidity
    opportunity.rating = score.quantize(Decimal("0.0001"))
    opportunity.details["ranking"] = {
        "formula": "100*(0.45*P/(P+scale)+0.25*min(ROI/cap,1)+0.15*freshness+0.15*quality)/(1+risk_penalty*flags)*liquidity",
        "profit_component": str(profit_component), "roi_component": str(roi_component),
        "freshness": str(freshness), "quality": str(quality), "risk_multiplier": str(penalty),
        "liquidity_multiplier": str(liquidity), "note": "deterministic ranking, not sale probability",
    }
    return opportunity


def rank_candidates(values: Iterable[Opportunity], strategy: Strategy, context: EvaluationContext,
                     unique: dict[tuple, Opportunity], run: Run) -> None:
    for value in values:
        # All plugins obey the same scope and integer-money contract.
        candidate = Opportunity.model_validate(value.model_dump())
        if (candidate.market != run.market or candidate.run_id != run.run_id
            or candidate.strategy_id != strategy.id or candidate.strategy_version != strategy.version
            or candidate.observed_at > (run.data_as_of or run.as_of)):
            raise ValueError("Strategy returned an opportunity outside its run context")
        if run.development_mode:
            candidate.details["development"] = {"enabled": True, "as_of": run.as_of.isoformat(),
                "data_as_of": run.data_as_of.isoformat() if run.data_as_of else None,
                "note": "All saved evidence with a frozen clock; not a historical replay or live signal"}
        key = (candidate.strategy_id, candidate.item_id, candidate.action,
               candidate.details.get("spell_id"), candidate.details.get("version_hash"))
        if key not in unique:
            unique[key] = rank(candidate, context)
