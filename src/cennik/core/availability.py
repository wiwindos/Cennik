"""Explicit Forever corrections; independent of editable yield probabilities.

Do not infer availability from missing prices or from an item's numeric range.
Devilcore is a SoD craft absent in Forever (owner-confirmed 2026-12-07).
The crafted enchanting wands below cannot be disenchanted in this game.
"""
UNAVAILABLE_CRAFT_ITEMS = frozenset({227847, 227848})
NON_DISENCHANTABLE_ITEMS = frozenset({11287, 11288, 11289, 11290, 217287})


def craft_available(recipe):
    return recipe.result_item_id not in UNAVAILABLE_CRAFT_ITEMS


def disenchant_available(item_id):
    return item_id not in NON_DISENCHANTABLE_ITEMS


def opportunity_clause():
    """Filter old publications too, before counts/facets/pagination. No full payload reads."""
    crafts = ','.join(map(str, sorted(UNAVAILABLE_CRAFT_ITEMS)))
    wands = ','.join(map(str, sorted(NON_DISENCHANTABLE_ITEMS)))
    return (f"NOT (strategy IN ('buy_disenchant','craft_disenchant') AND json_extract(payload,'$.item_id') IN ({wands})) "
        f"AND NOT (strategy IN ('simple_craft','craft_graph','craft_disenchant') AND "
        f"(json_extract(payload,'$.item_id') IN ({crafts}) OR "
        f"coalesce(json_extract(payload,'$.details.recipe.result_item_id'),0) IN ({crafts}) OR EXISTS "
        f"(SELECT 1 FROM json_tree(opportunities.payload,'$.details.steps') j WHERE j.key='result_item_id' AND j.atom IN ({crafts}))))")
