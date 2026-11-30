import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def test_queued_action_publishes_both_markers_without_a_frame_wait_and_keeps_pause_gates(exchange):
    lua = trading(exchange)
    lua.execute('''
      local a=Cennik.Automation
      CennikImport.automation={enabled=true,any_character=true,client_id='fixture',auto_trade=true,auto_sniper=false,
        trade_protocol=2,token='123456abcdef',start_revision=1}
      a:Initialize();Game.advance(4);a.initial_open=false
      tr.db.worker_required=false;tr.db.enabled=true
      tr:Queue({kind='buy',label='fixture',lot={item_id=2589,quantity=1}})
      assert(a.code==8 and tr.action,tostring(a.code)..' '..tostring(a.reason)..' '..tostring(tr:Active())..' '..tostring(tr.db.enabled))
      for i=1,13 do for j=1,4 do assert(a.cells[i].color[j]==a.mirrorCells[i].color[j]) end end
      a.db.local_pause=true
      tr:Queue({kind='buy',label='paused',lot={item_id=2589,quantity=1}})
      assert(a.code==0,'publishing cannot bypass local pause')
      a.db.local_pause=false;tr.manualFinancial={kind='buy'}
      tr:Queue({kind='buy',label='manual',lot={item_id=2589,quantity=1}})
      assert(a.code~=8 and not tr.action,'manual financial operation retains priority')
      CennikImport.automation={enabled=false};a:Initialize()
      assert(not a.marker:IsShown() and not a.mirror:IsShown())
    ''')


def start_bulk(lua):
    lua.execute('''
      local _,s=tr:AddStrategy(def);strategy=s;s.confirm_immediate=false
      key=C_AuctionHouse.MakeItemKey(2589)
      Game.commodity[2589]={{quantity=6,unitPrice=10,numOwnerItems=1,containsAccountItem=true}}
      tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      assert(tr:StrategyAction() and tr.action.lot.quantity==5)
      Game.click(function() assert(tr:Execute()) end)
    ''')


def test_same_call_cache_event_cannot_prepare_a_purchase_and_server_result_is_traced(exchange):
    lua = trading(exchange)
    lua.execute('''
      local _,s=tr:AddStrategy(def);tr.ownedAsked=GetTime()
      local key=C_AuctionHouse.MakeItemKey(2589)
      C_AuctionHouse.SendSearchQuery=function(k)
        Game.commodity[2589]={{quantity=100,unitPrice=1,numOwnerItems=0}}
        Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED')
        Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      end
      tr:SearchTick()
      assert(tr.search and tr.search.in_call==false and not tr.action and not tr.prices[2589])
      assert(not tr.search.wire_response_ms,'a same-call transport notice cannot prove freshness')
      local ticket=tr.search.ticket
      assert(ticket and ticket.row.outcome=='pending' and ticket.row.synchronous_cache_events==1)
      Game.advance(.2)
      Game.commodity[2589]={{quantity=4,unitPrice=10,numOwnerItems=1,containsAccountItem=true}}
      Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED')
      Game.event('AUCTION_HOUSE_NEW_RESULTS_RECEIVED',key)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr.search and tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==3)
      local audit=s.last_market.audit
      assert(audit.result_after_call and audit.synchronous_cache_events==1)
      assert(audit.elapsed_ms>=199 and audit.wire_response_ms>=199)
      assert(audit.server_notice=='AUCTION_HOUSE_NEW_RESULTS_RECEIVED')
      assert(ticket.row.outcome=='response' and ticket.row.elapsed_ms>=199 and ticket.row.server_notice_keyed)
    ''')


def test_cache_update_before_transport_response_waits_and_reads_final_server_cache(exchange):
    lua = trading(exchange)
    lua.execute('''
      local _,s=tr:AddStrategy(def);tr.ownedAsked=GetTime()
      tr:SearchTick();local q=tr.search
      Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_SENT')
      Game.commodity[2589]={{quantity=99,unitPrice=1,numOwnerItems=0}}
      Game.advance(.01);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.search==q and q.pending_result and not tr.action and not tr.prices[2589])
      assert(q.ticket.row.outcome=='pending' and q.ticket.row.pre_wire_results==1)
      Game.commodity[2589]={{quantity=4,unitPrice=10,numOwnerItems=1}}
      Game.advance(.19);Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED')
      assert(not tr.action,'finish the response event batch before reading the cache')
      Game.advance(.01)
      assert(not tr.search and tr.action and tr.action.lot.quantity==3 and tr.action.lot.unit_price==10)
      assert(s.last_market.audit.freshness=='transport_response')
      assert(q.ticket.row.outcome=='response' and q.ticket.row.elapsed_ms>=199)
    ''')


@pytest.mark.parametrize('supply,own,expected', [(3, 1, 1), (1, 0, 0)])
def test_expensive_bulk_quote_rechecks_fresh_supply_and_preserves_reserve(exchange, supply, own, expected):
    lua = trading(exchange)
    start_bulk(lua)
    lua.globals().supply, lua.globals().own, lua.globals().expected = supply, own, expected
    lua.execute('''
      Game.event('COMMODITY_PRICE_UPDATED',20,100)
      assert(not Cennik.db.pending and not tr.action and not tr.prices[2589])
      assert(strategy.price_probe and strategy.bought==0)
      local rejection
      for _,r in ipairs(tr.db.history) do if r.kind=='quote_rejected' then rejection=r end end
      assert(rejection.quantity==5 and rejection.quoted_unit==20 and rejection.quoted_total==100 and rejection.limit==10)
      Game.commodity[2589]={{quantity=supply,unitPrice=10,numOwnerItems=own,containsAccountItem=own>0}}
      tr.ownedAsked=GetTime();tr:SearchTick()
      assert(tr.search and tr.search.api=='SendSearchQuery' and not tr.action,'no speculative retry before a fresh search')
      Game.advance(.2);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      if expected==0 then
        assert(not tr.action and strategy.bought==0,'the only foreign bait must remain')
      else
        assert(tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==1 and tr.action.lot.price_probe)
        Game.click(function() assert(tr:Execute()) end)
        Game.event('COMMODITY_PRICE_UPDATED',10,10)
        Game.click(function() assert(tr:Execute()) end)
        Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
        assert(strategy.bought==1 and not Cennik.db.pending and not strategy.price_probe)
      end
    ''')


def test_single_unit_retry_stops_at_the_price_limit_without_recursive_requotes(exchange):
    lua = trading(exchange)
    start_bulk(lua)
    lua.execute('''
      Game.event('COMMODITY_PRICE_UPDATED',20,100)
      tr.ownedAsked=GetTime();tr:SearchTick();Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action.lot.quantity==1)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',11,11)
      assert(not Cennik.db.pending and not tr.action and not strategy.price_probe and strategy.bought==0)
      local retries=0
      for _,r in ipairs(tr.db.history) do if r.kind=='smaller_quote_retry' then retries=retries+1 end end
      assert(retries==1,'a one-unit expensive quote ends the fallback')
    ''')


def test_smaller_quote_retry_cannot_repeat_a_sent_or_unknown_purchase(exchange):
    lua = trading(exchange)
    start_bulk(lua)
    lua.execute('''
      local pending=Cennik.db.pending;local calls=#Game.calls
      for _,stage in ipairs({'buying','unknown'}) do
        pending.stage=stage
        assert(not tr:RetrySmallerQuote(pending,20,100))
        assert(Cennik.db.pending==pending and not strategy.price_probe and #Game.calls==calls)
      end
    ''')


def test_completed_manual_search_is_reused_after_short_courtesy_without_requery(exchange):
    lua = trading(exchange)
    lua.execute('''
      local _,s=tr:AddStrategy(def);local key=C_AuctionHouse.MakeItemKey(2589)
      C_AuctionHouse.SendSearchQuery(key,{},true)
      assert(tr.manual and tr:ManualBusy())
      Game.advance(.2)
      Game.commodity[2589]={{quantity=5,unitPrice=10,numOwnerItems=1}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr.manual and tr.prices[2589].api=='manual_completed_search' and not tr.action)
      local calls=#Game.calls
      Game.advance(.11);tr:Tick(.1)
      assert(tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==4)
      assert(#Game.calls==calls,'completed manual results should not require another server query')
    ''')


def test_full_scan_status_reports_its_real_phase_and_does_not_change_scan_flags(exchange):
    lua = trading(exchange)
    lua.execute('''
      tr:AddStrategy(def);local c=Cennik.MarketCollector
      c.requested_at=GetTime();Cennik.Adapter.fullScan=true
      local busy,reason,code=Cennik.Automation:Busy();assert(busy and code==6)
      c.response_received_at=GetTime();busy,reason,code=Cennik.Automation:Busy();assert(busy and code==7)
      c.packing={index=10,count=100};busy,reason,code=Cennik.Automation:Busy();assert(busy and code==5)
      tr.manualFinancial={kind='buy',item=2592}
      busy,reason,code=Cennik.Automation:Busy();assert(busy and code==4,'real user finances retain priority')
      assert(c.requested_at and c.packing and Cennik.Adapter.fullScan,'status changes must not disable the scan')
    ''')


def test_acknowledged_search_without_result_retries_without_twelve_second_stall_or_cache_purchase(exchange):
    lua = trading(exchange)
    lua.execute('''
      local _,s=tr:AddStrategy(def);tr.ownedAsked=GetTime()
      local key=C_AuctionHouse.MakeItemKey(2589)
      C_AuctionHouse.SendSearchQuery=function()
        Game.commodity[2589]={{quantity=99,unitPrice=1,numOwnerItems=0}}
        Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      end
      tr:SearchTick();local first=tr.search
      assert(first.cache_events==1 and not tr.action)
      Game.advance(.16);Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED')
      Game.advance(.49);tr:SearchTick();assert(tr.search==first and not tr.action)
      Game.advance(.02);tr:SearchTick()
      assert(not tr.search and not tr.prices[2589] and not tr.action)
      assert(first.ticket.row.outcome=='missing_result_after_response' and first.ticket.row.elapsed_ms<1000)
      tr:SearchTick();local second=tr.search
      assert(second and second~=first and not tr.action)
      Game.advance(.01);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(second.pending_result and not tr.action,'an update before the new response is still insufficient')
      Game.commodity[2589]={{quantity=4,unitPrice=10,numOwnerItems=1}}
      Game.advance(.19);Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED');Game.advance(0)
      assert(not tr.search and tr.action and tr.action.lot.quantity==3 and tr.action.lot.unit_price==10)
      assert(second.ticket.row.outcome=='response','the abandoned ticket must not contaminate the retry diagnostics')
    ''')
