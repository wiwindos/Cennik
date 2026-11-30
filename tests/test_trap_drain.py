from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading
from test_trap_rotation import rotation


def drain(exchange):
    lua=trading(exchange)
    lua.execute('''
      tr.db.worker_required=false
      local ok;ok,s=tr:AddStrategy(def);assert(ok)
      key=C_AuctionHouse.MakeItemKey(2589)
      function market(rows)
        Game.commodity[2589]=rows
        tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      end
    ''')
    return lua


def test_last_post_stays_active_without_inventory_until_fresh_market_is_empty(exchange):
    lua=drain(exchange)
    lua.execute('''
      market({{quantity=20,unitPrice=20,numOwnerItems=0}})
      Game.bagQuantity=0
      Cennik.db.pending={trading=true,stage='posting',strategy_id=s.id,item_id=2589,quantity=1,price=10,bait=true}
      tr:PostCreated(111);tr:ResourceTick(true)
      assert(not s.resource_pause and s.bait_draining and tr:StrategyEnabled(s))
      market({{quantity=1,unitPrice=10,numOwnerItems=1}})
      assert(not s.resource_pause and not tr:StrategyAction())
      Game.event('AUCTION_CANCELED',111);tr:ResourceTick(true)
      assert(not s.resource_pause,'a fresh book is needed after the last bait disappears')
      market({{quantity=10,unitPrice=20,numOwnerItems=0}})
      assert(s.resource_pause=='NO_BAIT' and s.enabled and not tr:StrategyEnabled(s))
      local count=#tr.db.history
      Game.advance(3);tr:ResourceTick(true);Game.advance(3);tr:ResourceTick(true)
      assert(#tr.db.history==count,'an old tracked listing cannot restart an empty card repeatedly')
    ''')


def test_foreign_reserve_keeps_card_alive_and_only_empty_market_stops_it(exchange):
    lua=drain(exchange)
    lua.execute('''
      Game.bagQuantity=0
      market({{quantity=5,unitPrice=9,numOwnerItems=0}})
      assert(s.bait_draining and not s.resource_pause and tr:StrategyAction())
      assert(tr.action.kind=='buy' and tr.action.lot.quantity==4)
      tr.action=nil
      market({{quantity=1,unitPrice=9,numOwnerItems=0}})
      assert(not s.resource_pause and not tr:StrategyAction(),'leave the final foreign bait')
      market({})
      assert(s.resource_pause=='NO_BAIT')
    ''')


def test_own_bait_below_limit_allows_buying_foreign_quantity_without_extra_reserve(exchange):
    lua=drain(exchange)
    lua.execute('''
      Game.bagQuantity=0
      market({{quantity=1,unitPrice=8,numOwnerItems=1},{quantity=3,unitPrice=10,numOwnerItems=0}})
      assert(s.bait_draining and not s.resource_pause and tr:StrategyAction())
      assert(tr.action.kind=='buy' and tr.action.lot.quantity==3)
      assert(s.last_market.reserve_own==1 and s.last_market.reserve==0)
    ''')


def test_unknown_owner_is_watched_without_buying_and_goal_and_gold_limits_remain(exchange):
    lua=drain(exchange)
    lua.execute('''
      Game.bagQuantity=0
      tr:Observe(2589,{{unit_price=9,quantity=1,search_quantity=1,ownership_known=false,commodity=true}},key,true)
      assert(not s.resource_pause and s.bait_draining and not tr:StrategyAction())
      s.total=2;market({{quantity=20,unitPrice=10,numOwnerItems=0}})
      assert(tr:StrategyAction() and tr.action.lot.quantity==2)
      tr.action=nil;Game.money=5;tr:ResourceTick(true)
      assert(s.resource_pause=='NO_GOLD' and not tr:StrategyEnabled(s))
    ''')


def test_circle_waits_for_foreign_bait_then_advances_when_it_disappears(exchange):
    lua=rotation(exchange)
    lua.execute('''
      startcircle();local first=goals[1]
      fresh(first,1000);Game.emptyItem=first.item_id
      fresh(first,first.price,1)
      first.smart_state.series_posts=first.smart_options.fast_count
      tr:StrategyAction();tr:RotationTick()
      assert(first.bait_draining and not first.resource_pause and not tr.db.rotation.advance)
      assert(tr.db.rotation.current==first.id and not tr.action)
      fresh(first,1000);tr:RotationTick()
      assert(first.resource_pause=='NO_BAIT' and tr.db.rotation.current==goals[2].id)
    ''')
