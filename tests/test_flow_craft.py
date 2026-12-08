import pytest
from test_trading_flow import flow,exchange,analytics_root


def modern(lua, count=3, casting=True):
    lua.execute("""
      Game.craftable=3;Game.autoCast=true
      C_TradeSkillUI={GetRecipeItemLink=function() return 'item:2996' end}
      ProfessionsFrame={CraftingPage={SchematicForm={GetTransaction=function() return {} end,
        GetRecipeInfo=function() return {recipeID=123} end},GetCraftableCount=function() return Game.craftable end,
        CreateAllButton=CreateFrame('Button')}}
      local b=ProfessionsFrame.CraftingPage.CreateAllButton
      b:SetScript('OnClick',function() Game.creates=(Game.creates or 0)+1;Game.casting=Game.autoCast end)
      Game.event('ADDON_LOADED','Blizzard_Professions')
      function create_no_sent()
        local b=ProfessionsFrame.CraftingPage.CreateAllButton
        Game.click(function() b:GetScript('OnClick')(b) end)
      end
    """)
    lua.globals().Game.craftable=count
    lua.globals().Game.autoCast=casting


def test_native_cast_without_sent_acknowledges_key_and_keeps_buying_beyond_three_seconds(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());Game.casting=true
      Game.clock=Game.clock+.1;f:Tick();assert(not f.action and f.craft_active and f:Running())
      Game.clock=Game.clock+20;assert(not f:Request() and f:Running())
      tr.search=nil;fresh(170,3);f:Tick();assert(tr.action and tr.action.kind=='buy')
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',170,510);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(f.db.stats.bought==3 and Game.casting and f:Running())
    """)


def test_native_create_all_without_spell_events_retires_request_immediately(exchange):
    lua=flow(exchange);modern(lua)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());create_no_sent()
      assert(not f.action and f.craft_started)
      Game.clock=Game.clock+4;f:Tick();assert(f:Running() and f.craft_active)
    """)


def test_output_only_acknowledges_and_counts_even_without_any_spell_event(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick())
      Game.inventory[1]=nil;additem(2996,2);Game.event('BAG_UPDATE_DELAYED')
      assert(not f.action and f.db.stats.crafted==2 and not f.craft_wait)
      Game.clock=Game.clock+4;f:Tick();assert(f:Running() and not f.craft_wait)
    """)


def test_consumed_materials_retire_request_before_delayed_output(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());Game.inventory[1]=nil
      f:Tick();assert(not f.action and f.craft_wait and f:Running())
      Game.clock=Game.clock+4;f:Tick();assert(f:Running())
      additem(2996,2);Game.event('BAG_UPDATE_DELAYED');f:Tick()
      assert(f.db.stats.crafted==2 and not f.craft_wait and f:Running())
    """)


@pytest.mark.parametrize('event',['UNIT_SPELLCAST_START','UNIT_SPELLCAST_CHANNEL_START','UNIT_SPELLCAST_SUCCEEDED'])
def test_actual_start_or_success_event_is_sufficient_without_sent(exchange,event):
    lua=flow(exchange)
    lua.execute("additem(2589,20);assert(f:CraftTick())")
    lua.globals().Game.event(event,'player')
    lua.execute("assert(not f.action and f:Running());Game.clock=Game.clock+4;assert(not f:Request() and f:Running())")


def test_insufficient_remainder_keeps_buying_and_reserve_finish_ships_remaining_output(exchange):
    lua=flow(exchange);modern(lua,count=0,casting=False)
    lua.execute("""
      additem(2589,1);additem(2996,5)
      assert(not f:CraftTick() and not f.action and f:Running())
      fresh(170,3);f:Tick();assert(tr.action and tr.action.kind=='buy');tr.action=nil
      Game.money=1000;f.finishing=true;assert(f:CanSendOutput());mailphase()
      for i=1,12 do f:Tick();if f.action then native() end;if not f:Running() then break end end
      assert(#Game.sent==1 and Game.sent[1].n==5 and not f:Running() and f:Bag(2589)==1)
    """)


def test_accepted_macro_without_real_cast_or_output_retries_without_stopping(exchange):
    lua=flow(exchange);modern(lua,casting=False)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());create_no_sent();assert(not f.action)
      Game.clock=Game.clock+4;f:Tick();assert(f:Running())
      Game.clock=Game.clock+12;tr.search=nil;f:Tick();assert(f:Running() and not f.db.stats.crafted and f.action.kind=='craft')
    """)


def test_two_buy_rounds_with_receive_craft_without_sent_ship_and_return_to_auction(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.config.send_stacks=1
      local oldInfo=C_Item.GetItemInfo
      C_Item.GetItemInfo=function(id) if id==2996 then return 'Output','item:2996',1,1,1,'Trade Goods','Cloth',1 end;return oldInfo(id) end
      fresh(170,2);f:Tick();assert(tr.action)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',170,340);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      Game.clock=Game.clock+10;Game.mail={{id=2589,n=2}};mailphase()
      f:Tick();native();f:Tick();assert(f.db.phase=='auction_target')
      f:Tick();native();f:Tick();native();f:Tick();assert(f.action.kind=='craft')
      Game.casting=true;f:Tick();assert(not f.action)
      if tr.search then Game.commodity[2589]={};Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589) end
      Game.inventory[1]=nil;additem(2996,1);Game.casting=false;Game.event('BAG_UPDATE_DELAYED')
      Game.clock=Game.clock+1;tr.search=nil;f:Tick();assert(f.db.phase=='mail_target')
      f:Tick();native();f:Tick();native()
      for i=1,12 do f:Tick();if f.action then native() end;if f.db.phase=='auction_target' then break end end
      assert(#Game.sent==1 and Game.sent[1].n==1 and f.db.phase=='auction_target')
      Game.clock=Game.clock+1;f:Tick();native();f:Tick();native()
      fresh(170,1);f:Tick();assert(tr.action and tr.action.kind=='buy')
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',170,170);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(f:Running() and f.db.stats.bought==3 and f.db.stats.received==2 and f.db.stats.crafted==1 and f.db.stats.sent==1)
    """)


def test_late_native_cast_retires_queued_retry_before_it_can_execute(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());Game.event('UNIT_SPELLCAST_SENT','player')
      assert(not f.action and f.craft_wait and not f.craft_active)
      Game.clock=Game.clock+4;f:Tick();assert(f:Running() and f.action and f.action.kind=='craft')
      Game.casting=true;f:Tick();assert(f.craft_active and not f.craft_wait and not f.action)
    """)
