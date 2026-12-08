from cennik.core.calculation import config_key
from cennik.core.models import AnalyticsConfig
from cennik.storage.sqlite import Store
from test_result_retention import run, opportunity


def publish(store,name,scope,selection,rows=(),generation='prices-v1'):
    r=run(name)
    r.config=AnalyticsConfig(enabled_strategies=['vendor_arbitrage','craft_graph','craft_disenchant'])
    r.generation=generation;r.strategy_versions={s:'1' for s in r.config.enabled_strategies}
    evidence=dict(generation=generation,config=config_key(r.config),computed_at=r.as_of.isoformat(),selection=selection)
    r.diagnostics={'calculation_scope':scope,'extended_analysis':evidence}
    values=[]
    for item_id,profession,profit,strategy in rows:
        o=opportunity(r,name+'-'+str(item_id)+'-'+strategy)
        o.item_id=item_id;o.potential_profit_copper=profit;o.strategy_id=strategy
        o.details={'recipe':{'profession':profession,'spell_id':item_id*10},'extended_analysis':evidence}
        values.append(o)
    store.begin(r,name);store.finish(r,values)
    return r


def items(store):
    return {(o['item_id'],o['strategy_id']):o for o in store.listing('market-a',limit=500)['items']}


def test_professions_accumulate_and_repeat_only_updates_selected_profession(tmp_path):
    store=Store(tmp_path/'state.sqlite')
    publish(store,'light','light',{},[(1,'',1,'vendor_arbitrage')])
    publish(store,'alchemy','extended',{'profession':'Alchemy'},[(10,'Alchemy',10,'craft_graph')])
    publish(store,'leather','extended',{'profession':'Leatherworking'},[(20,'Leatherworking',20,'craft_disenchant')])
    assert set(items(store))=={(1,'vendor_arbitrage'),(10,'craft_graph'),(20,'craft_disenchant')}
    publish(store,'alchemy-again','extended',{'profession':'alchemy'},[(11,'Alchemy',11,'craft_graph')])
    result=items(store)
    assert set(result)=={(1,'vendor_arbitrage'),(11,'craft_graph'),(20,'craft_disenchant')}
    assert result[(20,'craft_disenchant')]['details']['extended_analysis']['selection']['profession']=='Leatherworking'
    assert store.listing('market-a')['professions']==['Alchemy','Leatherworking']


def test_item_refresh_with_empty_result_removes_only_intersecting_roots(tmp_path):
    store=Store(tmp_path/'state.sqlite')
    publish(store,'all','extended',{},[(10,'Alchemy',10,'craft_graph'),(11,'Alchemy',11,'craft_graph'),
                                    (20,'Leatherworking',20,'craft_disenchant')])
    publish(store,'wrong-profession','extended',{'profession':'Leatherworking','item_ids':[10]})
    assert len(items(store))==3
    publish(store,'empty-root','extended',{'profession':'Alchemy','item_ids':[10]})
    assert set(items(store))=={(11,'craft_graph'),(20,'craft_disenchant')}
    publish(store,'empty-all','extended',{})
    assert not items(store)


def test_kept_scopes_keep_original_price_date_and_staleness(tmp_path):
    store=Store(tmp_path/'state.sqlite')
    first=publish(store,'alchemy','extended',{'profession':'Alchemy'},[(10,'Alchemy',10,'craft_graph')])
    publish(store,'new-prices','light',{},[(1,'',1,'vendor_arbitrage')],generation='prices-v2')
    publish(store,'leather','extended',{'profession':'Leatherworking'},[(20,'Leatherworking',20,'craft_disenchant')],generation='prices-v2')
    result=items(store)
    assert result[(10,'craft_graph')]['details']['extended_stale']
    assert result[(10,'craft_graph')]['details']['extended_analysis']['computed_at']==first.as_of.isoformat()
    assert not result[(20,'craft_disenchant')]['details']['extended_stale']


def test_repeated_same_item_does_not_duplicate_other_scopes(tmp_path):
    store=Store(tmp_path/'state.sqlite')
    publish(store,'all','extended',{},[(10,'Alchemy',10,'craft_graph'),(20,'Leatherworking',20,'craft_graph')])
    for i in range(4):
        publish(store,'repeat'+str(i),'extended',{'item_ids':[10]},[(10,'Alchemy',100+i,'craft_graph')])
    result=items(store)
    assert len(result)==2 and result[(10,'craft_graph')]['potential_profit_copper']==103
    assert result[(20,'craft_graph')]['potential_profit_copper']==20
