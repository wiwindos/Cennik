import json

from cennik.addon.catalog_names import with_item_names
from cennik.addon.lua_data import Parser
from cennik.worker.agent import WorkerAgent


def test_existing_catalog_ids_get_missing_names_and_localized_aliases():
    catalog = {"workspace_id": "scope", "items": [
        {"item_id": 14047, "name": ""},
        {"item_id": 4338, "name": "Магическая ткань"},
        {"item_id": 11370, "name": ""},
        {"item_id": 5634, "name": "Free Action Potion"},
    ]}
    result = with_item_names(catalog)
    assert [r["item_id"] for r in result["items"]] == [14047, 4338, 11370, 5634]
    assert result["items"][0]["name"] == "Runecloth"
    assert result["items"][1]["name"] == "Магическая ткань"
    assert result["items"][1]["aliases"] == ["Mageweave Cloth"]
    assert result["items"][2]["name"] == "Dark Iron Ore"
    assert with_item_names(result) == result
    assert catalog["items"][0]["name"] == ""
    assert "aliases" not in catalog["items"][1]


def test_worker_fills_shared_catalog_from_existing_reference(tmp_path, monkeypatch):
    agent = WorkerAgent(tmp_path / "worker")
    addon = tmp_path / "game/Interface/AddOns/CennikAddon"
    addon.mkdir(parents=True)
    agent.settings["game_root"] = str(tmp_path / "game")
    route = {"id": "a" * 32, "realm": "Fixture", "character": "Player"}
    agent.manifest = {"device_id": "b" * 32,
                      "profile": {"market": "forever.pvp.alliance.us"}, "clients": [route]}
    payload = {"client_id": route["id"], "market_collector": {"market": "forever.pvp.alliance.us"},
               "sniper_catalog": {"workspace_id": "scope", "items": [
                   {"item_id": 14047, "name": ""}, {"item_id": 11370, "name": ""}]}}
    imports = agent.root / "imports"
    imports.mkdir(parents=True)
    path = imports / (route["id"] + ".json")
    path.write_text(json.dumps(payload), "utf-8")
    monkeypatch.setattr(agent, "owned_import", lambda _: None)
    monkeypatch.setattr(agent.cycle, "wire", lambda _: {})
    agent.write_import()
    text = (addon / "ImportedData.lua").read_text("utf-8")
    envelope = Parser(text.split("CennikImport=", 1)[1]).value()
    rows = envelope["shared"]["sniper_catalog"]["items"]
    assert [(r["item_id"], r["name"]) for r in rows] == [(14047, "Runecloth"), (11370, "Dark Iron Ore")]
    assert json.loads(path.read_text("utf-8")) == payload
