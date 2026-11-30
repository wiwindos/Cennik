from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling


def test_legacy_263_posts_and_15_sales_cannot_block_new_42_unit_goal(exchange):
    lua = selling(exchange, total=42, portion=1)
    lua.execute("""
      sale.sale_cycle=nil;sale.posted=263;sale.returned_quantity=22;sale.sold=15
      sale.sale_state={batch_quantity=4,refill_quantity=0};sale.last_price=696
      tr:ResetSaleObservation(sale)
      assert(tr:Committed(sale)==0 and tr:SaleCycleSold(sale)==0 and sale.last_price==nil)
      quote({row(295,100),row(296,100),row(298,100)});posted(100)
      assert(Game.post.quantity==1 and Game.post.price==295)
      assert(sale.posted==264 and sale.sold==15 and sale.sale_cycle.posted==1)
      local goal=tr:Goals()[1]
      assert(goal.sold==0 and goal.lifetime_sold==15 and goal.posted==1)
    """)


def test_changed_target_starts_new_party_but_stop_resume_and_reload_preserve_it(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1000,1000)});posted(100);local previous=sale.sale_cycle.id
      tr:StopGoal('sell',sale.id);def.total=42
      assert(tr:StartGoal('sell',def,sale.id));tr.db.worker_required=false
      assert(sale.sale_cycle.id~=previous and tr:Committed(sale)==0 and sale.posted==20)
      local current=sale.sale_cycle.id
      quote({row(1000,1000)});posted(101)
      tr:StopGoal('sell',sale.id);assert(tr:StartGoal('sell',def,sale.id));tr.db.worker_required=false
      assert(sale.sale_cycle.id==current and tr:Committed(sale)==20)
      tr:Initialize();assert(sale.sale_cycle.id==current and tr:Committed(sale)==20)
      quote({row(1000,1000)});assert(not tr:StrategyAction())
    """)


def test_old_party_sales_and_cancellations_do_not_credit_or_refill_current_party(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(1000,1000)});posted(100)
      quote({row(1000,1001)});posted(101)
      tr:StopGoal('sell',sale.id);def.total=42;assert(tr:StartGoal('sell',def,sale.id));tr.db.worker_required=false
      quote({row(1000,1000)});posted(102)
      Game.owned={{auctionID=100,itemKey=key,quantity=20,status=1},
        {auctionID=101,itemKey=key,quantity=20,status=0},{auctionID=102,itemKey=key,quantity=20,status=0}}
      tr:OwnChanged();tr:NoteAuctionCancel(101);Game.event('AUCTION_CANCELED',101)
      assert(sale.sold==20 and tr:SaleCycleSold(sale)==0 and sale.sale_cycle.returned==0)
      assert(sale.sale_state.refill_quantity==0 and tr:Committed(sale)==20 and sale.enabled)
      Game.owned={{auctionID=102,itemKey=key,quantity=13,status=0}};tr:OwnChanged()
      assert(sale.sold==27 and tr:SaleCycleSold(sale)==7 and sale.sale_state.refill_quantity==0)
      assert(sale.sale_cycle.active_quantity==13)
    """)


def test_missing_owned_row_is_not_falsely_sold_or_released_for_duplicate_post(exchange):
    lua = selling(exchange, total=20)
    lua.execute("""
      quote({row(1000,1000)});posted(100)
      Game.owned={};tr:OwnChanged()
      assert(sale.sale_cycle.active_quantity==0 and sale.sale_cycle.missing_quantity==20)
      assert(tr:SaleCycleSold(sale)==0 and tr:Committed(sale)==20)
      quote({row(1000,1001)});assert(not tr:StrategyAction() and sale.wait_code=='SALE_OWNERSHIP_PENDING')
    """)


def test_completed_party_can_explicitly_start_same_target_without_losing_history(exchange):
    lua = selling(exchange, total=1, portion=1)
    lua.execute("""
      quote({row(1000,1000)});posted(100);local previous=sale.sale_cycle.id
      Game.owned={{auctionID=100,itemKey=key,quantity=1,status=1}};tr:OwnChanged()
      assert(not sale.enabled and tr:SaleCycleSold(sale)==1)
      assert(tr:AddStrategy(def,sale.id))
      assert(sale.sale_cycle.id~=previous and tr:SaleCycleSold(sale)==0 and sale.sold==1)
      quote({row(1000,1000)});posted(101)
      assert(sale.posted==2 and tr:Committed(sale)==1)
    """)
