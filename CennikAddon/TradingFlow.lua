local _,C=...
local T=C.Trading
local F={}
C.TradingFlow=F
local defaults={raw_item=0,output_item=0,price=0,batch=100,idle_seconds=10,send_stacks=10,min_free=2,
  reserve=1000,recipient="",auctioneer="Auctioneer Jaxon",craft_key="F1",auction_key="",delivery_seconds=120,
  turnover=false,vendor="",action_delay=1}
local phases={stopped="Остановлен",auction="Закупка + крафт",auction_target="Выбираю аукциониста",auction_interact="Открываю аукцион",
  mail_target="Переключаюсь на почту",mail_interact="Открываю почту",mail="Получение / отправка",blocked="Нужна проверка"}
F.phaseNames=phases
local numberNames={price="цена за штуку",batch="лимит штук за одну покупку",idle_seconds="пауза покупок перед почтой",
  send_stacks="число готовых стаков для отправки",min_free="свободные ячейки сумок",reserve="запас денег",delivery_seconds="ожидание доставки"}
local function trim(s) return tostring(s or ""):match("^%s*(.-)%s*$") end
local function call(fn,...)
  if type(fn)~="function" then return false,"API недоступен" end
  local ok,result=pcall(fn,...);return ok,result
end
local function itemID(value)
  local text=trim(value);local id=tonumber(text) or tonumber(text:match("item:(%d+)"))
  if not id then
    local get=C_Item and C_Item.GetItemInfoInstant or GetItemInfoInstant
    if get then local ok,v=pcall(get,text);if ok then id=v end end
  end
  return C:Integer(id) and id or nil
end
function F:Validate(config,complete)
  if config~=nil and type(config)~="table" then return nil,"Неверные настройки цикла" end
  local out={};for k,v in pairs(defaults) do out[k]=config and config[k];if out[k]==nil then out[k]=v end end
  if type(out.turnover)~="boolean" then return nil,"Неверный переключатель оборота через твинка" end
  out.vendor=trim(out.vendor);out.action_delay=tonumber(out.action_delay)
  if #out.vendor>100 or out.vendor:find("[%c;]") then return nil,"Проверьте точное имя торговца" end
  if not C:Integer(out.action_delay) or out.action_delay>10 then return nil,"Задержка между действиями: от 1 до 10 секунд" end
  if complete and out.turnover and out.vendor=="" then return nil,"В «Дополнительно» укажите имя торговца на твинке" end
  if complete and out.turnover and trim(out.recipient)==C:CharacterName() and not (C.TradingTurnover and C.TradingTurnover.resuming) then return nil,"Получатель должен быть твинком под основным персонажем" end
  if complete and out.turnover and not (C.Automation and C.Automation.config and C.Automation.config.any_character) then
    return nil,"Для смены персонажей включите в Worker работу с любым персонажем и выполните /reload"
  end
  out.raw_item=itemID(out.raw_item) or 0;out.output_item=itemID(out.output_item) or 0
  for _,key in ipairs({"price","batch","idle_seconds","send_stacks","min_free","reserve","delivery_seconds"}) do
    out[key]=tonumber(out[key]);if not C:Integer(out[key],key=="price" or key=="reserve" or key=="min_free") then return nil,"Введите целое число: "..numberNames[key] end
  end
  if out.batch>100000 or out.idle_seconds>300 or out.send_stacks>1000 or out.min_free>100 or out.delivery_seconds>600 then return nil,"Слишком большие параметры цикла" end
  out.recipient=trim(out.recipient);out.auctioneer=trim(out.auctioneer);out.craft_key=trim(out.craft_key):upper();out.auction_key=trim(out.auction_key):upper()
  if #out.recipient>100 or out.recipient:find("[%c;]") or #out.auctioneer>100 or out.auctioneer:find("[%c;]") then return nil,"Проверьте имя получателя и аукциониста" end
  for _,key in ipairs({out.craft_key,out.auction_key}) do if key~="" and not key:match("^F[1-9]$") and not key:match("^F1[012]$") then return nil,"Клавиша: F1–F12" end end
  if complete and (out.raw_item==0 or out.output_item==0 or out.raw_item==out.output_item or out.price==0 or out.recipient=="" or out.auctioneer=="" or out.craft_key=="") then
    return nil,"Укажите сырьё и результат (ID/ссылка), максимум за штуку, получателя и аукциониста"
  end
  local a=C.Automation and C.Automation.config or {}
  if complete and (out.craft_key==a.trade_key or out.craft_key==a.reload_key or out.craft_key==a.interact_key
    or out.auction_key~="" and (out.auction_key==out.craft_key or out.auction_key==a.trade_key or out.auction_key==a.reload_key or out.auction_key==a.interact_key)) then
    local occupied=out.craft_key==a.trade_key and "покупками" or out.craft_key==a.reload_key and "/reload" or out.craft_key==a.interact_key and "взаимодействием"
    if occupied then return nil,"Клавиша крафта "..out.craft_key.." занята "..occupied.." Worker. Назначьте макрос крафта на другую клавишу" end
    return nil,"Запасная клавиша выбора цели должна отличаться от клавиш Worker и крафта"
  end
  return out
end
function F:Initialize()
  self.db=T.db.flow or {config=C:Clone(defaults),stats={}};T.db.flow=self.db
  if self.db.turnover_original_config and not (C.TradingTurnover and C.TradingTurnover:Active()) then
    self.db.config=self.db.turnover_original_config;self.db.turnover_original_config=nil
  end
  self.db.config=self:Validate(self.db.config,false) or C:Clone(defaults);self.db.stats=self.db.stats or {}
  self.running=false;self.action=nil;self.take=self.db.receiving;self.opening=nil;self.scope=T.scope;self.mailOpen=false;self.rule=nil;self.sent_at=nil;self.run_id=nil
  self.db.running=false;self.craft_preparing=nil;self.craft_init_started=nil;self.craft_armed=false;self.craft_active=false;self.craft_wait=nil;self.craft_started=nil;self.craft_settle_until=nil;self.raw_seen=nil
  self.mail_requested=nil;self.craft_attempts=0;self.craft_confirmed=false;self.craft_retry_at=nil;self.craft_retry_wait=nil
  self.recipe_cache=nil;self.clearing=nil;self.delivery_wait=nil;self.mail_retry_at=nil;self.recipe_wait=nil
  self.receipt_wait_at=nil;self.receipt_refresh=nil;self.receipt_needs_refresh=self.take~=nil;self.inbox_revision=0
  self:InstallCraftGuard()
  if self.db.intent then self.db.phase="blocked";self.db.reason="Сверьте незавершённую отправку почты; повтор заблокирован"
  else self.db.phase="stopped" end
end
function F:Running() return self.running==true and self.scope==T:Scope() end
function F:Status()
  local turnover=C.TradingTurnover and C.TradingTurnover:Status();if turnover then return turnover end
  local reason=self.db and self.db.reason
  if self:Running() and self.take then reason=self.receipt_reason or "Получаю "..self.take.quantity.." шт.; жду ответ почты и сумки"
  elseif self:Running() and self.db.phase=="auction" then
    local count,missing=self:ReagentCount()
    reason=self.mail_requested and self.mail_requested.reason
      or self.craft_retry_wait and "Крафт ещё не начался; повторю F2 автоматически"
      or self.delivery_wait and "Жду доставку купленного; почту проверю повторно"
      or self.bags_wait and "Сумки заполнены; освободите место, цикл продолжится сам"
      or count==0 and missing or self.recipe_wait and "Жду готовность рецепта; откройте нужную профессию" or nil
    if not reason then
      local price=self.last_minimum;local limit=self.db.config.price
      if price and price>limit then reason="Жду цену: сейчас "..GetMoneyString(price,true)..", максимум "..GetMoneyString(limit,true) end
    end
  end
  return "Цикл · "..(phases[self.db and self.db.phase] or "Остановлен")..(reason and " · "..reason or "")
end
function F:Log(kind,fields)
  local row=C:Clone(fields or {});row.kind=kind;row.at=C:Now();self.db.log=self.db.log or {}
  self.db.log[#self.db.log+1]=row;if #self.db.log>100 then table.remove(self.db.log,1) end
end
function F:Phase(phase,reason)
  if self.db.phase~=phase then self:Log("phase",{phase=phase,reason=reason}) end
  self.db.phase=phase;self.db.reason=reason;self.phase_at=GetTime()
end
function F:ReleaseBinding()
  if self.owner and ClearOverrideBindings and not (InCombatLockdown and InCombatLockdown()) then ClearOverrideBindings(self.owner) end
  if T.db.enabled then T:BindInput() end
end
function F:Stop(reason,internal)
  if not self.db then return end
  if C.TradingTurnover then C.TradingTurnover:Stopped(reason) end
  self.running=false;self.db.running=false;self.action=nil;self.opening=nil;self.craft_wait=nil;self.craft_preparing=nil;self.craft_init_started=nil;self.craft_armed=false;self.craft_active=false;self.craft_started=nil;self.clearing=nil;self.mail_requested=nil;self.craft_retry_wait=nil
  T.db.auto_rules.flow_raw=nil
  if T.action and T.action.lot and T.action.lot.flow_token then T.action=nil end
  if self.rule then self.rule.enabled=false end
  self:ReleaseBinding();self:Phase(self.db.intent and "blocked" or "stopped",reason or "Остановлен пользователем")
  if not internal then T:Enable(false) end
end
function F:Configure(config)
  local turnover=C.TradingTurnover and C.TradingTurnover:State()
  if turnover and turnover.intent then return false,"Сначала сверьте незавершённую операцию оборота" end
  if self:Running() or self.db.intent or C.db.pending and C.db.pending.flow_token then return false,"Остановите цикл и завершите отправку перед изменением настроек" end
  local clean,why=self:Validate(config,false);if not clean then return false,why end
  if (self.db.undelivered or 0)>0 and clean.raw_item~=self.db.config.raw_item then return false,"Сначала получите уже купленное сырьё" end
  if self.db.receiving and (clean.raw_item~=self.db.config.raw_item or clean.output_item~=self.db.config.output_item) then return false,"Завершите получение почты перед сменой предметов" end
  self.db.config=clean
  if C.TradingTurnover and C.TradingTurnover:CanResume() then turnover.phase="cancelled" end
  return true
end
function F:Bag(item)
  local list={};local total,free=0,0
  local api=C_Container or {};local slots=api.GetContainerNumSlots or GetContainerNumSlots
  local info=api.GetContainerItemInfo or GetContainerItemInfo
  local reagent=Enum and Enum.BagIndex and Enum.BagIndex.ReagentBag
  local last=math.max(tonumber(NUM_BAG_SLOTS) or 4,tonumber(NUM_TOTAL_EQUIPPED_BAG_SLOTS) or 0,
    tonumber(REAGENTBAG_CONTAINER) or 0,tonumber(reagent) or 0)
  for bag=0,last do
    local ok,count=call(slots,bag)
    if ok and type(count)=="number" and count>0 then
      if api.GetContainerNumFreeSlots then local valid,n=call(api.GetContainerNumFreeSlots,bag);if valid and type(n)=="number" then free=free+n end end
      for slot=1,count do
        local value=info and info(bag,slot)
        if type(value)=="table" then
          local id=value.itemID
          if not id and api.GetContainerItemID then id=api.GetContainerItemID(bag,slot) end
          if id==item then
            local n=value.stackCount or 0;total=total+n
            if not value.isLocked and not value.isBound then list[#list+1]={bag=bag,slot=slot,quantity=n,item_id=item} end
          end
        end
      end
    end
  end
  return total,list,free
end
function F:ReceiptInventoryReady(p)
  local raw=self:Bag(self.db.config.raw_item);local output=self:Bag(self.db.config.output_item)
  if raw>=p.before+p.quantity then return true,raw,0 end
  -- The existing craft queue may consume delivered raw while the mailbox is open.
  -- Credit only a known fixed-yield recipe, using actual output visible in bags.
  local recipe=self:Recipe();local need=0
  if recipe and C:Integer(recipe.qty_min) and recipe.qty_min==recipe.qty_max then
    for _,input in ipairs(recipe.inputs) do if input.item_id==self.db.config.raw_item then need=need+input.quantity end end
    local made=math.max(0,output-(p.output_before or output));local yield=recipe.qty_min
    if (raw-p.before)*yield+made*need>=p.quantity*yield then return true,raw,made end
  end
  return false,raw,0
end
function F:ReceiptError(stage,message)
  local p=self.take;if not p then return end
  local reason=stage..": "..tostring(message or "Нет ответа"):sub(1,500)
  p.last_error=reason;self.receipt_reason="Получаю "..p.quantity.." шт. · "..reason.."; повторю после проверки почты"
  if p.logged_error~=reason then
    p.logged_error=reason;self:Log("receipt_error",{quantity=p.quantity,reason=reason,attempt=p.attempts or 1})
  end
end
function F:ReceiptCanFit(quantity)
  local _,rows,free=self:Bag(self.db.config.raw_item)
  if free>0 then return true end
  local get=C_Item and C_Item.GetItemInfo or GetItemInfo
  local stack=get and select(8,get(self.db.config.raw_item));local space=0
  if C:Integer(stack) then for _,r in ipairs(rows) do space=space+math.max(0,stack-r.quantity) end end
  return space>=quantity
end
function F:ReceiptTick()
  local p=self.take;if not p then return false end
  local now=GetTime();local removed=self:FingerprintCount(p.fingerprint)<p.count
  local visible,raw,made=self:ReceiptInventoryReady(p)
  if removed and visible then
    self.db.stats.received=(self.db.stats.received or 0)+p.quantity;self.db.undelivered=math.max(0,(self.db.undelivered or 0)-p.quantity)
    self:Log("received",{item_id=self.db.config.raw_item,quantity=p.quantity,raw_in_bags=raw,crafted_during_take=made,inventory_confirmed=true})
    self.take=nil;self.db.receiving=nil;self.receipt_wait_at=nil;self.receipt_refresh=nil;self.receipt_needs_refresh=nil;self.receipt_reason=nil
    self.mail_empty_at=nil;self.delivery_wait=nil;self.mail_retry_at=nil;return false
  end
  self.receipt_wait_at=self.receipt_wait_at or now
  if removed then
    self.receipt_reason="Получаю "..p.quantity.." шт.; вложение снято, жду обновления сумок"
    if now-self.receipt_wait_at>10 and not p.inventory_wait_logged then
      p.inventory_wait_logged=true;self:Log("inventory_wait",{quantity=p.quantity,raw_in_bags=raw,reason="Вложение исчезло из письма; жду появления предметов в сумках"})
    end
    return true
  end
  local delay=math.min(30,10*(p.attempts or 1))
  if not self.receipt_needs_refresh and now-self.receipt_wait_at<delay then return true end
  if self.action then return true end
  local refresh=self.receipt_refresh
  if not refresh then
    self:Queue("receipt_refresh",{fingerprint=p.fingerprint});return true
  end
  local fresh=(self.inbox_revision or 0)>refresh.revision or refresh.direct and now-refresh.at>=1
  if not fresh then
    if now-refresh.at>=5 then
      self.receipt_refresh=nil;self.receipt_needs_refresh=false;self.receipt_wait_at=now
      self:ReceiptError("обновление почты","Нет MAIL_INBOX_UPDATE; проверю снова")
    end
    return true
  end
  -- Visible inventory with a still-cached identical letter is ambiguous: refresh,
  -- never take another attachment until the mailbox catches up.
  if visible then
    self.receipt_reason="Получаю "..p.quantity.." шт.; предметы в сумках, жду обновления письма"
    self.receipt_refresh=nil;self.receipt_needs_refresh=false;self.receipt_wait_at=now;return true
  end
  if not self:ReceiptCanFit(p.quantity) then
    self.receipt_reason="Получаю "..p.quantity.." шт.; освободите место в сумках, продолжу автоматически"
    self.receipt_refresh=nil;self.receipt_needs_refresh=false;self.receipt_wait_at=now;return true
  end
  local found;for _,r in ipairs(self:Inbox()) do if r.fingerprint==p.fingerprint and r.quantity==p.quantity then found=r;break end end
  if found then found.retry=true;self:Queue("take",found) end
  return true
end
function F:BudgetTick()
  local money=GetMoney();local c=self.db.config;local finishing=money<=c.reserve+c.price
  if finishing~=self.finishing then
    self.finishing=finishing
    self:Log(finishing and "reserve_reached" or "reserve_replenished",{money=money,reserve=c.reserve,
      reason="Баланс "..GetMoneyString(money,true).."; резерв "..GetMoneyString(c.reserve,true)})
  end
end
function F:StackSize()
  local get=C_Item and C_Item.GetItemInfo or GetItemInfo
  local n=get and select(8,get(self.db.config.output_item))
  return C:Integer(n) and n or nil
end
function F:CanSendOutput()
  local n,_,free=self:Bag(self.db.config.output_item);local stack=self:StackSize()
  if not stack then if C_Item and C_Item.RequestLoadItemDataByID then C_Item.RequestLoadItemDataByID(self.db.config.output_item) end;return false end
  return n>0 and (n>=self.db.config.send_stacks*stack or free<=self.db.config.min_free or self.finishing and self:CraftExhausted() and not self:CraftBusy())
end
function F:MailDue()
  if not self:Running() or self.db.phase~="auction" then return end
  local c=self.db.config;local output,_,free=self:Bag(c.output_item)
  if self.take then return "Завершаю получение сырья",self.take.quantity end
  if self:CanSendOutput() then
    local stack=self:StackSize();local target=stack and stack*c.send_stacks
    return target and "Готово для отправки: "..output.." / "..target.." шт." or "Готовое пора отправлять",output,target
  end
  if (self.session_buys>0 or (self.db.undelivered or 0)>0) and free>c.min_free
    and GetTime()-self.last_spend>=c.idle_seconds and GetTime()>=(self.mail_retry_at or 0) then
    return "Пауза покупок: забираю сырьё",output
  end
  if self.finishing and not self:CraftBusy() and self:CraftExhausted() then return "Завершаю цикл по резерву денег",output end
end
function F:PlanMail()
  if C.db.pending then return self.mail_requested~=nil end
  local reason,output,target=self:MailDue()
  if reason and not self.mail_requested then
    self.mail_requested={reason=reason,at=GetTime()}
    self:Log("mail_due",{reason=reason,quantity=output,threshold=target})
  end
  if self.mail_requested and T.action and T.action.kind=="buy" and T.action.lot and T.action.lot.flow_token==self.run_id then
    T.action=nil;T.prices[self.db.config.raw_item]=nil
  end
  return self.mail_requested~=nil
end
function F:Rule()
  if not self.db then return end
  local c=self.db.config;local bought=self.db.stats.bought or 0
  self.rule=self.rule or {definition={id="flow_raw",market=C.db.current_market,mode="limit"},stock=0,bought=bought,spent=0,own_bought=bought,own_spent=0}
  local r=self.rule;r.definition.item_id=c.raw_item;r.definition.unit_limit_copper=c.price;r.goal=bought+c.batch;r.bought=bought
  r.enabled=self:Running() and self.db.phase=="auction" and self:CanBuy()
  return r
end
function F:Authorize(lot)
  if not lot.flow_token then return true end
  local c=self.db.config
  if not self:Running() or self.run_id~=lot.flow_token or self.db.phase~="auction" or not self:CanBuy()
    or lot.item_id~=c.raw_item or not lot.key or lot.key.itemID~=c.raw_item or lot.unit_price>c.price
    or not C:Integer(lot.quantity) or lot.quantity>c.batch or lot.cost>lot.quantity*c.price
    or lot.cost>math.max(0,GetMoney()-c.reserve) then return false,"FLOW_CONDITIONS_CHANGED" end
  return true
end
function F:PurchaseFinished(p,state)
  if not p.flow_token or not self.db then return end
  if state=="bought" then
    self.db.stats.bought=(self.db.stats.bought or 0)+p.quantity;self.db.stats.spent=(self.db.stats.spent or 0)+p.cost
    self.db.undelivered=(self.db.undelivered or 0)+p.quantity
    self.last_spend=GetTime();self.session_buys=(self.session_buys or 0)+p.quantity
    self:Log("bought",{item_id=p.item_id,quantity=p.quantity,cost=p.cost})
  end
  self.next_search=GetTime()
end
function F:BuildButtons()
  if self.owner then return true end
  if not SetOverrideBindingClick or not ClearOverrideBindings then return false,"Клиент не поддерживает привязку защищённых кнопок" end
  self.owner=CreateFrame("Frame",nil,UIParent)
  self.native=CreateFrame("Button","CennikFlowNativeButton",UIParent);self.native:RegisterForClicks("AnyUp")
  self.native:SetScript("OnClick",function() F:ExecuteNative() end)
  self.target=CreateFrame("Button","CennikFlowTargetButton",UIParent,"SecureActionButtonTemplate");self.target:RegisterForClicks("AnyUp");self.target:SetAttribute("useOnKeyDown",false)
  self.target:SetScript("PreClick",function(button)
    local a=F:Request()
    if not a or a.kind~="target_auction" and a.kind~="target_mail" and a.kind~="target_vendor" and a.kind~="logout_alt" and a.kind~="logout_main" then button:SetAttribute("type",nil) end
  end)
  self.target:SetScript("PostClick",function() F:TargetDone() end)
  return true
end
function F:Start()
  if C.TradingTurnover and C.TradingTurnover:CanResume() then return C.TradingTurnover:Resume() end
  local turnover=C.TradingTurnover and C.TradingTurnover:State()
  if turnover and turnover.intent and not C.TradingTurnover.resuming then return false,"Проверьте незавершённую операцию оборота и нажмите «Почта проверена вручную»" end
  if self.db.intent then return false,"Сначала сверьте незавершённую отправку почты" end
  if C.db.pending or T.search or C.Sniper.current then return false,"Дождитесь текущей покупки или поиска" end
  local c,why=self:Validate(self.db.config,true);if not c then return false,why end
  if not C.Automation or not C.Automation.config or not C.Automation.config.auto_trade then return false,"Подключите торговлю в Worker и выполните /reload" end
  if InCombatLockdown and InCombatLockdown() then return false,"Завершите бой" end
  local ok,reason=self:BuildButtons();if not ok then return false,reason end
  T:StopAll();C.Sniper:Pause();self.db.config=c
  if not T:Enable(true) then return false,T.message end
  self.mail_requested=nil;self.craft_attempts=0;self.craft_confirmed=false;self.craft_retry_at=nil;self.craft_retry_wait=nil
  self.recipe_cache=nil;self.clearing=nil;self.delivery_wait=nil;self.mail_retry_at=nil;self.recipe_wait=nil;self.bags_wait=nil;self.last_minimum=nil
  self.scope=T.scope;self.run_id=tostring(C:Now())..":"..tostring(GetTime());self.worker_token=C.Automation.config.token
  self.running=true;self.db.running=true;self.action=nil;self.take=self.db.receiving;self.opening=nil;self.finishing=false
  self.receipt_wait_at=GetTime();self.receipt_refresh=nil;self.receipt_needs_refresh=self.take~=nil;self.receipt_reason=nil
  self.last_spend=GetTime();self.session_buys=0;self.next_search=0;self.craft_wait=nil;self.next_craft=0
  self.output_seen=self:Bag(c.output_item);self.clear_mail_focus=nil;self.craft_preparing=nil;self.craft_init_started=nil;self.craft_armed=false;self.craft_active=false;self.craft_started=nil;self.craft_settle_until=nil;self.raw_seen=self:Bag(c.raw_item);self.craft_failures=0;self.mail_empty_at=nil;self.native_interact_failed=false;self.shipping=false;self.draft_owned=false;self.attach=nil
  T.db.auto_rules.flow_raw=true;self.db.undelivered=self.db.undelivered or 0
  self:Phase(C.Adapter:Open() and "auction" or "auction_target")
  self:Log("started",{raw_item=c.raw_item,output_item=c.output_item,recipient=c.recipient})
  if C.TradingTurnover then C.TradingTurnover:Started(c) end
  return true
end
function F:Ready()
  return self:Running() and C:MarketBindingMatches(C.db.current_market) and not (InCombatLockdown and InCombatLockdown())
    and not (GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus()) and not (CursorHasItem and CursorHasItem()) and not T:ManualBusy()
    and C.Automation and C.Automation.config and C.Automation.config.token==self.worker_token
end
function F:Request()
  if self.action and self.action.kind=="craft" then self:PollCraft() end
  local a=self.action
  if not a or not self:Ready() or C.db.pending or T:WorkerStatus() then return end
  if a.run_id~=self.run_id or a.scope~=T:Scope() then self:Stop("Изменился персонаж или контекст");return end
  if GetTime()-a.created>3 then self:Stop("Игра не подтвердила действие: "..a.label);return end
  return a
end
function F:Queue(kind,args,key)
  if self.action or C.db.pending or T.action or T.search or C.Sniper.current then return false end
  T.db.request=((T.db.request or 0)%4294967295)+1
  local a={kind=kind,args=args,nonce=T.db.request,created=GetTime(),run_id=self.run_id,scope=self.scope,
    input_key=key or C.Automation.config.trade_key or "F7",flow=true,label="Цикл: "..kind}
  self.action=a
  self:ReleaseBinding()
  if kind=="target_auction" or kind=="target_mail" or kind=="target_vendor" or kind=="logout_alt" or kind=="logout_main" then
    self.target:SetAttribute("unit",nil);self.target:SetAttribute("macrotext",nil)
    if kind=="logout_alt" or kind=="logout_main" then
      self.target:SetAttribute("type","macro");self.target:SetAttribute("macrotext","/logout")
      a.switch_direction=kind=="logout_alt" and "DOWN" or "UP"
      a.switch_target=C.TradingTurnover:TargetHash(kind)
      a.switch_delay=self.db.config.action_delay
      C.TradingTurnover:State().logout_nonce=a.nonce
    elseif kind=="target_vendor" then
      self.target:SetAttribute("type","macro");self.target:SetAttribute("macrotext","/targetexact "..self.db.config.vendor)
    elseif kind=="target_mail" then
      self.target:SetAttribute("type","macro");self.target:SetAttribute("macrotext","/cleartarget")
    elseif args and args.macro then
      self.target:SetAttribute("type","macro");self.target:SetAttribute("macrotext","/targetexact "..self.db.config.auctioneer)
    else self.target:SetAttribute("type","target");self.target:SetAttribute("unit",self.db.config.auctioneer) end
    SetOverrideBindingClick(self.owner,true,a.input_key,"CennikFlowTargetButton","LeftButton")
  elseif not key then SetOverrideBindingClick(self.owner,true,a.input_key,"CennikFlowNativeButton","LeftButton") end
  return true
end
function F:Consume()
  local a=self.action;self.action=nil;self:ReleaseBinding();return a
end
function F:TargetDone()
  if C.TradingTurnover and C.TradingTurnover:TargetDone() then return end
  local a=self:Request();if not a or a.kind~="target_auction" and a.kind~="target_mail" then return end
  self:Consume()
  if a.kind=="target_mail" then
    if UnitExists and UnitExists("target") then self.clearing={at=GetTime(),attempt=a.args and a.args.attempt or 1}
    else self.clearing=nil;self:Phase("mail_interact") end
  elseif UnitName and UnitName("target")==self.db.config.auctioneer then self:Phase("auction_interact")
  elseif not (a.args and a.args.macro) then self:Queue("target_auction",{macro=true})
  elseif self.db.config.auction_key~="" then self:Queue("external_auction",nil,self.db.config.auction_key)
  else self:Stop("Не найден аукционист. Укажите точное имя или резервную клавишу макроса выбора цели") end
end
function F:Draft()
  local items={};local total=0
  for i=1,(ATTACHMENTS_MAX_SEND or 12) do
    local link=GetSendMailItemLink and GetSendMailItemLink(i)
    local n=GetSendMailItem and select(4,GetSendMailItem(i))
    local name=GetSendMailItem and GetSendMailItem(i)
    if not link and (name or n and n>0) then return nil,"Дождитесь загрузки данных вложения; отправка заблокирована" end
    if link then
      local id=tonumber(link:match("item:(%d+)"));if id~=self.db.config.output_item or not C:Integer(n) then return nil,"В письме посторонний или неизвестный предмет" end
      items[#items+1]={slot=i,item_id=id,quantity=n};total=total+n
    end
  end
  if GetSendMailMoney and (GetSendMailMoney() or 0)>0 or GetSendMailCOD and (GetSendMailCOD() or 0)>0 then return nil,"В письме есть деньги или наложенный платёж" end
  return items,total
end
function F:Inbox()
  local list={};local total=0
  for index=1,(GetInboxNumItems and GetInboxNumItems() or 0) do
    local _,_,sender,subject,_,cod=GetInboxHeaderInfo(index)
    local kind=GetInboxInvoiceInfo and GetInboxInvoiceInfo(index)
    if kind=="buyer" and (cod or 0)==0 then
      for slot=1,(ATTACHMENTS_MAX_RECEIVE or 16) do
        local link=GetInboxItemLink and GetInboxItemLink(index,slot)
        local id=link and tonumber(link:match("item:(%d+)"));local n=GetInboxItem and select(4,GetInboxItem(index,slot))
        if id==self.db.config.raw_item and C:Integer(n) then
          local fingerprint=table.concat({sender or "",subject or "",kind,link,n},"|")
          list[#list+1]={index=index,slot=slot,fingerprint=fingerprint,quantity=n};total=total+n
        end
      end
    end
  end
  return list,total
end
function F:FingerprintCount(fp)
  local count=0;for _,r in ipairs(self:Inbox()) do if r.fingerprint==fp then count=count+1 end end;return count
end
function F:ExecuteNative()
  local a=self:Request();if not a then return false end
  self:Consume();local c=self.db.config
  if C.TradingTurnover and C.TradingTurnover:Execute(a) then return true end
  if a.kind=="interact" then
    self.opening={phase=self.db.phase,at=GetTime(),fallback=a.args and a.args.fallback}
    local unit=self.db.phase=="auction_interact" and "target" or "softinteract"
    local ok=call(InteractUnit,unit)
    if not ok then self.native_interact_failed=true;self.opening=nil end
  elseif a.kind=="receipt_refresh" then
    if not self.mailOpen or not self.take or self.take.fingerprint~=a.args.fingerprint then return false end
    self.receipt_refresh={at=GetTime(),revision=self.inbox_revision or 0,direct=type(CheckInbox)~="function"}
    if MailFrameTab_OnClick then call(MailFrameTab_OnClick,nil,1) elseif SetSendMailShowing then call(SetSendMailShowing,false) end
    self.clear_mail_focus=true
    if CheckInbox then local ok,why=call(CheckInbox);if not ok then self:ReceiptError("CheckInbox",why) end end
  elseif a.kind=="take" then
    if not self.mailOpen then return false end
    if a.args.retry and (not self.take or self:FingerprintCount(self.take.fingerprint)<self.take.count or self:ReceiptInventoryReady(self.take)) then return false end
    local found;for _,row in ipairs(self:Inbox()) do if row.index==a.args.index and row.slot==a.args.slot and row.fingerprint==a.args.fingerprint then found=row;break end end
    if not found then self.receipt_refresh=nil;self.receipt_needs_refresh=true;return false end
    if a.args.retry then
      self.take.attempts=(self.take.attempts or 1)+1;self.take.count=self:FingerprintCount(found.fingerprint)
      local p=self.take
      if p.attempts<=3 or not self.receipt_retry_log_at or GetTime()-self.receipt_retry_log_at>=60 then
        self.receipt_retry_log_at=GetTime();self:Log("receipt_retry",{quantity=p.quantity,attempt=p.attempts,reason="Вложение ещё в почте; повтор после свежей проверки"})
      end
    else
      self.take={fingerprint=found.fingerprint,count=self:FingerprintCount(found.fingerprint),quantity=found.quantity,at=GetTime(),attempts=1,
        before=self:Bag(c.raw_item),output_before=self:Bag(c.output_item)}
    end
    self.db.receiving=self.take
    self.receipt_wait_at=GetTime();self.receipt_refresh=nil;self.receipt_needs_refresh=false;self.receipt_reason=nil
    local ok,why=call(TakeInboxItem,found.index,found.slot);if not ok then self:ReceiptError("TakeInboxItem",why) end
  elseif a.kind=="attach" then
    if not self.mailOpen or CursorHasItem and CursorHasItem() then self:Stop("Проверьте почту и предмет на курсоре");return false end
    local items,why=self:Draft();if not items then self:Stop(why);return false end
    local _,rows=self:Bag(c.output_item);local found
    for _,row in ipairs(rows) do if row.bag==a.args.bag and row.slot==a.args.slot and row.quantity==a.args.quantity then found=row;break end end
    if not found then return false end
    local used={};for _,i in ipairs(items) do used[i.slot]=true end;local slot
    for i=1,(ATTACHMENTS_MAX_SEND or 12) do if not used[i] then slot=i;break end end
    if not slot then return false end
    self.attach={at=GetTime(),before=#items,quantity=found.quantity}
    local ok=call(C_Container and C_Container.PickupContainerItem or PickupContainerItem,found.bag,found.slot)
    if ok then ok=call(ClickSendMailItemButton,slot) end
    if not ok or CursorHasItem and CursorHasItem() then self:Stop("Не удалось прикрепить готовый предмет; проверьте курсор");return false end
    self.draft_owned=true
  elseif a.kind=="send" then
    if not self.mailOpen then return false end
    local items,n=self:Draft();local postage=GetSendMailPrice and GetSendMailPrice()
    if not items or not self.draft_owned or #items==0 or not C:Integer(postage,true) or GetMoney()<postage then self:Stop("Проверьте письмо, вложения и деньги на пересылку");return false end
    if n~=a.args.quantity or c.recipient~=a.args.recipient then self:Stop("Письмо изменилось до отправки");return false end
    self.db.intent={at=C:Now(),nonce=a.nonce,recipient=c.recipient,item_id=c.output_item,quantity=n,status="sent",run_id=self.run_id}
    self.sent_at=GetTime() -- set before the API: synchronous success/failure is possible
    local subject=C.TradingTurnover and C.TradingTurnover:ProductSubject() or "Cennik: "..C.Items:Name(c.output_item)
    local ok=call(SendMail,c.recipient,subject,"")
    if not ok and self.db.intent then self.db.intent.status="unknown";self:Stop("Результат отправки неизвестен; повтор не отправлен") end
  elseif a.kind=="more_mail" then call(InboxGetMoreMail)
  end
  return true
end
function F:OpeningTick()
  local target=self.db.phase=="auction_interact" and "auction" or "mail"
  if target=="auction" and C.Adapter:Open() then self.opening=nil;self:Phase("auction");return end
  if target=="mail" and self.mailOpen then self.opening=nil;self.mail_empty_at=nil;self:Phase("mail");return end
  if self.opening then
    if GetTime()-self.opening.at>8 then
      if not self.opening.fallback then self.native_interact_failed=true;self.opening=nil
      else self:Stop("Не открылось окно "..target..". Проверьте позицию, направление и клавишу взаимодействия") end
    end
    return
  end
  if self.native_interact_failed then
    local key=C.Automation.config.interact_key or "F9"
    if self:Queue("external_interact",nil,key) then self.opening={phase=self.db.phase,at=GetTime(),fallback=true} end
  else self:Queue("interact") end
end
function F:Search()
  if T.search or T.action or C.Sniper.current or GetTime()<(self.next_search or 0) then return end
  local strategy={id="flow_raw",item_id=self.db.config.raw_item,kind="flow",enabled=true,fast=true}
  if not C.Sniper:CanSend(true,strategy) then return end
  local key=C_AuctionHouse.MakeItemKey(strategy.item_id);local info=C_AuctionHouse.GetItemKeyInfo(key)
  if not info then return end
  local commodity=info.isCommodity
  if commodity==nil and C_AuctionHouse.GetItemCommodityStatus then commodity=C_AuctionHouse.GetItemCommodityStatus(strategy.item_id)==(Enum.ItemCommodityStatus and Enum.ItemCommodityStatus.Commodity or 1) end
  local q={kind="detail",strategy=strategy,key=key,started=GetTime(),pages=0,api="SendSearchQuery",in_call=true,commodity=commodity,flow_token=self.run_id}
  T.search=q;T.searchTypes[C.Sniper:Key(key)]=commodity;C.Sniper.lastSend=GetTime();self.next_search=GetTime()+.1
  local ok,_,ticket=C.Adapter:Call("SendSearchQuery",key,{{sortOrder=Enum.AuctionHouseSortOrder.Price,reverseSort=false}},true)
  q.in_call=false;q.ticket=ticket;if not ok then T.search=nil;self.next_search=GetTime()+.5 end
end
function F:BuyPlan()
  if not self:CanBuy() then return false end
  local c=self.db.config;local book=T.prices[c.raw_item]
  if not book or C:Now()-book.at>2 or not book.audit or not book.audit.result_after_call or book.audit.flow_token~=self.run_id then return false end
  local rows=C:Clone(book.rows);table.sort(rows,function(a,b) return a.unit_price<b.unit_price end)
  self.last_minimum=rows[1] and rows[1].unit_price
  local quantity,cost,maxPrice=0,0,0;local selected;local budget=math.max(0,GetMoney()-c.reserve)
  for _,row in ipairs(rows) do
    if row.item_id~=c.raw_item or not row.item_key or row.item_key.itemID~=c.raw_item then return false end
    if row.unit_price<=c.price and (row.search_quantity or row.quantity or 0)>0 then
      if row.commodity and (not row.ownership_known or row.owned or (row.owner_quantity or 0)>0) then return false end
      if row.ownership_known and not row.owned then
        if row.commodity then
          local n=math.min(row.available_quantity or row.quantity or 0,c.batch-quantity,math.floor(math.max(0,budget-cost)/row.unit_price))
          if n>0 then quantity=quantity+n;cost=cost+n*row.unit_price;maxPrice=row.unit_price;selected=row end
        elseif row.auction_id and row.unit_price<=budget then selected=row;quantity=1;cost=row.unit_price;maxPrice=row.unit_price;break end
      end
    end
  end
  if not selected or quantity==0 then return false end
  local lot={identity="flow:"..tostring(selected.auction_id or T.db.request),rule_id="flow_raw",item_id=c.raw_item,key=C:Clone(selected.item_key),
    commodity=selected.commodity,auction_id=selected.auction_id,quantity=quantity,cost=cost,unit_price=maxPrice,limit=c.price,at=book.at,flow_token=self.run_id}
  self:Rule();T:Queue({kind="buy",rule_id="flow_raw",lot=lot,label="Цикл: закупка сырья × "..quantity});T.prices[c.raw_item]=nil;return true
end
function F:GoMail()
  if C.db.pending or T.action or T.search or self.action then return false end
  T.prices={};if CloseAuctionHouse then call(CloseAuctionHouse) end
  self.native_interact_failed=false;self.mail_empty_at=nil;self.mail_requested=nil;self:Phase("mail_target");return true
end
function F:GoAuction()
  if self.action or C.db.pending or self.db.intent then return end
  if self.mailOpen then call(CloseMail) end
  self.mailOpen=false;self.native_interact_failed=false;self.session_buys=0;self.last_spend=GetTime();self:Phase("auction_target")
end
function F:InteractionDescription()
  local config=C.Automation and C.Automation.config
  if not config or not config.interact_key then return "Взаимодействие: подключите торговлю в Worker. Клавиша будет показана здесь после /reload" end
  local key=config.interact_key;local binding=GetBindingAction and GetBindingAction(key) or ""
  if binding=="INTERACTTARGET" then return "Взаимодействие: "..key.." → Взаимодействовать с целью. Клавиша взята из настроек Worker"
  elseif binding=="SOFTINTERACT" then return "Взаимодействие: "..key.." → Взаимодействовать. Клавиша взята из настроек Worker"
  elseif binding:match("^MACRO ") then return "Взаимодействие: "..key.." → ваш макрос «"..binding:sub(7).."». Клавиша взята из Worker"
  elseif binding=="" then return "Взаимодействие: "..key.." из Worker не назначена в игре. Назначьте ей «Взаимодействовать с целью» в настройках WoW"
  else return "Взаимодействие: "..key.." из Worker назначена на «"..binding.."». Проверьте назначение в настройках WoW" end
end
function F:Recipe()
  local c=self.db.config;local identity=C:RealmName()..":"..C:CharacterName()
  local profile=C.db.profession_profiles and C.db.profession_profiles[identity]
  local revision=profile and profile.observed_at or 0;local signature=identity..":"..c.raw_item..":"..c.output_item..":"..revision
  if self.recipe_cache and self.recipe_cache.signature==signature and (self.recipe_cache.recipe or GetTime()<(self.recipe_cache.retry_at or 0)) then return self.recipe_cache.recipe end
  local found
  for _,profession in pairs(profile and profile.professions or {}) do
    for _,recipe in pairs(profession.recipes or {}) do
      if recipe.item_id==c.output_item and type(recipe.inputs)=="table" then
        local valid,usesRaw=true,false
        for _,input in ipairs(recipe.inputs) do
          if not C:Integer(input.item_id) or not C:Integer(input.quantity) then valid=false end
          if input.item_id==c.raw_item then usesRaw=true end
        end
        if valid and usesRaw and C:Integer(recipe.spell_id) and (not found or recipe.spell_id<found.spell_id) then found=recipe end
      end
    end
  end
  self.recipe_cache={signature=signature,recipe=found,retry_at=GetTime()+1};return found
end
function F:ReagentCount()
  local recipe=self:Recipe();if not recipe then return end
  local count=math.huge;local missing,extra
  for _,input in ipairs(recipe.inputs) do
    local have=self:Bag(input.item_id);count=math.min(count,math.floor(have/input.quantity))
    if have<input.quantity then
      local text="Не хватает "..C.Items:Name(input.item_id)..": "..have.." / "..input.quantity
      if input.item_id~=self.db.config.raw_item then extra=true;missing=text.."; добавьте реагент в сумки"
      elseif not missing then missing=text.."; жду сырьё по заданной цене" end
    end
  end
  return count<math.huge and count or nil,missing,extra
end
function F:CanBuy()
  local _,_,extra=self:ReagentCount()
  return not self.finishing and not self.delivery_wait and not extra and not self.recipe_wait and not self.bags_wait and not self.mail_requested and not self.craft_retry_wait and not self.take
end
function F:CraftUnavailable()
  if self.action and self.action.kind=="craft" then self:Consume() end
  self.craft_preparing=nil;self.craft_init_started=nil;self.craft_wait=nil;self.craft_active=false;self.craft_armed=false;self.recipe_wait=nil;self.craft_attempts=0;self.craft_confirmed=false;self.craft_retry_wait=nil;self.craft_retry_at=nil
end
function F:PrepareRecipe()
  local recipe=self:Recipe();local page=ProfessionsFrame and ProfessionsFrame.CraftingPage
  local form=page and page.SchematicForm
  if not recipe or not form or not page.SelectRecipe or not C_TradeSkillUI or not C_TradeSkillUI.GetRecipeInfo then return end
  local selected=form.GetRecipeInfo and form:GetRecipeInfo()
  if selected and selected.recipeID==recipe.spell_id and form.GetTransaction and form:GetTransaction() then return end
  if GetTime()<(self.recipe_select_after or 0) then return end
  self.recipe_select_after=GetTime()+1
  local ok,info=call(C_TradeSkillUI.GetRecipeInfo,recipe.spell_id)
  if ok and info and info.learned~=false then call(page.SelectRecipe,page,info) end
end
function F:CraftEventMatches(...)
  local recipe=self:Recipe();local spell=select(select("#",...),...)
  return not recipe or type(spell)~="number" or spell==recipe.spell_id
end
function F:CraftForm()
  local page=ProfessionsFrame and ProfessionsFrame.CraftingPage
  local form=page and page.SchematicForm
  if form and type(form.GetTransaction)=="function" then return form end
end
function F:CraftInitializing()
  if self:Running() then
    if self:ReagentCount()==0 then self:CraftUnavailable();return end
    if self.action and self.action.kind=="craft" then self:Consume() end
    self:PrepareRecipe()
    self.craft_init_started=self.craft_init_started or GetTime();self.craft_preparing=true
    self.craft_wait=nil;self.craft_active=false;self.craft_retry_at=GetTime()+1.2
  elseif not self.craft_guard_message or GetTime()-self.craft_guard_message>5 then
    self.craft_guard_message=GetTime()
    print("Cennik: рецепт ещё загружается. Первое нажатие открыло профессию; когда рецепт готов, нажмите крафт снова")
  end
end
function F:InstallCraftGuard()
  if InCombatLockdown and InCombatLockdown() then return end
  local page=ProfessionsFrame and ProfessionsFrame.CraftingPage
  local button=page and page.CreateAllButton
  if not button or not button.GetScript or not self:CraftForm() then return end
  local original=button:GetScript("OnClick")
  if not original or button==self.craft_guard_button and original==self.craft_guard_handler then return end
  local handler=function(control,...)
    if F:Running() and F.craft_armed then
      if F:ReagentCount()==0 then F:CraftUnavailable();return end
      F:PrepareRecipe()
    end
    local form=page.SchematicForm
    if F:Running() and F.craft_armed and form and form.GetRecipeInfo then
      local recipe=F:Recipe();local selected=form:GetRecipeInfo()
      if recipe and (not selected or selected.recipeID~=recipe.spell_id) then F:CraftInitializing();return end
    end
    -- Only guard the known uninitialized recipe. All other native errors remain visible.
    if form and form.GetTransaction and not form:GetTransaction() then F:CraftInitializing();return end
    local result=original(control,...)
    F:CraftAccepted("create_all")
    return result
  end
  button:SetScript("OnClick",handler);self.craft_guard_button=button;self.craft_guard_handler=handler
end
function F:CraftBusy()
  return self.craft_active or self.craft_wait or GetTime()<(self.craft_settle_until or 0)
end
function F:CraftableCount()
  local known=self:ReagentCount();if known~=nil then return known end
  local form=self:CraftForm();local page=ProfessionsFrame and ProfessionsFrame.CraftingPage
  if not form or not form:GetTransaction() or not form.GetRecipeInfo or not page.GetCraftableCount
    or not C_TradeSkillUI or not C_TradeSkillUI.GetRecipeItemLink then return end
  local info=form:GetRecipeInfo();local link=info and info.recipeID and C_TradeSkillUI.GetRecipeItemLink(info.recipeID)
  if not link or tonumber(link:match("item:(%d+)"))~=self.db.config.output_item then return end
  local ok,n=pcall(page.GetCraftableCount,page)
  if ok and type(n)=="number" and n>=0 and n<math.huge and n==math.floor(n) then return n end
end
function F:CraftExhausted()
  return self:Bag(self.db.config.raw_item)==0 or not self:CraftBusy() and self:CraftableCount()==0
end
function F:CraftAccepted(source,confirmed)
  if not self:Running() or not self.craft_armed then return false end
  local action=self.action
  if action and action.kind=="craft" then self:Consume() end
  local casting=UnitCastingInfo and UnitCastingInfo("player") or UnitChannelInfo and UnitChannelInfo("player")
  confirmed=confirmed or casting or source=="cast" or source=="materials" or source=="bags"
    or source=="UNIT_SPELLCAST_START" or source=="UNIT_SPELLCAST_CHANNEL_START"
  self.craft_wait=self.craft_wait or GetTime()
  if confirmed then
    if not self.craft_started then
      self.craft_started=true;self.craft_output_start=self.db.stats.crafted or 0
      self:Log("craft_started",{source=source,request=action and action.nonce})
    end
    self.craft_confirmed=true;self.craft_retry_wait=nil;self.craft_attempts=0
    self.craft_last_activity=GetTime();self.craft_preparing=nil;self.craft_init_started=nil
  else self.craft_retry_at=self.craft_retry_at or GetTime()+1.2 end
  return true
end
function F:ExpectedCraftSpell(...)
  local recipe=self:Recipe();local spell=select(select("#",...),...)
  return recipe and type(spell)=="number" and recipe.spell_id==spell
end
function F:PollCraft()
  if not self:Running() or not self.craft_armed then return end
  local now=GetTime()
  local raw=self:Bag(self.db.config.raw_item)
  if self.raw_seen and raw<self.raw_seen then self:CraftAccepted("materials") end
  self.raw_seen=raw
  self:ObserveOutput()
  local casting=UnitCastingInfo and UnitCastingInfo("player") or UnitChannelInfo and UnitChannelInfo("player")
  if casting then
    self:CraftAccepted("cast");self.craft_active=true;self.craft_wait=nil;self.craft_idle_at=nil
  elseif self.craft_active then
    self.craft_idle_at=self.craft_idle_at or now
    if now-self.craft_idle_at>=.7 then
      self.craft_active=false;self.craft_idle_at=nil
      self.craft_wait=(self.db.stats.crafted or 0)<=(self.craft_output_start or 0) and now or nil
      self.craft_settle_until=now+.5;self.next_craft=now+.5
    end
  end
  if not casting and not self.craft_active and not self.craft_confirmed and self:CraftableCount()==0 then
    if self.action and self.action.kind=="craft" then self:Consume() end
    self.craft_wait=nil
    if not self.craft_started then self.craft_armed=false end
  end
  if self.craft_confirmed and self.craft_wait and not casting and now-self.craft_wait>15 then
    self.craft_confirmed=false;self.craft_retry_at=now;self.craft_attempts=0
  end
  if self.craft_started and not self:CraftBusy() and now-(self.craft_last_activity or now)>=1 then
    local made=(self.db.stats.crafted or 0)-(self.craft_output_start or 0)
    if made>0 then self:Log("craft_finished",{quantity=made}) end
    self.craft_started=nil;self.craft_armed=false;self.craft_confirmed=false;self.craft_attempts=0
  end
end
function F:CraftTick()
  local now=GetTime()
  if self.craft_active or UnitCastingInfo and UnitCastingInfo("player") or UnitChannelInfo and UnitChannelInfo("player") then return false end
  if self.craft_confirmed and self:CraftBusy() then return false end
  if self:ReagentCount()==0 then self:CraftUnavailable();return false end
  if self.mail_requested or C.db.pending or self.action or self.take then return false end
  local retry=self.craft_armed and not self.craft_confirmed
  if retry then
    if now<(self.craft_retry_at or 0) then return false end
    if self.craft_retry_wait then
      if now<self.craft_retry_wait then return false end
      self.craft_retry_wait=nil;self.craft_attempts=0
    elseif (self.craft_attempts or 0)>=3 then
      self.craft_retry_wait=now+5
      if now>=(self.craft_retry_log_after or 0) then
        self.craft_retry_log_after=now+30
        self:Log("craft_retry",{reason="Крафт не начался после трёх нажатий; повторю автоматически"})
      end
      return false
    end
    self:PrepareRecipe();self.craft_wait=nil;self.craft_preparing=nil;self.craft_init_started=nil;self.recipe_wait=nil
  elseif self.craft_preparing then
    self:PrepareRecipe()
    local form=self:CraftForm()
    if not form or not form:GetTransaction() then return false end
    self.craft_preparing=nil;self.craft_wait=nil
  end
  local raw=self:Bag(self.db.config.raw_item)
  if raw==0 or now<(self.next_craft or 0) or self.craft_confirmed and self:CraftBusy() or self:CraftableCount()==0 then return false end
  if self:Queue("craft",nil,self.db.config.craft_key) then
    self.craft_attempts=retry and (self.craft_attempts or 0)+1 or 1
    self.craft_confirmed=false;self.craft_wait=now;self.craft_retry_at=now+1.2;self.craft_armed=true
    self.craft_started=nil;self.craft_output_start=self.db.stats.crafted or 0;self.raw_seen=raw;self.craft_idle_at=nil
    return true
  end
  return false
end
function F:MailTick()
  if not self.mailOpen then self:Stop("Почта закрыта во время обработки");return end
  if self.db.intent then
    if self.sent_at and GetTime()-self.sent_at>15 then self.db.intent.status="unknown";self:Stop("Нет подтверждения отправки. Повтор заблокирован") end
    return
  end
  if self.attach then
    local items=self:Draft()
    if items and #items>self.attach.before then self.attach=nil
    elseif GetTime()-self.attach.at>5 then self:Stop("Прикрепление не подтверждено; проверьте письмо");return
    else return end
  end
  if self:ReceiptTick() then return end
  local draft,n=self:Draft();if not draft then self:Stop(n);return end
  if #draft>0 and not self.draft_owned then self:Stop("В почте уже есть подготовленное письмо. Завершите его вручную");return end
  local output,rows,free=self:Bag(self.db.config.output_item)
  if self:CanSendOutput() then self.shipping=true end
  if self.shipping or #draft>0 then
    if not self.draft_owned then
      if MailFrameTab_OnClick then call(MailFrameTab_OnClick,nil,2)
      elseif SetSendMailShowing then call(SetSendMailShowing,true) end
      if SendMailFrame and SendMailFrame.Show then SendMailFrame:Show() end
      self.clear_mail_focus=true
    end
    if #rows>0 and #draft<(ATTACHMENTS_MAX_SEND or 12) then self:Queue("attach",rows[1]);return end
    if #draft>0 then self:Queue("send",{quantity=n,recipient=self.db.config.recipient});return end
    if output>0 then return end
    self.shipping=false
  end
  local inbox=self:Inbox()
  if #inbox>0 then
    if free<=self.db.config.min_free then
      if output>0 then self.shipping=true;if rows[1] then self:Queue("attach",rows[1]) end;return end
      self:GoAuction();return
    end
    self:Queue("take",inbox[1]);return
  end
  local shown,total;if GetInboxNumItems then shown,total=GetInboxNumItems() end
  if (self.db.undelivered or 0)>0 then
    if self:Bag(self.db.config.raw_item)>0 then self:GoAuction();return end
    self.mail_empty_at=self.mail_empty_at or GetTime()
    if GetTime()-self.mail_empty_at>self.db.config.delivery_seconds then
      self.delivery_wait=true;self.mail_retry_at=GetTime()+math.min(30,self.db.config.delivery_seconds)
      self:Log("delivery_wait",{quantity=self.db.undelivered});self:GoAuction();return
    end
    if shown and total and total>shown and GetTime()>=(self.more_after or 0) then self.more_after=GetTime()+1;self:Queue("more_mail") end
    return
  end
  if self.finishing and not self:CraftBusy() and self:CraftExhausted() and output==0 and #draft==0 then
    local remaining=self:Bag(self.db.config.raw_item)
    self:Log("finished",{money=GetMoney(),reserve=self.db.config.reserve,raw_remaining=remaining,output_remaining=output,
      undelivered=self.db.undelivered or 0,reason="Баланс "..GetMoneyString(GetMoney(),true).."; сырьё "..remaining.." шт.; готовое "..output.." шт."})
    if C.TradingTurnover and C.TradingTurnover:FinishMain() then return end
    self:Stop("Достигнут резерв золота; готовое отправлено"..(remaining>0 and "; сырья недостаточно для следующего крафта: "..remaining.." шт." or ""));return
  end
  self:GoAuction()
end
function F:ObserveOutput()
  local output=self:Bag(self.db.config.output_item)
  if output>(self.output_seen or output) and self.craft_armed then
    self:CraftAccepted("bags")
    self.db.stats.crafted=(self.db.stats.crafted or 0)+output-self.output_seen
    self.raw_seen=self:Bag(self.db.config.raw_item)
    self.craft_last_output_at=GetTime()
    self.craft_failures=0;self.craft_wait=nil;self.craft_last_activity=GetTime()
    self.craft_settle_until=GetTime()+.7;self.next_craft=GetTime()+.7
  end
  self.output_seen=output;return output
end
function F:Tick()
  if not self:Running() then return end
  if self.scope~=T:Scope() then self:Stop("Изменился персонаж");return end
  if self.clear_mail_focus then
    self.clear_mail_focus=nil
    local focus=GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus()
    if focus and (focus==SendMailNameEditBox or focus==SendMailSubjectEditBox or focus==SendMailBodyEditBox) and focus.ClearFocus then focus:ClearFocus() end
  end
  self:PollCraft()
  if not self:Running() or not self:Ready() or T:WorkerStatus() then return end
  if C.TradingTurnover and C.TradingTurnover:Tick() then return end
  local output=self:ObserveOutput()
  if C.db.pending then return end
  self:BudgetTick()
  if self.db.phase=="auction" and self:PlanMail() then
    if self.action and self.action.kind=="craft" then self:Consume();self.craft_wait=nil;self.craft_armed=false end
    if not self.action and not T.search and not T.action then self:GoMail() end
    return
  end
  if self.action then return end
  local c=self.db.config
  if self.db.phase=="auction_target" then
    if self.mailOpen then call(CloseMail);self.mailOpen=false end
    self:Queue("target_auction")
  elseif self.db.phase=="mail_target" then
    if self.clearing then
      if not (UnitExists and UnitExists("target")) then self.clearing=nil;self:Phase("mail_interact")
      elseif GetTime()-self.clearing.at>=.3 then
        local attempt=self.clearing.attempt;self.clearing=nil
        if attempt<2 then self:Queue("target_mail",{attempt=attempt+1})
        else self:Stop("Команда /cleartarget не сняла цель. Проверьте журнал ошибок игры") end
      end
    else self:Queue("target_mail") end
  elseif self.db.phase=="auction_interact" or self.db.phase=="mail_interact" then self:OpeningTick()
  elseif self.db.phase=="mail" then self:MailTick()
  elseif self.db.phase=="auction" then
    if not C.Adapter:Open() then self:Phase("auction_target");return end
    if not C.AuctionContext:Check("buy") then self:Stop("Не подтверждён нужный аукционист/рынок");return end
    if T.action or T.search then return end
    local raw,_,free=self:Bag(c.raw_item)
    self.bags_wait=nil
    if free<=c.min_free and output==0 then
      local craftable=self:CraftableCount()
      if raw>0 and craftable~=0 then self:CraftTick() else self.bags_wait=true end
      return
    end
    if self:CraftTick() then return end
    if self:CanBuy() and self:BuyPlan() then return end
    if self:CanBuy() then self:Search() end
  end
end
function F:OnEvent(event,...)
  if event=="ADDON_LOADED" or event=="TRADE_SKILL_SHOW" or event=="PLAYER_REGEN_ENABLED" then self:InstallCraftGuard() end
  if not self.db then return end
  if C.TradingTurnover and C.TradingTurnover:Event(event,...) then return end
  if event=="MAIL_INBOX_UPDATE" or event=="MAIL_SHOW" then self.inbox_revision=(self.inbox_revision or 0)+1 end
  if self.take and self:Running() and not self.db.intent then
    if event=="UI_ERROR_MESSAGE" then
      local code,message=...;self:ReceiptError("Игра",type(message)=="string" and message or tostring(code))
    elseif event=="MAIL_FAILED" or event=="MAIL_SEND_FAILED" then self:ReceiptError(event,"Игра отклонила почтовое действие")
    elseif event=="ADDON_ACTION_BLOCKED" or event=="ADDON_ACTION_FORBIDDEN" then
      local addon,api=...;self:ReceiptError("Защищённый вызов",tostring(api).." · "..tostring(addon));return
    end
  end
  if event=="BAG_UPDATE_DELAYED" and self:Running() then self:ObserveOutput()
  elseif event=="MAIL_SHOW" then
    self.mailOpen=true
    if self.action and self.action.kind=="external_interact" then self:Consume() end
    if self:Running() and self.db.phase=="mail_interact" then self.opening=nil;self.clear_mail_focus=true;self:Phase("mail") end
  elseif event=="MAIL_CLOSED" then self.mailOpen=false
  elseif event=="AUCTION_HOUSE_SHOW" then
    if self.action and self.action.kind=="external_interact" then self:Consume() end
    if self:Running() and self.db.phase=="auction_interact" then self.opening=nil;self:Phase("auction") end
  elseif event=="PLAYER_TARGET_CHANGED" and self:Running() and self.db.phase=="mail_target" and self.clearing then
    if not (UnitExists and UnitExists("target")) then self.clearing=nil;self:Phase("mail_interact") end
  elseif event=="PLAYER_TARGET_CHANGED" and self.action and self.action.kind=="external_auction" then
    if UnitName("target")==self.db.config.auctioneer then self:Consume();self:Phase("auction_interact") end
  elseif event=="MAIL_SEND_SUCCESS" and self.db.intent and self.sent_at and self.db.intent.run_id==self.run_id then
    local p=self.db.intent;self.db.stats.sent=(self.db.stats.sent or 0)+p.quantity;self:Log("sent",p)
    if C.TradingTurnover then C.TradingTurnover:ProductSent(p) end
    self.db.intent=nil;self.sent_at=nil;self.draft_owned=false;self.clear_mail_focus=true;self.output_seen=self:Bag(self.db.config.output_item)
  elseif (event=="MAIL_SEND_FAILED" or event=="MAIL_FAILED") and self.db.intent then self.db.intent.status="failed";self:Stop("Почта сообщила ошибку отправки; проверьте письмо")
  elseif (event=="UNIT_SPELLCAST_SENT" or event=="UNIT_SPELLCAST_START" or event=="UNIT_SPELLCAST_CHANNEL_START") and ...=="player" and self:CraftEventMatches(...) then
    if self:CraftAccepted(event) then
      local casting=UnitCastingInfo and UnitCastingInfo("player") or UnitChannelInfo and UnitChannelInfo("player")
      if event~="UNIT_SPELLCAST_SENT" or casting then self.craft_active=true;self.craft_wait=nil;self.craft_idle_at=nil end
    end
  elseif event=="UNIT_SPELLCAST_SUCCEEDED" and ...=="player" and self:CraftEventMatches(...) then
    if self:CraftAccepted(event,self:ExpectedCraftSpell(...)) then
      self.last_craft_event=GetTime();self.craft_active=false
      if self.craft_confirmed then
        self.craft_wait=GetTime()-(self.craft_last_output_at or -100)>.5 and GetTime() or nil
        self.craft_settle_until=GetTime()+.7;self.next_craft=GetTime()+.7
      end
    end
  elseif (event=="UNIT_SPELLCAST_STOP" or event=="UNIT_SPELLCAST_CHANNEL_STOP") and ...=="player" and self:CraftEventMatches(...) then
    if self:CraftAccepted(event) then
      self.craft_active=false;self.craft_idle_at=nil
      self.craft_wait=self.craft_confirmed and GetTime()-(self.craft_last_output_at or -100)>.5 and GetTime() or nil
      self.craft_settle_until=GetTime()+.7;self.next_craft=GetTime()+.7
    end
  elseif (event=="UNIT_SPELLCAST_FAILED" or event=="UNIT_SPELLCAST_INTERRUPTED") and ...=="player" and self:CraftEventMatches(...) then
    if self:CraftAccepted(event) then
      self.craft_active=false;self.craft_wait=nil;self.craft_settle_until=GetTime()+.7;self.next_craft=GetTime()+.7
      self.craft_confirmed=false;self.craft_retry_at=GetTime()+1.2
    end
  elseif event=="TRADE_SKILL_SHOW" and self.action and self.action.kind=="craft" then
    self:Consume()
    local form=self:CraftForm();if form and not form:GetTransaction() then self:CraftInitializing() end
  elseif (event=="ADDON_ACTION_BLOCKED" or event=="ADDON_ACTION_FORBIDDEN") and self:Running() then
    if self.opening then self.native_interact_failed=true;self.opening=nil
    else self:Stop("Клиент заблокировал действие. Используйте резервную клавишу/макрос и проверьте журнал") end
  end
end
function F:ReconcileMail()
  if self:Running() then return false end
  self.db.intent=nil;self.sent_at=nil;self:Phase("stopped","Результат почты проверен вручную; можно запустить цикл")
  local s=C.TradingTurnover and C.TradingTurnover:State();if s then s.intent=nil;s.active=false end
  return true
end
local frame=CreateFrame("Frame");F.frame=frame
for _,event in ipairs({"ADDON_LOADED","PLAYER_REGEN_ENABLED","MAIL_SHOW","MAIL_CLOSED","MAIL_INBOX_UPDATE","MAIL_SEND_SUCCESS","MAIL_SEND_FAILED","MAIL_FAILED",
  "MERCHANT_SHOW","MERCHANT_CLOSED","PLAYER_LOGOUT","UI_ERROR_MESSAGE",
  "AUCTION_HOUSE_SHOW","PLAYER_TARGET_CHANGED","BAG_UPDATE_DELAYED","TRADE_SKILL_SHOW","UNIT_SPELLCAST_SENT","UNIT_SPELLCAST_SUCCEEDED",
  "UNIT_SPELLCAST_START","UNIT_SPELLCAST_STOP","UNIT_SPELLCAST_CHANNEL_START","UNIT_SPELLCAST_CHANNEL_STOP",
  "UNIT_SPELLCAST_FAILED","UNIT_SPELLCAST_INTERRUPTED","ADDON_ACTION_BLOCKED","ADDON_ACTION_FORBIDDEN"}) do pcall(frame.RegisterEvent,frame,event) end
frame:SetScript("OnEvent",function(_,event,...) F:OnEvent(event,...) end)
frame:SetScript("OnUpdate",function(_,elapsed)
  F.elapsed=(F.elapsed or 0)+elapsed;if F.elapsed<.05 then return end;F.elapsed=0
  if C.db and T.db and not F.db then F:Initialize() end
  if C.TradingTurnover then C.TradingTurnover:Bootstrap() end
  F:Tick()
  if F.panel and F.panel:IsShown() then F:Refresh() end
end)
