import pytest
from test_trading_flow import flow,exchange,analytics_root
from test_flow_ui import craft_page


def recipe(lua, extra=False):
    lua.execute("""
      local inputs={{item_id=2589,quantity=2}}
      Cennik.db.profession_profiles={[Cennik:RealmName()..':'..Cennik:CharacterName()]={observed_at=1,
        professions={tailoring={recipes={['123']={spell_id=123,item_id=2996,inputs=inputs}}}}}}
      function add_extra() table.insert(inputs,{item_id=2770,quantity=1}) end
    """)
    if extra: lua.execute('add_extra()')


def secure_target(lua):
    lua.execute("""
      Game.useOnKeyDown=true
      function secure_target_press()
        local b=f.target
        Game.click(function()
          b:GetScript('PreClick')(b)
          local down=false;local use=b:GetAttribute('useOnKeyDown')
          if use==nil then use=Game.useOnKeyDown end
          -- WoW runs secure keyboard actions only on the configured edge.
          if down==use then
            if b:GetAttribute('type')=='macro' and b:GetAttribute('macrotext')=='/cleartarget' then
              if (Game.clearFailures or 0)>0 then Game.clearFailures=Game.clearFailures-1
              elseif Game.clearDelay then C_Timer.After(.1,function() Game.target=nil;Game.event('PLAYER_TARGET_CHANGED') end)
              else Game.target=nil;Game.event('PLAYER_TARGET_CHANGED') end
            elseif b:GetAttribute('type')=='target' then Game.target=b:GetAttribute('unit') end
          end
          b:GetScript('PostClick')(b)
        end)
      end
    """)


def test_one_raw_before_profession_opens_waits_for_second_without_error_and_keeps_buying(exchange):
    lua=flow(exchange);recipe(lua)
    lua.execute("""
      additem(2589,1);assert(f:CraftableCount()==0 and not f:CraftTick() and not f.action)
      Game.clock=Game.clock+30;f:Tick();assert(f:Running() and not f.craft_preparing)
      tr.search=nil;fresh(170,1);f:Tick();assert(tr.action and tr.action.kind=='buy');tr.action=nil
      additem(2589,1);assert(f:CraftableCount()==1 and f:CraftTick() and f.action.kind=='craft')
    """)


def test_reagents_disappear_during_recipe_initialization_does_not_stop_or_retry_macro(exchange):
    lua=flow(exchange);recipe(lua);craft_page(lua)
    lua.execute("""
      additem(2589,2);assert(f:CraftTick());Game.event('TRADE_SKILL_SHOW')
      Game.inventory[1].n=1;createall();Game.clock=Game.clock+30
      assert(not f:CraftTick() and f:Running() and not f.craft_preparing and not Game.creates)
    """)


def test_extra_reagent_waits_without_new_raw_purchases_and_resumes_without_confirmation(exchange):
    lua=flow(exchange);recipe(lua,extra=True)
    lua.execute("""
      additem(2589,10);local n,why,extra=f:ReagentCount();assert(n==0 and extra and why)
      fresh(170,10);f:Tick();assert(f:Running() and not tr.action and not tr.search and not f.action)
      additem(2770,1);assert(f:CanBuy() and f:CraftableCount()==1)
      f:Tick();assert(f.action and f.action.kind=='craft');native();f:Tick();assert(tr.action and tr.action.kind=='buy')
    """)


def test_native_recipe_is_selected_before_create_all_instead_of_using_empty_schematic(exchange):
    lua=flow(exchange);recipe(lua);craft_page(lua)
    lua.execute("""
      C_TradeSkillUI={GetRecipeInfo=function(id) return {recipeID=id,learned=true} end}
      local page=ProfessionsFrame.CraftingPage
      page.SchematicForm.GetRecipeInfo=function() return Game.selectedRecipe end
      page.SelectRecipe=function(self,info) Game.selectedRecipe=info;Game.transaction={} end
      additem(2589,2);assert(f:CraftTick());createall()
      assert(Game.selectedRecipe.recipeID==123 and Game.creates==1 and f:Running())
    """)


def test_opening_profession_spell_does_not_count_as_finished_craft(exchange):
    lua=flow(exchange);recipe(lua)
    lua.execute("""
      additem(2589,2);assert(f:CraftTick());Game.event('UNIT_SPELLCAST_SUCCEEDED','player','cast',999)
      assert(f.action and not f.craft_started)
      Game.event('UNIT_SPELLCAST_START','player','cast',123);assert(not f.action and f.craft_started)
    """)


@pytest.mark.parametrize('delayed',[False,True])
def test_mail_target_uses_real_secure_macro_attributes_on_key_up_even_when_game_uses_key_down(exchange,delayed):
    lua=flow(exchange);secure_target(lua);lua.globals().Game.clearDelay=delayed
    lua.execute("""
      assert(f:GoMail());f:Tick();assert(f.action.kind=='target_mail')
      assert(f.target:GetAttribute('type')=='macro' and f.target:GetAttribute('macrotext')=='/cleartarget')
      secure_target_press();assert(f:Running())
      Game.advance(.2);f:Tick();assert(not Game.target and f.db.phase=='mail_interact')
      if f.action then native() end
      assert(f.db.phase=='mail')
    """)


def test_clear_target_retries_once_automatically_with_fresh_ticket(exchange):
    lua=flow(exchange);secure_target(lua)
    lua.execute("""
      Game.clearFailures=1;f:GoMail();f:Tick();local first=f.action.nonce;secure_target_press()
      assert(f.clearing and f:Running())
      Game.clock=Game.clock+.4;f:Tick();assert(f.action.nonce>first);secure_target_press()
      assert(not Game.target and f.db.phase=='mail_interact' and f:Running())
    """)


def test_delayed_mail_pauses_new_buys_rechecks_then_receives_and_resumes(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.undelivered=2;mailphase();f:Tick();Game.clock=Game.clock+121;f:Tick()
      assert(f:Running() and f.delivery_wait and f.db.phase=='auction_target' and not f:CanBuy())
      f:Tick();native();f:Tick();native()
      Game.clock=Game.clock+31;Game.mail={{id=2589,n=2}};tr.search=nil;f:Tick()
      assert(f.db.phase=='mail_target');f:Tick();native();f:Tick();native();f:Tick();native();f:Tick()
      assert(f.db.undelivered==0 and not f.delivery_wait and f:CanBuy() and f:Bag(2589)==2)
    """)


def test_full_bags_with_insufficient_raw_waits_and_resumes_when_space_freed(exchange):
    lua=flow(exchange);recipe(lua)
    lua.execute("""
      additem(2589,1);for i=2,16 do additem(2770,1) end
      f:Tick();assert(f:Running() and f.bags_wait and not f.action and not f:CanBuy())
      Game.inventory[14]=nil;Game.inventory[15]=nil;Game.inventory[16]=nil
      f:Tick();assert(f:Running() and not f.bags_wait and f:CanBuy())
    """)


def test_wrong_selected_recipe_is_not_crafted_when_native_selection_is_unavailable(exchange):
    lua=flow(exchange);recipe(lua);craft_page(lua)
    lua.execute("""
      ProfessionsFrame.CraftingPage.SchematicForm.GetRecipeInfo=function() return {recipeID=999} end
      Game.transaction={};additem(2589,2);assert(f:CraftTick());createall()
      assert(not Game.creates and f.craft_preparing and f:Running())
    """)
