from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling


def test_cancel_never_recreates_own_lot_without_a_new_market_event(exchange):
    lua = selling(exchange, portion=1, total=10)
    lua.execute("""
      quote({row(293,485)});posted(100)
      tr:NoteAuctionCancel(100);Game.event('AUCTION_CANCELED',100);Game.event('AUCTION_CANCELED',100)
      for i=1,5 do quote({row(293,485)});assert(not tr:StrategyAction()) end
      assert(sale.sale_state.refill_quantity==0 and sale.sale_cycle.returned==1)
      quote({row(293,505)});posted(101)
      assert(Game.post.quantity==1)
    """)


def test_sales_of_previous_portions_do_not_add_lots_when_current_portion_is_full(exchange):
    lua = selling(exchange, portion=1, total=10)
    lua.execute("""
      quote({row(293,485)});posted(100)
      quote({row(293,505)});posted(101)
      quote({row(293,509)});posted(102)
      Game.owned={{auctionID=100,itemKey=key,quantity=1,status=1},
        {auctionID=101,itemKey=key,quantity=1,status=1},{auctionID=102,itemKey=key,quantity=1,status=0}}
      tr:OwnChanged()
      assert(tr:SaleCycleSold(sale)==2 and sale.sale_state.refill_quantity==0)
      quote({row(293,509)});assert(not tr:StrategyAction())
      Game.owned={{auctionID=102,itemKey=key,quantity=1,status=1}};tr:OwnChanged()
      quote({row(293,509)});posted(103)
      quote({row(293,509)});assert(not tr:StrategyAction())
      assert(sale.sale_cycle.posted==4)
    """)


def test_multiple_confirmed_sales_coalesce_to_one_current_portion_not_a_backlog(exchange):
    lua = selling(exchange, portion=1, total=10)
    lua.execute("""
      quote({row(293,485)});posted(100)
      quote({row(293,505)});posted(101)
      quote({row(293,509)});posted(102)
      Game.owned={{auctionID=100,itemKey=key,quantity=1,status=1},
        {auctionID=101,itemKey=key,quantity=1,status=1},{auctionID=102,itemKey=key,quantity=1,status=1}}
      tr:OwnChanged();assert(sale.sale_state.refill_quantity==1 and tr:SaleCycleSold(sale)==3)
      quote({row(293,509)});posted(103)
      for i=1,5 do quote({row(293,509)});assert(not tr:StrategyAction()) end
      assert(sale.sale_state.refill_quantity==0)
    """)


def test_partial_current_portion_waits_for_full_sale_before_replacing_same_volume(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(293,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=0}};tr:OwnChanged()
      quote({row(293,1000)});assert(not tr:StrategyAction() and sale.sale_state.refill_quantity==0)
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=1}}
      tr:OwnChanged();assert(sale.sale_state.refill_quantity==20)
      quote({row(293,1000)});posted(101);assert(Game.post.quantity==20)
      quote({row(293,1000)});assert(not tr:StrategyAction())
    """)


def test_reload_preserves_front_and_legacy_backlog_is_migrated_conservatively(exchange):
    lua = selling(exchange, portion=1, total=10)
    lua.execute("""
      quote({row(293,485)});posted(100)
      quote({row(293,505)});posted(101)
      local front=sale.sale_state.front_id
      tr:Initialize();assert(sale.sale_state.front_id==front)
      quote({row(293,505)});assert(not tr:StrategyAction())
      sale.sale_state.front_id=nil;sale.sale_state.refill_quantity=5;sale.sale_state.batch_quantity=4
      sale.listings['100'].sale_front_id=nil;sale.listings['101'].sale_front_id=nil
      tr:ResetSaleObservation(sale)
      assert(sale.sale_state.refill_quantity==0 and sale.sale_state.batch_quantity==0)
      quote({row(293,505)});assert(not tr:StrategyAction())
    """)


def test_fragmented_portion_shares_one_front_and_cancel_stops_its_pending_tail(exchange):
    lua = selling(exchange)
    lua.execute("""
      Game.bagQuantity=7;quote({row(293,1000)});posted(100)
      local front=sale.listings['100'].sale_front_id
      Game.bagQuantity=13;quote({row(293,1000)});posted(101)
      assert(sale.listings['101'].sale_front_id==front)
      Game.owned={{auctionID=100,itemKey=key,quantity=0,status=1},{auctionID=101,itemKey=key,quantity=13,status=0}}
      tr:OwnChanged();assert(sale.sale_state.refill_quantity==0)
      tr:NoteAuctionCancel(101);Game.event('AUCTION_CANCELED',101)
      quote({row(293,1000)});assert(not tr:StrategyAction())
    """)
