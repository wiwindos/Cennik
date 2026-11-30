import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading
from test_trap_freshness_retry import start_bulk


def buying(exchange):
    lua = trading(exchange)
    lua.execute('''
      tr.db.worker_required=false;Game.advance(31)
      C_Container.GetContainerNumSlots=function(bag) return bag==0 and 2 or 0 end
      C_Container.GetContainerItemInfo=function(_,slot)
        if (Game.bagQuantity or 0)>0 then return {itemID=slot==1 and 2589 or 2592,stackCount=10} end
      end
      local second=Cennik:Clone(def);second.item_id=2592
      local ok;ok,other=tr:AddStrategy(second);assert(ok)
    ''')
    start_bulk(lua)
    lua.execute('''
      strategy.confirm_immediate=true
      other.checked=-1000;strategy.checked=GetTime();tr.lastUrgentSearch=strategy.id
      Game.commodity[2592]={{quantity=6,unitPrice=10,numOwnerItems=0}}
      tr:Observe(2592,Cennik.Adapter:Results(2592,C_AuctionHouse.MakeItemKey(2592),true),
        C_AuctionHouse.MakeItemKey(2592),true)
      searches={};ownedQueries=0;canSend=true
      C_AuctionHouse.IsThrottledMessageSystemReady=function() return canSend end
      C_AuctionHouse.QueryOwnedAuctions=function() ownedQueries=ownedQueries+1;Game.event('OWNED_AUCTIONS_UPDATED') end
      C_AuctionHouse.SendSearchQuery=function(key)
        assert(not Cennik.db.pending,'the previous financial operation must already be cleared')
        searches[#searches+1]=key.itemID
      end
      C_AuctionHouse.ConfirmCommoditiesPurchase=function(id,qty) Game.autoConfirmed={id=id,qty=qty} end
      Game.event('COMMODITY_PRICE_UPDATED',10,50)
      assert(Cennik.db.pending.stage=='buying')
      firstAttempt=Cennik.db.pending.attempt_id
    ''')
    return lua


def test_success_searches_same_item_before_older_card_and_owned_control_and_records_gaps(exchange):
    lua = buying(exchange)
    lua.execute('''
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(strategy.bought==5 and #searches==0 and not Cennik.db.pending)
      assert(tr.followupSearch==strategy.id and not tr.prices[2589])
      Game.advance(0)
      assert(#searches==1 and searches[1]==2589 and ownedQueries==0 and not tr.action)
      assert(not tr.followupSearch)
      local row=tr.search.ticket.row
      assert(row.priority=='after_purchase' and row.previous_purchase_attempt==firstAttempt)
      assert(row.after_purchase_ms==0)
      Game.advance(.2)
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action.strategy_id==strategy.id and tr.action.lot.quantity==2)
      local event=tr.db.history[#tr.db.history]
      assert(event.kind=='action_prepared' and event.previous_purchase_attempt==firstAttempt)
      assert(event.after_previous_purchase_ms>=199 and event.first_followup_search_ms==0)
      assert(strategy.last_market.audit.after_purchase_result_ms>=199)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',10,20)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(strategy.bought==7 and not Cennik.db.pending)
      event=tr.db.history[#tr.db.history]
      assert(event.kind=='purchase_bought' and event.previous_purchase_attempt==firstAttempt)
      assert(event.after_previous_purchase_ms>=199)
    ''')


def test_completed_goal_does_not_start_a_followup_search(exchange):
    lua = buying(exchange)
    lua.execute('''
      strategy.total=5
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);Game.advance(0)
      assert(strategy.bought==5 and not strategy.enabled and not tr.followupSearch and #searches==0)
    ''')


def test_followup_waits_for_api_ready_and_does_not_repeat_the_purchase(exchange):
    lua = buying(exchange)
    lua.execute('''
      canSend=false
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);Game.advance(0)
      assert(#searches==0 and tr.followupSearch==strategy.id)
      Game.advance(.4);canSend=true;Game.event('AUCTION_HOUSE_THROTTLED_SYSTEM_READY')
      assert(#searches==1 and searches[1]==2589 and not tr.followupSearch)
      assert(tr.search.ticket.row.after_purchase_ms>=399)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(strategy.bought==5 and #searches==1)
    ''')


@pytest.mark.parametrize('delay', [0, 3])
def test_followup_result_keeps_priority_until_ready_and_requeries_if_stale(exchange, delay):
    lua = buying(exchange)
    lua.execute('''
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);Game.advance(0)
      canSend=false
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr.action and tr.followupResult==strategy.id)
    ''')
    lua.execute(f"Game.advance({delay});canSend=true;Game.event('AUCTION_HOUSE_THROTTLED_SYSTEM_READY')")
    if delay:
        lua.execute('''
          assert(not tr.action and #searches==2 and searches[2]==2589 and ownedQueries==0)
          Game.event('AUCTION_HOUSE_NEW_RESULTS_RECEIVED',key)
          Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
        ''')
    lua.execute('''
      assert(tr.action and tr.action.strategy_id==strategy.id and tr.action.lot.quantity==2)
      assert(strategy.last_purchase.first_search_ms==0)
    ''')


@pytest.mark.parametrize('busy', ['manual', 'scan'])
def test_followup_yields_to_manual_financial_operation_and_full_scan(exchange, busy):
    lua = buying(exchange)
    lua.execute('busy='+repr(busy))
    lua.execute('''
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      if busy=='manual' then tr.manualFinancial={kind='post'} else Cennik.Adapter.fullScan=true end
      Game.advance(0)
      assert(#searches==0 and strategy.bought==5)
      tr.manualFinancial=nil;Cennik.Adapter.fullScan=false
      tr:Tick(.05)
      assert(#searches==1 and searches[1]==2589)
    ''')


def test_followup_checks_market_after_stock_ends_and_does_not_override_rotation_protection(exchange):
    lua = buying(exchange)
    lua.execute('''
      Game.bagQuantity=0
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);Game.advance(0)
      assert(not strategy.resource_pause and strategy.bait_draining and #searches==1)
      Game.commodity[2589]={};Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(strategy.resource_pause=='NO_BAIT' and not tr.followupSearch)
    ''')
    lua = buying(exchange)
    lua.execute('''
      tr.db.rotation={running=true,current=strategy.id,advance='BAIT_TAKEN_REPEATEDLY'}
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);Game.advance(0)
      assert(#searches==0 and not tr.followupSearch)
    ''')
