local _,C=...
-- Trading strategies and their addressed, one-shot input requests.
local T={elapsed=0,prices={},search=nil,action=nil}
C.Trading=T

function T:Notice(message)
  self.message=message
  if self.statusText then self.statusText:SetText(message) end
end
function T:Record(kind,fields)
  if not self.db then return end
  local entry=C:Clone(fields or {});entry.kind=kind;entry.at=C:Now()
  self.db.history[#self.db.history+1]=entry
  if #self.db.history>200 then table.remove(self.db.history,1) end
end
function T:Scope()
  return table.concat({C.db.workspace_id or "local",C.db.current_market or "",C:RealmName(),C:CharacterName()},"|")
end
function T:Initialize()
  self.smartSession=tostring(C:Now()) .. ":" .. tostring(GetTime())
  self.action=nil;self.search=nil;self.urgentSearch=nil;self.lastUrgentSearch=nil;self.prices={};self.searchTypes={};self.trapRules={};self.own={};self.ownReady=false
  self.ownedAsked=nil;self.ownedUpdated=nil;self.ownRefreshAfter=nil;self.ownRefreshReason=nil
  self.followupSearch=nil;self.followupResult=nil
  self.umoWindows={};self.umoSequence=0
  self.cancelIntents={}
  self.saleIndividualCommodityIDs={}
  C.Adapter.autoPurchaseReceipt=nil;C.Adapter.coalescedViews=nil
  self.workerReady=false;self.control=nil
  self.manual=nil;self.manualFinancial=nil;self.manualUntil=0
  C.db.trading_profiles=C.db.trading_profiles or {}
  self.scope=self:Scope()
  local db=C.db.trading_profiles[self.scope]
  if not db then db={enabled=false,fast=true,auto_confirm=true,auto_rules={},strategies={},sequence=0,request=0,history={}};C.db.trading_profiles[self.scope]=db end
  self.db=db
  db.loaded_addon_version=C.VERSION;db.loaded_at=C:Now()
  self:CrawlerInitialize()
  if C.TradingFlow then C.TradingFlow:Initialize() end
  db.managed_rules=db.managed_rules or {}
  if not db.immediate_default_v1 then db.immediate_default_v1=true;db.auto_confirm=true end
  self:MetricsInit()
  db.statistics=db.statistics or {since=C:Now(),goals={}}
  db.rotation=db.rotation or {running=false,visit=0}
  db.sale_queue=db.sale_queue or {running=false}
  for _,goal in pairs(db.strategies) do if goal.kind=="sell" and goal.batch_selected==nil then goal.batch_selected=true end end
  if self:CrawlerRunning() then self:CrawlerExclusive() end
  db.card_drafts=db.card_drafts or {}
  for _,goal in pairs(db.strategies) do if goal.kind=="trap" then
    if goal.batch_selected==nil then goal.batch_selected=true end
    if goal.fast==nil then goal.fast=db.fast~=false end
    if goal.confirm_immediate==nil then goal.confirm_immediate=db.auto_confirm==true end
    goal.last_search_at=nil
    goal.price_probe=nil
    goal.last_purchase=nil
    goal.bait_draining=nil
    goal.no_bait_verified_empty=nil
  end end
  for _,goal in pairs(db.strategies) do if goal.kind=="trap" then
    goal.smart_options=self:SmartConfig(goal)
    if goal.smart_state then
      goal.smart_state.probes=nil;goal.smart_state.competitor_price=nil
      goal.smart_state.series_posts=goal.smart_state.series_posts or goal.smart_state.bait_units or 0
      goal.smart_state.phase=goal.smart_state.phase or (goal.smart_state.pause_until and "paused" or "watch")
    end
  end end
  db.selected_goals=db.selected_goals or {}
  self:NormalizeTraps()
  for _,s in pairs(db.strategies) do s.per_minute=nil;s.window=nil end
  for id,s in pairs(db.strategies) do if s.kind=="sell" then
    local draft=db.card_drafts[id]
    if s.sell_from_bags==nil and draft and draft.kind=="sell" and draft.fields and tonumber(draft.fields.total)==0 then s.sell_from_bags=true end
    self:SaleRebaseTarget(s);self:ResetSaleObservation(s)
  end end
  for id in pairs(db.auto_rules) do db.managed_rules[id]=true end
  if CennikImport and CennikImport.automation then db.worker_required=true end
  C.Sniper.minimumInterval=db.enabled and db.fast and .65 or 1.25
  C.Sniper.interval=math.max(C.Sniper.minimumInterval,db.enabled and db.fast and .65 or C.Sniper.interval)
  for _,s in pairs(db.strategies) do if s.kind=="trap" then self:PurchaseRule(s.id) end end
  if not self.input then
    self.input=C.Fonts:CreateFrame("Button","CennikTradeActionButton",UIParent)
    self.input:SetSize(1,1);self.input:SetPoint("TOPLEFT",0,0);self.input:SetAlpha(0)
    self.input:RegisterForClicks("AnyUp")
    self.input:SetScript("OnClick",function() T:Execute() end)
  end
  if C.db.pending and (C.db.pending.trading or C.db.pending.auto_trade) then
    C.db.pending.stage="unknown";self:Notice(C.db.pending.sniper and "Покупка не подтверждена после reload; поиск продолжится" or "Операция прервана перезагрузкой. Уточните результат перед запуском")
  end
end
function T:WantsWork() return self.db and self.db.enabled==true end
function T:HandlesManual()
  local p=C.db and C.db.pending
  return self:WantsWork() or self:CrawlerRunning() or self.db and self.db.crawler and next(self.db.crawler.unresolved)~=nil or p and (p.auto_trade or p.trading)
end
function T:ManualBusy()
  if self.manualFinancial then return "Жду подтверждения вашей покупки или выставления; затем продолжу автоматически" end
  if self.manual then return "Жду завершения вашей операции аукциона; затем продолжу автоматически" end
  if GetTime()<(self.manualUntil or 0) then return "Ваши действия в приоритете; автоматизация ненадолго уступила аукцион" end
  local collector=C.MarketCollector
  if collector and collector.packing then return "Обрабатываем строки полного скана рынка","scan" end
  if collector and collector.requested_at then
    return collector.response_received_at and "Auctionator обрабатывает полный снимок рынка" or "Ждём ответ сервера на полный скан","scan"
  end
  if C.Adapter.fullScan then return "Выполняется полный скан Auctionator","scan" end
  if C.Adapter.shopping then return "Жду завершения поиска Auctionator","search" end
end
function T:BackgroundAllowed() return self:WantsWork() and not self:ManualBusy() end
function T:Yield(reason,beforeClick)
  if not self:HandlesManual() then return false end
  C.Adapter.autoPurchaseReceipt=nil
  C.Adapter.coalescedViews=nil
  local action=self.action
  self.action=nil;self.search=nil;self.prices={};self.nextSearch=nil
  self.manualUntil=GetTime()+.75
  if C.Sniper.current then C.Sniper:CancelSearch("Уступаю аукцион пользователю") end
  if action then self:Record("action_yielded",{request=action.nonce,reason=reason}) end
  local p=C.db.pending
  if beforeClick and p and p.auto_trade and (p.stage=="await_quote" or p.stage=="quoted") then C.Sniper:StopPurchase("MANUAL_PRIORITY") end
  return true
end
function T:ManualAPI(name,...)
  if not self.db then return false end
  if name=="CancelAuction" then self:NoteAuctionCancel(...) end
  local handled=self:HandlesManual()
  if handled then self:Yield(name) end
  local first=...
  local p=C.db.pending
  if p and p.auto_trade and (p.stage=="await_quote" or p.stage=="quoted") then
    -- The user's API call has already taken the commodity context. Do not
    -- cancel it here; our unconfirmed quote never submitted a purchase.
    p.cancel_reason="MANUAL_PRIORITY"
    C.Sniper:FinishPurchase("cancelled")
    p=nil
  end
  if p and p.sniper and p.auto_trade and p.stage=="buying" and
    ((name=="ConfirmCommoditiesPurchase" and p.commodity)
      or (name=="PlaceBid" and not p.commodity and first==p.auction_id)) then
    C.Sniper:PurchaseUnknown("Две отправленные покупки пересеклись; требуется уточнить автоматическую покупку")
  elseif p and p.trading and (name=="PostItem" or name=="PostCommodity" or name=="ConfirmPostItem" or name=="ConfirmPostCommodity") then
    self:Unknown("Ручное и автоматическое выставления пересеклись; требуется уточнить автоматическое")
  end
  if name=="SendSearchQuery" or name=="SendSellSearchQuery" or name=="RequestMoreItemSearchResults" or name=="RefreshItemSearchResults" then
    self.manual={kind="search",key=C:Clone(first),item=type(first)=="table" and first.itemID or first}
  elseif name=="RequestMoreCommoditySearchResults" or name=="RefreshCommoditySearchResults" then self.manual={kind="search",item=first}
  elseif name=="SendBrowseQuery" or name=="SearchForItemKeys" or name=="RequestMoreBrowseResults" then self.manual={kind="browse"}
  elseif name=="StartCommoditiesPurchase" then self.manual={kind="quote",item=first}
  elseif name=="ConfirmCommoditiesPurchase" then self.manual=nil;self.manualFinancial={kind="buy",item=first}
  elseif name=="PlaceBid" then self.manualFinancial={kind="buy",auction=first}
  elseif name=="PostItem" or name=="PostCommodity" or name=="ConfirmPostItem" or name=="ConfirmPostCommodity" then
    self.manualFinancial={kind="post",remaining=(name=="PostItem" or name=="ConfirmPostItem") and (select(3,...) or 1) or 1}
  elseif name=="CancelSell" then
    -- Removing the sell item can abandon its paginated price search without
    -- delivering another results event. Only the read-only wait is cancelled;
    -- an already submitted post or purchase still needs its own confirmation.
    if self.manual and (self.manual.kind=="search" or self.manual.kind=="browse") then
      self:Record("manual_finished",{event=name,cancelled=true,item_id=self.manual.item})
      self.manual=nil
    end
    if self.manualFinancial and self.manualFinancial.kind=="post_warning" then self.manualFinancial=nil end
  elseif name=="CancelCommoditiesPurchase" and self.manual and self.manual.kind=="quote" then self.manual=nil
  end
  if handled then
    C.Adapter.externalUntil=self.manualUntil
    self:Record("manual_action",{action=name})
  end
  return handled
end
function T:ManualEvent(event,...)
  local ref=...
  local finishedSearch
  for _,field in ipairs({"manual","manualFinancial"}) do
  local m=self[field]
  if m then
  local done=false
  if m.kind=="search" then
    if event=="COMMODITY_SEARCH_RESULTS_UPDATED" and ref==m.item then done=C_AuctionHouse.HasFullCommoditySearchResults(ref)
    elseif event=="ITEM_SEARCH_RESULTS_UPDATED" and m.key and C.Adapter:KeyEqual(ref,m.key) then done=C_AuctionHouse.HasFullItemSearchResults(ref) end
  elseif m.kind=="browse" then
    done=event=="AUCTION_HOUSE_BROWSE_FAILURE" or ((event=="AUCTION_HOUSE_BROWSE_RESULTS_UPDATED" or event=="AUCTION_HOUSE_BROWSE_RESULTS_ADDED")
      and (not C_AuctionHouse.HasFullBrowseResults or C_AuctionHouse.HasFullBrowseResults()))
  elseif m.kind=="quote" then done=event=="COMMODITY_PRICE_UNAVAILABLE"
  elseif m.kind=="buy" then
    if m.auction then done=event=="AUCTION_HOUSE_PURCHASE_COMPLETED" and ref==m.auction
    else done=(event=="COMMODITY_PURCHASE_SUCCEEDED" or event=="COMMODITY_PURCHASE_FAILED") and (ref==nil or ref==m.item) end
  elseif m.kind=="post" then
    if event=="AUCTION_HOUSE_AUCTION_CREATED" then m.remaining=(m.remaining or 1)-1;done=m.remaining<=0
    elseif event=="AUCTION_HOUSE_POST_WARNING" then m.kind="post_warning"
    elseif event=="AUCTION_MULTISELL_UPDATE" then local posted,total=...;done=posted==total
    elseif event=="AUCTION_MULTISELL_FAILURE" then done=true end
  end
  if event=="AUCTION_HOUSE_SHOW_ERROR" or field=="manual" and event=="AUCTION_HOUSE_CLOSED" then done=true end
  if done then
    self[field]=nil
    if field=="manual" and (m.kind=="search" or m.kind=="browse") then
      local previousUntil=self.manualUntil
      self.manualUntil=GetTime()+.1
      if C.Adapter.externalUntil==previousUntil then C.Adapter.externalUntil=self.manualUntil end
      if m.kind=="search" then finishedSearch=m end
    else self.manualUntil=math.max(self.manualUntil or 0,GetTime()+.1) end
    self:Record("manual_finished",{event=event})
  end
  end
  end
  return finishedSearch
end
function T:PurchaseRule(id)
  if id=="flow_raw" and C.TradingFlow then return C.TradingFlow:Rule() end
  if type(id)=="string" and id:match("^crawler_") then return self:CrawlerRule(id) end
  local s=self.db and self.db.strategies[id]
  if not s or s.kind~="trap" then return end
  local rule=self.trapRules[id]
  if not rule then
    rule={definition={id=id,item_id=s.item_id,market=s.market,mode="limit",unit_limit_copper=s.price},stock=0,
      goal=s.total,bought=s.bought or 0,spent=0,own_bought=s.bought or 0,own_spent=0,enabled=self:StrategyEnabled(s)}
    self.trapRules[id]=rule
  end
  rule.goal=s.unlimited and (s.bought or 0)+1000000 or s.total+(s.cycle_start_bought or 0);rule.bought=s.bought or 0;rule.enabled=self:StrategyEnabled(s);rule.definition.unit_limit_copper=s.price
  return rule
end
function T:Enable(enabled)
  if not self.db then return false end
  if enabled and C.db.pending then self:Notice("Сначала завершите или уточните текущую операцию");return false end
  if enabled and not C:MarketBindingMatches(C.db.current_market) then self:Notice("Подтвердите рынок");return false end
  local wasEnabled=self.db.enabled
  self.db.enabled=enabled==true
  if not enabled or not wasEnabled then self.action=nil;self.search=nil end
  self:Record(enabled and "trading_started" or "trading_stopped")
  C.Sniper.minimumInterval=enabled and self.db.fast and .65 or 1.25
  C.Sniper.interval=C.Sniper.minimumInterval
  if enabled then
    self.db.worker_required=true
    if not wasEnabled then self.workerReady=false;self.control=nil end
    if C.Automation then C.Automation.quiescing=false end
    local focus=GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus()
    if focus and focus.ClearFocus then focus:ClearFocus() end
    local config=C.Automation and C.Automation.config
    local bound=(not config or config.auto_trade) and self:BindInput()
    if C.Automation and C.Automation.config and C.Automation.config.auto_trade and not bound then
      self.db.enabled=false;return false
    end
  elseif C.db.pending and C.db.pending.sniper and (C.db.pending.stage=="quoted" or C.db.pending.stage=="await_quote") then C.Sniper:StopPurchase("TRADING_STOPPED") end
  if not enabled then
    if C.TradingFlow and C.TradingFlow:Running() then C.TradingFlow:Stop("Торговля остановлена",true) end
    self.umoWindows={}
    self.db.rotation.running=false;self.db.rotation.current=nil;self.db.rotation.advance=nil
    self.db.sale_queue={running=false}
    self:ReleaseInput()
  end
  self:Notice(enabled and (self:WorkerStatus() or "Ищу предложения") or "Остановлено")
  return true
end
function T:ReleaseInput()
  if ClearOverrideBindings and self.input and not (InCombatLockdown and InCombatLockdown()) then ClearOverrideBindings(self.input) end
  self.inputBound=false
end
function T:BindInput()
  self.inputBound=false
  local config=C.Automation and C.Automation.config
  local key=config and config.trade_key or "F7"
  if InCombatLockdown and InCombatLockdown() then return false end
  if SetOverrideBindingClick and ClearOverrideBindings then
    ClearOverrideBindings(self.input)
    local ok=pcall(SetOverrideBindingClick,self.input,true,key,"CennikTradeActionButton","LeftButton")
    self.inputBound=ok
    if not ok then self:Notice("Не удалось подключить торговую клавишу " .. key) end
    return ok
  end
  if type(SetBindingClick)~="function" then return false end
  local existing=GetBindingAction and GetBindingAction(key)
  if existing and existing~="" and existing~="CLICK CennikTradeActionButton:LeftButton" then
    self:Notice(key .. " занята. Освободите её в настройках клавиш игры или выберите другую в Worker");return false
  end
  local ok=SetBindingClick(key,"CennikTradeActionButton","LeftButton")
  if ok and SaveBindings and GetCurrentBindingSet then SaveBindings(GetCurrentBindingSet()) end
  self.inputBound=ok==true;return ok
end
function T:WorkerStatus()
  if not self.db or not self.db.worker_required then return end
  local config=C.Automation and C.Automation.config
  if not config or not config.enabled then return "Worker не подключён к этому окну. В Worker выберите игровое окно" end
  if not config.auto_trade then return "Ввод не подключён: в Worker нажмите «Подключить торговлю» и выполните /reload" end
  if config.trade_protocol~=2 then return "Нужен обновлённый Worker. После обновления выполните /reload" end
  if not self.inputBound then return self.message or "Торговая клавиша недоступна; завершите бой и запустите цель снова" end
  if not self.workerReady then return "Подключаю Worker и синхронизирую персонажа…" end
end
function T:ControlRequest()
  local config=C.Automation and C.Automation.config
  if not self.db or not self.db.enabled or not self.db.worker_required or self.workerReady or not config
    or not config.enabled or not config.auto_trade or config.trade_protocol~=2 or not self.inputBound or C.db.pending then return end
  if not self.control then
    self.db.request=((self.db.request or 0)%4294967295)+1
    self.control={nonce=self.db.request,created=GetTime(),context=C.AuctionContext:Snapshot(),label="Подключаю торговлю"}
  end
  -- Registration can wait for a large account upload. It has not submitted a
  -- purchase, so keep the same readiness ticket until acknowledged or stopped.
  return self.control
end
function T:Status()
  if C.TradingFlow and C.TradingFlow:Running() then return C.TradingFlow:Status() end
  local p=C.db and C.db.pending
  if p then
    if p.stage=="unknown" then return "Результат операции неизвестен — уточните его перед продолжением" end
    return p.trading and "Выставляю лот; жду ответ игры" or p.stage=="await_quote" and "Получаю цену покупки" or p.stage=="quoted" and "Подтверждаю цену покупки" or "Покупаю; жду ответ игры"
  end
  if not self.db or not self.db.enabled then return self.message or "Остановлено" end
  if not C.Adapter:Open() then return "Откройте аукцион у NPC" end
  if GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus() then return "Пауза: завершите ввод текста" end
  local manual=self:ManualBusy();if manual then return manual end
  local config=C.Automation and C.Automation.config
  local waiting=self:WorkerStatus()
  if waiting and (not config or not config.auto_trade) then return waiting end
  if C.Automation and C.Automation.Busy then
    local busy,reason=C.Automation:Busy();if busy then return reason end
  end
  if waiting then return waiting end
  if self.action then return self.action.label end
  local umo=self:UmoGoal();local w=umo and self:UmoWindow(umo)
  if w then return "Умом · "..C.Items:Name(umo.item_id).." · "..(w.phase=="restore" and "восстанавливаю приманку" or "ловлю предложения после выкупа приманки") end
  if self.search or C.Sniper.current then return "Проверяю цены и количество" end
  local rotation=self.db.rotation
  if rotation.running then
    local current=rotation.current and self.db.strategies[rotation.current]
    if not current then
      for _,s in pairs(self.db.strategies) do if s.enabled and s.batch_selected and s.resource_pause then return "Круг на паузе: пополните приманку или золото" end end
    end
    return current and ("Круг: " .. C.Items:Name(current.item_id) .. " · " .. (rotation.advance and "переход к следующей" or current.wait_reason or "работает")) or "Запускаю круг отмеченных ловушек"
  end
  local q=self.db.sale_queue
  if q.running then
    local current=q.current and self.db.strategies[q.current]
    return current and ("Очередь продаж: "..C.Items:Name(current.item_id).." · "..(current.wait_reason or "работает")) or "Перехожу к следующей продаже"
  end
  local active,paused=0,0
  for _,s in pairs(self.db.strategies) do if s.enabled and s.kind=="trap" then
    active=active+1
    if s.smart_state and s.smart_state.pause_until and C:Now()<s.smart_state.pause_until then paused=paused+1 end
  end end
  if paused>0 then return "Ловушек: " .. active .. " · пауза приманки у " .. paused .. ". Закупка работает у всех" end
  for _,s in pairs(self.db.strategies) do if s.enabled and s.wait_reason then return s.wait_reason end end
  return "Ищу подходящие предложения"
end
function T:Wait(s,code,message)
  if s.wait_code~=code or s.wait_reason~=message then
    self:Record("strategy_wait",{strategy=s.id,item_id=s.item_id,code=code,reason=message,market=s.last_market})
  end
  s.wait_code=code;s.wait_reason=message
  if self:RotationActive(s) and (code=="NO_BAIT_IN_BAGS" or code=="NOT_ENOUGH_GOLD" or code=="NO_PURCHASE_FUNDS"
    or code=="NOT_AUCTIONABLE" or code=="POST_UNAVAILABLE" or code=="LADDER_COPPER_LIMIT" or code=="LADDER_LIMIT"
    or code=="NO_DEPOSIT_API" or code=="NOT_ENOUGH_DEPOSIT" or code=="SMART_PRICE_PENDING" and self.prices[s.item_id]) then
    self.db.rotation.advance=code
  end
end
function T:Active()
  return self.db and self.scope==self:Scope() and self.db.enabled and not C.collectorOnly and C.Adapter:Open()
    and C:MarketBindingMatches(C.db.current_market) and not (C.Automation and C.Automation.quiescing)
    and not self:ManualBusy()
    and not (InCombatLockdown and InCombatLockdown())
    and not (GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus())
    and not self:WorkerStatus()
end
function T:StrategyEnabled(s)
  if self:CrawlerRunning() or not s or s.removed or not s.enabled or s.resource_pause then return false end
  local q=self.db.sale_queue
  if s.kind=="sell" and q and q.running and (q.current~=s.id or q.advance or not s.batch_selected) then return false end
  local r=self.db.rotation
  return s.kind~="trap" or not r or not r.running or r.current==s.id
end
function T:Fast(s) if self:UmoWindow(s) then return true end;if s and s.crawler then return true end;if s and s.kind=="trap" and s.fast~=nil then return s.fast end return self.db.fast~=false end
function T:AutoConfirm(s)
  if s and s.kind=="trap" and s.confirm_immediate~=nil then return s.confirm_immediate end
  return self.db.auto_confirm~=false
end
function T:PrepareQuoteConfirmation()
  local p=C.db.pending
  if not p or not p.sniper or not p.auto_trade or p.stage~="quoted" or self.action or not self:Active()
    or not C.Adapter:QuoteReady(p) then return false end
  if p.crawler or p.umo_token or p.flow_token or self:AutoConfirm(self.db.strategies[p.trade_strategy_id or ""]) then return C.Sniper:ConfirmPurchase() end
  self:Queue({kind="confirm",strategy_id=p.trade_strategy_id,label="Подтвердить котировку"})
  return true
end
function T:SetGoalSpeed(id,field,value)
  local s=self.db.strategies[id]
  if not s or s.kind~="trap" or (field~="fast" and field~="confirm_immediate") then return false end
  s[field]=value==true
  if s.pending_settings then s.pending_settings[field]=s[field] end
  if self.db.card_drafts[id] then self.db.card_drafts[id][field]=s[field] end
  self:Record("speed_changed",{strategy=id,fast=self:Fast(s),confirm_immediate=self:AutoConfirm(s)})
  return true
end
function T:ResourceTick(force)
  if not self.db or not self.db.enabled or C.db.pending then return end
  if not force and GetTime()<(self.resourcesAfter or 0) then return end
  self.resourcesAfter=GetTime()+1
  for _,s in pairs(self.db.strategies) do if s.kind=="trap" and s.enabled and not s.removed then
    local reason,threshold
    local umo=self:UmoWindow(s);local pursuing=umo and umo.phase~="restore"
    local stock=self:Bag(s.item_id)
    local book=self.prices[s.item_id]
    if stock then s.no_bait_verified_empty=nil
    elseif not pursuing then
      if book and C:Now()-book.at<=2 then
        s.no_bait_verified_empty=self:MarketBait(s,book)==0 or nil
        if s.no_bait_verified_empty then reason="NO_BAIT" end
      elseif s.resource_pause=="NO_BAIT" and (s.no_bait_verified_empty or not self:TrackedBait(s)) then reason="NO_BAIT" end
    end
    if reason~="NO_BAIT" then
      if book and C:Now()-book.at<=2 and s.price>0 then
        threshold=s.price
        for _,row in ipairs(book.rows) do
          if row.ownership_known and not row.owned and row.unit_price<=s.price then threshold=math.min(threshold,row.unit_price) end
        end
      elseif s.resource_pause=="NO_GOLD" then threshold=s.resource_price end
      if GetMoney()==0 or threshold and GetMoney()<threshold then reason="NO_GOLD" end
    end
    if reason and umo then self.umoWindows[s.id]=nil end
    local draining=not stock and reason~="NO_BAIT"
    if draining and not s.bait_draining then
      self:Record("bait_stock_exhausted",{strategy=s.id,item_id=s.item_id,market_pending=not book})
    end
    s.bait_draining=draining or nil
    if reason~=s.resource_pause then
      local previous=s.resource_pause
      s.resource_pause=reason;s.resource_price=reason=="NO_GOLD" and threshold or nil
      self:Record(reason and "resource_paused" or "resource_resumed",{strategy=s.id,reason=reason,previous=previous,money=GetMoney(),minimum=threshold})
      if self.action and self.action.strategy_id==s.id then self.action=nil end
      if reason and self.search and self.search.strategy==s then self.search=nil end
      if self:RotationActive(s) and reason then self.db.rotation.advance=reason end
      if not reason then
        s.wait_code=nil;s.wait_reason=nil;s.checked=nil
        if not draining then
          self.prices[s.item_id]=nil
          if s.smart_state then s.smart_state.reprice=true end
        end
        if self:RotationActive(s) and self.db.rotation.advance=="NO_BAIT" then self.db.rotation.advance=nil end
      end
    end
    if reason then
      s.wait_code=reason
      s.wait_reason=reason=="NO_BAIT" and "Пауза: приманка закончилась и подходящих лотов в стакане нет. Пополните запас — карточка продолжит сама"
        or "Пауза: недостаточно золота. После пополнения карточка продолжит сама"
    end
  end end
end
function T:RotationActive(s)
  local r=self.db and self.db.rotation
  return r and r.running and s and s.kind=="trap" and r.current==s.id
end
function T:RotationGoals(includePaused)
  local list={}
  for _,s in pairs(self.db.strategies) do
    if s.kind=="trap" and s.batch_selected and not s.removed and (includePaused or not s.resource_pause) and s.market==C.db.current_market and self:RemainingGoal(s)>0 then list[#list+1]=s end
  end
  table.sort(list,function(a,b) return tonumber(a.id:match("_(%d+)$"))<tonumber(b.id:match("_(%d+)$")) end)
  return list
end
function T:SetBatchSelected(id,checked,deferResources)
  local s=self.db.strategies[id];if not s or (s.kind~="trap" and s.kind~="sell") then return end
  s.batch_selected=checked==true
  if s.kind=="sell" then
    if self.db.sale_queue.running then
      s.enabled=s.batch_selected and self:SaleCycleSold(s)<s.total
      if not s.enabled and self.action and self.action.strategy_id==id and not C.db.pending then self.action=nil end
    end
    return
  end
  local r=self.db.rotation
  if r.running then
    s.enabled=s.batch_selected and self:RemainingGoal(s)>0
    if r.current==id and not s.enabled then r.advance="UNCHECKED" end
    if not s.enabled and self.action and self.action.strategy_id==id and not C.db.pending then self.action=nil end
    if s.enabled and not deferResources then self:ResourceTick(true) end
    self:PurchaseRule(id)
  end
end
function T:SetAllBatchSelected(checked,kind)
  kind=kind or "trap"
  for _,goal in ipairs(self:Goals()) do if goal.kind==kind then self:SetBatchSelected(goal.id,checked,true) end end
  if kind=="trap" and checked and self.db.rotation.running then self:ResourceTick(true) end
end
function T:StartAllTraps()
  if C.TradingFlow and C.TradingFlow:Running() then return false,"Сначала остановите производственный цикл" end
  if self:CrawlerRunning() then return false,"Сначала остановите краулер кнопкой «Стоп»" end
  if C.db.pending then return false,"Дождитесь результата текущей операции" end
  if self.FlushCardDrafts then local ok,reason=self:FlushCardDrafts();if not ok then return false,reason end end
  local goals=self:RotationGoals(true);if #goals==0 then return false,"Отметьте галочками невыполненные ловушки" end
  for _,s in ipairs(goals) do for _,other in pairs(self.db.strategies) do
    if other.enabled and other.kind~="trap" and other.item_id==s.item_id then return false,"Остановите продажу этого предмета перед запуском круга" end
  end end
  if not self:Enable(true) then return false,self.message end
  self.db.rotation={running=true,visit=0};self.action=nil;self.urgentSearch=nil
  for _,s in pairs(self.db.strategies) do if s.kind=="trap" then s.enabled=false end end
  for _,s in ipairs(goals) do s.enabled=true;self:StatsSession(s) end
  self:ResourceTick(true)
  for _,s in ipairs(goals) do if s.resource_pause then
    self:Record("rotation_skipped",{strategy=s.id,item_id=s.item_id,reason=s.resource_pause,checked=s.batch_selected})
  end end
  self:RotationTick();self:Record("rotation_started",{goals=#goals,runnable=#self:RotationGoals()})
  return true
end
function T:RotationTick()
  local r=self.db.rotation
  if not r.running or not self.db.enabled or C.db.pending or self.action or self.search or C.Sniper.current then return end
  local current=r.current and self.db.strategies[r.current]
  local umo=self:UmoWindow(current);if umo and umo.phase~="restore" then return end
  if current and self:StrategyEnabled(current) and current.batch_selected and self:RemainingGoal(current)>0 and not r.advance then return end
  local previous=r.current;local after=tonumber(previous and previous:match("_(%d+)$")) or 0
  local goals=self:RotationGoals();local selected
  for _,s in ipairs(goals) do if s.enabled and tonumber(s.id:match("_(%d+)$"))>after then selected=s;break end end
  if not selected then for _,s in ipairs(goals) do if s.enabled then selected=s;break end end end
  if not selected then
    for _,s in pairs(self.db.strategies) do if s.kind=="trap" and s.enabled and s.batch_selected and s.resource_pause and self:RemainingGoal(s)>0 then
      r.current=nil;r.advance=nil;self:Notice("Круг на паузе: пополните приманку или золото");return
    end end
    r.running=false;r.current=nil;r.advance=nil
    for id,s in pairs(self.db.strategies) do if s.kind=="trap" then s.enabled=false;self:PurchaseRule(id) end end
    local any=next(self.db.auto_rules)~=nil
    for _,s in pairs(self.db.strategies) do if s.enabled then any=true end end
    if not any then self:Enable(false) end
    self:Notice("Круг завершён: нет отмеченных невыполненных ловушек");return
  end
  self:ApplySavedSettings(selected,true)
  r.current=selected.id;r.visit=(r.visit or 0)+1
  local reason=r.advance;r.advance=nil
  selected.smart_state=nil;selected.wait_code=nil;selected.wait_reason=nil
  selected.price_pending=selected.smart and true or nil;selected.rotation_entered_at=GetTime()
  self.prices[selected.item_id]=nil;self.urgentSearch=nil;self.lastUrgentSearch=nil;selected.checked=nil
  if previous and self.db.strategies[previous] then self:PurchaseRule(previous) end
  self:PurchaseRule(selected.id)
  self:Record("rotation_enter",{strategy=selected.id,previous=previous,visit=r.visit,reason=reason})
  self:Notice("Круг: " .. C.Items:Name(selected.item_id) .. " · жду свежую цену")
end
function T:NormalizeTraps()
  -- Keep every explicitly enabled target; only conflicting targets of the same item stop.
  local seen={}
  local ordered={};for _,goal in pairs(self.db.strategies) do ordered[#ordered+1]=goal end
  table.sort(ordered,function(a,b) return (tonumber(a.id:match("_(%d+)$")) or 0)>(tonumber(b.id:match("_(%d+)$")) or 0) end)
  for _,goal in ipairs(ordered) do if goal.enabled and not (self.db.rotation.running and goal.kind=="trap") and not (self.db.sale_queue.running and goal.kind=="sell") then
    if seen[goal.item_id] then goal.enabled=false else seen[goal.item_id]=true end
  end end
  self.db.active_trap=nil
end
function T:SelectTrap(id)
  local s=self.db.strategies[id]
  if not s or s.kind~="trap" then return end
  s.enabled=true;self.db.selected_goals.trap=id
  self.prices[s.item_id]=nil
  if self.action and self.action.strategy_id==id then self.action=nil end
  if self.search and self.search.strategy and self.search.strategy.id==id then self.search=nil end
end
function T:ValidateStrategy(def)
  local smart=def and def.kind=="trap" and def.smart==true
  local unlimited=def and def.kind=="trap" and def.unlimited==true
  local total=unlimited and (C:Integer(def.total) and def.total<=1000000 and def.total or 1000) or def and def.total
  local options,smartError
  if def and def.kind=="trap" then options,smartError=self:SmartConfig(def);if not options then return nil,smartError end end
  if not def or (def.kind~="trap" and def.kind~="sell") or not C:Integer(def.item_id)
    or not C:Integer(def.price,smart or def.kind=="sell") or not C:Integer(def.portion) or def.portion>1000000
    or not C:Integer(total) or total>1000000
    or not C:Integer(def.max_active,def.kind=="sell") or not C:Integer(def.keep,true) or def.keep>1000000
    or not C:Integer(def.cooldown,true) or def.cooldown>3600 then return nil,"Проверьте цену и целые количества" end
  local out={}
  for _,key in ipairs({"kind","item_id","price","portion","total","keep","max_active","cooldown"}) do out[key]=def[key] end
  if def.umo~=nil and type(def.umo)~="boolean" then return nil,"Проверьте режим Умом" end
  out.umo=def.kind=="trap" and def.umo==true
  out.total=total;out.unlimited=unlimited
  out.smart=smart;out.smart_options=options
  if def.kind=="sell" then
    local sell,reason=self:SaleConfig(def);if not sell then return nil,reason end
    out.sell_options=sell;out.max_active=0;out.sell_from_bags=def.sell_from_bags==true
  end
  out.smart_ladder=def.kind=="trap" and def.smart_ladder==true or false
  if def.fast~=nil then out.fast=def.fast==true end
  if def.confirm_immediate~=nil then out.confirm_immediate=def.confirm_immediate==true or false end
  return out
end
function T:ApplySavedSettings(only,force)
  if C.db.pending or self.search or C.Sniper.current then return end
  for _,s in pairs(self.db.strategies) do if (not only or only==s) and s.pending_settings and (force or not self:RotationActive(s)) then
    local def=s.pending_settings;s.pending_settings=nil
    local saleChanged=s.kind=="sell" and (not s.sell_options or not def.sell_options
      or s.sell_options.gap_percent~=def.sell_options.gap_percent or s.sell_options.analysis_seconds~=def.sell_options.analysis_seconds
      or s.sell_options.bait_wait_seconds~=def.sell_options.bait_wait_seconds or s.sell_options.drop_wait_seconds~=def.sell_options.drop_wait_seconds)
    local reprice=s.price~=def.price and not def.smart or s.smart~=def.smart
      or def.smart and (not s.smart_options or s.smart_options.discount~=def.smart_options.discount)
    local keepPrice=s.smart and def.smart
    if self.action and self.action.strategy_id==s.id then self.action=nil end
    for key,value in pairs(def) do if key~="price" or not keepPrice then s[key]=C:Clone(value) end end
    if s.kind=="sell" then self:SaleRebaseTarget(s) end
    if saleChanged then self:ResetSaleObservation(s) end
    if s.kind~="trap" then s.smart_options=nil end
    if reprice then
      self.prices[s.item_id]=nil
      if s.smart and s.smart_state and s.smart_state.base then s.smart_state.reprice=true else s.smart_state=nil end
    end
    if s.kind=="trap" and self:RemainingGoal(s)==0 then s.enabled=false end
    self:PurchaseRule(s.id)
  end end
end
function T:SaveStrategy(def,id)
  local clean,reason=self:ValidateStrategy(def);if not clean then return false,reason end
  local s=id and self.db.strategies[id];local created=not s
  if created and clean.kind=="sell" and self.db.sale_queue.running then
    for _,other in pairs(self.db.strategies) do if other.enabled and other.kind~="sell" and other.item_id==clean.item_id then return false,"Остановите другую стратегию этого предмета" end end
  end
  if id and not s then return false,"Карточка удалена" end
  if s and (s.item_id~=clean.item_id or s.kind~=clean.kind) then return false,"Для другого предмета создайте новую карточку" end
  if not s then
    local count=0;for _ in pairs(self.db.strategies) do count=count+1 end
    if count>=200 then return false,"Максимум 200 карточек" end
    repeat self.db.sequence=self.db.sequence+1 until not self.db.strategies["trade_"..self.db.sequence]
    s=C:Clone(clean);s.id="trade_"..self.db.sequence;s.market=C.db.current_market
    s.enabled=false;s.batch_selected=true;s.bought=0;s.posted=0;s.sold=0;s.listings={};s.needs_post=true
    self.db.strategies[s.id]=s
  else s.pending_settings=clean end
  self:ApplySavedSettings(s)
  if created and s.kind=="sell" and self.db.sale_queue.running then
    s.enabled=true;self:ResetSaleObservation(s)
    self:SaleRecord("sale_queue_joined",{strategy=s.id,item_id=s.item_id})
  end
  self.db.card_drafts[s.id]=nil
  self.db.selected_goals[clean.kind]=s.id
  self:Record("card_saved",{strategy=s.id,discount=clean.smart_options and clean.smart_options.discount,series=clean.smart_options and clean.smart_options.fast_count,deferred=s.pending_settings~=nil})
  return true,s.id
end
function T:AddStrategy(def,existingID)
  if C.db.pending then return false,"Сначала завершите операцию" end
  local clean,reason=self:ValidateStrategy(def);if not clean then return false,reason end
  local smart,options=clean.smart,clean.smart_options
  for id,s in pairs(self.db.strategies) do
    if id~=existingID and s.enabled and s.item_id==def.item_id and not (self.db.rotation.running and s.kind=="trap" and def.kind=="trap")
      and not (self.db.sale_queue.running and s.kind=="sell" and def.kind=="sell") then return false,"Для предмета уже есть активная стратегия. Остановите её перед созданием новой" end
  end
  local previous=existingID and self.db.strategies[existingID]
  if existingID and not previous then return false,"Цель удалена. Выберите существующую цель или создайте новую" end
  if previous then
    if previous.item_id~=def.item_id or previous.kind~=def.kind then return false,"Для другого предмета создайте новую цель" end
    if previous.kind=="trap" and not clean.unlimited and clean.total<=self:CycleBought(previous) then return false,"Цель выполнена. Увеличьте общее количество" end
    for _,key in ipairs({"price","portion","total","keep","max_active","cooldown","sell_options","sell_from_bags","unlimited","umo"}) do previous[key]=C:Clone(clean[key]) end
    for _,key in ipairs({"fast","confirm_immediate"}) do if clean[key]~=nil then previous[key]=clean[key] end end
    previous.smart=smart;previous.smart_options=options;previous.smart_state=nil
    previous.smart_ladder=clean.smart_ladder
    previous.pending_settings=nil;self.db.card_drafts[previous.id]=nil
    previous.per_minute=nil;previous.window=nil;previous.wait_code=nil;previous.wait_reason=nil
    previous.enabled=true
    if previous.kind=="sell" then self:SalePrepareStart(previous);self:EnsureSaleCycle(previous,true);self:ResetSaleObservation(previous,true) end
    if previous.kind=="trap" then self:SelectTrap(previous.id) end
    self:PurchaseRule(previous.id);return true,previous
  end
  local count=0;for _ in pairs(self.db.strategies) do count=count+1 end
  if count>=200 then return false,"Максимум 200 стратегий на персонажа и рынок; удалите завершённые" end
  repeat self.db.sequence=self.db.sequence+1 until not self.db.strategies["trade_" .. self.db.sequence]
  local s=C:Clone(clean);s.id="trade_" .. self.db.sequence;s.market=C.db.current_market;s.enabled=true
  s.batch_selected=true
  if s.kind=="trap" and s.fast==nil then s.fast=self.db.fast~=false end
  if s.kind=="trap" and s.confirm_immediate==nil then s.confirm_immediate=self.db.auto_confirm==true end
  s.smart=smart;s.smart_options=options;s.smart_state=nil
  s.smart_ladder=clean.smart_ladder
  s.per_minute=nil;s.window=nil;s.bought=0;s.posted=0;s.sold=0;s.needs_post=true;s.listings={}
  if s.kind=="sell" then self:ResetSaleObservation(s) end
  self.db.strategies[s.id]=s
  if s.kind=="trap" then self:SelectTrap(s.id) end
  self:PurchaseRule(s.id)
  self:Record("strategy_created",s);self:Notice("Стратегия добавлена")
  return true,s
end
function T:SetAutoRule(id,enabled)
  if enabled and self:CrawlerRunning() then return false,"Сначала остановите краулер" end
  if not C.db.sniper.rules[id] then return false end
  self.db.auto_rules[id]=enabled and true or nil
  self.db.managed_rules[id]=true
  if enabled then C.db.sniper.rules[id].enabled=C.Sniper:Remaining(C.db.sniper.rules[id])>0 end
  return true
end
function T:StartGoal(mode,values,id)
  if C.TradingFlow and C.TradingFlow:Running() then return false,"Сначала остановите производственный цикл" end
  if self:CrawlerRunning() then return false,"Сначала остановите краулер кнопкой «Стоп»" end
  if C.db.pending then return false,"Сначала завершите текущую операцию" end
  local goalID
  if mode=="snipe" then
    if not C:Integer(values.item_id) or not C:Integer(values.price) or not C:Integer(values.total) then return false,"Укажите предмет, положительную цену и количество" end
    local old=id and C.db.sniper.rules[id]
    if id and (not old or old.removed) then return false,"Цель удалена. Создайте новую" end
    if old and old.definition.item_id~=values.item_id then return false,"Для другого предмета создайте новую цель" end
    if old and values.total-(old.stock or 0)<=(old.bought or 0) then return false,"Цель выполнена. Увеличьте количество для новой закупки" end
    local def=old and C:Clone(old.definition) or C.Sniper:NewDefinition(values.item_id,values.total,false)
    def.mode="limit";def.unit_limit_copper=values.price;def.quantity=values.total
    local ok,rule=C.Sniper:Add(def)
    if not ok then return false,rule end
    goalID=def.id;self:SetAutoRule(goalID,true)
  else
    local def=C:Clone(values);def.kind=mode
    local ok,s=self:AddStrategy(def,id);if not ok then return false,s end
    goalID=s.id
    if mode=="sell" and self.db.sale_queue.running then
      self.db.sale_queue={running=false}
      for otherID,other in pairs(self.db.strategies) do if other.kind=="sell" and otherID~=goalID then other.enabled=false end end
    end
    if mode=="trap" and self.db.rotation.running then
      self.db.rotation.running=false;self.db.rotation.current=nil;self.db.rotation.advance=nil
      for otherID,other in pairs(self.db.strategies) do if other.kind=="trap" and otherID~=goalID then other.enabled=false;self:PurchaseRule(otherID) end end
      self:PurchaseRule(goalID)
    end
  end
  local ok=self:Enable(true)
  if ok and mode=="trap" then self:StatsSession(self.db.strategies[goalID]) end
  return ok,goalID
end
function T:GoalRunning(mode,id)
  if not id or not self.db.enabled then return false end
  if mode=="snipe" then
    local rule=C.db.sniper.rules[id]
    return rule and not rule.removed and rule.enabled and self.db.auto_rules[id] and C.Sniper:Remaining(rule)>0 or false
  end
  local s=self.db.strategies[id];return s and s.kind==mode and s.enabled==true or false
end
function T:StopGoal(mode,id)
  if mode=="snipe" then
    local rule=C.db.sniper.rules[id];if rule then rule.enabled=false end
    self.db.auto_rules[id]=nil
  elseif self.db.strategies[id] then
    self.db.strategies[id].enabled=false;self.db.strategies[id].sale_restart_requested=nil
    if self.umoWindows then self.umoWindows[id]=nil end
    if self.db.rotation.running and self.db.rotation.current==id then self.db.rotation.advance="STOPPED" end
    if self.trapRules[id] then self.trapRules[id].enabled=false end
    if self.db.active_trap==id then self.db.active_trap=nil end
  end
  if self.action and (self.action.strategy_id==id or self.action.rule_id==id) then self.action=nil end
  if self.search and self.search.strategy and self.search.strategy.id==id then self.search=nil end
  if C.Sniper.current and C.Sniper.current.rule and C.Sniper.current.rule.definition.id==id then C.Sniper:CancelSearch("Цель остановлена") end
  local any=false
  for ruleID in pairs(self.db.auto_rules) do local rule=C.db.sniper.rules[ruleID];if rule and rule.enabled and not rule.removed and C.Sniper:Remaining(rule)>0 then any=true end end
  for _,s in pairs(self.db.strategies) do if s.enabled then any=true end end
  if self:CrawlerRunning() and self.db.crawler.auto_buy then any=true end
  if not any then self:Enable(false) else self:Notice("Цель остановлена; остальные продолжают работать") end
end
function T:StopAll()
  if C.TradingFlow and C.TradingFlow:Running() then C.TradingFlow:Stop("Остановлено всё",true) end
  self:CrawlerStop()
  self.db.sale_queue={running=false}
  self.db.rotation.running=false;self.db.rotation.current=nil;self.db.rotation.advance=nil
  for id in pairs(self.db.auto_rules) do local r=C.db.sniper.rules[id];if r then r.enabled=false end end
  self.db.auto_rules={};self.db.active_trap=nil
  for id,s in pairs(self.db.strategies) do s.enabled=false;s.sale_restart_requested=nil;if self.trapRules[id] then self.trapRules[id].enabled=false end end
  if C.Sniper.current then C.Sniper:CancelSearch("Все торговые цели остановлены") end
  self:Enable(false);self:Record("all_goals_stopped")
end
function T:DeleteGoal(mode,id)
  local p=C.db.pending
  if p and (p.rule_id==id or p.trade_strategy_id==id or p.strategy_id==id or mode=="snipe") then
    return false,"Сначала завершите или уточните операцию этой цели"
  end
  local row
  if mode=="snipe" then row=C.db.sniper.rules[id] else row=self.db.strategies[id] end
  if not row or mode~="snipe" and row.kind~=mode then return false,"Цель не найдена" end
  if mode=="snipe" and #C.db.sniper.events>=1900 then return false,"Сначала синхронизируйте журнал" end
  self:StopGoal(mode,id)
  self:Record("goal_deleted",{goal_id=id,goal_kind=mode,item_id=row.item_id or row.definition and row.definition.item_id,
    bought=row.bought,posted=row.posted,sold=row.sold,total=row.total})
  if mode=="snipe" then
    C.Sniper:RemoveGoal(row)
    self.db.managed_rules[id]=nil;self.db.auto_rules[id]=nil
    if C.Sniper.selected==id then C.Sniper.selected=nil end
  else self.db.strategies[id]=nil;self.trapRules[id]=nil;self.db.card_drafts[id]=nil end
  if self.db.selected_goals[mode]==id then self.db.selected_goals[mode]=nil end
  self:Notice("Цель удалена; выставленные лоты остаются на аукционе")
  return true
end
function T:Goals()
  local goals={}
  for id in pairs(self.db.managed_rules) do
    local rule=C.db.sniper.rules[id]
    if rule and not rule.removed then goals[#goals+1]={id=id,kind="snipe",item_id=rule.definition.item_id,price=rule.definition.unit_limit_copper or 0,total=rule.definition.quantity,bought=rule.bought,enabled=rule.enabled} end
  end
  for id,s in pairs(self.db.strategies) do local row=C:Clone(s);row.id=id
    if s.kind=="trap" then row.bought=self:DisplayBought(s);row.progress_bought=self:CycleBought(s) end
    if s.kind=="sell" then row.lifetime_sold=s.sold;row.sold=self:SaleCycleSold(s);row.posted=self:Committed(s) end
    goals[#goals+1]=row
  end
  table.sort(goals,function(a,b)
    if a.kind~=b.kind then return a.kind<b.kind end
    local first,last=tonumber(a.id:match("_(%d+)$")),tonumber(b.id:match("_(%d+)$"))
    if first and last and first~=last then return first<last end
    return a.id<b.id
  end)
  return goals
end
function T:Unknown(reason)
  local p=C.db.pending
  if p and p.trading then p.stage="unknown" end
  self.action=nil;self:Record("unknown",{reason=reason,pending=p});self:Notice(reason .. ". Повтор заблокирован; уточните результат")
end
function T:PurchaseFinished(p,state)
  if not p.auto_trade then return end
  if p.flow_token and C.TradingFlow then C.TradingFlow:PurchaseFinished(p,state) end
  if p.crawler then self:CrawlerPurchaseFinished(p,state) end
  if state=="bought" then self:MetricsPurchase(p) end
  local s=p.trade_strategy_id and self.db.strategies[p.trade_strategy_id]
  if s and state=="bought" then
    s.bought=(s.bought or 0)+p.quantity
    self:StatsAdd(s,"bought_qty",p.quantity);self:StatsAdd(s,"bought_cost",p.cost)
    if s.kind=="trap" then self:SmartPurchase(s,p.quantity) end
    if self:RemainingGoal(s)==0 then s.enabled=false end
  end
  local previous=s and s.last_purchase
  self:Record("purchase_" .. state,{crawler=p.crawler==true,list_revision=p.crawler_list_revision,item_id=p.item_id,quantity=p.quantity,cost=p.cost,resale_reference=p.resale_reference,reference_at=p.reference_at,strategy=p.trade_strategy_id,
    reason=p.cancel_reason,detail=p.unknown_reason,attempt_id=p.attempt_id,previous_purchase_attempt=previous and previous.attempt_id,
    after_previous_purchase_ms=previous and math.floor((GetTime()-previous.at)*1000),
    first_followup_search_ms=previous and previous.first_search_ms})
  if s and state=="bought" then s.last_purchase={at=GetTime(),attempt_id=p.attempt_id} end
  if s and p.umo_token then self:UmoRestore(s,state) end
  C.Adapter:NoteAutoPurchase(p,state)
  if p.trade_strategy_id then self.prices[p.item_id]=nil end
  self.action=nil
end
function T:FollowupGoal()
  local s=self.followupSearch and self.db and self.db.strategies[self.followupSearch]
  local rotation=self.db and self.db.rotation
  if s and s.kind=="trap" and self:StrategyEnabled(s) and self:RemainingGoal(s)>0
    and not (rotation and rotation.running and rotation.advance) then return s end
  self.followupSearch=nil
end
function T:ContinuePurchase(p,state,manual)
  if p.umo_token then return end
  if (state~="bought" and state~="api_error" and state~="unknown") or manual or not p.auto_trade then return end
  local s=p.trade_strategy_id and self.db.strategies[p.trade_strategy_id]
  if not s or s.kind~="trap" or not self:StrategyEnabled(s) or self:RemainingGoal(s)==0 then return end
  self.followupSearch=s.id;self.nextSearch=GetTime()
  local completed,scope=s.last_purchase,self.scope
  -- Run after the complete purchase event batch, when pending is already clear.
  -- Starting a search inside ConfirmCommoditiesPurchase would misassociate its
  -- response with the next request. No fixed retry delay is added here.
  C_Timer.After(0,function()
    if T.scope~=scope or T:FollowupGoal()~=s or s.last_purchase~=completed then return end
    T:ResourceTick(true)
    if T:FollowupGoal()==s then T:SearchTick() end
  end)
end
function T:Committed(s)
  if s.kind=="sell" then return s.sale_cycle and math.max(0,s.sale_cycle.posted-s.sale_cycle.returned) or 0 end
  return (s.posted or 0)-(s.returned_quantity or 0)
end
function T:Queue(action)
  self.db.request=((self.db.request or 0)%4294967295)+1
  action.nonce=self.db.request;action.created=GetTime();action.context=C.AuctionContext:Snapshot()
  self.action=action;self:Notice(action.label)
  local goal=action.strategy_id and self.db.strategies[action.strategy_id]
  local previous=goal and goal.last_purchase
  if action.kind~="buy" then previous=nil end
  self:Record("action_prepared",{strategy=action.strategy_id,action=action.kind,item_id=action.item_id or action.lot and action.lot.item_id,
    quantity=action.quantity or action.lot and action.lot.quantity,price=action.price,request=action.nonce,
    previous_purchase_attempt=previous and previous.attempt_id,
    after_previous_purchase_ms=previous and math.floor((GetTime()-previous.at)*1000),
    first_followup_search_ms=previous and previous.first_search_ms})
  -- Publish the nonce now instead of waiting for another OnUpdate. Tick keeps
  -- the normal local-pause, context and manual-input gates in effect.
  if C.Automation and C.Automation.config then C.Automation:Tick(.05) end
  return action
end
function T:Request()
  if C.TradingFlow and C.TradingFlow:Running() then C.TradingFlow:PlanMail() end
  if C.TradingFlow and C.TradingFlow:Running() and C.TradingFlow:Request() then return C.TradingFlow:Request() end
  if self.CrawlerProbeActive and self:CrawlerProbeActive() then self.action=nil;return end
  if not self:Active() then self:CrawlerActionRejected(self.action,"trading_inactive",self:WorkerStatus());self.action=nil;return end
  if not C.db.pending and C.MarketCollector:WantsTurn() then self:CrawlerActionRejected(self.action,"full_scan");self.action=nil;return end
  if self.action and GetTime()-self.action.created>3 then
    local action=self.action;self:CrawlerActionRejected(action,"action_expired");self.action=nil;self.prices={}
    if action.lot and action.lot.umo_token then self:UmoRestore(self.db.strategies[action.strategy_id],"action_expired") end
    self:Record("action_expired",{request=action.nonce,action=action.kind,strategy=action.strategy_id,
      item_id=action.item_id or action.lot and action.lot.item_id,age_ms=math.floor((GetTime()-action.created)*1000)})
    local p=C.db.pending
    if p and p.auto_trade and (p.stage=="await_quote" or p.stage=="quoted") then C.Sniper:StopPurchase("ACTION_EXPIRED") end
    self:Notice("Предложение устарело; проверяю свежие лоты и продолжаю цель");return
  end
  local a=self.action
  if a and a.crawler and a.kind=="buy" then
    -- Keep only this fresh candidate. Do not publish a nonce that cannot execute.
    if C.db.pending or self.search or C.Sniper.current or not C.Adapter:Ready("sniper") then
      if a.published_at then a.published_at=nil;a.needs_nonce=true end
      return
    end
    if a.needs_nonce then
      -- No financial API ran while blocked. Retire the unconsumed ticket, keeping
      -- the original candidate/deadline; never repeat a submitted purchase.
      self.db.request=((self.db.request or 0)%4294967295)+1;a.nonce=self.db.request;a.needs_nonce=nil
    end
    if not a.published_at then
      a.published_at=GetTime();a.ready_ms=math.max(0,math.floor((GetTime()-a.created)*1000+.5))
      self:CrawlerTiming("ready_ms",a.ready_ms)
    end
  end
  return a
end
function T:Execute()
  local flow=C.TradingFlow and C.TradingFlow:Request()
  if flow then return C.TradingFlow:ExecuteNative() end
  if self.db and self.db.enabled and not self.workerReady and self.control then
    if not C.db.pending and (C.TradingFlow and C.TradingFlow:Running() and C.TradingFlow:Ready() or C.AuctionContext:Matches(self.control.context)) then
      self.workerReady=true;self.control=nil;self:Notice("Worker подключён. Ищу предложения");return true
    end
    return false
  end
  local a=self:Request()
  if not a then return false end
  self.action=nil
  if not C.AuctionContext:Matches(a.context) or GetTime()-a.created>3 then self:CrawlerActionRejected(a,"context_or_age_changed");return false end
  if a.kind=="crawler_post" then return self:CrawlerPost(a) end
  if a.kind=="confirm" then return C.Sniper:ConfirmPurchase() end
  if a.kind=="post_confirm" then return self:ConfirmPost() end
  if C.db.pending or not C.Adapter:Ready("sniper") or C.Sniper.current or self.search then self:CrawlerActionRejected(a,"operation_busy");return false end
  if a.kind=="buy" then
    if a.crawler then return self:CrawlerExecute(a) end
    if a.strategy_id then self:ResourceTick(true) end
    self:Record("buy_input",{strategy=a.strategy_id,request=a.nonce,age_ms=math.floor((GetTime()-a.created)*1000)})
    local rule=C.db.sniper.rules[a.rule_id] or self:PurchaseRule(a.rule_id)
    if not rule or not rule.enabled or C.Sniper:Remaining(rule)==0 then return false end
    if a.strategy_id then
      local s=self.db.strategies[a.strategy_id]
      if not self:StrategyEnabled(s) or a.lot.quantity>self:RemainingGoal(s) then return false end
      local allowed=self:UmoAuthorize(a.lot,s)
      if not allowed then self:UmoRestore(s,"action_expired");return false end
    elseif not self.db.auto_rules[a.rule_id] then return false end
    if a.strategy_id and a.lot.commodity and a.lot.cost>GetMoney() then
      local quantity=math.min(a.lot.quantity,math.floor(GetMoney()/math.max(1,a.lot.unit_price)))
      if quantity<1 then return false end
      a.lot=C:Clone(a.lot);a.lot.quantity=quantity;a.lot.cost=quantity*a.lot.unit_price
    end
    C.Sniper.alerts[a.rule_id]=a.lot
    local ok,reason,code=C.Sniper:Buy(a.rule_id,true,a.strategy_id)
    if ok and a.lot.price_probe and a.strategy_id then self.db.strategies[a.strategy_id].price_probe=nil end
    if not ok and not C.db.pending then
      if a.lot.umo_token and a.strategy_id then self:UmoRestore(self.db.strategies[a.strategy_id],"buy_rejected") end
      -- Nothing was sent: discard this snapshot rather than issuing new input
      -- tickets for the same rejected lot on every frame. Sent/unknown operations
      -- retain their pending state and are never retried here.
      self.prices[a.lot.item_id]=nil;C.Sniper.alerts[a.rule_id]=nil;rule.checked_at=nil
      self.nextSearch=GetTime()
      self:Record("buy_rejected",{strategy=a.strategy_id,item_id=a.lot.item_id,auction_id=a.lot.auction_id,
        request=a.nonce,reason=reason,code=code,cost=a.lot.cost,money=GetMoney(),age=C:Now()-a.lot.at})
      self:Notice(reason or "Покупка не отправлена; проверяю свежие предложения")
    end
    return ok,reason
  end
  if a.kind=="post" then
    local ok=self:Post(a)
    if not ok and not C.db.pending then self:SaleQueueAdvance(self.db.strategies[a.strategy_id],"post_not_sent") end
    return ok
  end
end
function T:ResizeQuote(p,unit,total)
  if p.umo_token then return false end
  if not p.auto_trade or not p.trade_strategy_id or not p.commodity then return false end
  local s=self.db.strategies[p.trade_strategy_id]
  if not self:StrategyEnabled(s) then return false end
  local average=math.max(unit or 0,math.ceil(total/p.quantity),1)
  local quantity=math.min(p.quantity-1,self:RemainingGoal(s),math.floor(GetMoney()/average))
  if quantity<1 then return false end
  local lot={identity=p.identity,rule_id=p.rule_id,item_id=p.item_id,key=C:Clone(p.key),commodity=true,
    quantity=quantity,cost=quantity*average,unit_price=average,limit=p.limit,at=C:Now()}
  C.Sniper:StopPurchase("RESIZE_TO_FUNDS")
  self:Queue({kind="buy",rule_id=p.rule_id,strategy_id=p.trade_strategy_id,lot=lot,
    label="Выкуп на доступное золото: " .. quantity .. " шт."})
  return true
end
function T:RetrySmallerQuote(p,unit,total)
  if p.umo_token then return false end
  if C.db.pending~=p or p.stage~="await_quote" or not p.auto_trade or not p.commodity or p.quantity<=1 then return false end
  local s=p.trade_strategy_id and self.db.strategies[p.trade_strategy_id]
  if not self:StrategyEnabled(s) or s.kind~="trap" or self:RemainingGoal(s)==0 then return false end
  local previous=p.quantity
  C.Sniper:StopPurchase("PRICE_ABOVE_LIMIT") -- This quote has not submitted any purchase.
  s.price_probe={until_time=GetTime()+8}
  self.prices[s.item_id]=nil;s.checked=nil;self.nextSearch=GetTime();self.urgentSearch=s.id
  self:Record("smaller_quote_retry",{strategy=s.id,item_id=s.item_id,previous_quantity=previous,maximum_quantity=1,
    quoted_unit=unit,quoted_total=total,limit=p.limit})
  self:Notice("Цена полного объёма выросла. Проверяю свежий стакан для выкупа одной штуки")
  return true
end
function T:Reconcile(posted)
  if C.db.pending and C.db.pending.crawler_sale then return self:CrawlerReconcile(posted) end
  local p=C.db.pending
  if not p or not p.trading or p.stage~="unknown" then return false end
  -- Unknown posts are never counted as sold. A declared post consumes its posting quota.
  if posted then
    local s=self.db.strategies[p.strategy_id]
    if s then
      s.posted=s.posted+p.quantity;s.needs_post=false
      if s.kind=="sell" then s.last_price=p.price;self:SalePosted(s,p) end
    end
  end
  self:Record("post_reconciled",{posted=posted,item_id=p.item_id,quantity=p.quantity})
  C.db.pending=nil;self.ownReady=false;return true
end
function T:Tick(elapsed)
  if self.db then self:MetricsClock() end
  self.elapsed=self.elapsed+elapsed;if self.elapsed<.05 then return end;self.elapsed=0
  if self.db and self.scope~=self:Scope() and not C.db.pending then self:Initialize() end
  if self.db and C.db.pending and C.db.pending.trading and C.db.pending.stage~="unknown" and GetTime()-C.db.pending.sent>15 then self:Unknown("Нет подтверждения выставления");return end
  if self.CrawlerProbeActive and self:CrawlerProbeActive() then self:CrawlerProbeTick();return end
  self:ResourceTick()
  if self.db and self:CrawlerTick() then return end
  if not self.db or not self:Active() then self:CrawlerActionRejected(self.action,"trading_inactive");self.action=nil;return end
  local p=C.db.pending
  if p then
    if p.stage=="unknown" then return end
    if p.sniper and p.auto_trade and p.stage=="quoted" and not self.action then
      self:PrepareQuoteConfirmation()
    elseif p.trading and p.stage=="post_warning" and not self.action then
      self:Queue({kind="post_confirm",label="Подтвердить выставление"})
    elseif p.trading and GetTime()-p.sent>15 then self:Unknown("Нет подтверждения выставления") end
    return
  end
  if C.TradingFlow and C.TradingFlow:Running() then
    if self.action then self:Request() end
    if self.search then self:SearchTick() end
    return
  end
  if self:CrawlerRunning() then return end
  self:SaleQueueTick()
  self:RotationTick()
  self:ApplySavedSettings()
  if C.MarketCollector:WantsTurn() then
    self.action=nil
    if self.search then self:SearchTick() end
    return
  end
  if self.action then self:Request();return end
  if self.search then self:SearchTick();return end
  if C.Sniper.current or C.Scanner.active or (C.Bulk and C.Bulk.active) then return end
  if not C.Adapter:Ready("sniper") then return end
  if self.followupResult and self:StrategyAction() then return end
  if self:FollowupGoal() then
    self:SearchTick()
    if self.search or self.action then return end
  end
  for _,rule in ipairs(C.Sniper:Rules()) do
    if self.db.auto_rules[rule.definition.id] and rule.enabled then
      local lot=C.Sniper:CheapestFinding(rule)
      if lot and C:Now()-lot.at<=2 and lot.cost<=GetMoney() then
        self:Queue({kind="buy",rule_id=rule.definition.id,lot=C:Clone(lot),label="Выкуп снайпа: " .. C.Items:Name(lot.item_id)})
        return
      end
    end
  end
  if self:StrategyAction() then return end
  self:SearchTick()
end
local frame=CreateFrame("Frame")
frame:SetScript("OnUpdate",function(_,elapsed) T:Tick(elapsed) end)
