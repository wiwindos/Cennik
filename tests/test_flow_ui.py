import pytest
from test_trading_flow import flow, exchange, analytics_root


def test_save_button_persists_coin_fields_and_advanced_settings_across_reinitialize(exchange):
    lua=flow(exchange,start=False)
    lua.execute("""
      f:Show();local p=f.panel
      p.money.price.gold:SetText('1');p.money.price.silver:SetText('2');p.money.price.copper:SetText('3')
      p.money.reserve.gold:SetText('0');p.money.reserve.silver:SetText('10');p.money.reserve.copper:SetText('0')
      p.inputs.recipient:SetText('SavedReceiver');p.inputs.batch:SetText('250');p.inputs.idle_seconds:SetText('15')
      p.advanced:GetScript('OnClick')(p.advanced);assert(f.advancedPanel:IsShown())
      p.save:GetScript('OnClick')(p.save)
      assert(f.db.config.price==10203 and f.db.config.reserve==1000 and f.db.config.batch==250)
      assert(f.db.config.recipient=='SavedReceiver' and not f:Running())
      tr:Initialize();f:Show()
      assert(f.panel.money.price.gold:GetText()=='1' and f.panel.money.price.silver:GetText()=='2')
      assert(f.panel.money.price.copper:GetText()=='3' and f.panel.inputs.recipient:GetText()=='SavedReceiver')
      local preview=Cennik:SettingsPreview(Cennik:SettingsExport());assert(preview.flow.price==10203)
    """)


def test_invalid_coin_input_returns_message_without_error_or_partial_save(exchange):
    lua=flow(exchange,start=False)
    lua.execute("""
      f:Show();local before=f.db.config.price
      for _,invalid in ipairs({'100','-1','1.5','wrong'}) do
        f.panel.money.price.silver:SetText(invalid)
        local ok,why=f:SaveForm();assert(not ok and why and f.db.config.price==before)
      end
      f.panel.money.price.silver:SetText('');f.panel.money.price.copper:SetText('50')
      assert(f:SaveForm() and f.db.config.price==50)
    """)


def test_interaction_displays_actual_worker_key_and_its_current_game_binding(exchange):
    lua=flow(exchange,start=False)
    lua.execute("""
      Cennik.Automation.config.interact_key='F10';GetBindingAction=function() return '' end
      local text=f:InteractionDescription();assert(text:find('F10',1,true) and text:find('не назначена',1,true))
      GetBindingAction=function() return 'INTERACTTARGET' end
      f:Show();assert(f.panel.interaction:GetText():find('F10',1,true))
      Cennik.Automation.config.interact_key='F9';GetBindingAction=function() return 'MACRO MyMail' end
      assert(f:InteractionDescription():find('MyMail',1,true))
    """)


def craft_page(lua):
    lua.execute("""
      ProfessionsFrame={CraftingPage={SchematicForm={GetTransaction=function() return Game.transaction end},
        CreateAllButton=CreateFrame('Button')}}
      local button=ProfessionsFrame.CraftingPage.CreateAllButton
      button:SetScript('OnClick',function()
        assert(Game.transaction,'native nil transaction')
        if Game.craftError then error('unrelated native error') end
        Game.creates=(Game.creates or 0)+1
        if f:Running() then Game.casting=true;Game.event('UNIT_SPELLCAST_SENT','player') end
      end)
      Game.event('ADDON_LOADED','Blizzard_Professions')
      function createall()
        local b=ProfessionsFrame.CraftingPage.CreateAllButton
        Game.click(function() b:GetScript('OnClick')(b) end)
      end
    """)


def test_first_create_all_after_reload_waits_for_recipe_then_preserves_native_handler(exchange):
    lua=flow(exchange,start=False);craft_page(lua)
    lua.execute("""
      createall();assert(not Game.creates)
      Game.transaction={};createall();assert(Game.creates==1)
      local guard=ProfessionsFrame.CraftingPage.CreateAllButton:GetScript('OnClick')
      Game.event('TRADE_SKILL_SHOW');assert(guard==ProfessionsFrame.CraftingPage.CreateAllButton:GetScript('OnClick'))
      tr:Initialize();Game.transaction=nil;createall();assert(Game.creates==1)
      Game.transaction={};createall();assert(Game.creates==2)
    """)
    lua.execute('Game.craftError=true')
    with pytest.raises(Exception,match='unrelated native error'):
        lua.execute('createall()')


def test_worker_retries_craft_only_after_recipe_ready_with_new_request(exchange):
    lua=flow(exchange);craft_page(lua)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());local first=f.action.nonce
      Game.event('TRADE_SKILL_SHOW');createall()
      assert(not f.action and f.craft_preparing and not Game.creates)
      assert(not f:CraftTick() and not f.action)
      Game.transaction={};Game.clock=Game.clock+1.3;assert(f:CraftTick());assert(f.action.nonce>first and f.action.input_key=='F1')
      createall();assert(Game.creates==1 and not f.action and f.craft_active and not f.craft_preparing)
    """)


def test_missing_recipe_retries_in_small_batches_and_resumes_when_ready(exchange):
    lua=flow(exchange);craft_page(lua)
    lua.execute("""
      additem(2589,20);assert(f:CraftTick());Game.event('TRADE_SKILL_SHOW');createall()
      for i=1,2 do Game.clock=Game.clock+1.3;assert(f:CraftTick());createall() end
      Game.clock=Game.clock+1.3;assert(not f:CraftTick() and f.craft_retry_wait and f:Running() and not Game.creates)
      Game.transaction={};Game.clock=Game.clock+5;assert(f:CraftTick() and f.action.kind=='craft');createall()
      assert(Game.creates==1 and f.craft_active and f:Running())
    """)


def test_craft_conflict_displays_real_reserved_key_and_specific_start_error(exchange):
    lua=flow(exchange,start=False)
    lua.execute("""
      Cennik.Automation.config.trade_key='F1';Cennik.Automation.config.interact_key='F10';Cennik.Automation.config.reload_key='F7'
      f:Show();assert(f.panel.hints.craft_key:GetText():find('F1',1,true))
      assert(f.panel.help:GetText():find('F10',1,true))
      local ok,why=f:Start();assert(not ok and why:find('F1',1,true) and why:find('покупками',1,true))
      f.panel.inputs.craft_key:SetText('F2');f:Refresh();assert(not f.panel.hints.craft_key:GetText():find('занята',1,true))
      assert(f:SaveForm() and f.db.config.craft_key=='F2')
    """)
