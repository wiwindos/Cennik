import pytest
from test_trading_flow import flow,exchange,analytics_root
from test_flow_craft import modern
from test_flow_resources import recipe


def test_f2_retries_until_third_press_starts_then_does_not_press_during_cast(exchange):
    lua=flow(exchange);modern(lua,casting=False)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());local first=f.action.nonce;create_no_sent()
      assert(not f.craft_confirmed and not f.craft_started)
      Game.clock=Game.clock+1.3;assert(f:CraftTick() and f.action.nonce>first);create_no_sent()
      Game.autoCast=true;Game.clock=Game.clock+1.3;assert(f:CraftTick());create_no_sent();f:PollCraft()
      assert(Game.creates==3 and f.craft_confirmed and f.craft_active and not f.action)
      Game.clock=Game.clock+10;assert(not f:CraftTick() and not f.action and Game.creates==3 and f:Running())
    """)


def test_missing_start_after_three_attempts_waits_and_retries_automatically(exchange):
    lua=flow(exchange);modern(lua,casting=False)
    lua.execute("""
      additem(2589,20)
      for i=1,3 do assert(f:CraftTick());create_no_sent();Game.clock=Game.clock+1.3 end
      assert(not f:CraftTick() and f.craft_retry_wait and f:Running() and not f:CanBuy())
      Game.clock=Game.clock+5;assert(f:CraftTick() and f.action.kind=='craft' and f:Running())
    """)


def test_generic_success_does_not_claim_craft_started_or_disable_retries(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());Game.event('UNIT_SPELLCAST_SUCCEEDED','player')
      assert(not f.action and not f.craft_started and not f.craft_confirmed)
      Game.clock=Game.clock+1.3;assert(f:CraftTick() and f.action.kind=='craft')
    """)


def test_last_reagents_consumed_during_cast_do_not_disarm_result_tracking(exchange):
    lua=flow(exchange);recipe(lua)
    lua.execute("""
      additem(2589,2);assert(f:CraftTick());Game.casting=true;Game.event('UNIT_SPELLCAST_START','player','cast',123)
      Game.inventory[1]=nil;assert(not f:CraftTick() and f.craft_armed)
      Game.casting=false;Game.event('UNIT_SPELLCAST_SUCCEEDED','player','cast',123)
      assert(not f:CraftTick() and f.craft_armed)
      additem(2996,1);Game.event('BAG_UPDATE_DELAYED');assert(f.db.stats.crafted==1)
    """)


def test_full_stack_cancels_unsent_buy_and_goes_to_mail_with_actual_threshold_logged(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.config.send_stacks=1;fresh(170,1);f:Tick();assert(tr.action and tr.action.kind=='buy')
      additem(2996,20);f:Tick()
      assert(not tr.action and not Cennik.db.pending and f.db.phase=='mail_target')
      local found;for _,r in ipairs(f.db.log) do if r.kind=='mail_due' then found=r end end
      assert(found and found.quantity==20 and found.threshold==20)
      for _,call in ipairs(Game.calls) do assert(call.kind~='start') end
    """)


def test_full_stack_waits_for_submitted_purchase_then_goes_to_mail_before_next_buy(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.config.send_stacks=1;fresh(170,1);f:Tick()
      Game.click(function() assert(tr:Execute()) end);Game.event('COMMODITY_PRICE_UPDATED',170,170)
      additem(2996,20);f:Tick();assert(Cennik.db.pending and f.db.phase=='auction')
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);f:Tick()
      assert(not Cennik.db.pending and f.db.phase=='mail_target' and f.db.stats.bought==1)
    """)


def test_full_stack_prevents_search_paging_and_legacy_scheduler_from_replacing_flow_work(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.config.send_stacks=1;f:Search();assert(tr.search)
      tr.search.more='RequestMoreCommoditySearchResults';tr.search.ref=2589
      additem(2996,20);f:Tick();assert(f.mail_requested and tr.search and not f:CanBuy())
      tr:Tick(.1);assert(not tr.search)
      f:Tick();assert(f.db.phase=='mail_target')
    """)


def test_stack_size_and_shipment_hint_use_native_item_metadata(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.config.send_stacks=1
      local original=C_Item.GetItemInfo
      C_Item.GetItemInfo=function(id) if id==2996 then return 'Output','item:2996',1,1,1,'Trade Goods','Cloth',200 end;return original(id) end
      additem(2996,20);assert(not f:CanSendOutput())
      f:Show();assert(f.panel.inventory:GetText():find('20 / 200',1,true))
      additem(2996,180);assert(f:CanSendOutput());f:Tick();assert(f.db.phase=='mail_target')
    """)
