from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def trap(exchange):
    lua=trading(exchange)
    lua.execute("""
      def.price=200;def.keep=0;def.total=10000;def.confirm_immediate=false
      local ok;ok,s=tr:AddStrategy(def);assert(ok)
      key=C_AuctionHouse.MakeItemKey(2589)
      function row(price,quantity,id,known,owned)
        return {item_id=2589,item_key=key,unit_price=price,quantity=quantity,available_quantity=quantity,
          search_quantity=quantity,commodity=true,auction_id=id,ownership_known=known~=false,owned=owned==true,owner_quantity=0}
      end
      function depth(rows) tr:Observe(2589,rows,key,true) end
      function prepare()
        assert(tr:StrategyAction() and tr.action.kind=='buy')
        Game.click(function() assert(tr:Execute()) end)
        assert(Cennik.db.pending and Cennik.db.pending.stage=='await_quote')
      end
    """)
    return lua


def test_dense_first_level_does_not_block_trap_purchase_or_quote(exchange):
    lua=trap(exchange)
    lua.execute("""
      depth({row(200,300),row(300,500)});prepare()
      assert(Cennik.db.pending.quantity==300 and Cennik.db.pending.limit==200)
      Game.event('COMMODITY_PRICE_UPDATED',200,60000)
      Game.click(function() assert(Cennik.Sniper:ConfirmPurchase()) end)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(s.bought==300 and tr:StatsTotals('session',s.id).bought_cost==60000)
    """)


def test_trap_can_buy_without_second_price_and_without_first_level_only_cap(exchange):
    lua=trap(exchange)
    lua.execute("""
      depth({row(200,3)});prepare();assert(Cennik.db.pending.quantity==3)
      Cennik.Sniper:StopPurchase('fixture');s.price=300
      depth({row(200,100),row(250,100)});prepare()
      assert(Cennik.db.pending.quantity==200 and Cennik.db.pending.limit==300 and Cennik.db.pending.cost==45000)
      Game.event('COMMODITY_PRICE_UPDATED',250,45000)
      Game.click(function() assert(Cennik.Sniper:ConfirmPurchase()) end)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(s.bought==200)
    """)


def test_smart_and_unlimited_traps_have_no_crawler_ratio_filter(exchange):
    lua=trap(exchange)
    lua.execute("""
      s.smart=true;s.unlimited=true;s.smart_options=tr:SmartConfig(s)
      s.smart_state={base=1000,market_minimum=1000,phase='watch'}
      depth({row(200,300),row(300,500)})
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==300)
    """)
