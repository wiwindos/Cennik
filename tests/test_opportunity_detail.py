from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_workspace import workspace, scan
from test_bulk import opportunity
from test_disenchant import Provider
from test_server import server, AUTH

from cennik.core.models import Recipe, RecipeInput
from cennik.engines.craft_graph import complete, CraftGraph, MaterialOffer
from cennik.strategies.disenchant import DisenchantValuation
from cennik.workspace.item_context import item_context
from cennik.workspace.web import create_app
from cennik.core.models import Run


def test_unavailable_recipes_and_crafted_wands_are_hidden_before_pagination(workspace,tmp_path):
    gauntlet=opportunity('bad',strategy='craft_disenchant',item=227848)
    gauntlet.details['recipe']={'result_item_id':227848,'profession':'Leatherworking','spell_id':1}
    intermediate=opportunity('bad-chain',strategy='craft_graph',item=4239)
    intermediate.details['steps']=[{'recipe':{'result_item_id':227847}}]
    wand=opportunity('wand',strategy='buy_disenchant',item=11287)
    good=opportunity('good',strategy='craft_disenchant',item=4239)
    ordinary_wand=opportunity('resale',strategy='simple_craft',item=11287)
    now=workspace.evaluation_now()
    run=Run(run_id='bulk-fixture',market=workspace.market_key,started_at=now,as_of=now,
            generation=workspace.generation(),config=workspace.store.settings().config,
            strategy_versions={},status='completed')
    workspace.store.begin(run,'availability');workspace.store.finish(run,[gauntlet,intermediate,wand,good,ordinary_wand])
    result=workspace.store.listing(workspace.market_key,limit=1)
    assert result['total']==2 and len(result['items'])==1
    for op in (gauntlet,intermediate,wand):assert workspace.store.detail(workspace.market_key,op.id) is None
    assert workspace.store.detail(workspace.market_key,ordinary_wand.id)
    assert workspace.store.listing(workspace.market_key,item_id=4239)['total']==1


def test_unavailable_intermediate_cannot_be_used_in_craft_path():
    bad=Recipe(spell_id=1,version_hash='v',result_item_id=227848,qty_min=1,qty_max=1,
               inputs=[RecipeInput(item_id=2589,quantity=1)])
    root=Recipe(spell_id=2,version_hash='v',result_item_id=4239,qty_min=1,qty_max=1,
                inputs=[RecipeInput(item_id=227848,quantity=1)])
    graph=CraftGraph([bad,root],{2589:MaterialOffer(2589,1,'auction')})
    assert not complete(bad) and graph.plan(bad) is None and graph.plan(root) is None


def test_crafted_wand_never_gets_a_disenchant_valuation():
    from test_disenchant import context
    from cennik.engines.disenchant import BUNDLED,DisenchantRules
    # Real bundled models may contain generic weapon pools: policy wins over them.
    c=context(DisenchantRules.model_validate_json(BUNDLED.read_bytes()))
    value,reason=DisenchantValuation(c).quote(11287,1)
    assert value is None and reason=='item_not_disenchantable_forever'


def seed_prices(w):
    now=w.evaluation_now()
    rows=[
        dict(item_id=2589,market=w.market_key,source='AHL1',observed_at=now-timedelta(minutes=10),
             retrieved_at=now,min_copper=120,median_copper=150,median30d_copper=100),
        dict(item_id=2589,market=w.market_key,source='Cennik replicate',observed_at=now-timedelta(minutes=2),
             retrieved_at=now,min_copper=110,median_copper=140),
        dict(item_id=2589,market='other',source='AHL1',observed_at=now-timedelta(minutes=1),
             retrieved_at=now,min_copper=1,median30d_copper=1),
        dict(item_id=2589,market=w.market_key,source='AHL1',observed_at=now+timedelta(days=1),
             retrieved_at=now,min_copper=999,median30d_copper=999),
    ]
    for row in rows:
        row['observed_at']=row['observed_at'].isoformat()
        row['retrieved_at']=row['retrieved_at'].isoformat()
    w.market.insert_rows('price_snapshots',rows)


def test_context_keeps_history_distinct_from_snapshot_scoped_by_market_and_cutoff(workspace):
    seed_prices(workspace)
    result=item_context(workspace,[2589,2590])
    first,missing=result['items']
    assert first['history']['copper']==100 and first['history']['period_days']==30
    assert first['current']['min_copper']==110 and first['current']['median_copper']==140
    assert missing['history'] is None and missing['current'] is None
    workspace.save_settings(workspace.settings().model_copy(update={'own_data_only':True}))
    first=item_context(workspace,[2589])['items'][0]
    assert first['history'] is None and first['current']['min_copper']==110


def test_context_api_validates_bounded_ids_and_has_icon_csp(workspace):
    seed_prices(workspace)
    app=create_app(workspace.root,workspace=workspace)
    with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as client:
        r=client.get('/api/v2/opportunity-items?ids=2589')
        assert r.status_code==200 and r.json()['items'][0]['history']['copper']==100
        assert 'https://nether.wowhead.com' in r.headers['content-security-policy']
        for value in ('0','a','1,-2',','.join(map(str,range(1,152)))):
            assert client.get('/api/v2/opportunity-items',params={'ids':value}).status_code==422


def test_server_preserves_mounted_card_icon_policy_but_root_stays_local(server):
    app,http,p=server
    r=http.get('/m/'+p.id+'/',headers=AUTH)
    assert r.status_code==200
    assert "https://nether.wowhead.com" in r.headers['content-security-policy']
    assert "https://wow.zamimg.com" in r.headers['content-security-policy']
    assert 'nether.wowhead.com' not in http.get('/server/api/state',headers=AUTH).headers['content-security-policy']

# EOF
