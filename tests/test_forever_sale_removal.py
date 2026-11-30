from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling
from test_trap_rotation import rotation


def test_five_forever_sales_with_cancelled_events_continue_one_at_a_time(exchange):
    lua = selling(exchange, portion=1, total=28)
    lua.execute("""
      GetBuildInfo=function() return '1.60.1' end
      for id=100,104 do
        quote({row(302,920)});posted(id)
        Game.event('AUCTION_CANCELED',id)
        assert(sale.sale_cycle.sold==id-100 and sale.sale_cycle.returned==0)
        Game.advance(0);Game.owned={};tr:OwnChanged()
        assert(sale.sale_cycle.sold==id-99 and sale.sale_cycle.returned==0)
        assert(sale.sale_state.front_target==1 and sale.sale_state.refill_quantity==1)
      end
      quote({row(302,920)});posted(105)
      quote({row(302,920)});assert(not tr:StrategyAction())
      assert(sale.sale_cycle.posted==6 and sale.sale_cycle.sold==5)
    """)


def test_local_cancel_hook_after_synchronous_event_is_not_mistaken_for_sale(exchange):
    lua = selling(exchange, portion=1)
    lua.execute("""
      GetBuildInfo=function() return '1.60.1' end
      quote({row(302,920)});posted(100)
      Game.event('AUCTION_CANCELED',100)
      tr:ManualAPI('CancelAuction',100)
      Game.advance(0);Game.owned={};tr:OwnChanged()
      assert(sale.sale_cycle.sold==0 and sale.sale_cycle.returned==1)
      assert(sale.sale_state.refill_quantity==0 and sale.sale_state.front_target==0)
    """)


def test_removal_needs_fresh_absence_and_duplicates_cannot_double_count(exchange):
    lua = selling(exchange, portion=1)
    lua.execute("""
      GetBuildInfo=function() return '1.60.1' end
      quote({row(302,920)});posted(100)
      Game.event('AUCTION_CANCELED',100);Game.event('AUCTION_CANCELED',100)
      Game.advance(0)
      Game.owned={{auctionID=100,itemKey=key,quantity=1,status=0}};tr:OwnChanged()
      assert(sale.sale_cycle.sold==0 and sale.sale_state.refill_quantity==0)
      Game.owned={};tr:OwnChanged();tr:OwnChanged();Game.event('AUCTION_CANCELED',100)
      assert(sale.sale_cycle.sold==1 and sale.sale_state.refill_quantity==1)
    """)


def test_partial_sale_then_server_removal_credits_only_remaining_quantity(exchange):
    lua = selling(exchange)
    lua.execute("""
      GetBuildInfo=function() return '1.60.1' end
      quote({row(302,920)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=0}};tr:OwnChanged()
      quote({row(302,920)});assert(not tr:StrategyAction() and sale.sale_state.refill_quantity==0)
      Game.event('AUCTION_CANCELED',100);Game.advance(0)
      Game.owned={};tr:OwnChanged()
      assert(sale.sale_cycle.sold==20 and sale.sale_state.refill_quantity==20)
      quote({row(302,920)});posted(101);assert(Game.post.quantity==20)
    """)


def test_missing_row_alone_and_other_client_removals_are_not_sales(exchange):
    lua = selling(exchange, portion=1)
    lua.execute("""
      quote({row(302,920)});posted(100)
      Game.owned={};tr:OwnChanged();assert(sale.sale_cycle.sold==0)
      Game.event('AUCTION_CANCELED',100);Game.advance(0);tr:OwnChanged()
      assert(sale.sale_cycle.sold==0 and sale.sale_cycle.returned==0)
    """)


def test_circle_rechecks_checked_mithril_with_stale_no_bait_before_filtering(exchange):
    lua = rotation(exchange)
    lua.execute("""
      local mithril=goals[2]
      mithril.resource_pause='NO_BAIT';mithril.no_bait_verified_empty=true;mithril.enabled=false
      assert(mithril.batch_selected and Game.bagQuantity>0)
      startcircle()
      assert(mithril.enabled and not mithril.resource_pause and not mithril.no_bait_verified_empty)
      fresh(goals[1],1000);tr:SmartPause(goals[1],'fixture');tr:RotationTick()
      assert(tr.db.rotation.current==mithril.id)
    """)


def test_all_checked_empty_cards_stay_enabled_waiting_and_resume_after_stock(exchange):
    lua = rotation(exchange)
    lua.execute("""
      Game.bagQuantity=0
      for _,goal in ipairs(goals) do goal.resource_pause='NO_BAIT';goal.no_bait_verified_empty=true end
      startcircle()
      assert(tr.db.rotation.running and not tr.db.rotation.current)
      for _,goal in ipairs(goals) do assert(goal.enabled and goal.batch_selected and goal.resource_pause=='NO_BAIT') end
      Game.bagQuantity=10;tr:ResourceTick(true);tr:RotationTick()
      assert(tr.db.rotation.current==goals[1].id)
    """)
