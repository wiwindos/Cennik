"""Dependency-complete, compact input for a bounded extended calculation."""
from collections import defaultdict

from cennik.core.diagnostics import metadata_summary
from cennik.engines.craft_graph import complete


def recipe_scope(recipes, selection):
    profession = selection.get('profession', '').casefold()
    requested = set(selection.get('item_ids', []))
    roots = [r for r in recipes if (not profession or (r.profession or '').casefold() == profession)
             and (not requested or r.result_item_id in requested)]
    producers = defaultdict(list)
    for index, recipe in enumerate(recipes):
        if complete(recipe):
            producers[recipe.result_item_id].append(index)
    # Keep every producer of every reachable reagent, including other professions.
    # A visited item set terminates cycles without deleting alternative routes.
    kept = {id(r) for r in roots}
    frontier = [row.item_id for recipe in roots for row in recipe.inputs]
    visited = set()
    while frontier:
        item = frontier.pop()
        if item in visited:
            continue
        visited.add(item)
        for index in producers.get(item, ()):
            recipe = recipes[index]
            kept.add(id(recipe))
            frontier.extend(row.item_id for row in recipe.inputs)
    selected = [r for r in recipes if id(r) in kept]
    items = {r.result_item_id for r in selected if r.result_item_id is not None}
    items.update(row.item_id for recipe in selected for row in recipe.inputs)
    return selected, items, {r.result_item_id for r in roots if r.result_item_id is not None}


def compact_quality(quality, items):
    rows = quality.get('metadata', [])
    groups = {}
    for row in rows:
        item = row.get('item_id')
        if item is not None and item not in items:
            continue
        target = groups.setdefault(item, {'item_id': item, 'status': 'COMPLETE', 'warnings': False})
        if row.get('status') in {'FAILED', 'NOT_AVAILABLE', 'NO_SCANS'}:
            target['status'] = 'FAILED'
        if row.get('warnings') or row.get('gaps'):
            target['warnings'] = True
    # PriceEngine uses these flags, not the original warning texts or time buckets.
    return {**quality, 'metadata_summary': quality.get('metadata_summary') or metadata_summary(rows),
            'metadata': list(groups.values())}


def select_data(recipes, prices, items, rules, quality, sales, selection):
    selected, needed, targets = recipe_scope(recipes, selection)
    eligible = targets.intersection(rules.items)
    needed.update(y.material_item_id for item in eligible for y in rules.yields(item))
    rule_items = {i: rules.items[i] for i in eligible}
    if not rule_items:
        # The validated rules schema requires one item. No selected recipe uses it.
        identity = next(iter(rules.items))
        rule_items[identity] = rules.items[identity]
    pools = {r.pool for r in rule_items.values()}
    reduced_rules = rules.model_copy(update={'items': rule_items,
        'pools': {key: rules.pools[key] for key in pools},
        'exclusions': {i: text for i, text in rules.exclusions.items() if i in rule_items}})
    compact = compact_quality(quality, needed)
    return {'recipes': selected, 'prices': {i: p for i, p in prices.items() if i in needed},
            'items': {i: item for i, item in items.items() if i in needed},
            'quality': compact,
            'sales': {i: rows for i, rows in sales.items() if i in needed},
            'rules': reduced_rules, 'rules_metadata': rules.metadata(),
            'stats': {'recipes_before': len(recipes), 'recipes': len(selected), 'targets': len(targets),
                      'items_before': len(items), 'items': sum(i in needed for i in items),
                      'prices_before': len(prices), 'prices': sum(i in needed for i in prices),
                      'rules_before': len(rules.items), 'rules': len(rule_items),
                      'metadata_before': len(quality.get('metadata', [])),
                      'metadata': len(compact['metadata'])}}
