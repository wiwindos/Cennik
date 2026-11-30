from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling


def test_only_first_three_distinct_prices_define_gap_and_bait_blocks_posting(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1500,10000),row(1800,1),row(1800,1),row(1810,1),row(900000,999999)})
      assert(sale.sale_state.phase=='bait_wait' and not tr:StrategyAction())
      local ready=saleEvent('sale_market_ready')
      assert(ready.price==1800 and #ready.top==3 and ready.top[3].price==1810)
      quote({row(1800,1),row(1810,1),row(1820,1),row(900000,999999)})
      posted(100);assert(Game.post.price==1800)
    """)


def test_two_bait_levels_wait_for_both_and_growth_of_remaining_level_counts(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1500,10),row(1510,2),row(2000,1000)})
      assert(sale.sale_state.phase=='bait_wait')
      Game.advance(5);quote({row(1510,2),row(2000,1000)})
      assert(not tr:StrategyAction())
      Game.advance(5);quote({row(1510,3),row(2000,1000)})
      posted(100);assert(Game.post.price==1510)
    """)


def test_persistent_cheap_level_is_adopted_after_configured_wait(exchange):
    lua = selling(exchange)
    lua.execute("""
      sale.sell_options.bait_wait_seconds=12
      local book={row(1499,127),row(1500,35),row(1690,1000)}
      quote(book);Game.advance(11.9);quote(book)
      assert(sale.sale_state.phase=='bait_wait' and not tr:StrategyAction())
      Game.advance(.1);assert(not tr:StrategyAction(),'deadline alone cannot reuse the earlier book')
      quote(book);posted(100)
      assert(Game.post.price==1499 and saleEvent('sale_bait_timeout').elapsed_ms>=12000)
      quote(book);assert(not tr:StrategyAction(),'unchanged circle must not create another portion')
      assert(sale.sale_state.current_market_price==1499 and sale.sale_state.phase=='watch')
      quote({row(1499,128),row(1500,35),row(1690,1000)});posted(101)
      assert(Game.post.price==1499 and Game.post.quantity==20)
    """)


def test_further_price_fall_only_reclassifies_after_ten_seconds(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1500,1),row(2000,1000)})
      Game.advance(9);quote({row(1200,2),row(1500,1),row(2000,1000)})
      assert(not tr:StrategyAction())
      Game.advance(1);quote({row(1200,2),row(1500,1),row(2000,1000)})
      posted(100);assert(Game.post.price==1200)
    """)


def test_bait_timer_counts_from_first_detection_during_startup_analysis(exchange):
    lua = selling(exchange, seconds=5)
    lua.execute("""
      quote({row(1500,1),row(2000,1000)})
      Game.advance(5);quote({row(1500,2),row(2000,1000)})
      assert(not tr:StrategyAction())
      Game.advance(5);quote({row(1500,2),row(2000,1000)})
      posted(100);assert(Game.post.price==1500)
    """)


def test_fall_during_startup_keeps_original_bait_reference_and_deadline(exchange):
    lua = selling(exchange, seconds=5)
    lua.execute("""
      quote({row(1500,1),row(2000,1000)})
      Game.advance(4);quote({row(1200,2),row(1500,1),row(2000,1000)})
      Game.advance(1);quote({row(1200,2),row(1500,1),row(2000,1000)})
      assert(not tr:StrategyAction() and sale.sale_state.bait_wait.price==1500)
      Game.advance(5);quote({row(1200,2),row(1500,1),row(2000,1000)})
      posted(100);assert(Game.post.price==1200)
    """)


def test_price_drop_waits_before_first_post_and_requires_fresh_result_after_deadline(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1000,1000)});posted(100)
      quote({row(950,20),row(1000,1000)})
      assert(sale.sale_state.phase=='settling' and not tr:StrategyAction())
      Game.advance(1.9);quote({row(950,40),row(1000,1000)})
      assert(not tr:StrategyAction())
      Game.advance(.2);assert(not tr:StrategyAction(),'timer alone cannot reuse pre-deadline book')
      quote({row(950,60),row(1000,1000)});posted(101)
      assert(Game.post.price==950 and Game.post.quantity==20)
    """)


def test_equal_price_does_not_extend_delay_but_further_drop_restarts_it(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1000,1000)});posted(100)
      quote({row(950,20),row(1000,1000)});local until1=sale.sale_state.settle_until
      Game.advance(1);quote({row(950,40),row(1000,1000)})
      assert(sale.sale_state.settle_until==until1)
      quote({row(940,10),row(950,40),row(1000,1000)})
      assert(sale.sale_state.settle_until==until1+1)
      Game.advance(1);quote({row(940,20),row(950,40),row(1000,1000)})
      assert(not tr:StrategyAction())
      Game.advance(1);quote({row(940,30),row(950,40),row(1000,1000)})
      posted(101);assert(Game.post.price==940)
    """)


def test_sales_count_during_wait_without_adding_backlog_and_another_card_can_post(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1000,1000)});posted(100)
      quote({row(950,20),row(1000,1000)})
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=0}};tr:OwnChanged()
      assert(tr:SaleCycleSold(sale)==7 and sale.sale_state.refill_quantity==0 and not tr:StrategyAction())
      local other=Cennik:Clone(def);other.item_id=2592
      local ok,second=tr:AddStrategy(other);assert(ok)
      Game.bagItem=2592
      local otherKey=C_AuctionHouse.MakeItemKey(2592)
      tr:Observe(2592,{{item_id=2592,item_key=otherKey,quantity=1000,available_quantity=1000,
        unit_price=1000,commodity=true,owned=false,ownership_known=true,owner_quantity=0}},otherKey,true)
      assert(tr:StrategyAction() and tr.action.strategy_id==second.id)
      tr.action=nil;second.enabled=false;Game.bagItem=2589
      Game.advance(2);quote({row(950,40),row(1000,1000)})
      posted(101);assert(Game.post.quantity==20 and sale.sale_state.refill_quantity==0)
    """)


def test_prepared_post_cannot_bypass_new_price_wait(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1000,1000)});assert(tr:StrategyAction());local action=tr.action
      tr:SaleDrop(sale,950)
      assert(not tr.action and not Game.click(function() return tr:Post(action) end))
      assert(not Cennik.db.pending)
    """)


def test_accepted_bait_below_floor_stays_blocked_without_restarting_wait(exchange):
    lua=selling(exchange)
    lua.execute("""
      sale.price=1600
      local book={row(1499,127),row(1500,35),row(1690,1000)}
      quote(book);Game.advance(10);quote(book)
      assert(not tr:StrategyAction() and sale.wait_code=='SALE_BELOW_MINIMUM')
      for i=1,3 do Game.advance(3);quote(book);assert(not tr:StrategyAction() and sale.wait_code=='SALE_BELOW_MINIMUM') end
      assert(sale.sale_state.phase=='watch' and sale.sale_state.current_market_price==1499)
      quote({row(1690,1000)});posted(100);assert(Game.post.price==1690)
    """)


def test_timeout_during_price_drop_preserves_settling_delay_and_new_bait_wait(exchange):
    lua=selling(exchange)
    lua.execute("""
      quote({row(1690,1000)});posted(100)
      local book={row(1499,127),row(1500,35),row(1690,1000)}
      -- Circle selling protects a new suspicious cheap cluster first.
      assert(tr:StartSaleQueue());tr.db.worker_required=false
      function current(rows)
        tr:SaleQueueTick()
        tr:Observe(2589,rows,key,true,'SendSearchQuery',{result_after_call=true,sale_visit=tr.db.sale_queue.visit})
      end
      current(book);Game.advance(10);current(book)
      assert(sale.sale_state.phase=='settling' and not tr:StrategyAction())
      Game.advance(2);Game.owned={{auctionID=100,itemKey=key,quantity=20,status=0}};tr:OwnChanged()
      current(book);assert(tr:StrategyAction(),tostring(sale.wait_code)..':'..tostring(sale.sale_state.phase)..':'..tostring(tr:Status()))
      Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',101);assert(Game.post.price==1499)
      current(book);assert(not tr:StrategyAction())
      current({row(1200,2),row(1499,127),row(1690,1000)})
      assert(sale.sale_state.phase=='bait_wait' and not tr:StrategyAction())
    """)
