import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def umo(exchange):
    lua=trading(exchange)
    lua.execute("""
      def.price=175;def.total=1000;def.umo=true
      local ok;ok,s=tr:AddStrategy(def);assert(ok);tr.db.worker_required=false
      key=C_AuctionHouse.MakeItemKey(2589)
      Enum.AuctionHouseNotification={AuctionSold=5}
      C_AuctionHouse.ConfirmCommoditiesPurchase=function(id,n) table.insert(Game.calls,{kind='confirm',id=id,quantity=n}) end
      function postbait(id)
        Cennik.db.pending={trading=true,stage='posting',strategy_id=s.id,item_id=2589,quantity=1,price=175,bait=true}
        tr:PostCreated(id)
      end
      function sold(id) Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:2589',id) end
      function fresh(price,n,known,owned)
        local w=tr:UmoWindow(s)
        tr:Observe(2589,{{item_id=2589,item_key=key,unit_price=price,quantity=n,available_quantity=n,
          search_quantity=n,ownership_known=known~=false,owned=owned==true,owner_quantity=owned and n or 0,commodity=true}},
          key,true,'SendSearchQuery',{result_after_call=true,umo_token=w and w.token})
      end
      postbait(101);Game.advance(.1);sold(101)
    """)
    return lua


def test_confirmed_bait_sale_scans_without_post_and_buys_full_quantity_without_reserve(exchange):
    lua=umo(exchange)
    lua.execute("""
      local w=tr:UmoWindow(s);assert(w and w.phase=='search' and w.deadline==2.1)
      fresh(200,100);assert(not tr:StrategyAction() and not tr.action)
      Game.advance(.6);fresh(175,5);assert(tr:StrategyAction())
      assert(tr.action.kind=='buy' and tr.action.lot.quantity==5 and tr.action.lot.limit==175)
      Game.click(function() assert(tr:Execute()) end)
      Game.advance(2);Game.event('COMMODITY_PRICE_UPDATED',175,875)
      assert(Cennik.db.pending.stage=='buying','an in-flight quote may finish after the seek deadline')
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(s.bought==5 and tr:UmoWindow(s).phase=='restore' and not tr.followupSearch)
      fresh(200,100);assert(tr:StrategyAction() and tr.action.kind=='post')
      Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',102)
      assert(not tr:UmoWindow(s) and Game.post.price==175 and Game.post.quantity==1)
    """)


def test_fixed_two_second_timeout_requires_new_result_and_uses_foreign_bait_without_reposting(exchange):
    lua=umo(exchange)
    lua.execute("""
      local untilAt=tr:UmoWindow(s).deadline
      Game.advance(1);sold(101);assert(tr:UmoWindow(s).deadline==untilAt)
      fresh(174,1);assert(not tr.action)
      Game.advance(1);assert(tr:UmoWindow(s).phase=='restore')
      assert(not tr:StrategyAction(),'pre-timeout book is invalidated')
      fresh(174,1);assert(not tr:StrategyAction() and not tr.action)
      assert(not tr:UmoWindow(s) and s.wait_code=='WAITING_SUPPLY')
      assert(not Game.post,'foreign bait is sufficient; do not post on top')
      fresh(174,5);assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==4)
    """)


@pytest.mark.parametrize('case',['above','unknown','own','old_result'])
def test_rejected_books_never_buy_and_never_post_during_window(exchange,case):
    lua=umo(exchange)
    lua.execute("fresh(174,4)")
    if case=='above': lua.execute('fresh(176,4)')
    elif case=='unknown': lua.execute('fresh(174,4,false)')
    elif case=='own': lua.execute('fresh(174,4,true,true)')
    else: lua.execute('tr.prices[2589].audit.umo_token=nil')
    lua.execute("assert(not tr:StrategyAction() and not tr.action and not Cennik.db.pending)")


def test_expired_prepared_buy_and_rejected_quote_restore_without_smaller_retry(exchange):
    lua=umo(exchange)
    lua.execute("""
      fresh(170,4);assert(tr:StrategyAction());Game.advance(2.1)
      Game.click(function() assert(not tr:Execute()) end)
      assert(not Cennik.db.pending and tr:UmoWindow(s).phase=='restore')
      fresh(200,100);assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',102);sold(102)
      fresh(170,4);assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',176,704)
      assert(not Cennik.db.pending and tr:UmoWindow(s).phase=='restore' and not s.price_probe)
    """)


def test_zero_bags_do_not_pause_seek_but_pause_restoration_and_reload_clears_window(exchange):
    lua=umo(exchange)
    lua.execute("""
      Game.bagQuantity=0;fresh(170,2);tr:ResourceTick(true)
      assert(not s.resource_pause and tr:StrategyAction())
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',170,340);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      fresh(200,100);tr:ResourceTick(true);assert(s.resource_pause=='NO_BAIT' and not tr:UmoWindow(s))
      Game.bagQuantity=10;tr:ResourceTick(true);s.enabled=true;postbait(102);sold(102)
      assert(tr:UmoWindow(s));tr:Initialize();assert(not tr:UmoWindow(s) and s.umo)
    """)


def test_own_cache_absence_cancel_and_unrelated_notifications_do_not_start_window(exchange):
    lua=umo(exchange)
    lua.execute("""
      tr.umoWindows={};postbait(102)
      Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:2589',999)
      assert(not tr:UmoWindow(s))
      tr:NoteAuctionCancel(102);tr:AuctionRemoved('AUCTION_CANCELED',102,true)
      assert(not tr:UmoWindow(s))
      postbait(103);Game.advance(3);Game.owned={};tr:OwnChanged();assert(not tr:UmoWindow(s))
    """)


def test_actual_hot_search_is_prioritized_and_result_carries_window_token(exchange):
    lua=umo(exchange)
    lua.execute("""
      Game.commodity[2589]={{quantity=3,unitPrice=175,numOwnerItems=0},{quantity=10,unitPrice=200,numOwnerItems=0}}
      tr:SearchTick();assert(tr.search and tr.search.strategy==s and tr.search.umo_token==tr:UmoWindow(s).token)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==3)
    """)


def test_default_off_ui_save_and_portable_profile_preserve_mode_without_start(exchange):
    lua=trading(exchange)
    lua.execute("""
      local ok,id=tr:SaveStrategy(def);assert(ok);s=tr.db.strategies[id];assert(not s.umo)
      tr:Show('trap');tr:ChooseMode('trap',id);local p=tr.panel
      assert(not p.umo:GetChecked());p.umo:SetChecked(true);p.umo.scripts.OnClick()
      assert(tr:CommitCardDraft(id));assert(s.umo and not s.enabled)
      tr:ChooseMode('trap',id);assert(p.umo:GetChecked())
      local text=Cennik:SettingsExport();local preview,why=Cennik:SettingsPreview(text);assert(preview,why)
      s.umo=false;assert(Cennik:SettingsApply(text));assert(tr.db.strategies[id].umo and not tr.db.strategies[id].enabled)
    """)



def test_disabled_mode_keeps_ordinary_immediate_bait_behavior_and_stop_cancels_window(exchange):
    lua=umo(exchange)
    lua.execute("""
      tr:StopGoal('trap',s.id);assert(not tr:UmoWindow(s))
      s.enabled=true;tr.db.enabled=true;s.umo=false;postbait(102);sold(102);assert(not tr:UmoWindow(s))
      tr.urgentSearch=nil
      tr:Observe(2589,{{item_id=2589,item_key=key,unit_price=200,quantity=20,available_quantity=20,
        search_quantity=20,ownership_known=true,owned=false,owner_quantity=0,commodity=true}},key,true)
      assert(tr:StrategyAction() and tr.action.kind=='post')
    """)


def test_individual_item_is_bought_by_auction_id_and_price_snapshot(exchange):
    lua=umo(exchange)
    lua.execute("""
      local w=tr:UmoWindow(s)
      C_AuctionHouse.PlaceBid=function(id,cost) assert(id==500 and cost==170);return false end
      tr:Observe(2589,{{item_id=2589,item_key=key,unit_price=170,quantity=1,available_quantity=1,
        search_quantity=1,ownership_known=true,owned=false,commodity=false,auction_id=500}},key,false,
        'SendSearchQuery',{result_after_call=true,umo_token=w.token})
      assert(tr:StrategyAction() and tr.action.lot.auction_id==500 and tr.action.lot.quantity==1)
      -- Inspect the plan here: the adapter checks the native search row again before bidding.
      s.price=160;Game.click(function() assert(not tr:Execute()) end)
      assert(not Cennik.db.pending and tr:UmoWindow(s).phase=='restore')
    """)


def test_rotation_series_yield_waits_for_umo_opportunity_before_next_card(exchange):
    lua=umo(exchange)
    lua.execute("""
      tr.db.rotation={running=true,current=s.id,visit=1,advance='FAST_BAIT_SALES'}
      tr:RotationTick();assert(tr.db.rotation.current==s.id)
      fresh(170,2);assert(tr:StrategyAction() and tr.action.kind=='buy')
    """)



def test_confirmed_sale_notification_after_server_removal_still_opens_window(exchange):
    lua=umo(exchange)
    lua.execute("""
      tr.umoWindows={};postbait(102)
      tr:AuctionRemoved('AUCTION_CANCELED',102,false);assert(not tr:UmoWindow(s))
      sold(102);assert(tr:UmoWindow(s) and tr:UmoWindow(s).phase=='search')
      local deadline=tr:UmoWindow(s).deadline
      Game.advance(.5);sold(102);assert(tr:UmoWindow(s).deadline==deadline)
    """)



def test_smart_ladder_restore_uses_its_valid_bridge_price(exchange):
    lua=umo(exchange)
    lua.execute("""
      s.smart=true;s.smart_ladder=true;s.smart_options=tr:SmartConfig({smart_options={discount=10,fast_count=10}})
      s.smart_state={base=175,market_minimum=500,series_posts=0,phase='watch'}
      Game.advance(2);fresh(500,100)
      assert(tr:StrategyAction() and tr.action.kind=='post' and tr.action.price==475)
      Game.click(function() assert(tr:Execute()) end);assert(Game.post.price==475)
    """)



def test_no_stock_pause_before_sale_receipt_does_not_swallow_two_second_opportunity(exchange):
    lua=umo(exchange)
    lua.execute("""
      tr.umoWindows={};postbait(102);Game.bagQuantity=0
      fresh(200,100);tr:ResourceTick(true);assert(s.resource_pause=='NO_BAIT')
      sold(102);assert(not s.resource_pause and tr:UmoWindow(s).phase=='search')
      fresh(174,3);assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==3)
    """)



def test_enabling_mode_does_not_replay_a_sale_already_recorded_while_off(exchange):
    lua=umo(exchange)
    lua.execute("""
      tr.umoWindows={};s.umo=false;postbait(102);sold(102)
      assert(s.listings['102'].stats_sold==1 and not tr:UmoWindow(s))
      s.umo=true;sold(102);assert(not tr:UmoWindow(s))
    """)
