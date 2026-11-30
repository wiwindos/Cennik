from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_smart_trap import smart
from test_trading_lua import trading
from test_trap_rotation import rotation


def editing(lua):
    lua.execute("""
      function edit(box,text)
        box:SetText(text)
        local change=box:GetScript('OnTextChanged');if change then change(box,true) end
      end
    """)
    return lua


def test_save_new_card_without_starting_and_keep_unfocused_edits_after_reload(exchange):
    lua = editing(trading(exchange))
    lua.execute('''
      tr:StopAll();tr:Show('trap');local p=tr.panel
      p.item:SetText('2589');p.smart:SetChecked(true)
      Game.click(function() p.save.scripts.OnClick() end)
      local id=p.goalID;local goal=tr.db.strategies[id]
      assert(goal and not goal.enabled and not tr.db.enabled and not tr.action)
      assert(goal.smart_options.discount==18 and goal.batch_selected)
      edit(p.smartInputs.discount,'24')
      p.smartInputs.discount.scripts.OnEditFocusLost()
      assert(goal.smart_options.discount==24 and not goal.pending_settings)
      edit(p.smartInputs.fast_count,'7')
      assert(tr.db.card_drafts[id].smart_options.fast_count=='7')
      tr:Initialize();tr.panel=nil;tr:Show('trap');p=tr.panel
      assert(tonumber(p.smartInputs.fast_count:GetText())==7 and not tr.db.enabled)
      Game.click(function() p.startAll.scripts.OnClick() end)
      assert(tr.db.rotation.running and goal.smart_options.fast_count==7)
    ''')


def test_done_and_switching_cards_save_without_solo_start_or_counter_reset(exchange):
    lua = editing(rotation(exchange))
    lua.execute('''
      startcircle();fresh(goals[1],1000)
      tr:Show('trap');tr:ChooseMode('trap',goals[2].id)
      local p=tr.panel;local current=tr.db.rotation.current
      edit(p.smartInputs.discount,'30');edit(p.smartInputs.fast_count,'5')
      Game.click(function() tr.smartDone.scripts.OnClick() end)
      assert(goals[2].smart_options.discount==30 and goals[2].smart_options.fast_count==5)
      assert(tr.db.rotation.current==current and tr.db.rotation.running)
      edit(p.quantity,'1234');tr:ChooseMode('trap',goals[1].id)
      assert(goals[2].total==1234)
      edit(p.smartInputs.discount,'25')
      Game.click(function() p.save.scripts.OnClick() end)
      assert(goals[1].pending_settings.smart_options.discount==25)
      assert(goals[1].price==900 and tr.db.rotation.current==current)
      tr:SmartPause(goals[1],'fixture');tr:RotationTick()
      fresh(goals[2],1000);tr:SmartPause(goals[2],'fixture');tr:RotationTick()
      fresh(goals[3],1000);tr:SmartPause(goals[3],'fixture');tr:RotationTick()
      fresh(goals[1],1000)
      assert(goals[1].price==750 and not goals[1].pending_settings)
    ''')


def test_start_all_flushes_checked_drafts_and_rejects_invalid_card_settings(exchange):
    lua = editing(rotation(exchange))
    lua.execute('''
      tr:Show('trap');tr:ChooseMode('trap',goals[2].id)
      local p=tr.panel
      edit(p.smartInputs.fast_count,'abc')
      Game.click(function() tr.smartDone.scripts.OnClick() end);assert(p.formError)
      local ok=tr:StartAllTraps()
      assert(not ok and not tr.db.rotation.running and goals[2].smart_options.fast_count==3)
      edit(p.smartInputs.fast_count,'5');edit(p.smartInputs.discount,'30')
      Game.click(function() tr.smartDone.scripts.OnClick() end);assert(not p.formError)
      assert(tr:StartAllTraps())
      assert(goals[2].smart_options.fast_count==5 and goals[2].smart_options.discount==30)
      assert(not tr.db.card_drafts[goals[2].id] and tr.db.rotation.current==goals[1].id)
    ''')


def test_saved_settings_do_not_mutate_a_purchase_already_sent(exchange):
    lua = smart(exchange)
    lua.execute('''
      local old=s.price
      local pending={auto_trade=true,trade_strategy_id=s.id,stage='buying'}
      Cennik.db.pending=pending
      local edit=Cennik:Clone(def);edit.smart_options.discount=18;edit.total=2000
      assert(tr:SaveStrategy(edit,s.id))
      assert(Cennik.db.pending==pending and s.total==1000 and s.price==old and s.pending_settings)
      Cennik.db.pending=nil;tr:ApplySavedSettings()
      assert(s.total==2000 and s.price==old and s.smart_state.reprice)
      tr:Observe(2589,book(1000,20));assert(s.price==820)
    ''')


def test_five_posts_across_ladder_prices_and_long_delays_block_sixth(exchange):
    lua = editing(rotation(exchange))
    lua.execute('''
      local a=goals[1];a.smart_options.discount=30;a.smart_options.fast_count=5
      startcircle();Game.bagQuantity=100
      local rows={{item_id=a.item_id,item_key=C_AuctionHouse.MakeItemKey(a.item_id),quantity=20,
        available_quantity=20,unit_price=1819,commodity=true,ownership_known=true,owned=false,owner_quantity=0}}
      for i,expected in ipairs({1729,1643,1561,1274,1274}) do
        Game.advance(13);tr:Observe(a.item_id,rows)
        assert(tr:StrategyAction() and tr.action.price==expected)
        Game.click(function() assert(tr:Execute()) end)
        tr:PostCreated(950+i);tr.urgentSearch=nil
        if i<=3 then
          local own=Cennik:Clone(rows[1]);own.unit_price=expected;own.quantity=0;own.available_quantity=0;own.owned=true;own.owner_quantity=1
          rows[#rows+1]=own
        end
      end
      Game.advance(13);tr:Observe(a.item_id,rows)
      assert(not tr:StrategyAction() and not tr.action)
      assert(a.smart_state.series_posts==5 and a.smart_state.fast_count==0 and a.smart_state.rapid_posts==1)
      assert(tr.db.rotation.advance and tr:StatsTotals('session',a.id).bait_posts==5)
      tr:RotationTick();assert(tr.db.rotation.current==goals[2].id)
    ''')


def test_editing_price_preserves_series_but_explicit_reset_clears_it(exchange):
    lua = smart(exchange)
    lua.execute('''
      s.smart_options.fast_count=5
      for i=1,4 do post(100+i);Game.advance(13) end
      local edit=Cennik:Clone(def);edit.smart_options.discount=18;edit.smart_options.fast_count=5
      assert(tr:SaveStrategy(edit,s.id))
      tr:Observe(2589,book(1000,20))
      assert(s.price==820 and s.smart_state.series_posts==4)
      assert(tr:ResetGoalCounters('trap',s.id) and not s.smart_state and not s.enabled)
      assert(tr:StartGoal('trap',edit,s.id));tr:Observe(2589,book(1000,20))
      post(105);Game.advance(13)
      assert(tr:SmartPostingAllowed(s) and s.smart_state.series_posts==1)
    ''')


def test_late_sale_notifications_after_productive_buy_do_not_shorten_a_new_series(exchange):
    lua = smart(exchange)
    lua.execute('''
      s.smart_options.fast_count=5
      for i=1,3 do post(200+i) end
      tr:PurchaseFinished({auto_trade=true,trade_strategy_id=s.id,item_id=s.item_id,quantity=10,cost=9000},'bought')
      assert(s.smart_state.series_posts==0)
      for i=1,3 do Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:2589',200+i) end
      post(204);post(205)
      assert(s.smart_state.series_posts==2 and tr:SmartPostingAllowed(s) and not s.smart_state.pause_until)
    ''')


def test_named_drafts_without_item_ids_start_round_for_thorium_and_iron(exchange):
    lua = editing(rotation(exchange))
    lua.execute('''
      for i,entry in ipairs({{10620,'Thorium Ore'},{2772,'Iron Ore'}}) do
        local goal=goals[i];goal.item_id=entry[1]
        tr.db.card_drafts[goal.id]={kind='trap',item_id=false,smart=true,
          fields={item=entry[2],gold='0',silver='14',copper='17',quantity='1000',total='1000',
            portion='1',keep='1',max_active='20',cooldown='1'},
          smart_options={discount='17',fast_count='5',pause_minutes='1',pause_factor='2',max_pause_minutes='30'}}
      end
      assert(tr:StartAllTraps())
      assert(tr.db.rotation.current==goals[1].id and goals[1].item_id==10620 and goals[2].item_id==2772)
      assert(not tr.db.card_drafts[goals[1].id] and not tr.db.card_drafts[goals[2].id])
      tr:Show('trap');tr:ChooseMode('trap',goals[1].id)
      tr.panel.itemID=false;edit(tr.panel.quantity,'1200')
      assert(tr.db.card_drafts[goals[1].id].item_id==10620)
    ''')


def test_ladder_is_optional_off_by_default_and_checkbox_persists(exchange):
    lua = editing(smart(exchange))
    lua.execute('''
      local edit=Cennik:Clone(def);edit.smart_ladder=nil;edit.smart_options.discount=30
      assert(tr:SaveStrategy(edit,s.id));tr:Observe(2589,book(1819,20))
      assert(not s.smart_ladder and s.price==1274)
      assert(tr:SmartLadderPlan(s,tr.prices[2589])==1274)
      tr:Show('trap');tr:ChooseMode('trap',s.id)
      local p=tr.panel;p.ladder:SetChecked(true)
      Game.click(function() p.ladder.scripts.OnClick() end)
      assert(s.smart_ladder and tr:SmartLadderPlan(s,tr.prices[2589])==1729)
      tr:Initialize();s=tr.db.strategies[s.id]
      assert(s.smart_ladder)
      tr:ChooseMode('trap',s.id);p.ladder:SetChecked(false)
      Game.click(function() p.ladder.scripts.OnClick() end)
      tr:Observe(2589,book(1819,20))
      assert(not s.smart_ladder and tr:SmartLadderPlan(s,tr.prices[2589])==1274)
    ''')
