local _,C=...
local F,T=C.TradingFlow,C.Trading
local R={}
C.TradingTurnover=R
local titles={switch_alt="Выход на твинка",switch_main="Возврат на основного",seller_mail="Твинк: получение продукции",
  seller_vendor="Твинк: продажа торговцу",seller_send="Твинк: отправка денег",main_money="Основной: получение денег"}
for k,v in pairs(titles) do F.phaseNames[k]=v end
local function invoke(fn,...)
  if type(fn)~="function" then return false end
  return pcall(fn,...)
end
local function hash(realm,name)
  local n=5381;for b in (realm..":"..name):gmatch(".") do n=(n*33+b:byte())%4294967296 end;return n
end
local function senderMatches(sender,name)
  return sender==name or type(sender)=="string" and sender:match("^(.-)%-")==name
end
function R:State() return C.db and C.db.flow_turnover end
function R:Active() local s=self:State();return s and s.active==true end
function R:Actor()
  local s=self:State();if not s then return end
  local name=C:CharacterName();if name==s.main then return "main" elseif name==s.alt then return "alt" end
end
function R:Status()
  local s=self:State();if not self:Active() or s.phase=="main" then return end
  local phase=titles[self.mode] or "Подключение персонажа"
  local reason=s.intent and "Жду ответ игры" or self.mode=="seller_mail" and ("Получено "..s.received.." / "..s.expected.." шт.")
    or self.mode=="main_money" and "Жду письмо с деньгами от "..s.alt or nil
  return "Цикл · "..phase..(reason and " · "..reason or "")
end
function R:CanResume()
  local s=self:State()
  return not self.resuming and s and not s.active and s.phase=="blocked" and self:Actor()=="alt"
    and s.config and s.token==(C.Automation and C.Automation.config and C.Automation.config.token)
    and s.realm==C:RealmName() and s.market==C.db.current_market and s.workspace==C.db.workspace_id
end
function R:Resume()
  local s=self:State()
  if not self:CanResume() then return false,"Нет остановленного оборота этого персонажа" end
  if s.intent then return false,"Сверьте денежное письмо и нажмите «Почта проверена вручную», затем «Продолжить оборот»" end
  s.active=true;s.phase="seller";s.reason=nil
  self:Bootstrap()
  return F:Running(),F.db.reason
end
-- The paired character inherits only the realm explicitly chosen for this run.
-- No other character, account, faction or market is inferred.
function R:RestoreRealm()
  local s=self:State();if not self:Active() or not self:Actor() or C:RealmName()~="" then return end
  local imported=CennikImport
  if imported and imported.format_version==2 then
    local envelope=imported;imported=C:Clone((envelope.routes or {})[s.realm..":"..C:CharacterName()] or envelope.discovery or {})
    for k,v in pairs(envelope.shared or {}) do if imported[k]==nil then imported[k]=v end end
  end
  local a=imported and imported.automation
  if not a or not a.any_character or a.token~=s.token then return end
  if imported.market_collector and imported.market_collector.workspace_id~=s.workspace then return end
  local bindings={};for _,b in ipairs(imported.market_catalog or {}) do bindings[#bindings+1]=b end
  if imported.market_binding then bindings[#bindings+1]=imported.market_binding end
  for _,b in ipairs(bindings) do
    if b.market==s.market and b.faction==s.faction and C:RealmAlias(b)==s.realm then C:ConfirmRealmIdentity(b,true);return end
  end
end
function R:Started(config)
  if self.resuming then return end
  self.mode=nil;self.logout_at=nil;self.send_ready=nil;self.vendor_fallback=nil
  if not config.turnover then return end
  local main=C:CharacterName()
  if main==config.recipient then F:Stop("Получатель должен быть твинком под основным персонажем");return end
  C.db.flow_turnover={active=true,phase="main",main=main,alt=config.recipient,realm=C:RealmName(),market=C.db.current_market,
    workspace=C.db.workspace_id,faction=string.lower(UnitFactionGroup("player") or ""),token=C.Automation.config.token,
    config=C:Clone(config),round=tostring(C:Now()).."-"..tostring(T.db.request or 0),expected=0,received=0,rounds=0}
end
function R:Stopped(reason)
  if self.resuming then return end
  local s=self:State();if s and s.active then s.active=false;s.reason=reason or "Остановлен пользователем" end
  if F.db.turnover_original_config then F.db.config=F.db.turnover_original_config;F.db.turnover_original_config=nil end
end
function R:Fail(reason)
  local s=self:State();if s then s.reason=reason;s.phase="blocked" end
  F:Log("turnover_error",{reason=reason});F:Stop(reason)
end
function R:Bootstrap()
  if not self:Active() or not C.initialized or not C.Automation or not C.Automation.config or GetTime()<3 then return end
  local s=self:State();local a=C.Automation.config
  if not self:Actor() or s.realm~=C:RealmName() or s.market~=C.db.current_market or s.workspace~=C.db.workspace_id
    or s.faction~=string.lower(UnitFactionGroup("player") or "") or s.token~=a.token or not a.any_character then
    if F.db then self:Fail("Оборот остановлен: загружен другой персонаж, рынок или подключение") end;return
  end
  if F:Running() then return end
  if C.db.pending or F.db.intent or s.intent and s.intent.kind=="send_money" then
    self:Fail("Оборот прерван незавершённой операцией; проверьте почту перед новым запуском");return
  end
  if self:Actor()=="alt" and s.phase~="switch_alt" and s.phase~="seller" or self:Actor()=="main" and s.phase~="main" and s.phase~="switch_main" and s.phase~="main_money" then
    self:Fail("Порядок персонажей изменился; оборот остановлен");return
  end
  if self:Actor()=="alt" and not F.db.turnover_original_config then F.db.turnover_original_config=C:Clone(F.db.config) end
  F.db.config=C:Clone(s.config)
  self.resuming=true;local ok,why=F:Start();self.resuming=false
  if not ok then self:Fail(why);return end
  self.logout_at=nil;self.vendor_fallback=nil;self.send_ready=nil
  if self:Actor()=="alt" then s.phase="seller";self.mode="seller_mail";F:Phase("mail_target")
  elseif s.phase~="main" then s.phase="main_money";self.mode="main_money";F:Phase("mail_target")
  else self.mode=nil end
  self.next_at=GetTime()+s.config.action_delay
  F:Log("turnover_resume",{reason=self:Actor()=="alt" and "Твинк подключён" or "Основной персонаж подключён"})
end
function R:ProductSubject()
  local s=self:State();if self:Active() and self:Actor()=="main" then return "Cennik goods "..s.round end
  return "Cennik: "..C.Items:Name(F.db.config.output_item)
end
function R:ProductSent(p)
  if self:Active() and self:Actor()=="main" then local s=self:State();s.expected=s.expected+p.quantity end
end
function R:FinishMain()
  if not self:Active() then return false end
  local s=self:State();s.phase="switch_alt";self.mode="switch_alt";F:Phase("switch_alt");self.next_at=GetTime()+s.config.action_delay
  return true
end
function R:TargetHash(kind)
  local s=self:State();return s and hash(s.realm,kind=="logout_alt" and s.alt or s.main)
end
function R:TargetDone()
  local a=F.action;if not a or not self:Active() then return false end
  self:Delay()
  if a.kind=="logout_alt" or a.kind=="logout_main" then
    if not F:Request() then return true end
    F:Consume();self.logout_at=GetTime();self.next_at=math.huge
    F:Log("character_switch",{reason=a.switch_direction=="DOWN" and "Основной → твинк" or "Твинк → основной"});return true
  end
  if a.kind~="target_vendor" then return false end
  if not F:Request() then return true end
  F:Consume()
  if UnitName("target")~=F.db.config.vendor then self:Fail("Торговец не найден. Проверьте имя в «Дополнительно» и позицию твинка");return true end
  self.vendor_target=true;self.opened_at=nil;self.next_at=GetTime()+F.db.config.action_delay;return true
end
function R:Delay() self.next_at=GetTime()+F.db.config.action_delay end
function R:MailRows(money)
  local s=self:State();local rows={}
  for i=1,(GetInboxNumItems and GetInboxNumItems() or 0) do
    local _,_,sender,subject,gold,cod=GetInboxHeaderInfo(i)
    if (cod or 0)==0 and senderMatches(sender,money and s.alt or s.main) then
      if money then
        if subject=="Cennik gold "..s.round and C:Integer(gold) then rows[#rows+1]={index=i,quantity=gold,subject=subject} end
      else
        for j=1,(ATTACHMENTS_MAX_RECEIVE or 16) do
          local link=GetInboxItemLink and GetInboxItemLink(i,j);local n=GetInboxItem and select(4,GetInboxItem(i,j))
          if link and tonumber(link:match("item:(%d+)"))==s.config.output_item and C:Integer(n) then
            rows[#rows+1]={index=i,slot=j,quantity=n,subject=subject,tagged=subject=="Cennik goods "..s.round}
          end
        end
      end
    end
  end
  return rows
end
function R:MailCount(p)
  local n=0;for _,r in ipairs(self:MailRows(p.kind=="money")) do
    if r.subject==p.subject and r.quantity==p.quantity then n=n+1 end
  end;return n
end
function R:ToMail(mode)
  self.mode=mode;self.vendor_target=nil;self.merchant=false;self.opened_at=nil
  invoke(CloseMerchant);F.native_interact_failed=false;F.opening=nil;F:Phase("mail_target");self:Delay()
end
function R:ToVendor()
  invoke(CloseMail);F.mailOpen=false;self.mode="seller_vendor";F:Phase("seller_vendor")
  self.vendor_target=nil;self.merchant=false;self.opened_at=nil;self:Delay()
end
function R:MoneyError(stage,detail,fields)
  local row=C:Clone(fields or {});row.stage=stage;row.reason=stage..": "..tostring(detail):sub(1,500)
  local s=self:State();if s and s.intent then s.intent.error=row.reason end
  F:Log("money_error",row);self:Fail("Денежное письмо · "..row.reason)
end
function R:SendMoney()
  local s=self:State();if not F.mailOpen then return end
  local draft,why=F:Draft()
  if not draft or #draft>0 then self:MoneyError("проверка письма",why or "Есть вложения",{recipient=s.main});return end
  local balance=GetMoney();local fee=GetSendMailPrice and GetSendMailPrice();local amount=fee and balance-fee
  if not C:Integer(fee,true) or not C:Integer(amount) then
    self:MoneyError("расчёт суммы","Недостаточно денег или неизвестна стоимость пересылки",{balance=balance,postage=fee});return
  end
  local button=SendMailMailButton
  if not button or type(button.Click)~="function" or not SendMailMoney or type(MoneyInputFrame_SetCopper)~="function"
    or type(MoneyInputFrame_GetCopper)~="function" or not SendMailNameEditBox or not SendMailSubjectEditBox
    or not SendMailSendMoneyButton or not SendMailCODButton then
    self:MoneyError("подготовка формы","Не загружены штатные поля отправки почты");return
  end
  local subject="Cennik gold "..s.round
  local ok,err=pcall(function()
    SendMailSendMoneyButton:SetChecked(true);SendMailCODButton:SetChecked(false)
    SendMailNameEditBox:SetText(s.main);SendMailSubjectEditBox:SetText(subject)
    if SendMailBodyEditBox then SendMailBodyEditBox:SetText("") end
    MoneyInputFrame_SetCopper(SendMailMoney,amount)
    if SendMailFrame_CanSend then SendMailFrame_CanSend() end
    for _,box in ipairs({SendMailNameEditBox,SendMailSubjectEditBox,SendMailBodyEditBox}) do if box and box.ClearFocus then box:ClearFocus() end end
  end)
  if not ok then self:MoneyError("подготовка формы",err);return end
  local form_amount=MoneyInputFrame_GetCopper(SendMailMoney)
  if SendMailNameEditBox:GetText()~=s.main or SendMailSubjectEditBox:GetText()~=subject or form_amount~=amount
    or not SendMailSendMoneyButton:GetChecked() or SendMailCODButton:GetChecked() then
    self:MoneyError("проверка формы","Игра изменила получателя, тему, сумму или режим письма",{requested=amount,form_amount=form_amount});return
  end
  if button.IsEnabled and not button:IsEnabled() then self:MoneyError("кнопка отправки","Штатная кнопка «Отправить» недоступна");return end
  -- The native handler reads the form, clears COD, commits its money and sends.
  -- GetSendMailMoney is not a readiness acknowledgement for this UI operation.
  s.intent={kind="send_money",quantity=amount,before=balance,postage=fee,recipient=s.main,subject=subject,
    at=C:Now(),stage="native_click",protocol=2}
  self.intent_at=GetTime()
  F:Log("money_prepared",{cost=amount,postage=fee,recipient=s.main,reason="Заполнены штатные поля; тема: "..subject})
  ok,err=pcall(button.Click,button,"LeftButton")
  if not ok and s.intent then self:MoneyError("штатная отправка",err,{cost=amount,recipient=s.main});return end
  if not self:Active() then return end
  if s.intent then
    s.intent.stage="awaiting_ack"
    F:Log("money_submitted",{cost=amount,recipient=s.main,reason="Нажата штатная кнопка; жду MAIL_SEND_SUCCESS"})
  end
end
function R:Execute(a)
  if not a.kind:match("^turnover_") then return false end
  if not self:Active() then return true end
  local s=self:State();local p=a.args or {};local ok=true
  if a.kind=="turnover_take" or a.kind=="turnover_money" then
    if not F.mailOpen then return true end
    local row;for _,r in ipairs(self:MailRows(a.kind=="turnover_money")) do
      if r.index==p.index and r.slot==p.slot and r.subject==p.subject and r.quantity==p.quantity then row=r;break end
    end
    if not row then return true end
    s.intent={kind=a.kind=="turnover_take" and "take" or "money",quantity=row.quantity,before=a.kind=="turnover_take" and F:Bag(s.config.output_item) or GetMoney(),
      subject=row.subject,tagged=row.tagged,at=C:Now()}
    s.intent.mail_count=self:MailCount(s.intent)
    self.intent_at=GetTime()
    if a.kind=="turnover_take" then ok=invoke(TakeInboxItem,row.index,row.slot) else ok=invoke(TakeInboxMoney,row.index) end
  elseif a.kind=="turnover_interact" then
    if not self.vendor_target or UnitName("target")~=s.config.vendor then return true end
    self.opened_at=GetTime();ok=invoke(InteractUnit,"target")
    if not ok then self.vendor_fallback=true;self.opened_at=nil end
  elseif a.kind=="turnover_sell" then
    if not self.merchant or UnitName("target")~=s.config.vendor or not MerchantFrame or not MerchantFrame:IsShown() then return true end
    local _,rows=F:Bag(s.config.output_item);local found
    for _,r in ipairs(rows) do if r.bag==p.bag and r.slot==p.slot and r.quantity==p.quantity then found=r;break end end
    if not found then return true end
    -- Never sell an item with no known vendor value, nor anything outside output_item.
    local get=C_Item and C_Item.GetItemInfo or GetItemInfo;local value=get and select(11,get(s.config.output_item))
    if value==nil then invoke(C_Item and C_Item.RequestLoadItemDataByID,s.config.output_item);self:Delay();return true end
    if not C:Integer(value) then self:Fail("У готового предмета нет известной цены продажи торговцу");return true end
    s.intent={kind="sell",quantity=p.quantity,before=F:Bag(s.config.output_item),money_before=GetMoney(),at=C:Now()};self.intent_at=GetTime()
    ok=invoke(C_Container and C_Container.UseContainerItem or UseContainerItem,p.bag,p.slot)
  elseif a.kind=="turnover_send_money" then
    self:SendMoney();self:Delay();return true
  end
  self:Delay()
  if not ok and s.intent then self:Fail("Игра не подтвердила операцию оборота; проверьте почту/сумки") end
  return true
end
function R:IntentTick()
  local s=self:State();local p=s.intent;if not p then return false end
  local done=false
  if p.kind=="take" then
    done=F:Bag(s.config.output_item)>=p.before+p.quantity and self:MailCount(p)<p.mail_count
    if done and p.tagged then s.received=s.received+p.quantity end
  elseif p.kind=="sell" then
    done=F:Bag(s.config.output_item)<=p.before-p.quantity and GetMoney()>p.money_before
  elseif p.kind=="money" then done=GetMoney()>=p.before+p.quantity and self:MailCount(p)<p.mail_count end
  if done then
    F:Log(p.kind=="sell" and "vendor_sold" or p.kind=="money" and "money_received" or "product_received",{quantity=p.quantity,cost=p.kind=="money" and p.quantity or nil})
    local kind=p.kind;s.intent=nil;self.intent_at=nil;self:Delay()
    if kind=="money" then
      if GetMoney()<=s.config.reserve+s.config.price then self:Fail("Полученных денег недостаточно для новой закупки с заданным резервом");return true end
      s.rounds=s.rounds+1;s.round=tostring(C:Now()).."-"..s.rounds;s.expected=0;s.received=0;s.phase="main"
      self.mode=nil;F.finishing=false;F:GoAuction();F:Log("turnover_round",{reason="Деньги получены; закупка продолжена"})
    end
  elseif GetTime()-(self.intent_at or GetTime())>20 or C:Now()-(p.at or C:Now())>120 then
    if p.kind=="send_money" then self:MoneyError("ожидание ответа",p.ui_error or "За 20 с нет MAIL_SEND_SUCCESS; повтор не отправлен",{cost=p.quantity,balance=GetMoney()})
    else self:Fail("Нет подтверждения операции «"..p.kind.."». Повтор не отправлен") end
  end
  return true
end
function R:Event(event,...)
  if not self:Active() or not F:Running() then return false end
  local s=self:State()
  if event=="PLAYER_LOGOUT" and (s.phase=="switch_alt" or s.phase=="switch_main") and s.logout_nonce then
    s.departed_nonce=s.logout_nonce;s.departed_character=hash(s.realm,C:CharacterName())
    if self:Actor()=="alt" and F.db.turnover_original_config then
      F.db.config=F.db.turnover_original_config;F.db.turnover_original_config=nil
    end
  elseif event=="MERCHANT_SHOW" then
    self.merchant=UnitName("target")==s.config.vendor;self.opened_at=nil
    if F.action and F.action.kind=="external_vendor" then F:Consume() end
    self:Delay();return true
  elseif event=="MERCHANT_CLOSED" then self.merchant=false
  elseif event=="MAIL_SHOW" then self.mail_loaded_at=GetTime();self:Delay()
  elseif event=="UI_ERROR_MESSAGE" and s.intent and s.intent.kind=="send_money" then
    local code,message=...;message=type(message)=="string" and message or tostring(code)
    if s.intent.ui_error~=message then
      s.intent.ui_error=message;F:Log("money_game_error",{reason=message,stage=s.intent.stage,cost=s.intent.quantity})
    end
  elseif (event=="ADDON_ACTION_BLOCKED" or event=="ADDON_ACTION_FORBIDDEN") and s.intent and s.intent.kind=="send_money" then
    local addon,api=...;self:MoneyError("защищённый вызов",tostring(api).." · "..tostring(addon));return true
  elseif event=="MAIL_SEND_SUCCESS" and s.intent and s.intent.kind=="send_money" then
    F:Log("money_sent",{cost=s.intent.quantity,recipient=s.main});s.sent_money=s.intent.quantity;s.intent=nil
    s.phase="switch_main";self.mode="switch_main";F:Phase("switch_main");self:Delay();F.clear_mail_focus=true;return true
  elseif (event=="MAIL_SEND_FAILED" or event=="MAIL_FAILED") and s.intent then
    if s.intent.kind=="send_money" then self:MoneyError("ответ почты",event..(s.intent.ui_error and " · "..s.intent.ui_error or ""))
    else self:Fail("Ошибка почты при обороте денег") end;return true
  end
  return false
end
function R:Tick()
  if not self:Active() then return false end
  local s=self:State()
  if self:IntentTick() then return true end
  if s.phase=="main" then return false end
  if self.logout_at and GetTime()-self.logout_at>120 then self:Fail("Не удалось выйти на выбор персонажей");return true end
  if GetTime()<(self.next_at or 0) or F.action then return true end
  if self.mode=="switch_alt" or self.mode=="switch_main" then
    if not self.logout_at then
      invoke(CloseMail);invoke(CloseMerchant);invoke(CloseAuctionHouse)
      F:Queue(self.mode=="switch_alt" and "logout_alt" or "logout_main")
    end
    return true
  end
  if F.db.phase=="mail_target" or F.db.phase=="mail_interact" then return false end
  if self.mode=="seller_vendor" then
    if not self.vendor_target then F:Queue("target_vendor");return true end
    if not self.merchant then
      if self.opened_at then
        if GetTime()-self.opened_at>8 then
          if self.vendor_fallback then self:Fail("Не открылся торговец. Проверьте позицию твинка и взаимодействие")
          else self.vendor_fallback=true;self.opened_at=nil end
        end
      elseif self.vendor_fallback then
        if F:Queue("external_vendor",nil,C.Automation.config.interact_key) then self.opened_at=GetTime() end
      else F:Queue("turnover_interact") end
      return true
    end
    local qty,rows=F:Bag(s.config.output_item)
    if rows[1] then F:Queue("turnover_sell",rows[1])
    elseif qty==0 then self:ToMail("seller_mail") end
    return true
  end
  if not F.mailOpen then F:Phase("mail_target");return true end
  if GetTime()-(self.mail_loaded_at or GetTime())<math.max(2,s.config.action_delay) then return true end
  if self.mode=="main_money" then
    local rows=self:MailRows(true)
    if rows[1] then F:Queue("turnover_money",rows[1]) end
  elseif self.mode=="seller_send" then F:Queue("turnover_send_money");return true
  else
    local qty,_,free=F:Bag(s.config.output_item);local rows=self:MailRows(false)
    if qty>0 and (free<=s.config.min_free or #rows==0) then self:ToVendor();return true end
    if rows[1] then
      if free==0 then self:Fail("Сумки твинка заполнены посторонними предметами; освободите место")
      else F:Queue("turnover_take",rows[1]) end
      return true
    end
    if qty==0 and s.received>=s.expected and GetTime()-(self.mail_loaded_at or GetTime())>=math.max(3,s.config.action_delay) then
      if MailFrameTab_OnClick then invoke(MailFrameTab_OnClick,nil,2) elseif SetSendMailShowing then invoke(SetSendMailShowing,true) end
      F.clear_mail_focus=true;self.mode="seller_send";F:Phase("seller_send");self:Delay()
      -- The next tick waits for focus to clear before touching the draft.
      return true
    end
  end
  local shown,total=GetInboxNumItems()
  if total and shown and total>shown and GetTime()>=(self.more_at or 0) then self.more_at=GetTime()+2;F:Queue("more_mail") end
  return true
end
