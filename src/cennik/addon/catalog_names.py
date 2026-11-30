"""Reuse verified item names for existing catalog IDs; never add new items."""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def reference_item_names():
    path = Path(__file__).resolve().parents[1] / "reference/game_names.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text("utf-8")).get("names", {}).get("item", {})


def with_item_names(catalog):
    reference = reference_item_names()
    items = []
    for row in catalog.get("items", []):
        item = dict(row)
        english = reference.get(str(item.get("item_id")))
        if english:
            if not item.get("name"):
                item["name"] = english
            elif item["name"].casefold() != english.casefold():
                item["aliases"] = list(dict.fromkeys([*item.get("aliases", []), english]))
        items.append(item)
    return {**catalog, "items": items}
