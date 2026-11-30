
import json
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler
from test_auction_cycle import cycle,ROUTE
from cennik.worker.automation import Signal


def test_goldthorn_above_cap_skips_monitoring_and_next_item_is_scanned(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;0.0910\n2770;1'));tr.db.crawler.watch_seconds=30
      Game.commodity[2589]={{quantity=169,unitPrice=1005,numOwnerItems=0},{quantity=136,unitPrice=1006,numOwnerItems=0},{quantity=5,unitPrice=1330,numOwnerItems=0}}
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      tr:Tick(.05);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr:CrawlerHotWindow() and not tr.action)
      for i=1,126 do Game.advance(.25);Game.commodity[2589][1].quantity=169+i;observe() end
      assert(not tr:CrawlerHotWindow() and not tr.action and tr.db.crawler.bought==0)
      tr:Tick(.05);assert(tr.search and tr.search.strategy.item_id==2770)
      local resets=0;for _,event in pairs(tr.crawler.diagnostic.recent) do if event.kind=='watch_reset' then resets=resets+1 end end;assert(resets==0)
    """)


def test_only_new_eligible_depth_renews_not_decreases_or_higher_reference(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe();assert(tr:CrawlerHotWindow().hot_until==10)
      Game.advance(6);Game.commodity[2589][1].quantity=4;observe();assert(tr:CrawlerHotWindow().hot_until==16)
      Game.advance(1);Game.commodity[2589][1].quantity=3;observe();assert(tr:CrawlerHotWindow().hot_until==16)
      Game.advance(1);Game.commodity[2589][3].unitPrice=120;observe();assert(tr:CrawlerHotWindow().hot_until==16)
      Game.advance(1);Game.commodity[2589][1].unitPrice=79;observe();assert(tr:CrawlerHotWindow().hot_until==19)
      Game.advance(1);tr:Initialize();observe();assert(tr:CrawlerHotWindow().hot_until==19)
      Game.advance(9);observe();assert(not tr:CrawlerHotWindow())
    """)


def test_expired_gap_can_restart_after_verified_absence_but_not_unknown_owners(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe()
      local rows=Cennik.Adapter:Results(2589,key,true)
      Game.advance(4)
      local unknown=Cennik:Clone(rows);for _,r in ipairs(unknown) do r.ownership_known=false end
      tr:CrawlerObserve(2589,unknown,key,true,{result_after_call=true});observe();assert(tr:CrawlerHotWindow().hot_until==10)
      Game.advance(7);observe();assert(not tr:CrawlerHotWindow())
      tr:CrawlerObserve(2589,{{item_id=2589,item_key=key,unit_price=100,quantity=100,ownership_known=true,owned=false}},key,true,{result_after_call=true})
      observe();assert(tr:CrawlerHotWindow().hot_until==21)
    """)


def test_reload_of_old_watch_seeds_baseline_without_extending_and_restart_is_explicit(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe();tr.db.crawler.gap_observations={}
      Game.advance(4);tr:Initialize();observe();assert(tr:CrawlerHotWindow().hot_until==10)
      Game.advance(7);observe();assert(not tr:CrawlerHotWindow())
      tr:CrawlerStop();tr:CrawlerSetMonitoring(true);observe();assert(tr:CrawlerHotWindow().hot_until==21)
    """)


def test_new_individual_auction_extends_but_commodity_group_id_churn_does_not(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true)
      local rows={{item_id=2589,item_key=key,unit_price=80,quantity=1,ownership_known=true,owned=false,auction_id=11},
        {item_id=2589,item_key=key,unit_price=100,quantity=10,ownership_known=true,owned=false,auction_id=12}}
      tr:CrawlerObserve(2589,rows,key,false,{result_after_call=true});assert(tr:CrawlerHotWindow().hot_until==10)
      Game.advance(4);rows[1].auction_id=13
      tr:CrawlerObserve(2589,rows,key,false,{result_after_call=true});assert(tr:CrawlerHotWindow().hot_until==14)
      Game.advance(1);rows[1].auction_id=14
      tr:CrawlerObserve(2589,rows,key,true,{result_after_call=true});assert(tr:CrawlerHotWindow().hot_until==14)
    """)



def test_unverified_results_do_not_change_deadline_or_baseline(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe();Game.advance(4)
      Game.commodity[2589][1].quantity=5
      local rows=Cennik.Adapter:Results(2589,key,true)
      tr:CrawlerObserve(2589,rows,key,true,{result_after_call=false})
      assert(tr:CrawlerHotWindow().hot_until==10)
      tr:CrawlerObserve(2589,rows,key,true,{result_after_call=true})
      assert(tr:CrawlerHotWindow().hot_until==14)
    """)



def test_replaced_list_discards_old_gap_baselines(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe();assert(next(tr.db.crawler.gap_observations))
      tr.db.crawler.limits={};tr.db.crawler.list_revision=tr.db.crawler.list_revision+1
      tr:Initialize();assert(not next(tr.db.crawler.gap_observations) and not tr:CrawlerHotWindow())
    """)


def test_sent_key_wait_does_not_log_false_errors_or_recheck_retired_signal(tmp_path):
    h,w,c,_=cycle(tmp_path);h.settings.update(auto_trade=True,trade_key='F7')
    for pulse in (1,2):
        c[0]+=.2;w.value=Signal(8,pulse,3,123,44);h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert w.sent==['F7']
    c[0]+=.2;w.value=Signal(1,3,3,123,1)
    h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True,observed_signal=Signal(8,3,3,123,44))
    events=json.loads(h.events_path.read_text('utf-8'))
    assert not [e for e in events if e.get('reason') in {'ticket_already_sent','signal_recheck_failed'}]
    assert w.sent==['F7'] and h.state['phase']=='watch'


def test_real_input_timeout_still_blocks_and_last_moment_ack_is_not_false_error(tmp_path):
    h,w,c,_=cycle(tmp_path);h.settings.update(auto_trade=True,trade_key='F7')
    for pulse in (1,2):
        c[0]+=.2;w.value=Signal(8,pulse,3,123,44);h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    c[0]+=3.1;w.value=Signal(2,3,3,123,0)
    h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True,observed_signal=Signal(8,3,3,123,44))
    assert h.state['phase']=='watch' and not h.error_code and w.sent==['F7']
    c[0]+=.1;w.value=Signal(8,4,3,123,44);h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert h.state['phase']=='blocked' and h.error_code=='TRADE_INPUT_UNACKNOWLEDGED' and w.sent==['F7']
