from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling


def queued(exchange):
    lua = selling(exchange, total=20, portion=20)
    lua.execute("""
      goals={sale}
      C_Container.GetContainerNumSlots=function(bag) return bag==0 and 3 or 0 end
      C_Container.GetContainerItemInfo=function(bag,slot) return {itemID=2588+slot,stackCount=800} end
      for i=2,3 do
        local v=Cennik:Clone(def);v.item_id=2588+i
        local ok,s=tr:AddStrategy(v);assert(ok);goals[i]=s
      end
      function fresh(s,price)
        local k=C_AuctionHouse.MakeItemKey(s.item_id)
        tr:Observe(s.item_id,{{item_id=s.item_id,item_key=k,quantity=100,available_quantity=100,unit_price=price or 1000,
          commodity=true,ownership_known=true,owned=false,owner_quantity=0}},k,true,"SendSearchQuery",{result_after_call=true,sale_visit=tr.db.sale_queue.visit})
      end
      function startqueue() assert(tr:StartSaleQueue());tr.db.worker_required=false end
    """)
    return lua


def test_queue_moves_after_post_then_checks_all_cards_in_a_circle(exchange):
    lua = queued(exchange)
    lua.execute("""
      startqueue();assert(tr.db.sale_queue.current==sale.id)
      fresh(goals[2]);assert(not goals[2].sale_state.ready and not tr:StrategyEnabled(goals[2]))
      for i,s in ipairs(goals) do
        assert(tr.db.sale_queue.current==s.id)
        fresh(s);posted(100+i);tr:SaleQueueTick()
        assert(tr.db.sale_queue.current==goals[i%3+1].id)
      end
      assert(tr.db.sale_queue.running and sale.sold==0)
      for _,s in ipairs(goals) do
        assert(tr.db.sale_queue.current==s.id)
        fresh(s);assert(not tr:StrategyAction(),'unchanged front does not create duplicate listings')
        tr:SaleQueueTick()
      end
      assert(tr.db.sale_queue.current==sale.id and sale.posted==20)
    """)


def test_checkbox_skip_stop_delete_and_finish_keep_queue_membership(exchange):
    lua = queued(exchange)
    lua.execute("""
      tr:SetBatchSelected(goals[2].id,false);startqueue()
      assert(not goals[2].enabled and tr.db.sale_queue.current==sale.id)
      tr:SetBatchSelected(sale.id,false);tr:SaleQueueTick()
      assert(tr.db.sale_queue.current==goals[3].id)
      assert(tr:DeleteGoal('sell',goals[3].id));tr:SaleQueueTick()
      assert(not tr.db.sale_queue.running and not tr.db.enabled)
      assert(not sale.batch_selected and not goals[2].batch_selected)
    """)


def test_pending_post_and_search_finish_before_transition_and_reload_preserves_current(exchange):
    lua = queued(exchange)
    lua.execute("""
      startqueue();fresh(sale);assert(tr:StrategyAction())
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending and Cennik.db.pending.trading)
      tr:SetBatchSelected(sale.id,false);tr:SaleQueueTick()
      assert(tr.db.sale_queue.current==sale.id)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',100)
      assert(sale.sale_cycle.posted==20)
      tr.search={kind='detail',strategy=sale};tr:SaleQueueTick()
      assert(tr.db.sale_queue.current==sale.id)
      tr.search=nil;tr:SaleQueueTick();assert(tr.db.sale_queue.current==goals[2].id)
      tr:Initialize();tr.db.worker_required=false;tr:OwnChanged()
      assert(tr.db.sale_queue.current==goals[2].id and tr:StrategyEnabled(goals[2]) and not tr:StrategyEnabled(goals[3]))
      fresh(goals[2]);assert(tr:StrategyAction() and tr.action.strategy_id==goals[2].id)
    """)


def test_below_minimum_advances_and_solo_start_exits_queue_without_rearming_others(exchange):
    lua = queued(exchange)
    lua.execute("""
      sale.price=2000;startqueue();fresh(sale)
      assert(not tr:StrategyAction() and sale.wait_code=='SALE_BELOW_MINIMUM')
      tr:SaleQueueTick();assert(tr.db.sale_queue.current==goals[2].id)
      local v=Cennik:Clone(def);v.item_id=goals[2].item_id
      assert(tr:StartGoal('sell',v,goals[2].id))
      assert(not tr.db.sale_queue.running and goals[2].enabled and not sale.enabled and not goals[3].enabled)
      for _,s in ipairs(goals) do assert(s.batch_selected) end
    """)


def test_sale_ui_checkboxes_master_and_queue_button(exchange):
    lua = queued(exchange)
    lua.execute("""
      tr:Show('sell');tr:ChooseMode('sell',sale.id);local p=tr.panel
      assert(p.startAll:IsShown() and p.startAll:GetText()=='Начать по очереди')
      assert(p.rows[1].check:IsShown() and p.allTraps:IsShown())
      p.allTraps:SetChecked(false);p.allTraps.scripts.OnClick()
      for _,s in ipairs(goals) do assert(not s.batch_selected) end
      p.allTraps:SetChecked(true);p.allTraps.scripts.OnClick()
      Game.click(function() p.startAll.scripts.OnClick() end)
      assert(tr.db.sale_queue.running and tr.db.sale_queue.current==sale.id)
      tr:RefreshPanel();assert(p.rows[1].select:GetText():find('Сейчас') and p.rows[2].select:GetText():find('В очереди'))
      assert(p.run:GetText()=='Остановить')
      tr:StopAll();assert(not tr.db.sale_queue.running)
    """)


def test_crawler_and_settings_transfer_stop_sale_queue(exchange):
    lua = queued(exchange)
    lua.execute("""
      startqueue();local text,why=Cennik:SettingsExport();assert(text,why)
      tr:CrawlerExclusive();assert(not tr.db.sale_queue.running)
      for _,s in ipairs(goals) do assert(not s.enabled) end
      startqueue();local applied,why=Cennik:SettingsApply(text);assert(applied,why)
      assert(not tr.db.sale_queue.running and not tr.db.enabled)
      for _,s in pairs(tr.db.strategies) do assert(s.batch_selected and not s.enabled) end
    """)


def test_queue_completes_in_order_without_restarting_finished_cards(exchange):
    lua = queued(exchange)
    lua.execute("""
      startqueue()
      for i,s in ipairs(goals) do
        assert(tr.db.sale_queue.current==s.id)
        fresh(s);assert(tr:StrategyAction() and tr.action.strategy_id==s.id)
        Game.click(function() assert(tr:Execute()) end)
        Game.event('AUCTION_HOUSE_AUCTION_CREATED',100+i)
        Game.owned={{auctionID=100+i,itemKey=C_AuctionHouse.MakeItemKey(s.item_id),quantity=20,status=1}}
        tr:OwnChanged();tr:SaleQueueTick()
        assert(tr:SaleCycleSold(s)==20 and not s.enabled)
      end
      assert(not tr.db.sale_queue.running and not tr.db.enabled and not tr:StartSaleQueue())
      for _,s in ipairs(goals) do assert(s.batch_selected and s.posted==20 and s.sold==20) end
    """)


def test_same_item_cards_survive_reload_but_only_current_can_post(exchange):
    lua = queued(exchange)
    lua.execute("""
      goals[2].item_id=sale.item_id;startqueue()
      tr:Initialize();tr.db.worker_required=false;tr:OwnChanged()
      assert(sale.enabled and goals[2].enabled)
      fresh(sale)
      assert(sale.sale_state.ready and not goals[2].sale_state.ready)
      assert(tr:StrategyAction() and tr.action.strategy_id==sale.id)
      tr:SetBatchSelected(sale.id,false)
      assert(not tr.action);tr:SaleQueueTick()
      assert(tr.db.sale_queue.current==goals[2].id and not tr.prices[sale.item_id])
      fresh(goals[2]);assert(tr:StrategyAction() and tr.action.strategy_id==goals[2].id)
    """)


def test_analysis_and_bait_deadlines_survive_rounds_without_blocking_other_cards(exchange):
    lua = queued(exchange)
    lua.execute("""
      sale.sell_options.analysis_seconds=5;startqueue()
      fresh(sale);local started=sale.sale_state.started
      assert(not tr:StrategyAction() and sale.wait_code=='SALE_ANALYSIS')
      tr:SaleQueueTick();assert(tr.db.sale_queue.current==goals[2].id)
      fresh(goals[2]);posted(102);tr:SaleQueueTick()
      fresh(goals[3]);posted(103);tr:SaleQueueTick()
      assert(tr.db.sale_queue.current==sale.id and sale.sale_state.started==started)
      Game.advance(5);fresh(sale);assert(tr:StrategyAction() and tr.action.strategy_id==sale.id)
    """)


def test_start_without_solo_accepts_zero_minimum_and_total_bags_and_back_never_traps_user(exchange):
    lua = queued(exchange)
    lua.execute("""
      tr:StopAll();tr:Show('sell');tr:ChooseMode('sell',sale.id);local p=tr.panel
      Game.stock=800;p.gold:SetText('');p.silver:SetText('');p.copper:SetText('0');p.total:SetText('0')
      p.keep:SetText('bad hidden field');p.quantity:SetText('bad hidden field')
      p.saleInputs.gap_percent:SetText('12,5')
      p.detailsOpen=true;tr:RefreshPanel()
      Game.click(function() p.back.scripts.OnClick() end)
      assert(not p.detailsOpen and not p.formError and not sale.enabled)
      assert(sale.price==0 and sale.total==800 and sale.sell_options.gap_percent==12.5)
      Game.click(function() p.startAll.scripts.OnClick() end)
      assert(tr.db.sale_queue.running and tr.db.sale_queue.current==sale.id and not p.formError)
      tr:StopAll();p.saleInputs.gap_percent:SetText('invalid');p.detailsOpen=true
      Game.click(function() p.back.scripts.OnClick() end)
      assert(not p.detailsOpen and p.formError and sale.sell_options.gap_percent==12.5)
      Game.click(function() p.startAll.scripts.OnClick() end)
      assert(not tr.db.sale_queue.running and not tr.db.enabled)
    """)


def test_search_timeout_yields_next_card_and_never_adds_global_delay(exchange):
    lua = queued(exchange)
    lua.execute("""
      startqueue();tr.search={kind='detail',strategy=sale,key=key,started=GetTime()-11,pages=0}
      tr:SearchTick();assert(not tr.search and tr.db.sale_queue.advance=='search_timeout')
      assert(tr.nextSearch==GetTime());tr:SaleQueueTick()
      assert(tr.db.sale_queue.current==goals[2].id)
    """)


def test_actual_search_responses_move_from_check_to_post_to_next_without_stale_queries(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.price=2000;startqueue()
      tr.ownedAsked=GetTime();Cennik.Sniper.interval=0;Cennik.Sniper.minimumInterval=0
      Game.sent={}
      C_AuctionHouse.SendSearchQuery=function(k)
        Game.sent[#Game.sent+1]=k.itemID
      end
      for _,s in ipairs(goals) do Game.commodity[s.item_id]={{quantity=100,unitPrice=1000,numOwnerItems=0}} end
      tr:SearchTick();assert(tr.search and tr.search.strategy.id==sale.id)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',sale.item_id)
      assert(not tr.action and tr.db.sale_queue.advance=='SALE_BELOW_MINIMUM')
      tr:SearchTick();assert(tr.search and tr.search.strategy.id==goals[2].id)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',goals[2].item_id)
      assert(tr.action and tr.action.strategy_id==goals[2].id)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',102)
      tr:SearchTick();assert(tr.search and tr.search.strategy.id==goals[3].id)
      assert(#Game.sent==3 and Game.sent[1]==sale.item_id and Game.sent[2]==goals[2].item_id and Game.sent[3]==goals[3].item_id)
    """)


def test_new_saved_cards_join_running_queue_without_solo_start_and_wait_for_their_visit(exchange):
    lua=queued(exchange)
    lua.execute("""
      startqueue();fresh(sale);assert(tr:StrategyAction());local oldAction=tr.action
      Game.click(function() assert(tr:Execute()) end);local pending=Cennik.db.pending
      local v=Cennik:Clone(def);v.item_id=2595
      local ok,id=tr:SaveStrategy(v);assert(ok)
      local added=tr.db.strategies[id]
      assert(added.enabled and added.batch_selected and not tr:StrategyEnabled(added))
      assert(Cennik.db.pending==pending and tr.db.sale_queue.current==sale.id)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',100)
      tr:SaleQueueTick();assert(tr.db.sale_queue.current==goals[2].id)
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false);tr:SaleQueueTick()
      assert(tr.db.sale_queue.current==added.id)
      C_Container.GetContainerItemInfo=function() return {itemID=2595,stackCount=800} end
      fresh(added);assert(tr:StrategyAction() and tr.action.strategy_id==added.id)
    """)


def test_new_card_does_not_start_when_queue_is_stopped_or_conflicts_with_a_trap(exchange):
    lua=queued(exchange)
    lua.execute("""
      tr:StopAll();local v=Cennik:Clone(def);v.item_id=2595
      local ok,id=tr:SaveStrategy(v);assert(ok and not tr.db.strategies[id].enabled)
      startqueue();local trap=Cennik:Clone(def);trap.kind='trap';trap.item_id=2596;trap.max_active=10;trap.keep=1
      local success,other=tr:AddStrategy(trap);assert(success)
      v.item_id=2596;local before=tr.db.sequence
      assert(not tr:SaveStrategy(v) and tr.db.sequence==before)
    """)


def test_round_only_checks_until_competitor_then_posts_a_portion_within_cap(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=55;sale.sale_cycle.total=55
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false);startqueue()
      fresh(sale);posted(100);tr:SaleQueueTick()
      fresh(sale);assert(not tr:StrategyAction() and sale.wait_code=='SALE_WAITING_COMPETITOR')
      assert(sale.sale_cycle.posted==20);tr:SaleQueueTick()
      for i,n in ipairs({20,15}) do
        tr:Observe(sale.item_id,{row(1000,100+i)},key,true,'SendSearchQuery',
          {result_after_call=true,sale_visit=tr.db.sale_queue.visit})
        assert(tr:StrategyAction() and tr.action.quantity==n and tr.action.sale_reason=='competitor')
        Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',100+i);tr:SaleQueueTick()
      end
      assert(tr:Committed(sale)==55 and sale.sale_cycle.active_quantity==55 and sale.sold==0)
      fresh(sale);assert(not tr:StrategyAction() and sale.wait_code=='SALE_ALL_POSTED')
    """)


def test_price_increase_does_not_create_a_new_portion_and_new_bait_still_blocks_refill(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=100;sale.sale_cycle.total=100
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false);startqueue()
      fresh(sale,1000);posted(100);tr:SaleQueueTick()
      fresh(sale,1500);assert(not tr:StrategyAction() and sale.sale_state.selected_price==1000)
      assert(sale.sale_cycle.posted==20);tr:SaleQueueTick()
      tr:Observe(sale.item_id,{row(700,1),row(1500,100)},key,true,'SendSearchQuery',
        {result_after_call=true,sale_visit=tr.db.sale_queue.visit})
      assert(not tr:StrategyAction() and sale.wait_code=='SALE_BAIT_WAIT')
      local started=sale.sale_state.bait_wait.started;tr:SaleQueueTick()
      tr:Observe(sale.item_id,{row(700,1),row(1500,100)},key,true,'SendSearchQuery',
        {result_after_call=true,sale_visit=tr.db.sale_queue.visit})
      assert(not tr:StrategyAction() and sale.sale_state.bait_wait.started==started)
      Game.owned={{auctionID=100,itemKey=key,quantity=20,status=1}};tr:OwnChanged()
      tr:SaleQueueTick();fresh(sale,1500)
      assert(tr:StrategyAction() and tr.action.quantity==20 and tr.action.sale_reason=='refill')
    """)


def test_manual_cached_old_visit_empty_and_stale_results_cannot_authorize_round_posts(exchange):
    lua=queued(exchange)
    lua.execute("""
      startqueue();local oldVisit=tr.db.sale_queue.visit
      tr:Observe(sale.item_id,{row(1000,100)},key,true,'manual_completed_search',{result_after_call=true})
      assert(not tr.db.sale_queue.checked and not tr:StrategyAction())
      fresh(sale);assert(tr:StrategyAction());local action=tr.action;tr.action=nil
      tr:SaleQueueAdvance(sale,'fixture');tr:SaleQueueTick()
      assert(not Game.click(function() return tr:Post(action) end))
      local current=goals[2]
      tr:Observe(current.item_id,{},C_AuctionHouse.MakeItemKey(current.item_id),true,'SendSearchQuery',
        {result_after_call=true,sale_visit=oldVisit})
      assert(not tr.db.sale_queue.checked and not tr:StrategyAction())
      fresh(current);assert(tr:StrategyAction());local a=tr.action;tr.action=nil
      Game.advance(3);assert(not Game.click(function() return tr:Post(a) end))
      assert(not Cennik.db.pending)
    """)


def test_missing_market_after_first_post_does_not_reuse_old_sale_price(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=60;sale.sale_cycle.total=60
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false);startqueue()
      fresh(sale);posted(100);tr:SaleQueueTick()
      tr:Observe(sale.item_id,{},key,true,'SendSearchQuery',{result_after_call=true,sale_visit=tr.db.sale_queue.visit})
      assert(not tr:StrategyAction() and sale.wait_code=='SALE_NO_PRICE' and not tr.action)
      assert(sale.posted==20 and sale.sale_check.verified and sale.sale_check.reason=='SALE_NO_PRICE')
    """)


def test_same_card_new_visit_rejects_old_action_even_with_identical_price_and_fresh_book(exchange):
    lua=queued(exchange)
    lua.execute("""
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false);startqueue()
      fresh(sale);assert(tr:StrategyAction());local old=tr.action;tr.action=nil
      tr:SaleQueueAdvance(sale,'fixture');tr:SaleQueueTick();fresh(sale)
      assert(tr.db.sale_queue.visit~=old.sale_visit and tr:SaleFreshCheck(sale,tr.prices[sale.item_id]))
      assert(not Game.click(function() return tr:Post(old) end) and not Cennik.db.pending)
      assert(tr:StrategyAction() and tr.action.sale_visit==tr.db.sale_queue.visit)
    """)


def test_incomplete_search_cannot_skip_price_validation_or_advance_to_next_card(exchange):
    lua=queued(exchange)
    lua.execute("""
      startqueue();tr.ownedAsked=GetTime();Cennik.Sniper.interval=0;Cennik.Sniper.minimumInterval=0
      C_AuctionHouse.SendSearchQuery=function() end
      C_AuctionHouse.RequestMoreCommoditySearchResults=function() end
      Game.commodity[sale.item_id]={{quantity=100,unitPrice=1000,numOwnerItems=0}}
      Game.full=false;tr:SearchTick();local q=tr.search
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',sale.item_id)
      assert(tr.search==q and q.more and not tr.action and not tr.db.sale_queue.checked)
      assert(tr.db.sale_queue.current==sale.id and not tr.db.sale_queue.advance)
      tr:SearchTick();Game.full=true;Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',sale.item_id)
      assert(not tr.search and tr.action and tr.action.strategy_id==sale.id and sale.sale_check.verified)
    """)
