import json
import subprocess
import sys

from test_disenchant import NOW, Provider, price
from test_extended_analysis import seed
from test_workspace import workspace as workspace

from ahledger.models import JobSpec
from ahledger.parsers import parse
from cennik.core.models import Recipe, RecipeInput
from cennik.engines.disenchant import BUNDLED, DisenchantRules
from cennik.workspace.extended_snapshot import compact_quality, recipe_scope, select_data
from cennik.workspace.extended_worker import calculate
from cennik.workspace.models import RefreshRequest


def provider():
    p = Provider()
    p.crafts[0].profession = 'Leatherworking'
    def recipe(spell, item, reagent, profession):
        return Recipe(spell_id=spell, version_hash='v1', result_item_id=item, qty_min=1, qty_max=1,
                      profession=profession, inputs=[RecipeInput(item_id=reagent, quantity=1)])
    p.crafts.extend([recipe(101, 10, 21, 'Alchemy'), recipe(102, 10, 22, 'Blacksmithing'),
                     recipe(103, 22, 10, 'Engineering'), recipe(999, 999, 998, 'Tailoring')])
    p.prices.update({21: price(21, 10), 22: price(22, 4), 998: price(998, 1), 999: price(999, 1000)})
    return p


def test_scope_keeps_cross_profession_alternatives_and_terminates_cycles():
    p = provider()
    recipes, items, targets = recipe_scope(p.crafts, {'profession': 'Leatherworking'})
    assert {r.spell_id for r in recipes} == {100, 101, 102, 103}
    assert {10, 11, 21, 22, 4239} <= items
    assert targets == {4239}
    assert 998 not in items and 999 not in items
    assert recipe_scope(p.crafts, {'profession': 'Tailoring', 'item_ids': [4239]}) == ([], set(), set())


def test_filtered_calculation_matches_full_input_and_keeps_rule_provenance(workspace, tmp_path):
    run = seed(workspace)
    run.as_of = NOW
    p = provider()
    rules = DisenchantRules.model_validate_json(BUNDLED.read_bytes())
    quality = {'metadata': [
        {'item_id': None, 'status': 'PARTIAL', 'warnings': ['coverage'], 'gaps': [{'day': 1}]},
        {'item_id': 10, 'status': 'FAILED', 'warnings': []},
        {'item_id': 998, 'status': 'FAILED', 'warnings': ['unrelated']}]}
    selection = {'profession': 'Leatherworking', 'item_ids': []}
    reduced = select_data(p.crafts, p.prices, p.catalog, rules, quality, {}, selection)
    full = {'recipes': p.crafts, 'prices': p.prices, 'items': p.catalog, 'rules': rules,
            'quality': quality, 'sales': {}}
    results = []
    for index, source in enumerate([full, reduced]):
        data = {'market': p.market, 'as_of': NOW.isoformat(), 'run': run.model_dump(mode='json'),
                'selection': selection, 'strategies': ['craft_graph', 'craft_disenchant'],
                'prices': {i: row.model_dump(mode='json') for i, row in source['prices'].items()},
                'items': {i: row.model_dump(mode='json') for i, row in source['items'].items()},
                'recipes': [r.model_dump(mode='json') for r in source['recipes']],
                'rules': source['rules'].model_dump(mode='json'), 'rules_metadata': rules.metadata(),
                'quality': source['quality'], 'sales_history': {}}
        path = tmp_path / f'input-{index}.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        result = tmp_path / f'output-{index}.json'
        calculate(path, result, tmp_path / 'progress.json')
        results.append(json.loads(result.read_text())['items'])
    assert results[0] and results[0] == results[1]
    assert len(reduced['rules'].items) == 1
    assert results[1][0]['details']['disenchant']['rules']['sha256'] == rules.sha256


def test_compact_quality_retains_global_and_selected_item_flags():
    quality = {'metadata': [{'item_id': None, 'status': 'NO_SCANS', 'gaps': [1]},
                            {'item_id': None, 'status': 'COMPLETE'},
                            {'item_id': 10, 'status': 'PARTIAL', 'warnings': ['x']},
                            {'item_id': 20, 'status': 'FAILED'}]}
    compact = compact_quality(quality, {10})
    flags = {r['item_id']: r for r in compact['metadata']}
    assert flags[None]['status'] == 'FAILED' and flags[None]['warnings']
    assert flags[10]['warnings'] and 20 not in flags
    assert compact['metadata_summary']['record_count'] == 4


def test_worker_does_not_import_database_runtime():
    subprocess.run([sys.executable, '-c', "import sys; import cennik.workspace.extended_worker; "
                    "assert not {'duckdb','pyarrow','cennik.services.analytics'}.intersection(sys.modules)"], check=True)


def test_reference_refresh_requests_full_catalog(workspace, monkeypatch):
    specs = []
    monkeypatch.setattr(workspace, 'request', lambda spec: specs.append(spec) or {'changed': False})
    workspace.refresh(RefreshRequest(dataset='references'))
    assert len(specs) == len(workspace.settings().professions)
    assert all(s.params['all'] == '1' and s.params['limit'] == '3000' for s in specs)


def test_560_recipes_are_complete_but_reaching_api_limit_is_partial():
    def response(count, limit):
        return json.dumps({'market': 'forever.pvp.alliance.eu', 'marketStatus': 'scanned',
            'generatedAt': NOW.isoformat(), 'pricesAsOf': NOW.isoformat(), 'filters': {'limit': limit},
            'recipes': [{'recipe': {'spellId': i}, 'result': {'id': i}, 'reagents': [{'id': 1, 'qty': 1}]}
                        for i in range(1, count + 1)]}).encode()
    spec = JobSpec(dataset='crafting', url='https://api.ahledger.com/v1/crafting/forever.pvp.alliance.eu',
                   market='forever.pvp.alliance.eu', params={'profession': 'Leatherworking', 'all': '1', 'limit': '3000'})
    assert parse(spec, response(560, 3000)).status == 'COMPLETE'
    assert parse(spec, response(3000, 3000)).status == 'PARTIAL'
