import pytest
from test_trading_flow import flow,exchange,analytics_root
from test_flow_resources import recipe


def delayed_take(lua, delay=None):
    lua.execute("""
      Game.takeCalls=0
      TakeInboxItem=function(index,slot)
        assert(Game.hardware);Game.takeCalls=Game.takeCalls+1
        local r=table.remove(Game.mail,index);Game.event('MAIL_INBOX_UPDATE')
        if Game.takeDelay then C_Timer.After(Game.takeDelay,function()
          additem(r.id or 2589,r.n);Game.event('BAG_UPDATE_DELAYED')
        end) end
      end
    """)
    if delay is not None: lua.globals().Game.takeDelay=delay


def test_exact_twenty_six_after_reserve_is_received_then_crafted_and_shipped_before_stopping(exchange):
    lua=flow(exchange);recipe(lua);delayed_take(lua,.3)
    lua.execute("""
      Game.money=1000;f.db.config.send_stacks=1;f.db.undelivered=26
      additem(2589,1);additem(2996,12);Game.mail={{id=2589,n=20},{id=2589,n=6}};mailphase()
      for i=1,12 do f:Tick();if f.action then native() end;if f.take then break end end
      assert(#Game.sent==1 and Game.sent[1].n==12 and f.take.quantity==20 and f:Bag(2589)==1)
      f:Tick();assert(f:Running() and f.take and not f.db.stats.received and f.db.undelivered==26)
      Game.advance(.31);f:Tick();assert(f.db.stats.received==20 and f.action.kind=='take');native()
      f:Tick();assert(f:Running() and f.take.quantity==6 and f.db.undelivered==6)
      Game.advance(.31);f:Tick()
      assert(f:Running() and f.db.stats.received==26 and f:Bag(2589)==27 and f.db.phase=='auction_target')
      f:Tick();native();f:Tick();native();f:Tick();assert(f.action.kind=='craft');native()
      for slot,r in pairs(Game.inventory) do if r.id==2589 then Game.inventory[slot]=nil end end
      additem(2589,1);additem(2996,13);Game.casting=false
      Game.event('UNIT_SPELLCAST_SUCCEEDED','player','cast',123);Game.event('BAG_UPDATE_DELAYED')
      Game.advance(1);tr.search=nil;f:Tick();assert(f.db.phase=='mail_target')
      f:Tick();native();f:Tick();native()
      for i=1,15 do f:Tick();if f.action then native() end;if not f:Running() then break end end
      assert(not f:Running() and #Game.sent==2 and Game.sent[2].n==13)
      assert(f.db.stats.crafted==13 and f.db.stats.sent==25 and f.db.undelivered==0 and not f.db.receiving)
      local last;for _,r in ipairs(f.db.log) do if r.kind=='finished' then last=r end end
      assert(last and last.raw_remaining==1 and last.money==940 and last.reserve==1000)
    """)


def test_removed_mail_waits_for_bags_without_double_take_or_premature_finish(exchange):
    lua=flow(exchange);recipe(lua);delayed_take(lua)
    lua.execute("""
      Game.money=1000;additem(2589,1);f.db.undelivered=26;Game.mail={{id=2589,n=26}};mailphase()
      f:Tick();native();f:Tick();Game.clock=Game.clock+11;f:Tick()
      assert(f:Running() and f.take and f.db.receiving and not f.db.stats.received and f.db.undelivered==26)
      assert(Game.takeCalls==1 and f:Status():find('сумок',1,true))
      additem(2589,26);Game.event('BAG_UPDATE_DELAYED');f:Tick()
      assert(f:Running() and not f.take and not f.db.receiving and f.db.stats.received==26 and Game.takeCalls==1)
      assert(f.db.phase=='auction_target')
    """)


@pytest.mark.parametrize('source',['total','enum'])
def test_raw_in_reagent_bag_is_counted_and_not_treated_as_one_leftover(exchange,source):
    lua=flow(exchange);recipe(lua)
    lua.execute("""
      NUM_BAG_SLOTS=4;additem(2589,1)
      local slots,info,free=C_Container.GetContainerNumSlots,C_Container.GetContainerItemInfo,C_Container.GetContainerNumFreeSlots
      C_Container.GetContainerNumSlots=function(b) return b==5 and 4 or slots(b) end
      C_Container.GetContainerNumFreeSlots=function(b) return b==5 and 3 or free(b) end
      C_Container.GetContainerItemInfo=function(b,s) if b==5 then if s==1 then return {itemID=2589,stackCount=26} end;return end;return info(b,s) end
    """)
    lua.execute('NUM_TOTAL_EQUIPPED_BAG_SLOTS=5' if source=='total' else 'Enum.BagIndex={ReagentBag=5}')
    lua.execute("""
      assert(f:Bag(2589)==27 and f:CraftableCount()==13)
      Game.money=1000;mailphase();f:Tick();assert(f:Running() and f.db.phase=='auction_target')
    """)


@pytest.mark.parametrize('yield_count',[1,2])
def test_receipt_accounts_for_crafting_that_consumes_raw_during_mail_take(exchange,yield_count):
    lua=flow(exchange);recipe(lua)
    lua.globals().Game.yieldCount=yield_count
    lua.execute("""
      local r=f:Recipe();r.qty_min=Game.yieldCount;r.qty_max=Game.yieldCount
      additem(2589,5);assert(f:CraftTick());native();f.db.undelivered=2
      Game.mail={{id=2589,n=2}}
      TakeInboxItem=function(index,slot)
        assert(Game.hardware);table.remove(Game.mail,index)
        -- +2 received, -2 used by the ongoing craft in the same bag update.
        additem(2996,Game.yieldCount);Game.event('MAIL_INBOX_UPDATE');Game.event('BAG_UPDATE_DELAYED')
      end
      mailphase();f:Tick();native();f:Tick()
      assert(f.db.stats.received==2 and f.db.undelivered==0 and not f.db.receiving and f:Running())
    """)


def test_receiving_intent_survives_reload_and_is_reconciled_once_after_inventory_arrives(exchange):
    lua=flow(exchange);recipe(lua);delayed_take(lua)
    lua.execute("""
      additem(2589,1);f.db.undelivered=26;Game.mail={{id=2589,n=26}};mailphase();f:Tick();native();f:Tick()
      assert(f.db.receiving and Game.takeCalls==1)
      tr:Initialize();assert(not f:Running() and f.db.receiving)
      additem(2589,26);assert(f:Start());tr.db.worker_required=false;tr.workerReady=true
      mailphase();f:Tick();assert(f.db.stats.received==26 and not f.db.receiving and f.db.undelivered==0)
      assert(Game.takeCalls==1)
    """)


def test_balance_replenishment_clears_finish_flag_and_logs_actual_money(exchange):
    lua=flow(exchange)
    lua.execute("""
      Game.money=1000;f:BudgetTick();assert(f.finishing)
      Game.money=100000;f:BudgetTick();assert(not f.finishing and f:CanBuy())
      local reached,restored
      for _,r in ipairs(f.db.log) do if r.kind=='reserve_reached' then reached=r elseif r.kind=='reserve_replenished' then restored=r end end
      assert(reached.money==1000 and reached.reserve==1000 and restored.money==100000)
    """)


def test_cached_item_id_is_read_from_container_api_when_info_table_has_no_id(exchange):
    lua=flow(exchange)
    lua.execute("""
      C_Container.GetContainerItemInfo=function(b,s) if b==0 and s==1 then return {stackCount=26} end end
      C_Container.GetContainerItemID=function(b,s) if b==0 and s==1 then return 2589 end end
      assert(f:Bag(2589)==26)
    """)


def retrying_mail(lua):
    lua.execute("""
      Game.takeCalls=0;Game.refreshCalls=0
      CheckInbox=function() assert(Game.hardware);Game.refreshCalls=Game.refreshCalls+1;Game.event('MAIL_INBOX_UPDATE') end
      TakeInboxItem=function(index,slot)
        assert(Game.hardware);Game.takeCalls=Game.takeCalls+1
        if Game.takeCalls==1 then Game.event('UI_ERROR_MESSAGE',123,'fixture mailbox busy');return end
        local r=Game.mail[index];additem(r.id or 2589,r.n);table.remove(Game.mail,index)
        Game.event('MAIL_INBOX_UPDATE');Game.event('BAG_UPDATE_DELAYED')
      end
    """)


def test_seven_cloth_retry_after_fresh_mailbox_and_confirmation_credits_once(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      additem(2589,1);f.db.undelivered=7;Game.mail={{id=2589,n=7}};mailphase();f:Tick();native()
      assert(f.take.quantity==7 and f:Running() and f.take.last_error:find('fixture mailbox busy',1,true))
      Game.advance(10.1);f:Tick();assert(f.action.kind=='receipt_refresh');native();f:Tick()
      assert(f.action.kind=='take' and f.action.args.retry);native();f:Tick()
      assert(Game.takeCalls==2 and Game.refreshCalls==1 and f.db.stats.received==7 and f.db.undelivered==0)
      assert(not f.take and not f.db.receiving and f:Bag(2589)==8 and f:Running())
      f:Tick();assert(f.db.stats.received==7)
    """)


def test_legacy_receipt_recovers_after_reload_with_expired_or_restarted_gettime(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      additem(2589,1);f.db.undelivered=7;Game.mail={{id=2589,n=7}};mailphase();f:Tick();native()
      f.db.receiving.at=113177.9;f:Stop('user');tr:Initialize();Game.clock=2
      assert(f:Start());tr.db.worker_required=false;tr.workerReady=true;mailphase()
      f:Tick();assert(f:Running() and f.action.kind=='receipt_refresh');native();f:Tick();native();f:Tick()
      assert(Game.takeCalls==2 and f.db.stats.received==7 and not f.db.receiving)
    """)


def test_refresh_without_server_update_waits_and_does_not_repeat_stale_attachment(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      CheckInbox=function() Game.refreshCalls=Game.refreshCalls+1 end
      f.db.undelivered=7;Game.mail={{id=2589,n=7}};mailphase();f:Tick();native()
      Game.advance(11);f:Tick();native();f:Tick();assert(not f.action and Game.takeCalls==1)
      Game.advance(6);f:Tick();assert(f:Running() and Game.takeCalls==1 and f.take.last_error:find('MAIL_INBOX_UPDATE',1,true))
      Game.event('MAIL_INBOX_UPDATE');Game.advance(11);f:Tick();native();Game.event('MAIL_INBOX_UPDATE');f:Tick();native();f:Tick()
      assert(f.db.stats.received==7 and Game.takeCalls==2)
    """)


def test_shifted_mail_index_before_worker_click_never_takes_another_item(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      f.db.undelivered=7;Game.mail={{id=2589,n=7}};mailphase();f:Tick();native()
      Game.advance(11);f:Tick();native();f:Tick();assert(f.action.args.retry)
      table.insert(Game.mail,1,{id=2770,n=20})
      Game.click(function() f:ExecuteNative() end)
      assert(Game.takeCalls==1 and #Game.mail==2 and f:Bag(2770)==0)
      f:Tick();native();f:Tick();assert(f.action.args.index==2);native();f:Tick()
      assert(Game.takeCalls==2 and #Game.mail==1 and Game.mail[1].id==2770 and f.db.stats.received==7)
    """)


def test_late_receipt_between_retry_queue_and_worker_key_is_never_taken_twice(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      f.db.undelivered=7;Game.mail={{id=2589,n=7}};mailphase();f:Tick();native()
      Game.advance(11);f:Tick();native();f:Tick();assert(f.action.args.retry)
      additem(2589,7);table.remove(Game.mail,1);Game.event('MAIL_INBOX_UPDATE')
      Game.click(function() f:ExecuteNative() end);f:Tick()
      assert(Game.takeCalls==1 and f.db.stats.received==7 and f.db.undelivered==0)
    """)


def test_visible_inventory_with_unchanged_mail_cache_does_not_authorize_retry(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      f.db.undelivered=7;Game.mail={{id=2589,n=7}};mailphase();f:Tick();native();additem(2589,7)
      Game.advance(11);f:Tick();native();f:Tick()
      assert(not f.action and Game.takeCalls==1 and f:Running() and f.take)
      table.remove(Game.mail,1);Game.event('MAIL_INBOX_UPDATE');f:Tick()
      assert(f.db.stats.received==7 and not f.take)
    """)


def test_full_bags_retry_uses_space_in_existing_raw_stack(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      local info=C_Item.GetItemInfo
      C_Item.GetItemInfo=function(id) if id==2589 then return 'Raw','item:2589',1,1,1,'Trade Goods','Cloth',20 end;return info(id) end
      f.db.undelivered=7;Game.mail={{id=2589,n=7}};additem(2589,1);mailphase();f:Tick();native()
      for i=2,16 do additem(2770,20) end
      TakeInboxItem=function(index,slot)
        assert(Game.hardware);Game.takeCalls=Game.takeCalls+1;Game.inventory[1].n=Game.inventory[1].n+7;table.remove(Game.mail,index)
        Game.event('MAIL_INBOX_UPDATE');Game.event('BAG_UPDATE_DELAYED')
      end
      Game.advance(11);f:Tick();native();f:Tick();native();f:Tick()
      assert(f.db.stats.received==7 and f:Bag(2589)==8)
    """)


def test_repeated_native_take_error_keeps_running_and_logs_exact_error_without_spam(exchange):
    lua=flow(exchange);retrying_mail(lua)
    lua.execute("""
      f.db.undelivered=7;Game.mail={{id=2589,n=7}};mailphase()
      TakeInboxItem=function() Game.takeCalls=Game.takeCalls+1;error('fixture TakeInboxItem failure') end
      f:Tick();native();assert(f:Running() and f.take.last_error:find('fixture TakeInboxItem failure',1,true))
      for i=1,2 do Game.advance(i*10+.1);f:Tick();native();f:Tick();native() end
      local errors=0;for _,r in ipairs(f.db.log) do if r.kind=='receipt_error' then errors=errors+1 end end
      assert(Game.takeCalls==3 and errors==1 and f:Running() and f.db.undelivered==7)
    """)
