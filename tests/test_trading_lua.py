from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_sniper import found, game


def trading(exchange):
    lua = game(exchange)
    lua.execute("""
      tr=Cennik.Trading;tr:Initialize()
      tr.db.enabled=true;tr.db.auto_confirm=true
      Enum.ItemCommodityStatus={Commodity=1,Item=2};Enum.AuctionStatus={Active=0,Sold=1}
      Game.owned={};Game.bagQuantity=10
      C_AuctionHouse.GetNumOwnedAuctions=function() return #Game.owned end
      C_AuctionHouse.GetOwnedAuctionInfo=function(i) return Game.owned[i] end
      C_AuctionHouse.QueryOwnedAuctions=function() Game.event('OWNED_AUCTIONS_UPDATED') end
      C_AuctionHouse.GetItemCommodityStatus=function() return 1 end
      C_AuctionHouse.CalculateCommodityDeposit=function() return 1 end
      C_Container={GetContainerNumSlots=function(bag) return bag==0 and 1 or 0 end,
        GetContainerItemInfo=function() if (Game.bagQuantity or 0)>0 then return {itemID=Game.bagItem or 2589,stackCount=Game.bagQuantity} end end}
      ItemLocation={CreateFromBagAndSlot=function(_,bag,slot) return {bag=bag,slot=slot} end}
      C_AuctionHouse.PostCommodity=function(location,duration,quantity,price)
        assert(Game.hardware,'post needs input');Game.post={quantity=quantity,price=price};return false
      end
      Cennik.Adapter:Initialize()
      tr:OwnChanged()
      def={kind='trap',item_id=2589,price=10,portion=1,total=100,per_minute=7,keep=1,max_active=10,cooldown=0}
    """)
    return lua


def test_five_traps_start_exact_selected_row_and_run_in_parallel(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr:Show('trap');local p=tr.panel
      local ids={}
      for i=1,5 do
        tr:ChooseMode('trap');p.item:SetText(tostring(2588+i));p.copper:SetText(tostring(i))
        Game.click(function() p.run.scripts.OnClick() end)
        ids[i]=p.goalID
        assert(tr.db.selected_goals.trap==ids[i])
        local active=0;for _,s in pairs(tr.db.strategies) do if s.enabled then active=active+1 end end
        assert(active==i)
      end
      for _,index in ipairs({2,5,1,4}) do
        local row=p.rows[index]
        Game.click(function() row.select.scripts.OnClick() end)
        assert(p.goalID==ids[index] and p.itemID==2588+index)
        if tr:GoalRunning('trap',p.goalID) then Game.click(function() p.run.scripts.OnClick() end) end
        Game.click(function() p.run.scripts.OnClick() end)
        assert(tr.db.selected_goals.trap==ids[index] and tr.db.strategies[ids[index]].enabled)
        local active=0;for _,s in pairs(tr.db.strategies) do if s.enabled then active=active+1 end end
        assert(active==5)
        assert(row.select:GetText():find('›'))
      end
    """)


def test_trap_variants_of_same_item_require_stopping_conflicting_target(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok,first=tr:AddStrategy(def);assert(ok)
      first.bought=7
      tr:Queue({kind='buy',strategy_id=first.id,rule_id=first.id,label='old',lot={quantity=1}})
      local secondDef=Cennik:Clone(def);secondDef.price=11
      assert(not tr:AddStrategy(secondDef))
      tr:StopGoal('trap',first.id)
      local _,second=tr:AddStrategy(secondDef);assert(second and second.id~=first.id)
      assert(not first.enabled and not tr.action)
      assert(not tr:StartGoal('trap',def,first.id))
      tr:StopGoal('trap',second.id)
      assert(tr:StartGoal('trap',def,first.id))
      assert(first.enabled and not second.enabled and first.bought==7)
      tr.db.worker_required=false
      tr.action={kind='buy',strategy_id=second.id,rule_id=second.id,created=GetTime(),
        context=Cennik.AuctionContext:Snapshot(),lot={quantity=1}}
      assert(not Game.click(function() return tr:Execute() end))
      assert(not Cennik.db.pending)
    """)


def test_stop_all_clears_flags_and_new_start_does_not_resume_old_goals(exchange):
    lua = trading(exchange)
    lua.execute("""
      local _,first=tr:AddStrategy(def)
      local nextDef=Cennik:Clone(def);nextDef.item_id=2592
      local _,second=tr:AddStrategy(nextDef)
      assert(tr:SetAutoRule(r.definition.id,true))
      tr:StopAll()
      assert(not tr.db.enabled and not first.enabled and not second.enabled and not r.enabled)
      assert(not next(tr.db.auto_rules) and not tr.db.active_trap)
      assert(tr:StartGoal('trap',nextDef,second.id))
      assert(second.enabled and not first.enabled and not r.enabled)
    """)


def test_saved_parallel_targets_remain_enabled_except_conflicting_same_item(exchange):
    lua = trading(exchange)
    lua.execute("""
      for i=1,5 do local v=Cennik:Clone(def);v.item_id=2588+i;assert(tr:AddStrategy(v)) end
      tr:Initialize()
      assert(not tr.db.active_trap)
      for _,s in pairs(tr.db.strategies) do assert(s.enabled) end
      tr.db.strategies.trade_2.item_id=tr.db.strategies.trade_5.item_id
      tr:Initialize()
      assert(not tr.db.strategies.trade_2.enabled and tr.db.strategies.trade_5.enabled)
      assert(tr.db.strategies.trade_1.enabled and tr.db.strategies.trade_3.enabled)
    """)


def test_delete_goal_buttons_remain_addressed_after_list_shifts(exchange):
    lua = trading(exchange)
    lua.execute("""
      for i=1,5 do local v=Cennik:Clone(def);v.item_id=2588+i;assert(tr:AddStrategy(v)) end
      tr:Show('trap');local p=tr.panel
      local pending={rule_id='trade_5',trade_strategy_id='trade_5',sniper=true,stage='buying'}
      Cennik.db.pending=pending
      Game.click(function() p.rows[2].select.scripts.OnClick() end)
      Game.click(function() p.deleteSelected.scripts.OnClick() end)
      assert(not tr.db.strategies.trade_2 and tr.db.strategies.trade_5.enabled)
      assert(Cennik.db.pending==pending,'deleting an unrelated goal must preserve an in-flight purchase')
      Cennik.db.pending=nil
      assert(p.rows[2].id=='trade_3')
      Game.click(function() p.rows[2].select.scripts.OnClick() end)
      Game.click(function() p.deleteSelected.scripts.OnClick() end)
      assert(not tr.db.strategies.trade_3 and tr.db.strategies.trade_5.enabled)
      tr:ChooseMode('trap','trade_5')
      local row;for _,entry in ipairs(p.rows) do if entry.id=='trade_5' then row=entry end end
      Game.click(function() p.deleteSelected.scripts.OnClick() end)
      assert(not tr.db.strategies.trade_5 and not p.goalID and tr.db.enabled)
      assert(not tr.trapRules.trade_5 and #tr:Goals()==2)
    """)


def test_delete_cannot_erase_pending_purchase_and_sniper_removal_is_published(exchange):
    lua = trading(exchange)
    lua.execute("""
      local _,s=tr:AddStrategy(def)
      assert(not tr:DeleteGoal('snipe',s.id),'a strategy ID is not a sniper target')
      assert(tr.db.strategies[s.id])
      Cennik.db.pending={sniper=true,rule_id=s.id,trade_strategy_id=s.id,stage='unknown'}
      assert(not tr:DeleteGoal('trap',s.id))
      assert(tr.db.strategies[s.id] and Cennik.db.pending.stage=='unknown')
      Cennik.db.pending=nil
      tr:SetAutoRule(r.definition.id,true)
      local id=r.definition.id
      assert(tr:DeleteGoal('snipe',id))
      assert(r.removed and not tr.db.managed_rules[id] and not tr.db.auto_rules[id])
      assert(Cennik.db.sniper.events[#Cennik.db.sniper.events].kind=='rule_remove')
      assert(not tr:StartGoal('snipe',{item_id=2589,price=10,total=30},id))
    """)


def test_cancelled_trap_purchase_records_actual_quote_failure_reason(exchange):
    lua = trading(exchange)
    lua.execute("""
      local _,strategy=tr:AddStrategy(def)
      tr.db.auto_confirm=false;strategy.confirm_immediate=false
      -- Exercise terminal cancellation; quote resizing has separate coverage.
      tr.RetrySmallerQuote=function() return false end
      local function prepare()
        tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
        assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
        assert(Cennik.db.pending.stage=='await_quote')
      end
      prepare();Game.event('COMMODITY_PRICE_UNAVAILABLE')
      assert(not Cennik.db.pending)
      assert(tr.db.history[#tr.db.history].reason=='PRICE_UNAVAILABLE')
      prepare();local quantity=Cennik.db.pending.quantity
      Game.event('COMMODITY_PRICE_UPDATED',11,quantity*11)
      assert(not Cennik.db.pending and tr.db.history[#tr.db.history].reason=='PRICE_ABOVE_LIMIT')
      prepare();tr:Yield('manual test',true)
      assert(not Cennik.db.pending and tr.db.history[#tr.db.history].reason=='MANUAL_PRIORITY')
      assert(strategy.bought==0)
    """)


def test_auto_snipe_starts_only_on_input_and_quote_can_confirm_without_second_click(exchange):
    lua = trading(exchange)
    found(lua)
    lua.execute("""
      assert(tr:SetAutoRule(r.definition.id,true));tr.search=nil;Cennik.Sniper.current=nil
      tr:Tick(.1);assert(tr.action.kind=='buy' and not Cennik.db.pending)
      assert(Game.click(function() return tr:Execute() end))
      assert(Cennik.db.pending.auto_trade and Cennik.db.pending.stage=='await_quote')
      C_AuctionHouse.ConfirmCommoditiesPurchase=function(id,qty)
        Game.autoConfirmed={id=id,qty=qty};table.insert(Game.calls,{kind='confirm'})
      end
      Game.event('COMMODITY_PRICE_UPDATED',10,250)
      assert(Game.autoConfirmed.qty==25 and Cennik.db.pending.stage=='buying')
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(r.bought==25 and not Cennik.db.pending)
    """)


def test_trap_keeps_reserve_and_buys_until_total_without_minute_limit(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.total=12;tr.db.auto_confirm=false
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      assert(not strategy.per_minute and not strategy.window)
      local key=C_AuctionHouse.MakeItemKey(2589)
      for _,quantity in ipairs({5,5,2}) do
        tr:Observe(2589,{{item_id=2589,item_key=key,quantity=6,available_quantity=6,unit_price=10,
          commodity=true,ownership_known=true,owned=false,owner_quantity=0}})
        assert(tr:StrategyAction());assert(tr.action.lot.quantity==quantity)
        Game.click(function() assert(tr:Execute()) end)
        Game.event('COMMODITY_PRICE_UPDATED',10,quantity*10)
        Game.click(function() assert(Cennik.Sniper:ConfirmPurchase()) end)
        Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      end
      assert(strategy.bought==12 and not strategy.enabled and not Cennik.db.pending)
      assert(not tr:StrategyAction(),'finished total must stop purchases')
    """)


def test_trap_posts_own_bait_before_buying_and_uses_one_shared_pending(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok);Game.bagQuantity=10
      tr:Observe(2589,{},C_AuctionHouse.MakeItemKey(2589))
      assert(tr:StrategyAction());assert(tr.action.kind=='post' and tr.action.quantity==1)
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.trading);assert(not tr.action)
      tr:Tick(.1);assert(not tr.action)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',123)
      assert(not Cennik.db.pending and strategy.listings['123'].remaining==1)
      assert(strategy.posted==0,'bait is not counted toward sale quota')
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());assert(tr.action.kind=='buy','a delayed AH price book must not duplicate the bait')
    """)


def test_sale_replenishes_after_confirmed_sale_and_competitor_change(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.kind='sell';def.sell_options={analysis_seconds=0};def.total=3;Game.bagQuantity=10
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local key=C_AuctionHouse.MakeItemKey(2589)
      local function quote(q) tr:Observe(2589,{{item_id=2589,item_key=key,quantity=q,available_quantity=q,unit_price=10,
        commodity=true,ownership_known=true,owned=false,owner_quantity=0}}) end
      quote(100);assert(tr:StrategyAction())
      Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',123)
      assert(strategy.posted==1 and not strategy.needs_post)
      quote(100);assert(not tr:StrategyAction(),'same snapshot is not a new competitor')
      quote(101);assert(tr:StrategyAction(),'new equal-price supply should prepare another portion')
      tr.action=nil;strategy.needs_post=false
      Game.owned={{auctionID=123,itemKey=key,quantity=1,status=1}}
      Game.event('OWNED_AUCTIONS_UPDATED')
      assert(strategy.sold==1 and strategy.needs_post)
      Game.event('OWNED_AUCTIONS_UPDATED');assert(strategy.sold==1,'sale must not double count')
    """)


def test_unknown_post_never_repeats_after_reload_or_close(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.kind='sell';def.sell_options={analysis_seconds=0};Game.bagQuantity=10
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() tr:Execute() end)
      Game.event('AUCTION_HOUSE_CLOSED')
      assert(Cennik.db.pending.stage=='unknown' and tr.db.enabled)
      Cennik:Initialize();assert(Cennik.db.pending.stage=='unknown')
      assert(not tr:Enable(true));assert(tr:Reconcile(false));assert(not Cennik.db.pending)
    """)


def test_trade_ui_uses_existing_cennik_window_system(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr:Show('trap');assert(tr.panel:IsShown());assert(tr.editMode=='trap')
      tr:Show('sell');assert(tr.editMode=='sell')
      assert(not tr:AddStrategy({kind='sell',item_id=2589,price=-1}))
    """)


def test_trap_command_raises_over_sniper_and_fits_resized_game(exchange):
    lua = trading(exchange)
    found(lua)
    lua.execute("""
      local sniper=Cennik.Sniper
      sniper:ShowFindings();assert(sniper.activeWindow==sniper.overlay)
      UIParent=CreateFrame('Frame');UIParent:SetSize(880,460)
      SlashCmdList.CENNIK('trap')
      local panel=tr.panel
      assert(panel:IsShown() and sniper.activeWindow==panel)
      assert(panel:GetFrameStrata()=='DIALOG' or panel:GetFrameStrata()=='FULLSCREEN_DIALOG')
      assert(panel.cennikTradeScale*panel:GetHeight()<=420 and panel.cennikTradeScale*panel:GetWidth()<=848)
      sniper:FocusWindow(sniper.overlay)
      SlashCmdList.CENNIK('trap');assert(sniper.activeWindow==panel,'repeated command must raise again')
      panel.advancedButton.scripts.OnClick()
      assert(panel.details:IsShown() and panel.groups.trap:IsShown() and sniper.activeWindow==panel)
      panel.back.scripts.OnClick()
      assert(not panel.details:IsShown() and panel.editor:IsShown() and sniper.activeWindow==panel)
    """)


def test_trap_reopens_saved_goal_and_resumes_after_manual_pause(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      SlashCmdList.CENNIK('trap')
      local panel=tr.panel
      assert(panel.goalID==strategy.id and panel.quantity:GetText()==100)
      Cennik.Sniper:HoldForManualSearch('Native results','manual')
      Cennik.Sniper.foreignTab=true;tr:RefreshPanel()
      assert(panel.run:GetText()=='Остановить')
      assert(tr:ManualBusy())
      Game.advance(1)
      assert(tr.db.enabled and strategy.enabled and tr.db.sequence==1)
      assert(tr:BackgroundAllowed() and Cennik.Sniper.foreignTab)
      assert(panel:IsShown() and Cennik.Sniper.activeWindow==panel)
    """)


def test_price_increase_cancels_auto_purchase_without_counting_it(exchange):
    lua = trading(exchange)
    found(lua)
    lua.execute("""
      assert(tr:SetAutoRule(r.definition.id,true));r.definition.mode='limit';r.definition.unit_limit_copper=20
      tr:Tick(.1);Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',21,525)
      assert(not Cennik.db.pending and r.bought==0)
      assert(Game.calls[#Game.calls].kind~='confirm')
    """)


def test_own_bait_does_not_reduce_purchase_of_foreign_units(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local key=C_AuctionHouse.MakeItemKey(2589)
      tr:Observe(2589,{{item_id=2589,item_key=key,quantity=1,available_quantity=0,unit_price=10,
        commodity=true,ownership_known=true,owned=true,owner_quantity=1},
        {item_id=2589,item_key=key,quantity=6,available_quantity=6,unit_price=10,
        commodity=true,ownership_known=true,owned=false,owner_quantity=0}})
      assert(tr:StrategyAction());assert(tr.action.lot.quantity==6)
    """)


def test_noncommodity_trap_buys_only_one_auction_and_keeps_reserve(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local key=C_AuctionHouse.MakeItemKey(2589)
      tr:Observe(2589,{{item_id=2589,item_key=key,quantity=1,available_quantity=4,unit_price=10,
        commodity=false,auction_id=123,ownership_known=true,owned=false,owner_quantity=0}})
      assert(tr:StrategyAction());assert(tr.action.lot.quantity==1 and tr.action.lot.auction_id==123)
    """)


def test_rejected_recipe_purchase_refreshes_before_posting_bait(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.item_id=288206;Game.bagItem=288206;local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local key=C_AuctionHouse.MakeItemKey(def.item_id)
      local row={quantity=4,buyoutAmount=10,containsOwnerItem=false,containsAccountItem=false,auctionID=123,itemKey=key}
      Game.items[def.item_id]={row}
      tr:Observe(def.item_id,Cennik.Adapter:Results(def.item_id,key,false),key)
      assert(tr:StrategyAction() and tr.action.kind=='buy')
      row.buyoutAmount=11 -- The selected offer changed before its input arrived.
      Game.click(function() assert(not tr:Execute()) end)
      assert(not Cennik.db.pending and not tr.prices[def.item_id])
      assert(tr.db.history[#tr.db.history].kind=='buy_rejected')
      assert(tr.db.history[#tr.db.history].code=='ITEM_PRICE_CHANGED')
      local request=tr.db.request
      for i=1,20 do assert(not tr:StrategyAction()) end
      assert(tr.db.request==request,'a rejected snapshot must not produce more input tickets')
      C_Container.GetContainerItemInfo=function() return {itemID=def.item_id,stackCount=1} end
      C_AuctionHouse.GetItemCommodityStatus=function() return 2 end
      C_AuctionHouse.CalculateItemDeposit=function() return 1 end
      C_AuctionHouse.PostItem=function(location,duration,quantity,bid,buyout)
        assert(Game.hardware and duration==1 and quantity==1 and bid==nil and buyout==10)
        Game.recipePosted=true
      end
      Game.items[def.item_id]={};tr:Observe(def.item_id,{},key)
      assert(tr:StrategyAction() and tr.action.kind=='post' and not tr.action.commodity)
      Game.click(function() assert(tr:Execute()) end)
      assert(Game.recipePosted and Cennik.db.pending.stage=='posting')
      tr:Tick(.1);assert(not tr.action,'sent posting must remain protected by the shared pending state')
    """)


def test_recipe_refresh_replaces_cached_reserve_and_then_posts_below_market(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.item_id=288206;Game.bagItem=288206;def.price=139800
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local key=C_AuctionHouse.MakeItemKey(def.item_id)
      local function row(id,price,quantity) return {quantity=quantity,buyoutAmount=price,auctionID=id,itemKey=key,
        containsOwnerItem=false,containsAccountItem=false} end
      Game.items[def.item_id]={row(123,130000,1)} -- Last old reserve, not current market supply.
      C_AuctionHouse.HasSearchResults=function() return true end
      C_AuctionHouse.GetItemKeyInfo=function() return {isCommodity=false} end
      C_AuctionHouse.SendSearchQuery=function(k)
        assert(Cennik.Adapter:KeyEqual(k,key));Game.refreshed=(Game.refreshed or 0)+1
        Game.items[def.item_id]=Game.freshItems
      end
      Cennik.Adapter:Initialize()
      tr.ownedAsked=GetTime();Cennik.Sniper.interval=0;Cennik.Sniper.minimumInterval=0
      tr:Observe(def.item_id,Cennik.Adapter:Results(def.item_id,key,false),key)
      assert(not tr:StrategyAction() and strategy.last_market.foreign==1)
      Game.freshItems={row(124,130000,1),row(125,130000,1),row(126,139900,1)}
      tr:SearchTick();assert(tr.search and tr.search.api=='SendSearchQuery' and Game.refreshed==1)
      assert(not tr.action,'wait for the response before using the refreshed book')
      Game.event('ITEM_SEARCH_RESULTS_UPDATED',key)
      assert(tr.action and tr.action.kind=='buy' and tr.action.lot.auction_id==124)
      assert(strategy.last_market.foreign==2 and strategy.last_market.reserve==1)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('AUCTION_HOUSE_PURCHASE_COMPLETED',124)
      assert(strategy.bought==1 and not Cennik.db.pending)
      Game.freshItems={row(126,139900,1),row(127,140000,1),row(128,149900,2)}
      C_Container.GetContainerItemInfo=function() return {itemID=def.item_id,stackCount=13} end
      C_AuctionHouse.GetItemCommodityStatus=function() return Enum.ItemCommodityStatus.Item end
      C_AuctionHouse.CalculateItemDeposit=function() return 1 end
      C_AuctionHouse.PostItem=function(location,duration,quantity,bid,buyout)
        assert(Game.hardware and quantity==1 and buyout==139800);Game.recipePosted=true
      end
      tr:SearchTick();assert(Game.refreshed==2 and not tr.action)
      Game.event('ITEM_SEARCH_RESULTS_UPDATED',key)
      assert(tr.action and tr.action.kind=='post' and tr.action.price==139800)
      assert(strategy.last_market.minimum==139900 and strategy.last_market.foreign==0)
      Game.click(function() assert(tr:Execute()) end)
      assert(Game.recipePosted and Cennik.db.pending.stage=='posting')
    """)


def test_cached_commodity_search_refreshes_by_item_id_and_respects_throttle(exchange):
    lua = trading(exchange)
    lua.execute("""
      local _,s=tr:AddStrategy(def)
      C_AuctionHouse.HasSearchResults=function() return true end
      C_AuctionHouse.GetItemKeyInfo=function() return {isCommodity=true} end
      C_AuctionHouse.SendSearchQuery=function(key)
        assert(key.itemID==2589);Game.commodityRefreshed=true
      end
      tr.ownedAsked=GetTime();Cennik.Sniper.interval=0;Cennik.Sniper.minimumInterval=0
      Game.throttled=true;tr:SearchTick();assert(not Game.commodityRefreshed and not tr.search)
      Game.throttled=false;tr:SearchTick()
      assert(Game.commodityRefreshed and tr.search.api=='SendSearchQuery' and not tr.action)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action and tr.action.kind=='buy')
    """)


def test_manual_item_refresh_has_priority_until_its_results_arrive(exchange):
    lua = trading(exchange)
    lua.execute("""
      local _,s=tr:AddStrategy(def)
      C_AuctionHouse.RefreshItemSearchResults=function() end
      Cennik.Adapter:Initialize()
      local key=C_AuctionHouse.MakeItemKey(2589)
      C_AuctionHouse.RefreshItemSearchResults(key)
      assert(tr.manual and tr.manual.kind=='search' and tr:ManualBusy())
      Game.advance(1);assert(tr:ManualBusy(),'manual refresh is still waiting for its response')
      Game.event('ITEM_SEARCH_RESULTS_UPDATED',key)
      Game.advance(.11);assert(not tr:ManualBusy(),'automation resumes without another button')
    """)


def test_post_warning_and_expiration_do_not_count_as_sales(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.kind='sell';def.sell_options={analysis_seconds=0};def.total=1;Game.bagQuantity=10
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      Game.event('AUCTION_HOUSE_POST_WARNING');tr:Tick(.1)
      assert(tr.action.kind=='post_confirm')
      C_AuctionHouse.ConfirmPostCommodity=function() assert(Game.hardware);Game.postConfirmed=true end
      Game.click(function() assert(tr:Execute()) end)
      assert(Game.postConfirmed)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',123)
      assert(tr:Committed(strategy)==1)
      Game.event('AUCTION_HOUSE_AUCTIONS_EXPIRED',123)
      Game.event('AUCTION_HOUSE_AUCTIONS_EXPIRED',123)
      assert(strategy.sold==0 and tr:Committed(strategy)==0 and strategy.needs_post)
    """)


def test_stale_action_retains_goal_and_foreign_search_does_not_lock_pending_post(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr:Queue({kind='buy',label='fixture'});Game.advance(4)
      assert(not tr:Request() and tr.db.enabled)
      tr.db.enabled=true;def.kind='sell';def.sell_options={analysis_seconds=0};Game.bagQuantity=10
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(2592),{},true)
      assert(Cennik.db.pending.stage=='posting' and not Cennik.db.pending.external_conflict)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',123)
      assert(not Cennik.db.pending and strategy.posted==1)
    """)


def test_trading_profiles_do_not_follow_another_market(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr:SetAutoRule(r.definition.id,true)
      Cennik.db.current_market='forever.pvp.horde.us'
      assert(not tr:Active())
      tr:Initialize();assert(not tr.db.enabled and not next(tr.db.auto_rules))
    """)


def test_each_trap_purchase_has_a_distinct_accounting_identity(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.per_minute=100
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local key=C_AuctionHouse.MakeItemKey(2589)
      C_AuctionHouse.ConfirmCommoditiesPurchase=function() end
      local ids={}
      for i=1,2 do
        tr:Observe(2589,{{item_id=2589,item_key=key,quantity=6,available_quantity=6,unit_price=10,
          commodity=true,ownership_known=true,owned=false,owner_quantity=0}})
        assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
        ids[i]=Cennik.db.pending.attempt_id
        Game.event('COMMODITY_PRICE_UPDATED',10,50)
        Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      end
      assert(ids[1]~=ids[2] and strategy.bought==10)
    """)


def test_addon_paints_trade_request_with_identity_and_checksum(exchange):
    from PIL import Image, ImageDraw

    from cennik.worker.automation import decode_signal

    lua = trading(exchange)
    lua.execute("""
      SetBindingClick=function() return true end;GetBindingAction=function() return '' end
      CennikImport.automation={enabled=true,any_character=true,client_id='fixture',token='123456abcdef',
        auto_trade=true,trade_key='F7',auto_scan=false}
      Cennik.Automation:Initialize();Game.advance(4)
      tr:Queue({kind='buy',label='fixture request'})
      Cennik.Automation:Tick(1)
      assert(Cennik.Automation.code==8)
    """)
    image = Image.new("RGB", (320, 100), "black")
    draw = ImageDraw.Draw(image)
    for i in range(1, 14):
        color = lua.eval(f"Cennik.Automation.cells[{i}].color")
        draw.rectangle((12+(i-1)*10, 12, 21+(i-1)*10, 21),
                       fill=tuple(round(color[j]*255) for j in (1, 2, 3)))
    value = decode_signal(image, "123456abcdef")[0]
    assert value.code == 8 and value.request == lua.eval("tr.action.nonce")
    assert value.character == lua.eval("Cennik.Automation.characterKey")


def test_simple_start_waits_for_worker_then_runs_without_extra_target_switch(exchange):
    lua = trading(exchange)
    lua.execute("""
      SetOverrideBindingClick=function() Game.bound=true end
      ClearOverrideBindings=function() Game.released=true end
      CennikImport.automation={enabled=true,any_character=true,client_id='fixture',token='123456abcdef',
        auto_trade=true,trade_key='F7',trade_protocol=2,auto_scan=false}
      Cennik.Automation:Initialize();Game.advance(4)
      assert(tr:StartGoal('snipe',{item_id=2589,price=10,total=25},r.definition.id))
      assert(tr.db.auto_rules[r.definition.id] and tr.db.enabled)
      assert(not tr:Active() and not tr.action,'no buy before Worker readiness')
      Cennik.Automation:Tick(1)
      assert(Cennik.Automation.code==9 and tr.control)
      Game.advance(4);tr:Tick(.1)
      assert(tr.db.enabled,'registration is not a three-second purchase timeout')
      local nonce=tr.control.nonce
      Game.advance(180)
      assert(tr:ControlRequest().nonce==nonce and tr.db.enabled,'slow upload must not disable trading')
      local available,reason,code=Cennik.MarketCollector:Available(false)
      assert(code~='TRADING_PRIORITY','Worker readiness must not block scanning')
      Game.click(function() assert(tr:Execute()) end)
      assert(tr.workerReady and tr:Active())
      Game.released=false
      tr:OnEvent('AUCTION_HOUSE_CLOSED')
      assert(Game.released and not tr.inputBound and not tr.workerReady)
      Game.bound=false
      tr:OnEvent('AUCTION_HOUSE_SHOW')
      assert(Game.bound and tr.inputBound and not tr.workerReady)
      tr:StopGoal('snipe',r.definition.id)
      assert(not tr.db.enabled and not r.enabled and Game.released)
    """)


def test_disabled_worker_permission_is_visible_and_never_queues_purchase(exchange):
    lua = trading(exchange)
    lua.execute("""
      SetBindingClick=function() return true end
      CennikImport.automation={enabled=true,any_character=true,client_id='fixture',token='123456abcdef',
        auto_trade=false,trade_key='F7',trade_protocol=2,auto_scan=false}
      Cennik.Automation:Initialize();Game.advance(4)
      assert(tr:StartGoal('snipe',{item_id=2589,price=10,total=25},r.definition.id))
      assert(not tr:Active() and not tr:ControlRequest())
      assert(tr:Status():find('Подключить торговлю'))
      Game.advance(10);tr:Tick(.1);assert(tr.db.enabled and not tr.action)
    """)


def test_simple_form_starts_trap_and_hides_unrelated_fields(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr:Show('trap');local p=tr.panel
      assert(p.unlimited:GetChecked() and not p.quantity:IsShown())
      p.unlimited:SetChecked(false);p.unlimited.scripts.OnClick();tr:RefreshPanel()
      assert(p.quantity:IsShown() and p.keep:IsShown() and not p.total:IsShown())
      p.item:SetText('2589');p.copper:SetText('10');p.quantity:SetText('1000');p.keep:SetText('3')
      Game.click(function() p.run.scripts.OnClick() end)
      assert(p.goalID and tr.db.strategies[p.goalID].enabled and tr.db.enabled)
      assert(p.run:GetText()=='Остановить')
      assert(tr.db.strategies[p.goalID].total==1000 and tr.db.strategies[p.goalID].keep==3)
      assert(not tr.db.strategies[p.goalID].per_minute)
      Game.click(function() p.run.scripts.OnClick() end)
      assert(not tr.db.enabled and p.run:GetText()=='Запустить')
      tr:ChooseMode('sell')
      assert(p.total:IsShown() and p.portion:IsShown() and not p.keep:IsShown() and not p.quantity:IsShown())
    """)


def test_trade_start_clears_text_focus_and_does_not_prohibit_background_scan(exchange):
    lua = trading(exchange)
    lua.execute("""
      Game.focus=true
      GetCurrentKeyBoardFocus=function() if Game.focus then return {ClearFocus=function() Game.focus=false end} end end
      assert(tr:StartGoal('snipe',{item_id=2589,price=10,total=25},r.definition.id))
      assert(not Game.focus)
      local ok,reason,code=Cennik.MarketCollector:Available(false)
      assert(code~='TRADING_PRIORITY')
    """)


def test_bait_posts_only_after_empty_price_check_and_ignores_other_price_volume(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.keep=3;Game.bagQuantity=10
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      Game.owned={{auctionID=999,itemKey=C_AuctionHouse.MakeItemKey(2589),quantity=500,buyoutAmount=20,status=0}}
      tr:OwnChanged();assert(not tr.prices[2589])
      assert(not tr:StrategyAction(),'must inspect existing bait before posting')
      tr:Observe(2589,{},C_AuctionHouse.MakeItemKey(2589))
      assert(tr:StrategyAction() and tr.action.kind=='post' and tr.action.quantity==3)
      Game.click(function() assert(tr:Execute()) end)
      assert(Game.post.quantity==3 and Game.post.price==10 and Cennik.db.pending)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',123)
      tr.action=nil
      assert(not tr:StrategyAction(),'known bait must not be posted twice')
      assert(tr:BaitQuantity(strategy)==3)
    """)


def test_missing_bait_and_deposit_reasons_are_visible_and_recorded(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok);Game.bagQuantity=0;tr.db.worker_required=false
      tr:Observe(2589,{},C_AuctionHouse.MakeItemKey(2589))
      assert(not tr:StrategyAction());assert(strategy.wait_code=='NO_BAIT' and strategy.resource_pause=='NO_BAIT')
      assert(tr:Status()==strategy.wait_reason)
      local n=#tr.db.history;tr:StrategyAction();assert(#tr.db.history==n,'wait logging must not flood')
      Game.bagQuantity=10;Game.event('BAG_UPDATE_DELAYED');tr:Observe(2589,{},C_AuctionHouse.MakeItemKey(2589));assert(tr:StrategyAction())
      C_AuctionHouse.CalculateCommodityDeposit=function() return nil end
      Game.click(function() assert(not tr:Execute()) end)
      assert(strategy.wait_code=='DEPOSIT_PENDING' and not Cennik.db.pending)
      assert(tr:Status()==strategy.wait_reason)
    """)


def test_fast_trap_uses_server_ready_and_queues_buy_on_result_event(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local sniper=Cennik.Sniper
      sniper.minimumInterval=.65;sniper.interval=.65;sniper.lastSend=GetTime()
      tr.ownedAsked=GetTime()
      assert(sniper:CanSend(true),'no fixed interval while server is ready')
      Game.throttled=true;tr:Tick(.05);assert(not tr.search and not tr.action)
      Game.throttled=false;tr:Tick(.05)
      assert(tr.search and tr.search.kind=='detail')
      Game.commodity[2589]={{quantity=501,unitPrice=10,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==100)
      tr.action=nil;tr.prices={}
      sniper:Tick(.1);assert(not sniper.current,'ordinary sniper must not take the strategy queue')
      tr:Tick(.05);assert(tr.search,'next query must not wait 1.3 seconds')
      tr.search=nil;sniper.interval=1.3;sniper.lastSend=GetTime()
      assert(not sniper:CanSend(true),'server backoff is retained')
      Game.advance(1.31);assert(sniper:CanSend(true))
    """)


def test_old_trap_migration_preserves_progress_and_drops_minute_cap(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      strategy.bought=40;strategy.per_minute=1;strategy.window={{at=Cennik:Now(),quantity=1}}
      local id=strategy.id
      tr:Initialize()
      strategy=tr.db.strategies[id]
      assert(strategy.bought==40 and strategy.total==100 and strategy.keep==1)
      assert(not strategy.per_minute and not strategy.window)
      assert(tr:PurchaseRule(id).bought==40)
    """)


def test_existing_foreign_bait_prevents_posting_even_with_stock_in_bags(exchange):
    lua = trading(exchange)
    lua.execute("""
      Game.bagQuantity=10
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      local key=C_AuctionHouse.MakeItemKey(2589)
      for _,price in ipairs({10,9}) do
        tr.action=nil
        tr:Observe(2589,{{item_id=2589,item_key=key,quantity=6,available_quantity=6,unit_price=price,
          commodity=true,ownership_known=true,owned=false,owner_quantity=0}})
        assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==5)
      end
      assert(not Game.post,'existing bait must not trigger an own listing')
      tr.action=nil;tr:Observe(2589,{},key)
      assert(tr:StrategyAction() and tr.action.kind=='post')
      tr:Observe(2589,{{item_id=2589,item_key=key,quantity=1,available_quantity=1,unit_price=10,
        commodity=true,ownership_known=true,owned=false,owner_quantity=0}})
      Game.click(function() assert(not tr:Execute()) end)
      assert(not Game.post and not Cennik.db.pending,'new bait arriving before input cancels our prepared post')
    """)


def test_user_search_yields_prepared_action_and_resumes_without_switching_tabs(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction() and tr.action.kind=='buy')
      Cennik.UI.Show=function() error('automation must not open or select its own tab') end
      Cennik.Sniper.foreignTab=true
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(2592),{},true)
      assert(not tr.action and tr.db.enabled and tr.manual.item==2592)
      Game.advance(2);tr:Tick(.1)
      assert(not tr.action and not tr.search and not Cennik.Sniper:CanSend(true))
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589);assert(tr.manual)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2592);Game.advance(1)
      tr:Tick(.1);tr:Tick(.1)
      assert(tr.search and tr.search.kind=='detail')
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action and tr.action.kind=='buy' and tr.db.enabled)
      assert(Cennik.Sniper.foreignTab,'native tab must remain selected')
    """)


def test_manual_purchase_replaces_unconfirmed_auto_quote_without_cancelling_user_quote(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr.db.auto_confirm=false
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='await_quote')
      local cancelled=0
      C_AuctionHouse.CancelCommoditiesPurchase=function() cancelled=cancelled+1 end
      Game.click(function() C_AuctionHouse.StartCommoditiesPurchase(2592,2) end)
      assert(not Cennik.db.pending and tr.manual.kind=='quote' and cancelled==0)
      Game.event('COMMODITY_PRICE_UPDATED',10,20);Game.advance(2);tr:Tick(.1)
      assert(tr.manual and not tr.action and strategy.bought==0)
      Game.click(function() C_AuctionHouse.ConfirmCommoditiesPurchase(2592,2) end)
      assert(tr.manualFinancial.kind=='buy')
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2592);Game.advance(1)
      assert(not tr.manual and not tr.manualFinancial and tr.db.enabled and strategy.bought==0)
      tr:Tick(.1);tr:Tick(.1);assert(tr.search,'automation resumes after the user purchase')
    """)


def test_starting_automation_does_not_take_over_an_existing_user_quote(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Enable(false)
      Game.click(function() C_AuctionHouse.StartCommoditiesPurchase(2592,1) end)
      assert(tr.manual and tr.manual.kind=='quote')
      Cennik.UI.Show=function() error('must not change the user tab') end
      assert(tr:Enable(true));Game.advance(4);tr:Tick(.1)
      assert(tr.manual and not tr.action and not tr.search)
      Game.click(function() C_AuctionHouse.CancelCommoditiesPurchase() end)
      Game.advance(1);assert(not tr:ManualBusy() and tr.db.enabled)
    """)


def test_user_search_and_quote_cancel_do_not_lose_pending_manual_purchase(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      Game.click(function() C_AuctionHouse.StartCommoditiesPurchase(2592,1) end)
      Game.click(function() C_AuctionHouse.ConfirmCommoditiesPurchase(2592,1) end)
      Game.click(function() C_AuctionHouse.CancelCommoditiesPurchase() end)
      assert(tr.manualFinancial and tr.manualFinancial.kind=='buy')
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(2593),{},true)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2593);Game.advance(2)
      assert(not tr.manual and tr.manualFinancial and tr:ManualBusy())
      tr:Tick(.1);assert(not tr.search and not tr.action)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2592);Game.advance(1)
      assert(not tr:ManualBusy() and tr.db.enabled and strategy.bought==0)
    """)


def test_user_browsing_does_not_make_sent_auto_purchase_unknown(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr.db.auto_confirm=false
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      local quantity=Cennik.db.pending.quantity
      Game.event('COMMODITY_PRICE_UPDATED',10,quantity*10)
      Game.click(function() assert(Cennik.Sniper:ConfirmPurchase()) end)
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(2592),{},true)
      assert(Cennik.db.pending.stage=='buying' and not Cennik.db.pending.external_conflict)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(not Cennik.db.pending and strategy.bought==quantity and tr.manual)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2592)
      assert(not tr.manual and tr.db.enabled)
    """)


def test_native_mouse_click_cancels_only_unconfirmed_auto_quote_before_user_action(exchange):
    lua = trading(exchange)
    found(lua)
    lua.execute("""
      tr.db.auto_confirm=false
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      local button=CreateFrame('Button',nil,AuctionHouseFrame)
      Game.mouseFoci={button};Game.event('GLOBAL_MOUSE_DOWN','LeftButton')
      assert(not Cennik.db.pending and tr.db.enabled and strategy.bought==0)
      assert(Cennik.Sniper.activeWindow==AuctionHouseFrame and tr:ManualBusy())
      Game.click(function() C_AuctionHouse.StartCommoditiesPurchase(2592,1) end)
      assert(tr.manual.item==2592 and tr.manual.kind=='quote')
    """)


def test_manual_post_finishes_before_automation_resumes_and_is_not_credited_to_strategy(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      Game.click(function() C_AuctionHouse.PostCommodity({},1,2,20) end)
      assert(tr.manualFinancial.kind=='post' and not Cennik.db.pending)
      Game.advance(2);tr:Tick(.1);assert(not tr.action and not tr.search)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',999);Game.advance(1)
      assert(not tr.manualFinancial and strategy.posted==0 and tr.db.enabled)
      tr:Tick(.1);tr:Tick(.1);assert(tr.search)
    """)


def test_manual_multisell_waits_for_whole_batch_and_warning_can_be_cancelled(exchange):
    lua = trading(exchange)
    lua.execute("""
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      C_AuctionHouse.PostItem=function() assert(Game.hardware) end
      C_AuctionHouse.CancelSell=function() end
      Cennik.Adapter:Initialize()
      Game.click(function() C_AuctionHouse.PostItem({},1,3,nil,20) end)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',1)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',2)
      assert(tr.manualFinancial and tr.manualFinancial.remaining==1)
      Game.event('AUCTION_MULTISELL_UPDATE',3,3);Game.advance(1)
      assert(not tr.manualFinancial and tr.db.enabled)
      Game.click(function() C_AuctionHouse.PostCommodity({},1,1,20) end)
      Game.event('AUCTION_HOUSE_POST_WARNING')
      assert(tr.manualFinancial.kind=='post_warning')
      Game.click(function() C_AuctionHouse.CancelSell() end);Game.advance(1)
      assert(not tr.manualFinancial and tr.db.enabled and strategy.posted==0)
    """)


def test_cancelling_sell_clears_abandoned_price_search_and_resumes_trading(exchange):
    lua = trading(exchange)
    lua.execute("""
      local _,strategy=tr:AddStrategy(def)
      C_AuctionHouse.CancelSell=function() end
      Cennik.Adapter:Initialize()
      local key=C_AuctionHouse.MakeItemKey(2592)
      C_AuctionHouse.SendSearchQuery(key,{},true)
      Game.full=false;C_AuctionHouse.RequestMoreItemSearchResults(key)
      assert(tr.manual and tr.manual.kind=='search' and tr:ManualBusy())
      Game.click(function() C_AuctionHouse.CancelSell() end)
      Game.advance(1)
      assert(not tr.manual and not tr:ManualBusy() and tr.db.enabled)
      Game.full=true;tr:Tick(.1);tr:Tick(.1)
      assert(tr.search,'no reload or resume button is needed after cancelling the sell form')
    """)


def test_auction_close_clears_manual_search_but_preserves_sent_financial_operations(exchange):
    lua = trading(exchange)
    lua.execute("""
      local _,strategy=tr:AddStrategy(def)
      C_AuctionHouse.CancelSell=function() end
      Cennik.Adapter:Initialize()
      Game.click(function() C_AuctionHouse.PostCommodity({},1,1,20) end)
      local pendingPost=tr.manualFinancial
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(2592),{},true)
      Game.click(function() C_AuctionHouse.CancelSell() end)
      assert(not tr.manual and tr.manualFinancial==pendingPost,'CancelSell cannot erase a submitted post')
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(2592),{},true)
      Game.event('AUCTION_HOUSE_CLOSED')
      assert(not tr.manual and tr.manualFinancial==pendingPost,'closing AH only abandons the read-only search')
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',999)
      Game.advance(1);assert(not tr:ManualBusy() and strategy.posted==0)
      Game.click(function() C_AuctionHouse.StartCommoditiesPurchase(2592,1) end)
      Game.click(function() C_AuctionHouse.ConfirmCommoditiesPurchase(2592,1) end)
      local pendingBuy=tr.manualFinancial
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(2592),{},true)
      Game.click(function() C_AuctionHouse.CancelSell() end)
      Game.event('AUCTION_HOUSE_CLOSED')
      assert(not tr.manual and tr.manualFinancial==pendingBuy,'submitted purchases retain their confirmation wait')
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2592)
      Game.advance(1);assert(not tr:ManualBusy() and tr.db.enabled)
    """)


def test_actual_overlapping_purchase_is_archived_and_continues_without_manual_confirmation(exchange):
    lua = trading(exchange)
    lua.execute("""
      tr.db.auto_confirm=false
      local ok;ok,strategy=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true))
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',10,Cennik.db.pending.quantity*10)
      Game.click(function() assert(Cennik.Sniper:ConfirmPurchase()) end)
      Game.click(function() C_AuctionHouse.ConfirmCommoditiesPurchase(2589,1) end)
      assert(not Cennik.db.pending and tr.db.enabled)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(not Cennik.db.pending and strategy.bought==0)
      assert(#Cennik.db.sniper.unconfirmed_purchases==1)
    """)


def test_stale_prepared_action_does_not_enable_scan_or_autoreload(exchange):
    lua = trading(exchange)
    lua.execute("""
      SetBindingClick=function() return true end
      CennikImport.automation={enabled=true,any_character=true,client_id='fixture',token='123456abcdef',auto_trade=true,trade_key='F7',trade_protocol=2}
      Cennik.Automation:Initialize();Game.advance(4)
      local a=Cennik.Automation
      Cennik.db.collector.last_scan={full=true,scan_id='new',saved=false}
      tr:Queue({kind='buy',label='fixture'});Game.advance(4)
      tr:Request()
      assert(tr.db.enabled and not a:SaveDue())
      local ok,reason,code=Cennik.MarketCollector:Available(false)
      assert(code~='TRADING_PRIORITY')
      tr:Enable(false);assert(a:SaveDue(),'saving may resume after explicit stop')
    """)
