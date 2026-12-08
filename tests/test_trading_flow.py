import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def flow(exchange, start=True):
    lua=trading(exchange)
    lua.execute(r"""
      f=Cennik.TradingFlow;T=tr
      SetOverrideBindingClick=function(owner,priority,key,name) Game.binding={key=key,name=name} end
      ClearOverrideBindings=function() Game.binding=nil end
      GetBindingAction=function() return 'INTERACTTARGET' end
      C_AuctionHouse.ConfirmCommoditiesPurchase=function(id,n) table.insert(Game.calls,{kind='confirm',id=id,quantity=n}) end
      Cennik.Automation.config={enabled=true,auto_trade=true,trade_protocol=2,trade_key='F7',interact_key='F9',reload_key='F8',token='123456abcdef'}
      Game.inventory={};Game.mail={};Game.draft={};Game.sent={};Game.target='FixtureAuctioneer'
      local oldName=UnitName
      UnitName=function(unit) if unit=='target' then return Game.target end;return oldName(unit) end
      UnitExists=function(unit) return unit=='target' and Game.target~=nil end
      C_Container.GetContainerNumSlots=function(b) return b==0 and 16 or 0 end
      C_Container.GetContainerNumFreeSlots=function(b)
        if b~=0 then return 0 end
        local n=0;for i=1,16 do if not Game.inventory[i] then n=n+1 end end;return n
      end
      C_Container.GetContainerItemInfo=function(b,slot)
        if b~=0 then return end
        local r=Game.inventory[slot];if r then return {itemID=r.id,stackCount=r.n,isLocked=r.locked,isBound=r.bound} end
      end
      function additem(id,n)
        for i=1,16 do if not Game.inventory[i] then Game.inventory[i]={id=id,n=n};return end end
        error('fixture bags full')
      end
      local oldGet=C_Item.GetItemInfo
      C_Item.GetItemInfo=function(id)
        if id==2996 then return 'Output','item:2996',1,1,1,'Trade Goods','Cloth',20 end
        return oldGet(id)
      end
      C_Container.PickupContainerItem=function(b,slot) assert(Game.hardware);Game.cursor=Game.inventory[slot];Game.inventory[slot]=nil end
      CursorHasItem=function() return Game.cursor~=nil end
      ClickSendMailItemButton=function(slot)
        assert(Game.hardware and Game.cursor and not Game.draft[slot]);Game.draft[slot]=Game.cursor;Game.cursor=nil
        Game.event('MAIL_SEND_INFO_UPDATE')
      end
      GetSendMailItemLink=function(slot) local r=Game.draft[slot];return r and ('item:'..r.id) end
      GetSendMailItem=function(slot) local r=Game.draft[slot];if r then return 'Item',r.id,1,r.n end end
      GetSendMailMoney=function() return Game.draftMoney or 0 end
      GetSendMailCOD=function() return Game.draftCOD or 0 end
      GetSendMailPrice=function() return 30 end
      SendMail=function(who,subject,body)
        assert(Game.hardware)
        local n=0;for _,r in pairs(Game.draft) do n=n+r.n end
        table.insert(Game.sent,{who=who,n=n});Game.money=Game.money-30
        if not Game.noSendAck then Game.draft={};Game.event('MAIL_SEND_SUCCESS') end
      end
      GetInboxNumItems=function() return #Game.mail,Game.totalMail or #Game.mail end
      GetInboxHeaderInfo=function(index) local r=Game.mail[index];if r then return nil,nil,'AH','Purchase '..(r.id or 2589),0,r.cod or 0,30,1 end end
      GetInboxInvoiceInfo=function(index) return Game.mail[index] and (Game.mail[index].kind or 'buyer') end
      GetInboxItemLink=function(index,slot) local r=Game.mail[index];if r and slot==1 then return 'item:'..(r.id or 2589) end end
      GetInboxItem=function(index,slot) local r=Game.mail[index];if r and slot==1 then return 'Raw',r.id or 2589,1,r.n end end
      TakeInboxItem=function(index,slot)
        assert(Game.hardware and slot==1);local r=Game.mail[index];additem(r.id or 2589,r.n);table.remove(Game.mail,index)
        Game.event('MAIL_INBOX_UPDATE');Game.event('BAG_UPDATE_DELAYED')
      end
      CloseMail=function() Game.event('MAIL_CLOSED') end
      CloseAuctionHouse=function() AuctionHouseFrame:Hide();Game.event('AUCTION_HOUSE_CLOSED') end
      InteractUnit=function(unit)
        assert(Game.hardware)
        if Game.interactFails then error('protected') end
        if Game.target then AuctionHouseFrame:Show();Game.event('AUCTION_HOUSE_SHOW')
        else Game.event('MAIL_SHOW') end
      end
      UnitCastingInfo=function() return Game.casting and 'Craft' end
      UnitChannelInfo=function() end
      function craftresult(n)
        for slot,r in pairs(Game.inventory) do if r.id==2589 then Game.inventory[slot]=nil;break end end;additem(2996,n);Game.casting=false
        Game.event('UNIT_SPELLCAST_SUCCEEDED','player');Game.event('BAG_UPDATE_DELAYED')
      end
      function native()
        assert(f.action)
        if f.action.kind=='target_mail' then Game.target=nil;Game.click(function() f:TargetDone() end)
        elseif f.action.kind=='target_auction' then Game.target=f.db.config.auctioneer;Game.click(function() f:TargetDone() end)
        elseif f.action.kind=='craft' then Game.casting=true;Game.click(function() Game.event('UNIT_SPELLCAST_SENT','player') end)
        else Game.click(function() assert(f:ExecuteNative()) end) end
      end
      function mailphase()
        T.search=nil;T.action=nil;assert(f:GoMail());f:Tick();native();f:Tick();native();assert(f.db.phase=='mail')
      end
      function fresh(price,n)
        Game.commodity[2589]={{quantity=n,unitPrice=price,numOwnerItems=0}}
        local key=C_AuctionHouse.MakeItemKey(2589)
        T:Observe(2589,{{item_id=2589,item_key=key,unit_price=price,quantity=n,available_quantity=n,search_quantity=n,
          commodity=true,ownership_known=true,owned=false,owner_quantity=0}},key,true,'SendSearchQuery',
          {result_after_call=true,flow_token=f.run_id})
      end
      local c={raw_item=2589,output_item=2996,price=175,batch=100,idle_seconds=10,send_stacks=2,min_free=2,
        reserve=1000,recipient='Receiver',auctioneer='FixtureAuctioneer',craft_key='F1',auction_key='',delivery_seconds=120}
      assert(f:Configure(c))
    """)
    if start:
        lua.execute("assert(f:Start());tr.db.worker_required=false;tr.workerReady=true;Game.advance(1)")
    return lua


def test_default_off_settings_ui_and_portable_profile_do_not_start_or_copy_runtime(exchange):
    lua=flow(exchange,start=False)
    lua.execute("""
      assert(not f:Running());f:Show();assert(f.panel and f.panel.inputs.raw_item)
      local text=Cennik:SettingsExport();assert(text)
      local p,why=Cennik:SettingsPreview(text);assert(p,why);assert(p.flow.recipient=='Receiver' and p.flow.craft_key=='F1')
      f.db.config.recipient='Other';assert(Cennik:SettingsApply(text));assert(f.db.config.recipient=='Receiver' and not f:Running())
    """)


def test_small_purchases_reset_idle_clock_and_do_not_trigger_mail_per_unit(exchange):
    lua=flow(exchange)
    lua.execute("""
      for i=1,3 do
        f:PurchaseFinished({flow_token=f.run_id,item_id=2589,quantity=1,cost=100},'bought')
        Game.advance(9);f:Tick();assert(f.db.phase=='auction')
        tr.search=nil
      end
      Game.advance(1);f:Tick();assert(f.db.phase=='mail_target')
      assert(f.db.stats.bought==3 and f.db.stats.spent==300 and f.db.undelivered==3)
    """)


def test_actual_sniper_buy_uses_fresh_search_and_confirms_at_limit(exchange):
    lua=flow(exchange)
    lua.execute("""
      Game.commodity[2589]={{quantity=4,unitPrice=170,numOwnerItems=0},{quantity=100,unitPrice=200,numOwnerItems=0}}
      f:Tick();assert(tr.search and tr.search.flow_token==f.run_id,tostring(f:Status())..':ready='..tostring(f:Ready())..':active='..tostring(tr:Active())..':can='..tostring(Cennik.Sniper:CanSend(true,{kind='flow',fast=true}))..':last='..tostring(Cennik.Sniper.lastSend)..':worker='..tostring((tr:WorkerStatus())))
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589);f:Tick()
      assert(tr.action and tr.action.lot.quantity==4 and tr.action.lot.flow_token==f.run_id)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',170,680);assert(Cennik.db.pending.stage=='buying')
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(f.db.stats.bought==4 and f.db.stats.spent==680 and f.db.undelivered==4)
    """)


def test_crafting_and_sniper_purchase_run_concurrently(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2589,20);f:Tick();assert(f.action.kind=='craft' and f.action.input_key=='F1');native()
      assert(Game.casting and f.craft_active and not f.action)
      fresh(174,3);f:Tick();assert(tr.action and tr.action.kind=='buy')
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',174,522);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(Game.casting and f.craft_active and f.db.stats.bought==3)
      craftresult(2);f:Tick();assert(f.db.stats.crafted==2)
    """)


def test_native_target_mail_take_only_configured_auction_purchases_and_craft_resume(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.undelivered=10
      Game.mail={{id=2589,n=10},{id=2770,n=20},{id=2589,n=5,cod=100},{id=2589,n=7,kind='seller'}}
      mailphase();f:Tick();assert(f.action.kind=='take');native();f:Tick()
      assert(f.db.stats.received==10 and f.db.undelivered==0 and #Game.mail==3)
      assert(f:Bag(2589)==10 and f.db.phase=='auction_target')
      f:Tick();native();f:Tick();native();assert(f.db.phase=='auction')
      f:Tick();assert(f.action.kind=='craft')
    """)


def test_send_all_output_in_multiple_confirmed_packets_leaving_other_items(exchange):
    lua=flow(exchange)
    lua.execute("""
      for i=1,14 do additem(2996,20) end;additem(2770,5)
      mailphase()
      for i=1,60 do
        if not f:Running() then break end
        f:Tick();if f.action then native() end
        if f.db.phase~='mail' then break end
      end
      assert(#Game.sent==2 and Game.sent[1].n==240 and Game.sent[2].n==40)
      assert(Game.sent[1].who=='Receiver' and f.db.stats.sent==280 and not f.db.intent)
      assert(f:Bag(2770)==5 and f:Bag(2996)==0)
    """)


def test_send_unknown_is_never_retried_and_blocks_restart_reload_or_profile_import(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2996,40);Game.noSendAck=true;mailphase()
      f:Tick();native();f:Tick();f:Tick();native();assert(f.db.intent and #Game.sent==1)
      Game.advance(16);f:Tick();assert(not f:Running() and f.db.intent.status=='unknown')
      assert(not f:Start());local text=Cennik:SettingsExport();assert(not Cennik:SettingsApply(text))
      tr:Initialize();assert(f.db.intent and not f:Running());Game.event('MAIL_SEND_SUCCESS')
      assert(f.db.intent,'an unrelated event after reload cannot acknowledge the old mail')
      assert(f:ReconcileMail() and not f.db.intent and #Game.sent==1)
    """)


@pytest.mark.parametrize('kind',['foreign','uncached','gold','cod'])
def test_foreign_draft_money_and_cod_are_never_sent(exchange,kind):
    lua=flow(exchange)
    if kind=='foreign': lua.execute("Game.draft[1]={id=2770,n=1}")
    elif kind=='uncached': lua.execute("Game.draft[1]={id=2770,n=1};GetSendMailItemLink=function() end")
    elif kind=='gold': lua.execute('Game.draftMoney=100')
    else: lua.execute('Game.draftCOD=100')
    lua.execute("mailphase();f:Tick();assert(not f:Running() and #Game.sent==0)")


def test_no_space_raw_is_crafted_instead_of_infinite_auction_mail_switching(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2589,100);for i=2,16 do additem(2770,1) end
      f:Tick();assert(f.db.phase=='auction' and f.action.kind=='craft');native()
      f:Tick();assert(f.db.phase=='auction' and Game.casting)
    """)


def test_price_reserve_unknown_owner_and_stale_cycle_never_authorize_buy(exchange):
    lua=flow(exchange)
    lua.execute("""
      fresh(176,3);f:Tick();assert(not tr.action);tr.search=nil
      fresh(170,3);tr.prices[2589].rows[1].ownership_known=false;f:Tick();assert(not tr.action);tr.search=nil
      fresh(170,3);tr.prices[2589].audit.flow_token='old';f:Tick();assert(not tr.action);tr.search=nil
      Game.money=1200;fresh(100,10);assert(f:BuyPlan() and tr.action.lot.quantity==2 and tr.action.lot.cost==200)
      f:Stop('stop');Game.click(function() assert(not tr:Execute()) end);assert(not Cennik.db.pending)
    """)


def test_exclusive_mode_suppresses_regular_reopen_scan_and_other_goals(exchange):
    lua=flow(exchange)
    lua.execute("""
      assert(not tr:CrawlerSetMonitoring(true) and not tr:CrawlerSetAutoBuy(true))
      assert(not tr:StartGoal('trap',def) and not tr:StartAllTraps() and not tr:StartSaleQueue())
      assert(not Cennik.Sniper:ResumeSearch() and not Cennik.MarketCollector:WantsTurn())
      f:GoMail();assert(tr.workerReady and tr.inputBound,'controlled auction close keeps the addressed connection')
      tr:StopAll();assert(not f:Running())
    """)


def test_native_interaction_failure_uses_worker_interact_binding_and_waits_for_real_mail_event(exchange):
    lua=flow(exchange)
    lua.execute("""
      f:GoMail();f:Tick();native();Game.interactFails=true;f:Tick();native()
      f:Tick();assert(f.action.kind=='external_interact' and f.action.input_key=='F9')
      Game.event('MAIL_SHOW');assert(not f.action and f.db.phase=='mail')
    """)


def test_config_requires_explicit_recipient_distinct_keys_and_cannot_change_during_run(exchange):
    lua=flow(exchange,start=False)
    lua.execute("""
      local c=Cennik:Clone(f.db.config);c.recipient='';assert(f:Configure(c));assert(not f:Start())
      c.recipient='Receiver';c.craft_key='F8';assert(f:Configure(c));assert(not f:Start())
      c.craft_key='F1';assert(f:Configure(c));assert(f:Start());assert(not f:Configure(c))
    """)



def test_completed_mail_visit_starts_new_buying_epoch_without_immediate_mail_ping_pong(exchange):
    lua=flow(exchange)
    lua.execute("""
      f:PurchaseFinished({flow_token=f.run_id,item_id=2589,quantity=10,cost=1000},'bought')
      Game.advance(10);Game.mail={{id=2589,n=10}};f:Tick();assert(f.db.phase=='mail_target')
      f:Tick();native();f:Tick();native();f:Tick();native();f:Tick()
      assert(f.db.phase=='auction_target' and f.db.undelivered==0 and f.session_buys==0)
      f:Tick();native();f:Tick();native();f:Tick()
      assert(f.db.phase=='auction' and f.action.kind=='craft')
    """)


def test_finishing_crafts_remaining_raw_before_sending_below_threshold(exchange):
    lua=flow(exchange)
    lua.execute("""
      Game.money=1000;f.finishing=true;additem(2589,20);additem(2996,1)
      assert(not f:CanSendOutput(),'one output does not trigger mail while remaining raw can be crafted')
      f:Tick();assert(f.action and f.action.kind=='craft',f:Status()..':search='..tostring(tr.search)..':action='..tostring(tr.action)..':ready='..tostring(f:Ready())..':craft='..tostring(f.craft_active)..':time='..GetTime());native();craftresult(4)
      Game.clock=Game.clock+1;f:PollCraft();assert(f:CanSendOutput(),'final remainder is sent once raw is exhausted')
    """)



def test_partial_delivery_returns_to_buying_and_crafting_without_waiting_for_all_mail(exchange):
    lua=flow(exchange)
    lua.execute("""
      f.db.undelivered=20;Game.mail={{id=2589,n=10}};mailphase()
      f:Tick();native();f:Tick()
      assert(f.db.undelivered==10 and f.db.phase=='auction_target' and f:Bag(2589)==10)
    """)


def test_cursor_blocks_native_target_to_avoid_dropping_user_item_on_npc(exchange):
    lua=flow(exchange)
    lua.execute("""
      f:GoMail();f:Tick();assert(f.action.kind=='target_mail')
      Game.cursor={id=2770,n=1};assert(not f:Request() and not f:Ready())
      f.target.scripts.PreClick(f.target)
      assert(Game.cursor.id==2770 and not f.db.intent)
    """)



def test_crafted_counter_uses_own_craft_events_even_while_buy_is_pending(exchange):
    lua=flow(exchange)
    lua.execute("""
      additem(2996,5);Game.event('BAG_UPDATE_DELAYED');assert(not f.db.stats.crafted)
      additem(2589,10);f:Tick();native()
      Cennik.db.pending={sniper=true,auto_trade=true,stage='buying',flow_token=f.run_id}
      craftresult(2);assert(f.db.stats.crafted==2)
      Cennik.db.pending=nil
    """)


def test_actual_lua_marker_roundtrips_requested_craft_key_into_worker_decoder(exchange):
    from PIL import Image, ImageDraw
    from cennik.worker.automation import decode_signal
    lua=flow(exchange)
    lua.execute("""
      CennikImport.automation=Cennik:Clone(Cennik.Automation.config);CennikImport.automation.any_character=true
      Cennik.Automation:Initialize();tr.workerReady=true
      Cennik.Automation.characterKey=123;Cennik.Automation.db.boot=1
      additem(2589,20);f:Tick();assert(f.action and f.action.input_key=='F1')
      Cennik.Automation:Paint(8)
    """)
    image=Image.new('RGB',(320,100),'black');draw=ImageDraw.Draw(image)
    for i in range(1,15):
        color=lua.eval(f'Cennik.Automation.cells[{i}].color')
        draw.rectangle((12+(i-1)*10,12,21+(i-1)*10,21),fill=tuple(round(color[j]*255) for j in (1,2,3)))
    decoded=decode_signal(image,'123456abcdef')
    assert decoded is not None
    signal=decoded[0]
    assert signal.code==8 and signal.character==123 and signal.input_key=='F1'
    assert signal.request==lua.eval('f.action.nonce')


def test_reserve_finish_waits_for_inflight_last_craft_before_final_mail_or_stop(exchange):
    lua=flow(exchange)
    lua.execute("""
      Game.money=1000;f.finishing=true;additem(2589,20);f:Tick();native()
      Game.inventory[1]=nil -- reagents consumed before the cast produces output
      f:Tick();assert(f.db.phase=='auction' and f:Running() and Game.casting)
      mailphase();f:Tick();assert(f:Running(),'mail must not finish while the last craft is in flight')
      craftresult(4);Game.clock=Game.clock+1;f:PollCraft();assert(f:Running() and f:CanSendOutput() and f.db.stats.crafted==4)
    """)


def test_native_mail_autofocus_after_open_and_each_send_does_not_stall_cycle(exchange):
    lua=flow(exchange)
    lua.execute("""
      local originalFocus=GetCurrentKeyBoardFocus
      SendMailNameEditBox={ClearFocus=function() Game.mailFocus=nil end}
      GetCurrentKeyBoardFocus=function() return Game.mailFocus or originalFocus and originalFocus() end
      MailFrameTab_OnClick=function() Game.mailFocus=SendMailNameEditBox end
      local originalSend=SendMail
      SendMail=function(...) originalSend(...);Game.mailFocus=SendMailNameEditBox end
      for i=1,14 do additem(2996,20) end
      mailphase();Game.mailFocus=SendMailNameEditBox
      for i=1,60 do
        f:Tick();if f.action and not Game.mailFocus then native() end
        if f.db.phase~='mail' then break end
      end
      assert(#Game.sent==2 and f.db.stats.sent==280 and not f.db.intent)
    """)


def test_hidden_foreign_mail_does_not_loop_forever_or_block_completed_delivery(exchange):
    lua=flow(exchange)
    lua.execute("""
      Game.mail={{id=2770,n=1}};Game.totalMail=100;mailphase();f:Tick()
      assert(f.db.phase=='auction_target' and f:Running())
    """)
    lua=flow(exchange)
    lua.execute("""
      Game.mail={{id=2770,n=1}};Game.totalMail=100;f.db.undelivered=10;mailphase()
      f:Tick();assert(f.action.kind=='more_mail');native()
      Game.advance(121);f:Tick();assert(f:Running() and f.delivery_wait and f.db.phase=='auction_target' and f.db.undelivered==10)
    """)
