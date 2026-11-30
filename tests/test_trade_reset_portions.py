from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling


def test_four_twenty_unit_portions_sold_together_replace_only_twenty(exchange):
    lua = selling(exchange)
    lua.execute('''
      for id=100,103 do quote({row(293,1000+id)});posted(id) end
      Game.owned={}
      for id=100,103 do Game.owned[#Game.owned+1]={auctionID=id,itemKey=key,quantity=20,status=1} end
      tr:OwnChanged();tr:OwnChanged()
      assert(sale.sale_cycle.sold==80 and sale.sale_state.refill_quantity==20)
      quote({row(293,1103)});posted(104);assert(Game.post.quantity==20)
      for i=1,3 do quote({row(293,1103)});assert(not tr:StrategyAction()) end
      assert(sale.sale_cycle.posted==100)
    ''')


def test_explicit_restart_rearms_cancelled_front_without_market_change(exchange):
    lua = selling(exchange)
    lua.execute('''
      quote({row(293,1000)});posted(100)
      tr:NoteAuctionCancel(100);Game.event('AUCTION_CANCELED',100)
      quote({row(293,1000)});assert(not tr:StrategyAction())
      tr:StopGoal('sell',sale.id);tr:Initialize()
      assert(tr:StartGoal('sell',def,sale.id));tr.db.worker_required=false;tr:OwnChanged()
      quote({row(293,1000)});posted(101)
      assert(Game.post.quantity==20)
      quote({row(293,1000)});assert(not tr:StrategyAction())
    ''')


def test_sale_reset_creates_clean_cycle_and_keeps_old_lots_and_history(exchange):
    lua = selling(exchange)
    lua.execute('''
      quote({row(293,1000)});posted(100)
      local cycle=sale.sale_cycle.id;local history=tr.db.sale_history
      sale.resource_pause='NO_GOLD';sale.wait_code='SALE_ALL_POSTED'
      assert(tr:ResetGoalCounters('sell',sale.id))
      assert(not sale.enabled and not sale.resource_pause and not sale.wait_code)
      assert(sale.sale_cycle.id>cycle and tr:Committed(sale)==0 and tr:SaleCycleSold(sale)==0)
      assert(sale.posted==20 and sale.listings['100'].remaining==20 and tr.db.sale_history==history)
      assert(sale.portion==20 and sale.total==800 and sale.price==1)
      assert(tr:StartGoal('sell',def,sale.id));tr.db.worker_required=false
      quote({row(293,1000)});posted(101)
      Game.owned={{auctionID=100,itemKey=key,quantity=20,status=1},
        {auctionID=101,itemKey=key,quantity=20,status=0}}
      tr:OwnChanged();quote({row(293,1000)});assert(not tr:StrategyAction())
      assert(sale.sold==20 and tr:SaleCycleSold(sale)==0)
      tr:Show('sell');assert(tr.panel.resetSelected:IsShown() and tr.panel.resetSelected:IsEnabled())
    ''')


def test_reset_does_not_discard_sent_financial_operation(exchange):
    lua = selling(exchange)
    lua.execute('''
      quote({row(293,1000)});assert(tr:StrategyAction())
      Game.click(function() assert(tr:Execute()) end)
      local pending=Cennik.db.pending;local cycle=sale.sale_cycle.id
      assert(not tr:ResetGoalCounters('sell',sale.id))
      assert(Cennik.db.pending==pending and sale.sale_cycle.id==cycle)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',100)
      assert(tr:ResetGoalCounters('sell',sale.id))
    ''')


def test_legacy_partial_credit_is_removed_on_reload_without_losing_full_credit(exchange):
    lua = selling(exchange)
    lua.execute('''
      quote({row(293,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=0}};tr:OwnChanged()
      sale.sale_state.refill_quantity=7
      tr:Initialize();assert(sale.sale_state.refill_quantity==0)
      quote({row(293,1000)});assert(not tr:StrategyAction())
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=1}};tr:OwnChanged()
      tr:Initialize();tr:OwnChanged();assert(sale.sale_state.refill_quantity==20)
      quote({row(293,1000)});posted(101);assert(Game.post.quantity==20)
    ''')


def test_reload_during_fragmented_refill_keeps_only_unposted_tail(exchange):
    lua = selling(exchange)
    lua.execute('''
      quote({row(293,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=20,status=1}};tr:OwnChanged()
      Game.bagQuantity=7;quote({row(293,1000)});posted(101)
      assert(sale.sale_state.batch_quantity==13 and sale.sale_state.refill_quantity==13)
      Game.owned={{auctionID=101,itemKey=key,quantity=7,status=0}}
      tr:Initialize();tr:OwnChanged()
      Game.bagQuantity=13;quote({row(293,1000)});posted(102)
      assert(Game.post.quantity==13 and sale.sale_state.refill_quantity==0)
      quote({row(293,1000)});assert(not tr:StrategyAction())
    ''')
