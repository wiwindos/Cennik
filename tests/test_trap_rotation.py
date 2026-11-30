from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_smart_trap import smart


def rotation(exchange):
    lua = smart(exchange)
    lua.execute('''
      goals={s}
      C_Container.GetContainerNumSlots=function(bag) return bag==0 and 3 or 0 end
      C_Container.GetContainerItemInfo=function(bag,slot)
        if (Game.bagQuantity or 0)>0 and Game.emptyItem~=2588+slot then return {itemID=2588+slot,stackCount=Game.bagQuantity} end
      end
      for i=2,3 do
        local v=Cennik:Clone(def);v.item_id=2588+i
        local ok,goal=tr:AddStrategy(v);assert(ok);goals[i]=goal
      end
      function fresh(goal,price,quantity)
        local key=C_AuctionHouse.MakeItemKey(goal.item_id)
        tr:Observe(goal.item_id,{{item_id=goal.item_id,item_key=key,quantity=quantity or 20,
          available_quantity=quantity or 20,unit_price=price,commodity=true,
          ownership_known=true,owned=false,owner_quantity=0}},key)
      end
      function startcircle()
        assert(tr:StartAllTraps());tr.db.worker_required=false
      end
      function soldbait(goal,id)
        Cennik.db.pending={trading=true,stage='posting',strategy_id=goal.id,item_id=goal.item_id,
          quantity=1,price=goal.price,bait=true}
        tr:PostCreated(id);Game.advance(.1)
        Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:'..goal.item_id,id)
      end
    ''')
    return lua


def test_defaults_checkboxes_start_all_and_reload_preserve_selection(exchange):
    lua = rotation(exchange)
    lua.execute('''
      tr:Show('trap');tr:ChooseMode('trap')
      local p=tr.panel
      assert(tonumber(p.smartInputs.discount:GetText())==18 and tonumber(p.smartInputs.fast_count:GetText())==5)
      assert(tonumber(p.smartInputs.pause_minutes:GetText())==1 and tonumber(p.keep:GetText())==1)
      local row=p.rows[2];row.check:SetChecked(false)
      Game.click(function() row.check.scripts.OnClick() end)
      assert(not goals[2].batch_selected and goals[1].batch_selected and goals[3].batch_selected)
      Game.click(function() p.startAll.scripts.OnClick() end)
      assert(tr.db.rotation.running and tr.db.rotation.current==goals[1].id)
      assert(tr:StrategyEnabled(goals[1]) and not tr:StrategyEnabled(goals[3]))
      assert(not goals[2].enabled and goals[3].enabled)
      tr:Initialize()
      for i=1,3 do goals[i]=tr.db.strategies[goals[i].id] end
      assert(not goals[2].batch_selected and goals[3].batch_selected)
      assert(tr.db.rotation.current==goals[1].id and not tr:PurchaseRule(goals[3].id).enabled)
      tr:StopAll();assert(goals[1].batch_selected and goals[3].batch_selected)
      startcircle();assert(tr.db.rotation.current==goals[1].id)
    ''')


def test_round_robin_ignores_timers_reprices_on_return_and_preserves_session(exchange):
    lua = rotation(exchange)
    lua.execute('''
      for _,goal in ipairs(goals) do
        goal.smart_options.fast_count=1;goal.smart_options.pause_minutes=100
        goal.smart_options.pause_factor=10;goal.smart_options.max_pause_minutes=1000
      end
      startcircle()
      local start=Game.now
      for i,goal in ipairs(goals) do
        assert(tr.db.rotation.current==goal.id)
        fresh(goal,1000*i);assert(goal.price==900*i)
        soldbait(goal,700+i)
        assert(tr.db.rotation.advance and not goal.smart_state.pause_until)
        tr:RotationTick()
        assert(tr.db.rotation.current==goals[i%3+1].id)
      end
      assert(Game.now-start<1 and tr.db.rotation.visit==4)
      assert(not goals[1].smart_state)
      fresh(goals[1],2000);assert(goals[1].price==1800)
      assert(tr:StatsTotals('session',goals[1].id).bait_units==1)
      assert(goals[1].smart_state.fast_count==0 and goals[1].smart_options.pause_minutes==100)
      assert(not tr:StrategyEnabled(goals[2]) and not tr:PurchaseRule(goals[2].id).enabled)
    ''')


def test_rotation_waits_for_a_sent_purchase_and_keeps_its_accounting(exchange):
    lua = rotation(exchange)
    lua.execute('''
      startcircle();tr.db.auto_confirm=false;for _,goal in ipairs(goals) do goal.confirm_immediate=false end
      local a=goals[1];fresh(a,1000);fresh(a,800,5)
      assert(tr:StrategyAction() and tr.action.strategy_id==a.id)
      Game.click(function() assert(tr:Execute()) end)
      local pending=Cennik.db.pending;assert(pending.stage=='await_quote')
      tr:SmartPause(a,'fixture');tr:RotationTick()
      assert(tr.db.rotation.current==a.id and Cennik.db.pending==pending)
      Game.event('COMMODITY_PRICE_UPDATED',800,3200)
      Game.click(function() assert(Cennik.Sniper:ConfirmPurchase()) end)
      assert(Cennik.db.pending.stage=='buying')
      tr:SetBatchSelected(a.id,false);tr:RotationTick()
      assert(tr.db.rotation.current==a.id)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',a.item_id)
      tr:RotationTick()
      assert(a.bought==4 and tr:StatsTotals('session',a.id).bought_qty==4)
      assert(tr.db.rotation.current==goals[2].id and not tr:PurchaseRule(a.id).enabled)
    ''')


def test_no_bait_completed_and_unchecked_goals_do_not_stall_the_circle(exchange):
    lua = rotation(exchange)
    lua.execute('''
      tr:SetBatchSelected(goals[3].id,false);startcircle()
      local a,b=goals[1],goals[2]
      Game.emptyItem=a.item_id;fresh(a,1000)
      assert(not tr:StrategyAction() and tr.db.rotation.advance=='NO_BAIT')
      tr:RotationTick();assert(tr.db.rotation.current==b.id)
      tr:PurchaseFinished({auto_trade=true,trade_strategy_id=b.id,item_id=b.item_id,quantity=b.total,cost=100},'bought')
      tr:RotationTick();assert(not tr.db.rotation.current and tr.db.rotation.running)
      tr:SetBatchSelected(a.id,false);tr:RotationTick()
      assert(not tr.db.rotation.running and not tr.db.enabled)
      assert(b.batch_selected and not a.batch_selected and not goals[3].batch_selected)
    ''')


def test_circle_finishes_inflight_search_before_starting_the_next_goal(exchange):
    lua = rotation(exchange)
    lua.execute('''
      startcircle();local a=goals[1];fresh(a,1000)
      tr.search={kind='detail',strategy=a,key=C_AuctionHouse.MakeItemKey(a.item_id),started=GetTime(),pages=0}
      tr:SmartPause(a,'fixture');tr:RotationTick()
      assert(tr.db.rotation.current==a.id and tr.search)
      Game.commodity[a.item_id]={{quantity=20,unitPrice=1000,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',a.item_id)
      assert(not tr.search and not tr.action,'outgoing search must not prepare another old-goal post')
      tr:RotationTick();assert(tr.db.rotation.current==goals[2].id)
    ''')


def test_circle_handles_same_item_variants_and_deleting_the_current_row(exchange):
    lua = rotation(exchange)
    lua.execute('''
      goals[2].item_id=goals[1].item_id
      startcircle();tr:Initialize();tr.db.worker_required=false
      assert(goals[1].enabled and goals[2].enabled,'queued variants must survive reload')
      fresh(goals[1],1000)
      tr:SmartPause(goals[1],'fixture');tr:RotationTick()
      assert(tr.db.rotation.current==goals[2].id and not goals[2].smart_state)
      assert(tr:DeleteGoal('trap',goals[2].id))
      tr:RotationTick();assert(tr.db.rotation.current==goals[3].id)
      assert(not tr:PurchaseRule(goals[1].id).enabled)
    ''')


def test_solo_card_start_exits_the_circle_but_preserves_membership(exchange):
    lua = rotation(exchange)
    lua.execute('''
      startcircle()
      local v=Cennik:Clone(def);v.item_id=goals[2].item_id
      assert(tr:StartGoal('trap',v,goals[2].id))
      assert(not tr.db.rotation.running and goals[2].enabled and not goals[1].enabled)
      for _,goal in ipairs(goals) do assert(goal.batch_selected) end
    ''')


def test_late_sale_from_previous_visit_cannot_spend_the_new_visits_guard(exchange):
    lua = rotation(exchange)
    lua.execute('''
      for _,goal in ipairs(goals) do goal.smart_options.fast_count=1 end
      startcircle();local a=goals[1];fresh(a,1000)
      local originalGeneration=a.smart_state.generation
      Cennik.db.pending={trading=true,stage='posting',strategy_id=a.id,item_id=a.item_id,quantity=1,price=a.price,bait=true}
      tr:PostCreated(901)
      tr:SmartPause(a,'fixture');tr:RotationTick()
      for i=2,3 do fresh(goals[i],1000);tr:SmartPause(goals[i],'fixture');tr:RotationTick() end
      fresh(a,2000)
      assert(a.smart_state.generation~=originalGeneration and tr.db.rotation.current==a.id)
      Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:'..a.item_id,901)
      assert(not tr.db.rotation.advance and a.smart_state.fast_count==0)
      assert(tr:StatsTotals('session',a.id).bait_sold==1,'old sale still belongs in statistics')
      local previous=a.smart_state.generation
      tr:StopAll();startcircle();fresh(a,2000)
      assert(a.smart_state.generation~=previous,'restarting a circle also creates a fresh generation')
    ''')


def test_stopping_the_only_card_stops_rotation_and_keeps_its_checkbox(exchange):
    lua = rotation(exchange)
    lua.execute('''
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false)
      startcircle();tr:StopGoal('trap',goals[1].id)
      assert(not tr.db.enabled and not tr.db.rotation.running and goals[1].batch_selected)
    ''')


def test_foreign_single_bait_keeps_draining_until_it_disappears(exchange):
    lua = rotation(exchange)
    lua.execute('''
      startcircle();local a=goals[1];Game.emptyItem=a.item_id
      fresh(a,1000);fresh(a,900,1)
      assert(not tr:StrategyAction() and not tr.action)
      assert(not tr.db.rotation.advance and a.bait_draining)
      assert(tr.prices[a.item_id].rows[1].available_quantity==1)
      fresh(a,1000);assert(tr.db.rotation.advance=='NO_BAIT')
      tr:RotationTick();assert(tr.db.rotation.current==goals[2].id)
    ''')
