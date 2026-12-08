from test_trading_flow import flow, exchange, analytics_root


def turnover(exchange):
    lua=flow(exchange,start=False)
    lua.execute(r"""
      r=Cennik.TradingTurnover
      Cennik.initialized=true;Cennik.Automation.config.any_character=true
      f.db.config.turnover=true;f.db.config.vendor='FixtureVendor';f.db.config.action_delay=1
      Game.main=Cennik:CharacterName();Game.actor=Game.main
      Cennik.CharacterName=function() return Game.actor end
      Cennik.MarketBindingMatches=function() return true end
      assert(f:Start());tr.db.worker_required=false;tr.workerReady=true;Game.advance(4)
      MerchantFrame=CreateFrame('Frame');MerchantFrame:Hide()
      local originalInfo=C_Item.GetItemInfo
      C_Item.GetItemInfo=function(id)
        if id==2996 then return 'Output','item:2996',1,1,1,'Trade Goods','Cloth',20,nil,nil,100 end
        return originalInfo(id)
      end
      C_Container.UseContainerItem=function(bag,slot)
        assert(Game.hardware and MerchantFrame:IsShown())
        local row=Game.inventory[slot];assert(row.id==2996)
        if not Game.noSellAck then Game.inventory[slot]=nil;Game.money=Game.money+row.n*100 end
      end
      SetSendMailMoney=function(n) Game.draftMoney=n end
      SetSendMailCOD=function(n) Game.draftCOD=n end
      SendMailMoney=CreateFrame('Frame');SendMailMailButton=CreateFrame('Button')
      SendMailNameEditBox=CreateFrame('EditBox');SendMailSubjectEditBox=CreateFrame('EditBox');SendMailBodyEditBox=CreateFrame('EditBox')
      SendMailSendMoneyButton=CreateFrame('CheckButton');SendMailCODButton=CreateFrame('CheckButton')
      MoneyInputFrame_SetCopper=function(_,n) Game.formMoney=n end
      MoneyInputFrame_GetCopper=function() return Game.formMoney or 0 end
      SendMailFrame_CanSend=function() SendMailMailButton:Enable() end
      function SendMailMailButton:Click()
        assert(Game.hardware,'native send needs worker input')
        Game.nativeMailClicks=(Game.nativeMailClicks or 0)+1
        SetSendMailCOD(0);SetSendMailMoney(0)
        if SendMailSendMoneyButton:GetChecked() then SetSendMailMoney(MoneyInputFrame_GetCopper(SendMailMoney)) end
        SendMail(SendMailNameEditBox:GetText(),SendMailSubjectEditBox:GetText(),SendMailBodyEditBox:GetText())
      end
      GetInboxHeaderInfo=function(i)
        local m=Game.mail[i];if m then return nil,nil,m.sender,m.subject,m.money or 0,m.cod or 0,30,1 end
      end
      TakeInboxMoney=function(i)
        assert(Game.hardware);Game.money=Game.money+Game.mail[i].money;table.remove(Game.mail,i)
      end
      SendMail=function(who,subject)
        assert(Game.hardware and subject~='')
        Game.sent[#Game.sent+1]={who=who,subject=subject,money=Game.draftMoney or 0}
        Game.money=Game.money-30-(Game.draftMoney or 0)
        if not Game.noSendAck then Game.draft={};Game.draftMoney=0;Game.event('MAIL_SEND_SUCCESS') end
      end
      function change(actor)
        f.running=false;f.action=nil;f:ReleaseBinding();Game.actor=actor;Game.target=nil;Game.inventory={};Game.mail={}
        r.mode=nil;r.logout_at=nil;r.next_at=nil;r.merchant=false;r.mail_loaded_at=nil
        tr:Initialize();r:Bootstrap();assert(f:Running(),f:Status());tr.db.worker_required=false;tr.workerReady=true
      end
      function turn(seconds) Game.advance(seconds or 1.1);f:Tick() end
      function atmail()
        f.mailOpen=true;Game.event('MAIL_SHOW');f:Phase('mail');Game.advance(4)
      end
      function execute() Game.click(function() assert(f:ExecuteNative()) end) end
      function vendor()
        turn();assert(f.action and f.action.kind=='target_vendor',f:Status())
        Game.target='FixtureVendor';Game.click(function() f:TargetDone() end)
        MerchantFrame:Show();Game.event('MERCHANT_SHOW');turn()
      end
    """)
    return lua


def test_money_round_collects_sells_sends_returns_and_resumes_purchase(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:ProductSent({quantity=20});local subject=r:ProductSubject()
      assert(r:FinishMain());turn();assert(f.action.kind=='logout_alt' and f.action.switch_direction=='DOWN')
      local target=f.action.switch_target;Game.click(function() f:TargetDone() end);assert(not f.action)
      change('Receiver')
      assert(r:TargetHash('logout_alt')==target)
      Game.money=1000;Game.mail={{id=2996,n=20,sender=Game.main,subject=subject}};atmail();turn()
      assert(f.action.kind=='turnover_take');execute();turn()
      assert(r:State().received==20 and #Game.mail==0)
      turn();assert(r.mode=='seller_vendor');vendor()
      assert(f.action.kind=='turnover_sell');execute();turn();assert(Game.money==3000)
      assert(f:Bag(2996)==0 and not r:State().intent)
      turn();assert(r.mode=='seller_mail');atmail();turn();assert(r.mode=='seller_send')
      turn();assert(f.action.kind=='turnover_send_money');execute()
      assert(#Game.sent==1 and Game.sent[1].money==2970 and Game.sent[1].who==Game.main)
      assert(Game.sent[1].subject:find('Cennik gold ',1,true) and r.mode=='switch_main')
      turn();assert(f.action.kind=='logout_main' and f.action.switch_direction=='UP')
      Game.event('PLAYER_LOGOUT');assert(not f.db.turnover_original_config and not f.db.config.turnover)
      Game.click(function() f:TargetDone() end)
      local cashSubject=Game.sent[1].subject
      change(Game.main);Game.money=1000;Game.mail={{sender='Receiver',subject=cashSubject,money=2970}};atmail();turn()
      assert(f.action.kind=='turnover_money');execute();turn()
      assert(r:State().phase=='main' and r:State().rounds==1 and not r.mode)
      assert(Game.money==3970 and f:Running() and f.db.phase=='auction_target')
    """)


def test_alt_waits_for_current_round_mail_and_never_sells_unlisted_item(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:ProductSent({quantity=20});local subject=r:ProductSubject();r:FinishMain();change('Receiver')
      additem(2770,20);atmail();for i=1,5 do turn() end
      assert(not f.action and r.mode=='seller_mail' and #Game.sent==0)
      Game.mail={{id=2770,n=20,sender=Game.main,subject=subject},{id=2996,n=20,sender='Stranger',subject=subject},
        {id=2996,n=20,sender=Game.main,subject=subject,cod=1}}
      turn();assert(not f.action and #Game.mail==3 and f:Bag(2770)==20)
      Game.mail[4]={id=2996,n=20,sender=Game.main,subject=subject};turn();execute();turn();turn();vendor();execute();turn()
      assert(f:Bag(2770)==20 and f:Bag(2996)==0 and r:State().received==20)
    """)


def test_missing_vendor_or_wrong_character_never_runs_financial_action(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:FinishMain();change('Receiver');r:ToVendor();turn();Game.target='Other NPC'
      Game.click(function() f:TargetDone() end)
      assert(not f:Running() and not r:Active() and #Game.sent==0)
    """)


def test_ambiguous_money_send_persists_and_is_not_retried(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:FinishMain();change('Receiver');Game.money=3000;atmail();r.mode='seller_send'
      Game.noSendAck=true;turn();execute();assert(#Game.sent==1 and r:State().intent.kind=='send_money')
      Game.advance(21);f:Tick();assert(not f:Running() and #Game.sent==1)
      local ok,why=f:Start();assert(not ok and why:find('Почта проверена вручную',1,true))
      r:Bootstrap();assert(#Game.sent==1)
    """)


def test_turnover_defaults_off_fields_saved_and_exported_without_runtime(exchange):
    lua=flow(exchange,start=False)
    lua.execute(r"""
      assert(not f.db.config.turnover);f:Show();f.panel.turnover:SetChecked(true)
      f.panel.inputs.vendor:SetText('My vendor');f.panel.inputs.action_delay:SetText('3');assert(f:SaveForm())
      assert(f.db.config.turnover and f.db.config.vendor=='My vendor' and f.db.config.action_delay==3)
      local preview=Cennik:SettingsPreview(Cennik:SettingsExport());assert(preview.flow.vendor=='My vendor' and not preview.flow_turnover)
      f.db.config.action_delay=0;assert(not f:Validate(f.db.config,false))
    """)


def test_native_logout_receipt_is_addressed_and_stop_cancels_auto_resume(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      assert(r:FinishMain());turn();local nonce=f.action.nonce
      assert(not r:State().departed_nonce)
      Game.event('PLAYER_LOGOUT');assert(r:State().departed_nonce==nonce)
      assert(r:State().departed_character==r:TargetHash('logout_main'))
      f:Stop('User stop');assert(not r:Active());r:Bootstrap();assert(not f:Running())
    """)


def test_full_bags_sell_received_output_then_return_for_remaining_mail(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:ProductSent({quantity=40});local subject=r:ProductSubject();r:FinishMain();change('Receiver')
      for i=1,14 do additem(2770,20) end
      Game.mail={{id=2996,n=20,sender=Game.main,subject=subject},{id=2996,n=20,sender=Game.main,subject=subject}}
      atmail();turn();execute();turn();turn();assert(r.mode=='seller_vendor')
      vendor();execute();turn();turn();assert(r.mode=='seller_mail' and #Game.mail==1)
      assert(r:State().received==20 and #Game.sent==0 and f:Bag(2770)==280)
      atmail();turn();execute();turn();assert(r:State().received==40)
    """)


def test_paired_alt_can_resolve_hidden_realm_from_addressed_import_envelope(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      local s=r:State();s.realm='forever-eu-pvp';Game.actor=s.alt
      GetBuildInfo=function() return '1.60.1','fixture' end
      GetRealmName=function() return '' end;GetNormalizedRealmName=function() return '' end
      UnitGUID=function() return 'Player-0-ALT' end
      Cennik.db.realm_confirmations={}
      local b={market=s.market,faction=s.faction,client_family='forever',region='eu',ruleset='pvp',realm_names={'forever-eu-pvp'}}
      CennikImport={format_version=2,discovery={market_binding=b,automation={any_character=true,token=s.token},
        market_collector={workspace_id=s.workspace}}}
      assert(Cennik:RealmName()=='');r:RestoreRealm();assert(Cennik:RealmName()=='forever-eu-pvp')
      Cennik.db.realm_confirmations={};Game.actor='Unrelated';r:RestoreRealm();assert(Cennik:RealmName()=='')
    """)


def test_native_money_send_handles_delayed_api_readback_and_real_failed_balance(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:FinishMain();change('Receiver');Game.money=30400;atmail();r.mode='seller_send'
      GetSendMailMoney=function() return 0 end
      GetSendMailCOD=function() return nil end
      turn();execute()
      assert(Game.nativeMailClicks==1 and #Game.sent==1 and Game.sent[1].money==30370)
      assert(Game.money==0 and Game.sent[1].who==Game.main and Game.sent[1].subject~='')
      assert(r.mode=='switch_main' and not r:State().intent)
    """)


def test_money_preparation_error_keeps_exact_stage_and_does_not_create_send_intent(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:FinishMain();change('Receiver');Game.money=30400;atmail();r.mode='seller_send'
      MoneyInputFrame_SetCopper=function() error('fixture money field not ready') end
      turn();execute();local s=r:State()
      assert(not f:Running() and not s.intent and #Game.sent==0)
      assert(s.reason:find('подготовка формы',1,true) and s.reason:find('fixture money field not ready',1,true))
    """)


def test_native_send_error_records_exact_call_and_preserves_ambiguous_intent(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:FinishMain();change('Receiver');Game.money=30400;atmail();r.mode='seller_send'
      SendMailMailButton.Click=function() error('fixture SendMail refused') end
      turn();execute();local s=r:State()
      assert(not f:Running() and s.intent.protocol==2 and #Game.sent==0)
      assert(s.reason:find('штатная отправка',1,true) and s.reason:find('fixture SendMail refused',1,true))
      assert(not f:Start() and #Game.sent==0)
    """)


def test_money_game_error_is_in_timeout_and_recovery_resumes_alt_not_new_buy_cycle(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:FinishMain();change('Receiver');Game.money=30400;atmail();r.mode='seller_send'
      SendMailMailButton.Click=function() Game.event('UI_ERROR_MESSAGE',123,'fixture recipient not found') end
      turn();execute();Game.advance(21);f:Tick()
      local s=r:State();assert(s.reason:find('fixture recipient not found',1,true))
      assert(s.intent and not f:Start())
      assert(f:ReconcileMail());assert(f:Start());assert(r:Active() and r.mode=='seller_mail' and f.db.phase=='mail_target')
      assert(s.main==Game.main and f.db.config.recipient=='Receiver')
    """)


def test_new_configuration_cannot_discard_money_intent_or_unexpectedly_resume_old_round(exchange):
    lua=turnover(exchange)
    lua.execute(r"""
      r:FinishMain();change('Receiver');Game.money=30400;atmail();r.mode='seller_send'
      SendMailMailButton.Click=function() error('fixture blocked') end
      turn();execute();local cfg=Cennik:Clone(f.db.config)
      assert(not f:Configure(cfg) and r:State().intent)
      assert(f:ReconcileMail());assert(f:Configure(cfg));assert(not r:CanResume())
    """)
