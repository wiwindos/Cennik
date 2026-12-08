from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def smart(exchange):
    lua = trading(exchange)
    lua.execute('''
      def.smart=true;def.smart_ladder=true;def.price=0;def.total=1000;def.smart_options={discount=10,fast_count=3,pause_minutes=3}
      local ok;ok,s=tr:AddStrategy(def);assert(ok)
      key=C_AuctionHouse.MakeItemKey(2589)
      function book(price,quantity)
        return {{item_id=2589,item_key=key,quantity=quantity,available_quantity=quantity,
          unit_price=price,commodity=true,ownership_known=true,owned=false,owner_quantity=0}}
      end
      tr:Observe(2589,book(1000,20))
      Enum.AuctionHouseNotification={AuctionSold=5}
      function post(id)
        Cennik.db.pending={trading=true,stage='posting',strategy_id=s.id,item_id=s.item_id,quantity=1,price=s.price,bait=true}
        tr:PostCreated(id)
      end
      function fastsale(id,delay)
        post(id);Game.advance(delay or .1)
        Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:2589',id)
        return s.listings[tostring(id)]
      end
      function resume()
        Game.advance(s.smart_state.pause_until-Game.now)
        tr:Observe(2589,book(1000,20))
        assert(tr:SmartPostingAllowed(s))
      end
    ''')
    return lua


def test_percent_price_stays_fixed_and_competitor_does_not_raise_it(exchange):
    lua = smart(exchange)
    lua.execute('''
      assert(s.price==900)
      tr:Observe(2589,book(2000,20));assert(s.price==900)
      tr:Observe(2589,book(900,1));assert(s.price==900)
      assert(not tr.SmartRaise and not tr.smartDefaults.probes and not tr.smartDefaults.jump)
      tr:StopGoal('trap',s.id)
      local v=Cennik:Clone(def);v.smart_options={discount=12.5,fast_count=3}
      assert(tr:StartGoal('trap',v,s.id));tr:Observe(2589,book(1234,20))
      assert(s.price==1080)
    ''')


def test_fast_series_pauses_then_only_one_probe_and_increasing_wait(exchange):
    lua = smart(exchange)
    lua.execute('''
      fastsale(1);fastsale(2)
      assert(not s.smart_state.pause_until and s.price==900)
      fastsale(3)
      assert(s.smart_state.phase=='paused' and s.smart_state.pause_until==Game.now+180)
      assert(not tr:SmartPostingAllowed(s))
      resume();assert(s.smart_state.phase=='probe')
      fastsale(4)
      assert(s.smart_state.pause_until==Game.now+360 and s.price==900)
      for _,minutes in ipairs({12,24,30,30}) do
        resume();fastsale(100+minutes)
        assert(s.smart_state.pause_until==Game.now+minutes*60)
      end
    ''')


def test_missing_sale_notifications_cannot_spend_an_unbounded_series(exchange):
    lua = smart(exchange)
    lua.execute('''
      post(1);Game.advance(4);post(2);Game.advance(4);post(3)
      assert(s.smart_state.fast_count==0 and s.smart_state.rapid_posts==3)
      assert(not tr:SmartPostingAllowed(s) and s.smart_state.pause_until)
      assert(tr:StatsTotals('all',s.id).bait_units==3)
      assert(tr:StatsTotals('all',s.id).bait_sold==0)
      resume();post(4)
      assert(not tr:SmartPostingAllowed(s),'one probe must not become another whole series')
      assert(s.smart_state.pause_level==2)
    ''')


def test_probe_that_is_not_swallowed_returns_to_watching_without_extra_bait(exchange):
    lua = smart(exchange)
    lua.execute('''
      tr:SmartPause(s,'test');resume()
      post(1);assert(s.smart_state.phase=='probe')
      Game.advance(11)
      local rows=book(1000,20);rows[2]=book(900,0)[1];rows[2].owned=true;rows[2].owner_quantity=1
      tr:Observe(2589,rows)
      assert(s.smart_state.phase=='watch' and not s.smart_state.probe_posted)
      assert(tr:StatsTotals('all',s.id).bait_posts==1)
      assert(s.price==900)
    ''')


def test_sale_deduplication_and_unconfirmed_disappearance_are_separate(exchange):
    lua = smart(exchange)
    lua.execute('''
      local listing=fastsale(1,.999)
      Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:2589',1)
      assert(tr:StatsTotals('all',s.id).bait_sold==1)
      Game.advance(4);tr:OwnChanged()
      assert(tr:StatsTotals('all',s.id).uncertain_bait==0)
      post(2);Game.advance(4);tr:OwnChanged()
      local totals=tr:StatsTotals('all',s.id)
      assert(totals.bait_sold==1 and totals.uncertain_bait==1 and totals.bait_gross==900)
      assert(s.smart_state.fast_count==1)
    ''')


def test_small_purchases_do_not_hide_bait_cost_and_pause_does_not_end_early(exchange):
    lua = smart(exchange)
    lua.execute('''
      fastsale(1);fastsale(2);fastsale(3)
      local until_at=s.smart_state.pause_until
      tr:PurchaseFinished({auto_trade=true,trade_strategy_id=s.id,quantity=1,cost=900,item_id=2589},'bought')
      assert(s.smart_state.pause_level==1 and s.smart_state.fast_count==3)
      tr:PurchaseFinished({auto_trade=true,trade_strategy_id=s.id,quantity=10,cost=9000,item_id=2589},'bought')
      assert(s.smart_state.pause_level==0 and s.smart_state.fast_count==0)
      assert(s.smart_state.pause_until==until_at and not tr:SmartPostingAllowed(s))
      assert(tr.db.enabled)
    ''')


def test_reset_clears_operational_state_and_progress_but_preserves_history(exchange):
    lua = smart(exchange)
    lua.execute('''
      tr:PurchaseFinished({auto_trade=true,trade_strategy_id=s.id,quantity=108,cost=10800,item_id=2589},'bought')
      tr:SmartPause(s,'fixture')
      tr:Show('trap');local row=tr.panel.rows[1]
      assert(row.select:GetText():find('108'))
      tr.panel.quantity:SetText('777')
      Game.click(function() tr.panel.resetSelected.scripts.OnClick() end)
      assert(tr.panel.quantity:GetText()=='777','reset must not overwrite edits in the form')
      assert(tr:DisplayBought(s)==0 and tr:CycleBought(s)==0 and s.bought==108 and tr:RemainingGoal(s)==1000)
      assert(row.select:GetText():find('0 шт.'))
      assert(s.price==900 and not s.smart_state and not s.enabled)
      assert(tr:StatsTotals('all',s.id).bought_qty==108)
      assert(tr:StatsTotals('today',s.id).bought_cost==10800)
      assert(tr:StatsTotals('session',s.id).bought_qty==108)
      assert(Cennik.Sniper:Remaining(tr:PurchaseRule(s.id))==1000)
      Cennik.db.pending={auto_trade=true,trade_strategy_id=s.id,stage='buying'}
      assert(not tr:ResetGoalCounters('trap',s.id))
      Cennik.db.pending=nil
      assert(not s.smart_state)
      tr:PurchaseFinished({auto_trade=true,trade_strategy_id=s.id,quantity=2,cost=1800,item_id=2589},'bought')
      assert(tr:DisplayBought(s)==2 and tr:CycleBought(s)==2 and tr:RemainingGoal(s)==998)
      assert(tr:StatsTotals('all',s.id).bought_qty==110)
      assert(not s.smart_state.pause_until and s.smart_state.series_posts==0)
      tr:Initialize();s=tr.db.strategies[s.id];assert(tr:DisplayBought(s)==2)
    ''')


def test_limited_gold_selects_cheapest_affordable_prefix(exchange):
    lua = smart(exchange)
    lua.execute('''
      Game.money=75;Game.bagQuantity=10
      local rows=book(10,5);local second=book(20,10)[1];rows[2]=second
      tr:Observe(2589,rows);assert(tr:StrategyAction())
      assert(tr.action.kind=='buy' and tr.action.lot.quantity==6 and tr.action.lot.cost==70)
      tr.action=nil;Game.money=5;Game.bagQuantity=10
      tr:Observe(2589,book(1000,20))
      assert(not tr:StrategyAction() and not tr.action,'do not feed bait when unable to buy')
    ''')


def test_funds_change_requotes_smaller_quantity_before_any_confirmation(exchange):
    lua = smart(exchange)
    lua.execute('''
      tr.db.auto_confirm=false;s.confirm_immediate=false;Game.money=100
      tr:Observe(2589,book(10,10));assert(tr:StrategyAction())
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.quantity==9)
      Game.money=25;Game.event('COMMODITY_PRICE_UPDATED',10,90)
      assert(not Cennik.db.pending and tr.action.kind=='buy' and tr.action.lot.quantity==2)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',10,20)
      assert(Cennik.db.pending.stage=='quoted' and Cennik.db.pending.quantity==2)
      Game.click(function() assert(Cennik.Sniper:ConfirmPurchase()) end)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr:CycleBought(s)==2 and tr:StatsTotals('all',s.id).bought_cost==20)
    ''')


def test_buys_have_priority_across_parallel_goals(exchange):
    lua = smart(exchange)
    lua.execute('''
      Game.bagQuantity=10
      tr:Observe(2589,book(1000,20))
      local other=Cennik:Clone(def);other.smart=false;other.item_id=2592;other.price=10
      local ok,b=tr:AddStrategy(other);assert(ok and b.enabled and s.enabled)
      tr:Observe(2592,book(10,10),C_AuctionHouse.MakeItemKey(2592))
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.strategy_id==b.id)
      tr:StopGoal('trap',b.id);assert(s.enabled)
    ''')


def test_statistics_periods_survive_reload_and_window_is_in_front(exchange):
    lua = smart(exchange)
    lua.execute('''
      tr:StatsAdd(s,'bought_qty',2);tr:StatsAdd(s,'bought_cost',20)
      Game.advance(86400);tr:StatsAdd(s,'bought_qty',3)
      assert(tr:StatsTotals('today',s.id).bought_qty==3)
      assert(tr:StatsTotals('week',s.id).bought_qty==5)
      tr:Initialize();s=tr.db.strategies[s.id]
      assert(tr:StatsTotals('session',s.id).bought_qty==5)
      tr:Show('trap');Game.click(function() tr.panel.statistics.scripts.OnClick() end)
      assert(tr.statsPanel:IsShown() and Cennik.Sniper.activeWindow==tr.statsPanel)
      local _,newStats=tr:MetricsReport('all','all');assert(newStats.bought==0)
      assert(tr.statsPanel.filter=='all' and tr.statsPanel.rows[1]:IsShown())
      assert(not tr.smartDefaults.probes and not tr.panel.smartInputs.probes)
      tr:DeleteGoal('trap',s.id)
      assert(tr:StatsTotals('all',false).bought_qty==5,'deleting a target preserves statistics')
    ''')


def test_default_ladder_bridges_the_book_and_rechecks_missing_upper_steps(exchange):
    lua = smart(exchange)
    lua.execute('''
      assert(tr.smartDefaults.discount==18)
      s.smart_options.fast_count=5
      s.smart_options.discount=29;s.smart_state=nil
      local rows=book(10000,20);tr:Observe(2589,rows)
      assert(s.price==7100)
      local previous=10000;local id=100
      Game.bagQuantity=100
      for _=1,12 do
        local price,quantity=tr:SmartLadderPlan(s,tr.prices[2589])
        if not price then break end
        assert(quantity==1 and price<previous and price*100>=previous*(price==s.price and 81 or 95))
        assert(tr:StrategyAction() and tr.action.kind=='post' and tr.action.price==price)
        Game.click(function() assert(tr:Execute()) end)
        id=id+1;tr:PostCreated(id)
        assert(tr.urgentSearch==s.id and not tr:StrategyAction())
        local own=book(price,0)[1];own.owned=true;own.owner_quantity=1;own.quantity=0
        rows[#rows+1]=own
        tr.urgentSearch=nil;tr:Observe(2589,rows)
        assert(not s.smart_state.pause_until and s.smart_state.rapid_posts==1)
        previous=price
      end
      assert(previous==7100 and not tr:SmartLadderPlan(s,tr.prices[2589]))
      -- The target bait remains, but a missing upper bridge is repaired first.
      table.remove(rows,2);tr:Observe(2589,rows)
      assert(tr:SmartLadderPlan(s,tr.prices[2589])==9500)
      assert(tr:StatsTotals('all',s.id).bait_units==4)
    ''')


def test_ladder_revalidates_before_post_and_stops_at_copper_precision(exchange):
    lua = smart(exchange)
    lua.execute('''
      Game.bagQuantity=10
      assert(tr:StrategyAction() and tr.action.price==900)
      local rows=book(1200,20);tr:Observe(2589,rows)
      assert(not Game.click(function() return tr:Execute() end) and not Cennik.db.pending)
      s.smart_options.discount=30;s.smart_state=nil;tr:Observe(2589,book(10,20))
      assert(s.price==7 and not tr:SmartLadderPlan(s,tr.prices[2589]))
      assert(s.wait_code=='LADDER_COPPER_LIMIT')
      tr:Observe(2589,book(7,20));assert(tr:StrategyAction() and tr.action.kind=='buy')
    ''')


def test_pause_reprices_only_on_fresh_foreign_book_and_preserves_backoff(exchange):
    lua = smart(exchange)
    lua.execute('''
      tr:SmartPause(s,'fixture');Game.advance(180)
      assert(not tr:SmartPostingAllowed(s) and s.price==900)
      local own=book(800,0)[1];own.owned=true;own.owner_quantity=1
      local rows=book(2000,20);rows[2]=own
      tr:Observe(2589,rows)
      assert(s.price==1800 and s.smart_state.phase=='probe' and s.smart_state.pause_level==1)
      local p=tr:SmartLadderPlan(s,tr.prices[2589]);assert(p==1800)
      Cennik.db.pending={trading=true,stage='posting',strategy_id=s.id,item_id=s.item_id,quantity=1,price=p,bait=true}
      tr:PostCreated(321)
      rows[#rows+1]=book(p,0)[1];rows[#rows].owned=true;rows[#rows].owner_quantity=1
      tr:Observe(2589,rows)
      assert(not tr:SmartPostingAllowed(s) and not s.smart_state.pause_until,'wait for one probe before adding ladder steps')
      Game.advance(11);tr:Observe(2589,rows)
      assert(tr:SmartPostingAllowed(s) and s.smart_state.phase=='watch')
      tr:SmartPause(s,'fixture');assert(s.smart_state.pause_until==Game.now+360)
    ''')


def test_reset_reopens_a_completed_goal_and_clears_guard_for_explicit_start(exchange):
    lua = smart(exchange)
    lua.execute('''
      s.smart_state.fast_count=2;s.smart_state.rapid_posts=2
      s.bought=1000;s.enabled=false
      assert(tr:ResetGoalCounters('trap',s.id))
      assert(tr:DisplayBought(s)==0 and tr:RemainingGoal(s)==1000)
      assert(not s.smart_state and not s.enabled)
      assert(tr:StartGoal('trap',def,s.id))
    ''')


def test_post_search_precedes_owned_refresh_and_other_goal_posting(exchange):
    lua = smart(exchange)
    lua.execute('''
      local other=Cennik:Clone(def);other.smart=false;other.item_id=2592;other.price=10
      local ok,b=tr:AddStrategy(other);assert(ok)
      C_Container.GetContainerNumSlots=function(bag) return bag==0 and 2 or 0 end
      C_Container.GetContainerItemInfo=function(_,slot) return {itemID=slot==1 and 2589 or 2592,stackCount=10} end
      b.checked=-50;s.checked=GetTime()
      tr:Observe(2592,book(20,20),C_AuctionHouse.MakeItemKey(2592))
      tr.ownedAsked=GetTime()-6;post(444)
      assert(tr.ownedAsked==GetTime()-6 and tr.urgentSearch==s.id)
      local ownedQueries=0;C_AuctionHouse.QueryOwnedAuctions=function() ownedQueries=ownedQueries+1 end
      C_AuctionHouse.SendSearchQuery=function(k) Game.searched=k.itemID end
      tr.db.worker_required=false;tr:SearchTick()
      assert(Game.searched==2589 and ownedQueries==0 and not tr.urgentSearch)
      tr.search=nil;tr.nextSearch=0;tr.ownedAsked=GetTime()
      post(445)
      tr:SearchTick();assert(Game.searched==2592,'other traps get the next normal turn')
    ''')


def test_fresh_search_keeps_foreign_reserve_after_bait_sold_before_owned_poll(exchange):
    lua = smart(exchange)
    lua.execute('''
      post(999)
      Game.owned={{auctionID=999,itemKey=key,quantity=1,unitPrice=900,status=0}}
      tr:OwnChanged();assert(tr:BaitQuantity(s)==1)
      tr.urgentSearch=nil
      tr:Observe(2589,book(900,3))
      assert(tr:BaitQuantity(s)==0,'fresh book must replace stale ownership')
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==2)
    ''')


def test_one_bait_up_to_nineteen_percent_then_five_percent_bridges_and_final_jump(exchange):
    lua = smart(exchange)
    lua.execute('''
      for _,discount in ipairs({1,5,10,18,19,19.01,30}) do
        s.smart_options.discount=discount;s.smart_state=nil
        local rows=book(10000,20);tr:Observe(2589,rows)
        local expected=discount<=19 and {s.price} or discount==19.01 and {9500,s.price} or {9500,9025,8574,7000}
        for _,price in ipairs(expected) do
          assert(tr:SmartLadderPlan(s,tr.prices[2589])==price,'wrong level for '..discount)
          local own=book(price,0)[1];own.owned=true;own.owner_quantity=1
          rows[#rows+1]=own;tr:Observe(2589,rows)
        end
        assert(not tr:SmartLadderPlan(s,tr.prices[2589]),'no extra levels below the target')
      end
      -- A 19% discount is still possible on a low-price item without bridges.
      s.smart_options.discount=19;s.smart_state=nil;tr:Observe(2589,book(10,20))
      assert(s.price==9 and tr:SmartLadderPlan(s,tr.prices[2589])==9)
    ''')


def test_fast_sale_pauses_only_its_goal_and_does_not_block_another_ticket_or_purchase(exchange):
    lua = smart(exchange)
    lua.execute('''
      local other=Cennik:Clone(def);other.item_id=2592
      local ok,b=tr:AddStrategy(other);assert(ok)
      tr:Observe(2592,book(1000,20),C_AuctionHouse.MakeItemKey(2592))
      assert(b.smart_state~=s.smart_state)
      Game.bagQuantity=100
      tr.Bag=function(self,item) return ItemLocation:CreateFromBagAndSlot(0,item),100 end
      tr:ResourceTick(true) -- stock recovery invalidates the previous market snapshot
      tr:Observe(2592,book(1000,20),C_AuctionHouse.MakeItemKey(2592))
      tr.ownedAsked=GetTime()
      s.smart_options.fast_count=1
      post(888);tr.urgentSearch=nil
      tr:Observe(2589,book(1000,20))
      s.checked=GetTime();b.checked=GetTime()-1
      -- B's pending ticket must survive A's sale notification.
      assert(tr:PostPlan(b,1,b.price,true));local ticket=tr.action
      tr.urgentSearch=s.id
      Game.advance(.1);Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:2589',888)
      assert(s.smart_state.pause_until and not b.smart_state.pause_until)
      assert(tr.action==ticket and not tr.urgentSearch and tr.db.enabled)
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.strategy_id==b.id)
      tr:PostCreated(889);tr.urgentSearch=nil
      tr:Observe(2589,book(900,4))
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.strategy_id==s.id,'paused goal still buys')
      tr.action=nil;tr:Observe(2589,book(1000,20))
      tr:Observe(2592,book(900,4),C_AuctionHouse.MakeItemKey(2592))
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.strategy_id==b.id,'other goal still buys')
      tr.action=nil;tr:Observe(2592,book(1000,20),C_AuctionHouse.MakeItemKey(2592))
      assert(tr:StrategyAction() and tr.action.kind=='post' and tr.action.strategy_id==b.id,'other goal still posts')
      assert(b.smart_state.pause_level==0 and b.smart_state.fast_count==0)
      tr.action=nil;tr:Show('trap')
      assert(tr:Status():find('Ловушек: 2') and tr:Status():find('у 1'))
    ''')


def test_late_post_confirmation_of_paused_goal_does_not_restore_global_priority(exchange):
    lua = smart(exchange)
    lua.execute('''
      tr:SmartPause(s,'fixture');post(789)
      assert(not tr.urgentSearch and s.smart_state.pause_until)
    ''')
