import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def purchasing(exchange):
    lua = trading(exchange)
    lua.execute('''
      local _,s=tr:AddStrategy(def);strategy=s;s.confirm_immediate=false
      local key=C_AuctionHouse.MakeItemKey(2589)
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=1,containsAccountItem=true}}
      tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      assert(tr:StrategyAction() and tr.action.lot.quantity==2)
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='await_quote')
      Game.throttled=true;Auctionator.AH.Queue={queue={'queued search'}}
      assert(not Cennik.Adapter:Ready('sniper'))
    ''')
    return lua


def test_worker_confirm_is_queued_on_quote_without_waiting_for_search_queue(exchange):
    lua = purchasing(exchange)
    lua.execute('''
      Game.event('COMMODITY_PRICE_UPDATED',10,20)
      local pending=Cennik.db.pending;local action=tr.action;local request=tr.db.request
      assert(pending.stage=='quoted' and action and action.kind=='confirm')
      assert(tr:Request()==action and Cennik.Adapter:QuoteReady(pending))
      tr:Tick(.1);assert(tr.action==action and tr.db.request==request,'one ticket per quote')
      Game.click(function() assert(tr:Execute()) end)
      assert(pending.stage=='buying' and Game.calls[#Game.calls].kind=='confirm')
      local calls=#Game.calls
      Game.click(function() assert(not tr:Execute()) end)
      tr:Tick(.1);assert(#Game.calls==calls,'a sent confirmation must never repeat')
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(strategy.bought==2 and not Cennik.db.pending)
      assert(not Cennik.Adapter:Ready('sniper'),'new searches retain their throttle/queue gates')
    ''')


def test_immediate_mode_confirms_on_quote_without_an_extra_input_ticket(exchange):
    lua = purchasing(exchange)
    lua.execute('''
      strategy.confirm_immediate=true
      C_AuctionHouse.ConfirmCommoditiesPurchase=function(item,quantity)
        assert(item==2589 and quantity==2);Game.immediateCount=(Game.immediateCount or 0)+1
      end
      local request=tr.db.request
      Game.event('COMMODITY_PRICE_UPDATED',10,20)
      assert(Cennik.db.pending.stage=='buying' and Game.immediateCount==1)
      assert(not tr.action and tr.db.request==request,'no second Worker ticket in immediate mode')
      Game.event('COMMODITY_PRICE_UPDATED',10,20);tr:Tick(.1)
      assert(Game.immediateCount==1)
    ''')


@pytest.mark.parametrize('condition', ['price', 'money', 'manual', 'market'])
def test_fast_confirmation_keeps_price_funds_manual_priority_and_market_guards(exchange, condition):
    lua = purchasing(exchange)
    lua.globals().condition = condition
    lua.execute('''
      strategy.confirm_immediate=true
      C_AuctionHouse.ConfirmCommoditiesPurchase=function() Game.unexpectedConfirmation=true end
      if condition=='money' then Game.money=5
      elseif condition=='manual' then tr.manual={kind='search',item=2592}
      elseif condition=='market' then Cennik.db.binding.market='another-market' end
      local unit=condition=='price' and 11 or 10
      Game.event('COMMODITY_PRICE_UPDATED',unit,unit*2)
      if Cennik.db.pending and Cennik.db.pending.stage=='quoted' then
        Game.click(function() assert(not Cennik.Sniper:ConfirmPurchase()) end)
      end
      assert(not Game.unexpectedConfirmation and not tr.action)
      assert(not Cennik.db.pending or Cennik.db.pending.stage~='buying')
    ''')
