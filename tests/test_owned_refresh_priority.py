from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def watching(exchange):
    lua = trading(exchange)
    lua.execute('''
      tr.db.worker_required=false
      local _,s=tr:AddStrategy(def);strategy=s
      key=C_AuctionHouse.MakeItemKey(2589)
      function reserve()
        Game.commodity[2589]={{quantity=1,unitPrice=10,numOwnerItems=0}}
        tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      end
      reserve();ownedQueries=0;detailQueries=0
      C_AuctionHouse.QueryOwnedAuctions=function()
        ownedQueries=ownedQueries+1;Game.event('OWNED_AUCTIONS_UPDATED')
      end
      C_AuctionHouse.SendSearchQuery=function() detailQueries=detailQueries+1 end
      function searchAfter(seconds)
        tr.search=nil;Game.advance(seconds);reserve();tr:SearchTick()
      end
    ''')
    return lua


def test_trap_control_refresh_is_thirty_seconds_and_free_owned_events_postpone_it(exchange):
    lua = watching(exchange)
    lua.execute('''
      searchAfter(6);assert(ownedQueries==0 and detailQueries==1)
      searchAfter(23);assert(ownedQueries==0 and detailQueries==2)
      searchAfter(1);assert(ownedQueries==1 and detailQueries==2)
      Game.advance(20);Game.event('OWNED_AUCTIONS_UPDATED')
      searchAfter(11);assert(ownedQueries==1,'the unsolicited owned update already refreshed the book')
      searchAfter(19);assert(ownedQueries==2)
    ''')


def test_ready_purchase_precedes_due_owned_refresh_and_keeps_our_bait(exchange):
    lua = watching(exchange)
    lua.execute('''
      Game.advance(31)
      Game.commodity[2589]={{quantity=6,unitPrice=10,numOwnerItems=1}}
      tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      tr:SearchTick()
      assert(ownedQueries==0 and detailQueries==0)
      assert(tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==5)
    ''')


def test_unrelated_cancellations_do_not_request_our_auctions(exchange):
    lua = watching(exchange)
    lua.execute('''
      for id=111,147 do Game.event('AUCTION_CANCELED',id) end
      searchAfter(.6)
      assert(ownedQueries==0 and detailQueries==1 and not tr.ownRefreshAfter)
      local events=Cennik.AHDiagnostics.profile.ownership_events
      assert(#events==37 and events[#events].classification=='unrelated' and not events[#events].own_refresh)
      assert(strategy.sold==0)
    ''')


def test_active_sales_keep_the_five_second_owned_control(exchange):
    lua = watching(exchange)
    lua.execute('''
      strategy.enabled=false
      local sell=Cennik:Clone(def);sell.kind='sell';sell.item_id=2592
      local ok,s=tr:AddStrategy(sell);assert(ok)
      Game.advance(6);tr:SearchTick()
      assert(ownedQueries==1)
    ''')


def test_our_bait_cancellation_removes_phantom_ownership_and_fresh_purchase_keeps_reserve(exchange):
    lua = watching(exchange)
    lua.execute('''
      Game.owned={{auctionID=111,itemKey=key,quantity=1,unitPrice=10,status=0}}
      tr:OwnChanged()
      strategy.listings['111']={remaining=1,original_quantity=1,price=10,bait=true}
      Game.event('AUCTION_CANCELED',111)
      assert(not tr.own['111'] and strategy.listings['111'].returned)
      assert(not tr.prices[2589] and tr.urgentSearch==strategy.id and not tr.ownRefreshAfter)
      tr:SearchTick()
      assert(detailQueries==1 and ownedQueries==0 and not tr.action)
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==2)
      assert(strategy.sold==0,'cancel is not proof of sale')
    ''')


def test_visible_foreign_cancellation_discards_prepared_action_and_inflight_old_search(exchange):
    lua = watching(exchange)
    lua.execute('''
      tr.prices[2589].rows[1].auction_id=777
      tr:SearchTick();local previous=tr.search
      tr.action={kind='buy',strategy_id=strategy.id,lot={item_id=2589,quantity=1}}
      Game.event('AUCTION_CANCELED',777)
      assert(not tr.action and not tr.prices[2589] and previous.invalidated)
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr.search and not tr.action,'the older search cannot prepare a purchase')
      tr:SearchTick();Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(ownedQueries==0 and detailQueries==2 and tr.action.lot.quantity==2)
    ''')


def test_cancellation_never_discards_a_submitted_purchase_or_counts_a_sale(exchange):
    lua = watching(exchange)
    lua.execute('''
      strategy.listings['111']={remaining=1,original_quantity=1,price=10,bait=true}
      local pending={sniper=true,auto_trade=true,stage='buying',trade_strategy_id=strategy.id}
      Cennik.db.pending=pending
      tr.action={kind='confirm',strategy_id=strategy.id}
      local action=tr.action
      Game.event('AUCTION_CANCELED',111)
      assert(Cennik.db.pending==pending and tr.action==action)
      assert(strategy.sold==0 and not tr.ownRefreshAfter)
    ''')


def test_known_sale_cancellations_refresh_once_and_duplicate_does_not_change_returned_quantity(exchange):
    lua = watching(exchange)
    lua.execute('''
      strategy.enabled=false
      local sell=Cennik:Clone(def);sell.kind='sell';sell.item_id=2592
      local ok,s=tr:AddStrategy(sell);assert(ok)
      s.posted=2
      for _,id in ipairs({111,112}) do
        s.listings[tostring(id)]={remaining=1,original_quantity=1,price=10}
        tr.own[tostring(id)]={auctionID=id,itemKey=C_AuctionHouse.MakeItemKey(2592),quantity=1,unitPrice=10,status=0}
        Game.event('AUCTION_CANCELED',id)
      end
      Game.event('AUCTION_CANCELED',111)
      assert(s.returned_quantity==2 and s.sold==0 and tr:OwnQuantity(s)==0)
      searchAfter(.4);assert(ownedQueries==0)
      searchAfter(.2);assert(ownedQueries==1 and not tr.ownRefreshAfter)
      searchAfter(3);assert(ownedQueries==1)
    ''')
