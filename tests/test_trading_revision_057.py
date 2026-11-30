
import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler
from test_trading_lua import trading
from test_sniper import game, found
from test_auction_cycle import cycle, ROUTE
from cennik.worker.automation import Signal


def test_unknown_trap_purchase_archives_without_inventing_profit_and_releases_search(exchange):
    lua=trading(exchange)
    lua.execute(r"""
      C_AuctionHouse.ConfirmCommoditiesPurchase=function() end
      tr.db.worker_required=false;local ok,s=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',10,Cennik.db.pending.quantity*10)
      local attempt=Cennik.db.pending.attempt_id
      Cennik.Sniper:PurchaseUnknown('timeout')
      assert(not Cennik.db.pending and s.bought==0 and tr.db.enabled)
      assert(tr.followupSearch==s.id)
      local a=Cennik.db.sniper.unconfirmed_purchases[1];assert(a.attempt_id==attempt and a.quantity>0 and a.cost>0)
      local _,t=tr:MetricsReport('all','trap');assert(t.bought==0 and t.spent==0 and t.entry_profit==0)
      tr:Show('trap');tr:ShowCrawler();Cennik.Sniper:ShowFindings()
      assert(not rawget(tr.panel,'reconcile') and not rawget(tr.crawlerPanel,'reconcile') and not rawget(Cennik.Sniper.overlay,'reconcile'))
    """)


def test_crawler_unknown_keeps_gap_timer_and_can_buy_again_from_fresh_results(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      local deadline=tr:CrawlerHotWindow().hot_until
      Game.click(function() assert(tr:Execute()) end)
      local attempt=Cennik.db.pending.attempt_id
      Cennik.Sniper:PurchaseUnknown('no receipt')
      assert(not Cennik.db.pending and tr.db.crawler.bought==0 and tr.db.crawler.monitoring and tr.db.crawler.auto_buy)
      assert(tr:CrawlerHotWindow().hot_until==deadline)
      Game.advance(.1);observe();assert(tr.action and tr.action.crawler)
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.attempt_id~=attempt)
      Game.event('COMMODITY_PRICE_UPDATED',80,560);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(not Cennik.db.pending and tr.db.crawler.bought==7)
      assert(#Cennik.db.sniper.unconfirmed_purchases==1)
    """)


def test_manual_unknown_timeout_releases_pending_and_late_receipt_does_not_fabricate_purchase(exchange):
    lua=game(exchange, gear=True);found(lua, gear=True)
    lua.execute(r"""
      Game.click(function() assert(Cennik.Sniper:Buy(r.definition.id)) end)
      Game.advance(16);assert(not Cennik.db.pending and r.bought==0)
      Game.event('AUCTION_HOUSE_PURCHASE_COMPLETED',123);assert(r.bought==0)
      Cennik.Sniper.sharedBlocked=true
    """)
    found(lua, gear=True)
    lua.execute("Game.click(function() assert(Cennik.Sniper:Buy(r.definition.id)) end)")


@pytest.mark.parametrize('error', ['ADDON_BLOCKED','TRADE_INPUT_UNACKNOWLEDGED'])
def test_worker_recovers_on_fresh_handshake_without_manual_reset(tmp_path,error):
    h,w,c,_=cycle(tmp_path);h.settings.update(auto_trade=True,trade_key='F7')
    prior=[h.settings['token'],123,41];h.state.update(trade_sent=prior,trade_sent_at=0)
    h.block(error,'old purchase block')
    for heartbeat in (1,2,3):
        c[0]+=.3;w.value=Signal(9,heartbeat,3,123,42)
        h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert h.state['phase']=='watch' and not h.error_code and w.sent==['F7']
    assert h.state['trade_sent']==[h.settings['token'],123,42]


def test_recovery_preserves_financial_ticket_and_does_not_repeat_same_request(tmp_path):
    h,w,c,_=cycle(tmp_path);h.settings.update(auto_trade=True,trade_key='F7')
    prior=[h.settings['token'],123,41];h.state.update(trade_sent=prior,trade_sent_at=0)
    h.block('ADDON_BLOCKED','old block')
    for heartbeat in (1,2):
        c[0]+=.3;w.value=Signal(2,heartbeat,3,123,0)
        h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert h.state['phase']=='watch' and h.state['trade_sent']==prior and not w.sent
    c[0]+=.3;w.value=Signal(8,3,3,123,41)
    h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert not w.sent and h.state['trade_sent']==prior


@pytest.mark.parametrize('code,change',[(6,False),(9,True)])
def test_worker_waits_for_valid_context_and_final_signal_recheck(tmp_path,code,change):
    h,w,c,_=cycle(tmp_path);h.settings.update(auto_trade=True,trade_key='F7')
    h.block('ADDON_BLOCKED','not ready')
    if change:h.confirmed_signal=lambda *_:False
    for heartbeat in (1,2):
        c[0]+=.3;w.value=Signal(code,heartbeat,3,123,42)
        h.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert h.state['phase']=='blocked' and not w.sent
