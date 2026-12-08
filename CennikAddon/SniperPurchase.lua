local _, C = ...
local S=C.Sniper
local function reject(reason,code) S:Notice(reason); return false,reason,code end
function S:PurchaseUnknown(reason)
  local p=C.db.pending
  if not p or not p.sniper then return end
  if p.commodity and (p.stage=="await_quote" or p.stage=="quoted") then C.Adapter:Call("CancelCommoditiesPurchase") end
  p.stage="unknown";p.cancel_reason="UNCONFIRMED_CONTINUED";p.unknown_reason=reason
  local archive=C.db.sniper.unconfirmed_purchases or {};C.db.sniper.unconfirmed_purchases=archive
  local row={at=C:Now(),reason=reason}
  for _,key in ipairs({"attempt_id","item_id","quantity","cost","unit_price","auction_id","commodity","rule_id","trade_strategy_id","crawler","started_at"}) do row[key]=p[key] end
  archive[#archive+1]=row;if #archive>100 then table.remove(archive,1) end
  -- User-selected risk policy: release the attempt without inventing a receipt.
  -- Every subsequent buy still needs a fresh book, limits and a new input nonce.
  self:FinishPurchase("unknown")
  self:Notice("Покупка не подтверждена: "..tostring(reason)..". Поиск продолжен; возможен повторный выкуп")
end
function S:FinishPurchase(state,manual)
  local p=C.db.pending
  if not p or not p.sniper then return end
  local rule=C.db.sniper.rules[p.rule_id] or (C.Trading and C.Trading.db and C.Trading:PurchaseRule(p.rule_id))
  if state=="bought" then
    rule.own_bought=(rule.own_bought or rule.bought)+p.quantity;rule.own_spent=(rule.own_spent or rule.spent)+p.cost
    rule.bought=rule.bought+p.quantity; rule.spent=rule.spent+p.cost
    C.db.sniper.spent=C.db.sniper.spent+p.cost
    if self:Remaining(rule)==0 then rule.enabled=false end
    if C.Accounting then C.Accounting:Purchase("sniper:" .. p.attempt_id,p.item_link or p.item_id,p.quantity,p.cost,
      {source="auction",confirmation=manual and "manual" or "client",details={rule_id=p.rule_id,item_key=p.key}}) end
  end
  self:Emit("purchase",{state=state,rule_id=p.rule_id,attempt_id=p.attempt_id,item_id=p.item_id,
    auction_id=p.auction_id,quantity=state=="bought" and p.quantity or 0,cost_copper=state=="bought" and p.cost or 0,
    manually_confirmed=manual==true,remaining=rule and self:Remaining(rule) or 0,surplus=rule and math.max(0,rule.bought-rule.goal) or 0,reason=p.cancel_reason,detail=p.unknown_reason})
  if p.rule_id then self.alerts[p.rule_id]=nil end
  local book=self.findings[p.rule_id]
  if book then
    for _,snapshot in pairs(book.keys) do
      if p.identity then snapshot.rows[p.identity]=nil end
    end
  end
  if C.Trading then C.Trading:PurchaseFinished(p,state) end
  C.db.pending=nil; self.pauseUntil=GetTime()+(p.auto_trade and 0 or 1)
  if C.Trading then C.Trading:ContinuePurchase(p,state,manual) end
  self.overlayHidden=false; self.overlayRequested=true
  if state=="bought" then
    self:Notice("|cff66ff99Куплено: " .. C.Items:Label(p.item_id) .. " × " .. p.quantity .. ". Потрачено " .. GetMoneyString(p.cost,true) .. "; осталось " .. self:Remaining(rule) .. " шт.|r")
  else
    local labels={cancelled="Котировка отменена. Покупка не отправлена",not_bought="Вы отметили: не куплено",api_error="Игра отклонила покупку. Предмет не куплен"}
    self:Notice(labels[state] or ("Покупка: " .. state))
  end
  if C.UI and C.UI.section=="Sniper" then C:Refresh() end
end
function S:Buy(identity,automatic,strategyID)
  if C.Trading and C.Trading.CrawlerProbeActive and C.Trading:CrawlerProbeActive() then return reject("Тест скорости: покупки выключены") end
  if not automatic and C.Trading and C.Trading:WantsWork() then C.Trading:Yield("Ручная покупка в Cennik",true) end
  if C.Automation and C.Automation.config and C.Automation.config.any_character and not C.Automation.config.client_id then return reject("Дождитесь автоматического подключения персонажа") end
  local lot=self.alerts[identity or self.selected]
  local rule=lot and (C.db.sniper.rules[lot.rule_id] or (C.Trading and C.Trading:PurchaseRule(lot.rule_id)))
  if C.db.pending then return reject("Предыдущая покупка ещё не завершена; смотрите её результат в окне") end
  if not rule then return reject("Выбранный лот недоступен. Дождитесь проверки или выберите «Другой лот»") end
  if not rule.enabled then return reject("Цель приостановлена. Включите поиск кнопкой «Пуск»") end
  if lot.item_id~=rule.definition.item_id or not lot.key or lot.key.itemID~=rule.definition.item_id then
    return reject("Предмет лота не совпадает с целью. Покупка заблокирована","ITEM_IDENTITY_MISMATCH")
  end
  if lot.crawler or type(lot.rule_id)=="string" and lot.rule_id:match("^crawler_") then
    local allowed,reason=C.Trading:CrawlerAuthorize(lot,lot.rule_id)
    if not allowed then return reject("Предмет или список краулера изменился. Покупка заблокирована",reason) end
  end
  if lot.flow_token then
    local allowed,reason=C.TradingFlow:Authorize(lot)
    if not allowed then return reject("Условия производственного цикла изменились",reason) end
  end
  if lot.umo_token then
    local allowed,reason=C.Trading:UmoAuthorize(lot,C.Trading.db.strategies[strategyID])
    if not allowed then return reject("Окно Умом завершено",reason) end
  end
  if self.current then self:CancelSearch("Проверка приостановлена для покупки выбранной находки"); self.pauseUntil=GetTime()+5 end
  if not C.Adapter:Ready("sniper") then return reject("Аукцион занят другой операцией. Покупка не отправлена; нажмите снова после её завершения") end
  if not C:MarketBindingMatches(rule.definition.market) or C.db.sniper.workspace_id~=C.db.workspace_id then return reject("Подтвердите рынок и рабочее пространство. Покупка не отправлена") end
  if #C.db.sniper.events>=1900 then return reject("Сначала сохраните и синхронизируйте журнал. Покупка не отправлена") end
  if lot.cost>GetMoney() then return reject("На этом персонаже недостаточно золота для покупки. Покупка не отправлена; поиск продолжается") end
  local limit=self:Limit(rule)
  if self:Remaining(rule)==0 or lot.quantity>self:Remaining(rule) or not limit or lot.unit_price>limit or C:Now()-lot.at>(automatic and 2 or 15) then
    self.alerts[lot.rule_id]=nil; rule.checked_at=nil
    return reject("Лот устарел либо цена, количество или условия изменились. Покупка не отправлена; ждём свежую проверку","LOT_CONDITIONS_CHANGED")
  end
  local available,reason=C.Adapter:LotStillAvailable(lot)
  if not available then
    self.alerts[lot.rule_id]=nil;rule.checked_at=nil
    return reject("Лот не подтверждён текущими данными аукциона. Покупка не отправлена; проверяю свежие предложения",reason or "LOT_UNAVAILABLE")
  end
  local p=C:Clone(lot)
  p.sniper=true;p.auto_trade=automatic==true;p.trade_strategy_id=strategyID
  p.started_at=C:Now();p.started_monotonic=GetTime();p.stage=lot.commodity and "await_quote" or "buying"
  p.attempt_id=C.db.device_id .. ":snipe-buy:" .. ((C.db.sniper.sequence or 0)+1)
  C.db.pending=p
  if p.crawler and C.Trading then C.Trading:CrawlerPurchaseStage(p,"purchase_started") end
  if p.crawler and not p.commodity and C.Trading then C.Trading:CrawlerPurchaseStage(p,"buy_confirmed") end
  self.overlayHidden=false; self.overlayRequested=true
  self:Emit("purchase",{state="started",rule_id=p.rule_id,attempt_id=p.attempt_id,item_id=p.item_id})
  local ok
  if p.commodity then ok=C.Adapter:Call("StartCommoditiesPurchase",p.item_id,p.quantity)
  else ok=C.Adapter:Call("PlaceBid",p.auction_id,p.cost) end
  if not ok then self:PurchaseUnknown("API отклонил вызов"); return false,self.message end
  C_Timer.After(15,function()
    if C.db.pending~=p then return end
    if p.stage=="await_quote" or p.stage=="quoted" then S:StopPurchase("QUOTE_TIMEOUT"); S:Notice("Котировка не подтверждена за 15 секунд. Покупка не отправлена")
    elseif p.stage=="buying" then S:PurchaseUnknown("Нет подтверждения покупки") end
  end)
  self:Notice(p.commodity and "Получаем котировку: требуется отдельное подтверждение" or "Покупка отправлена; ждём подтверждения")
  return true
end
function S:ConfirmPurchase()
  local p=C.db.pending
  if not p or not p.sniper or p.stage~="quoted" then return reject("Нет котировки для подтверждения") end
  local rule=C.db.sniper.rules[p.rule_id] or (C.Trading and C.Trading.db and C.Trading:PurchaseRule(p.rule_id))
  local limit=rule and self:Limit(rule)
  if rule and (p.item_id~=rule.definition.item_id or not p.key or p.key.itemID~=rule.definition.item_id) then
    self:StopPurchase("ITEM_IDENTITY_MISMATCH");return reject("Предмет котировки не совпадает с целью. Покупка заблокирована")
  end
  if p.crawler or type(p.rule_id)=="string" and p.rule_id:match("^crawler_") then
    local allowed,reason=C.Trading:CrawlerAuthorize(p,p.rule_id)
    if not allowed then self:StopPurchase(reason);return reject("Список краулера изменился. Покупка заблокирована") end
  end
  if p.flow_token then
    local allowed,reason=C.TradingFlow:Authorize(p)
    if not allowed then self:StopPurchase(reason);return reject("Условия производственного цикла изменились") end
  end
  if p.umo_token then
    local allowed,reason=C.Trading:UmoAuthorize(p,C.Trading.db.strategies[p.trade_strategy_id])
    if not allowed then self:StopPurchase(reason);return reject("Условия режима Умом изменились") end
  end
  if C:Now()-p.quoted_at>3 then self:StopPurchase("QUOTE_EXPIRED"); return reject("Котировка старше 3 секунд. Покупка не отправлена; получите новую котировку") end
  if p.cost>GetMoney() then
    if C.Trading and C.Trading:ResizeQuote(p,p.unit_price,p.cost) then return false,"Объём уменьшен; запрашиваю новую котировку" end
    self:StopPurchase("NOT_ENOUGH_GOLD"); return reject("Для этой котировки недостаточно золота. Покупка не отправлена; поиск продолжается")
  end
  if not rule or not rule.enabled or not limit or p.unit_price>limit
    or not C:MarketBindingMatches(rule.definition.market) or not C.Adapter:QuoteReady(p) then
    self:StopPurchase("CONDITIONS_CHANGED"); return reject("Котировка или условия изменились. Покупка не отправлена")
  end
  p.stage="buying"
  if p.crawler and C.Trading then C.Trading:CrawlerPurchaseStage(p,"buy_confirmed") end
  if p.auto_trade and C.Trading then C.Trading:Record("quote_confirmed",{strategy=p.trade_strategy_id,item_id=p.item_id,
    delay_ms=p.quoted_monotonic and math.floor((GetTime()-p.quoted_monotonic)*1000) or nil,quantity=p.quantity,cost=p.cost}) end
  local ok=C.Adapter:Call("ConfirmCommoditiesPurchase",p.item_id,p.quantity)
  if not ok then self:PurchaseUnknown("API не подтвердил вызов"); return false,self.message end
  self:Notice("Подтверждение отправлено; ждём результата")
  return true
end
function S:StopPurchase(reason)
  local p=C.db.pending
  if not p or not p.sniper then return end
  if p.stage=="await_quote" or p.stage=="quoted" then
    p.cancel_reason=reason or "USER_CANCELLED"
    C.Adapter:Call("CancelCommoditiesPurchase"); self:FinishPurchase("cancelled")
  else self:PurchaseUnknown("Покупка уже отправлена; отмена не подтверждена") end
end
function S:Reconcile(bought,quantity,cost)
  local p=C.db.pending
  if not p or not p.sniper or p.stage~="unknown" then return false end
  if bought then
    if not C:Integer(quantity) or not C:Integer(cost) then return false end
    if not p.commodity and quantity~=1 then self:Notice("Один AuctionID — одна вещь. Остальные покупки учитывайте отдельно"); return false end
    p.quantity,p.cost=quantity,cost
  end
  self:FinishPurchase(bought and "bought" or "not_bought",true)
  return true
end
function S:OnPurchaseEvent(event,...)
  local p=C.db.pending
  if not p or not p.sniper or p.external_conflict then return end
  if (event=="ADDON_ACTION_BLOCKED" or event=="ADDON_ACTION_FORBIDDEN") and ...~="CennikAddon" then return end
  if event=="COMMODITY_PRICE_UPDATED" and p.commodity and p.stage=="await_quote" then
    local unit,total=...
    if not C:Integer(unit) or not C:Integer(total) then self:StopPurchase("INVALID_QUOTE"); self:Notice("Игра вернула некорректную котировку. Покупка не отправлена"); return end
    if unit>p.limit or math.ceil(total/p.quantity)>p.limit then
      if p.auto_trade and C.Trading then
        C.Trading:Record("quote_rejected",{strategy=p.trade_strategy_id,item_id=p.item_id,quantity=p.quantity,
          quoted_unit=unit,quoted_total=total,quoted_average=math.ceil(total/p.quantity),limit=p.limit,reason="PRICE_ABOVE_LIMIT"})
        if C.Trading:RetrySmallerQuote(p,unit,total) then return end
      end
      self:StopPurchase("PRICE_ABOVE_LIMIT");self:Notice("Текущая цена превысила ваш предел. Покупка не отправлена");return
    end
    if total>GetMoney() then
      if C.Trading and C.Trading:ResizeQuote(p,unit,total) then return end
      self:StopPurchase("NOT_ENOUGH_GOLD"); self:Notice("Для текущей котировки недостаточно золота. Покупка не отправлена; поиск продолжается"); return
    end
    p.unit_price,p.cost,p.stage,p.quoted_at=unit,total,"quoted",C:Now();p.quoted_monotonic=GetTime()
    if p.auto_trade and C.Trading then C.Trading:Record("quote_received",{strategy=p.trade_strategy_id,item_id=p.item_id,quantity=p.quantity,
      unit_price=unit,cost=total,age_ms=p.started_monotonic and math.floor((GetTime()-p.started_monotonic)*1000) or nil}) end
    if p.crawler and C.Trading then C.Trading:CrawlerPurchaseStage(p,"quote_received") end
    self:Notice("Котировка получена. Проверьте полную стоимость и подтвердите")
    if p.auto_trade and C.Trading then C.Trading:PrepareQuoteConfirmation() end
  elseif event=="COMMODITY_PRICE_UNAVAILABLE" and p.commodity and p.stage=="await_quote" then self:StopPurchase("PRICE_UNAVAILABLE"); self:Notice("Товар по этой цене уже недоступен. Покупка не отправлена")
  elseif p.stage=="buying" then
    if p.commodity and (event=="COMMODITY_PURCHASE_SUCCEEDED" or event=="COMMODITY_PURCHASE_FAILED") then
      local item=...; if item~=nil and item~=p.item_id then return end
      self:FinishPurchase(event=="COMMODITY_PURCHASE_SUCCEEDED" and "bought" or "api_error")
    elseif not p.commodity and event=="AUCTION_HOUSE_PURCHASE_COMPLETED" then
      local auction=...
      if auction==p.auction_id then self:FinishPurchase("bought")
      elseif auction==nil then self:PurchaseUnknown("Клиент не сообщил AuctionID") end
    elseif event=="AUCTION_HOUSE_SHOW_ERROR" or event=="ADDON_ACTION_BLOCKED" or event=="ADDON_ACTION_FORBIDDEN" then
      self:PurchaseUnknown("Клиент сообщил ошибку покупки")
    end
  end
end
