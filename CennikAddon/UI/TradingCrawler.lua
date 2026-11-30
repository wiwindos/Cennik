local _,C=...
local T,S=C.Trading,C.Sniper
local function money(n) return n and GetMoneyString(n,true) or "не задана" end
local reasonLabels={jorka_reserve="Жорка · оставлена 1 шт.",CRAWLER_JORKA_RESERVE="Жорка · последнюю единицу не покупаем",depth_ratio="Q1 больше 20% Q2",depth_unknown="Нет объёмов двух цен",depth_stale="Стакан устарел",no_gap="Нет гэпа",empty_book="Стакан пуст",no_foreign_lots="Нет чужих лотов",
  insufficient_levels="Мало разных цен",ownership_unknown="Неизвестен владелец",above_max_price="Выше вашего лимита",
  monitor_only="Находка · только поиск",strategy_priority="Приоритет другой стратегии",not_enough_gold="Не хватает золота",
  own_lot_in_prefix="Свои лоты перед покупкой",own_lots="Свои лоты",missing_auction_id="Нет AuctionID",
  no_quantity="Нет доступного количества",worker_not_ready="Worker не готов",trading_inactive="Выкуп приостановлен",
  operation_busy="Аукцион занят",queued="Передано на выкуп",unverified_result="Ответ не подтверждён",
  stale_result="Результат устарел",not_in_list="Нет в списке",item_identity_mismatch="Предмет не совпал"}
function T:CrawlerReasonLabel(reason)
  if reason=="no_gap" then return "Нет гэпа "..self:CrawlerGap().."%" end
  return reasonLabels[reason] or reason
end
function T:ShowCrawlerSettings()
  local p=self.crawlerSettings
  if not p then
    p=S.MakePanel(520,420);self.crawlerSettings=p;p.cennikKeepOnAuctionTab=true
    S.MakeText(p,"Настройки краулера",18,-18,480)
    S.MakeText(p,"Мониторинг после гэпа, секунд",18,-70,300)
    p.seconds=S.MakeInput(p,30,338,-62,140)
    S.MakeText(p,"Минимальный гэп, %",18,-120,300)
    p.gap=S.MakeInput(p,18,338,-112,140)
    S.MakeText(p,"Порог второй цены, шт.",18,-170,300)
    p.secondUnits=S.MakeInput(p,50,338,-162,140)
    p.jorka=C.Fonts:CreateFrame("CheckButton",nil,p,"UICheckButtonTemplate");p.jorka:SetSize(24,24);p.jorka:SetPoint("TOPLEFT",18,-205)
    S.MakeText(p,"Жорка · оставлять 1 шт. чужой приманки",48,-212,430)
    local help=S.MakeText(p,"Выкуп: Q1/Q2 ≤20%; только первая цена.\nЖорка: одну единицу не трогаем, остальные выкупаем.\nОбъём 2-й цены выше порога — 3-я игнорируется.\nЧастый поиск продлевают новые подходящие лоты.",18,-247,480);help:SetHeight(60)
    p.message=S.MakeText(p,"",18,-315,480);p.message:SetHeight(38)
    p.onUserClose=function() p.seconds:ClearFocus();p.gap:ClearFocus();p.secondUnits:ClearFocus() end
    S.MakeButton(p,"Сохранить",18,-371,220,function()
      local seconds=tonumber((p.seconds:GetText():gsub(",",".")));local gap=tonumber((p.gap:GetText():gsub(",",".")))
      local ok,reason=T:CrawlerSaveSettings(seconds,gap,tonumber(p.secondUnits:GetText()),p.jorka:GetChecked()==true)
      if not ok then p.message:SetText(reason);return end
      p.onUserClose();p:Hide();T:RefreshCrawler()
    end)
    S.MakeButton(p,"Закрыть",258,-371,220,function() p.onUserClose();p:Hide() end)
  end
  p.seconds:SetText(self:CrawlerWatchSeconds());p.gap:SetText(self:CrawlerGap());p.secondUnits:SetText(self:CrawlerSecondPriceUnits());p.jorka:SetChecked(self:CrawlerJorka());p.message:SetText("")
  self:FitWindows();S:OpenWindow(p)
end
local function timing(d,key,seconds)
  local row=d.timings[key]
  if not row or row.count==0 then return "—" end
  return string.format(seconds and "%.1f с" or "%.1f мс",row.sum/row.count/(seconds and 1000 or 1))
end
function T:CrawlerDiagnosticReport()
  local d=self.crawler.diagnostic;local out={"Cennik · отчёт краулера · "..C.VERSION,"Сеанс: "..d.id,
    "Проверки: "..d.checks.."; гэпы: "..d.gaps.."; подготовлено: "..d.queued.."; попытки: "..d.attempts.."; куплено: "..d.bought,
    "Полных кругов: "..d.rounds.."; текущий: "..(d.covered or 0).." / "..#self:CrawlerTargets(),
    "Гэп: только три самых дешёвых лота, одинаковые цены занимают отдельные места",
    "Время работы: "..string.format("%.1f с",d.running_ms/1000)}
  for _,key in ipairs({"round_ms","search_ms","analysis_ms","send_interval_ms","result_to_next_search_ms","worker_ms",
    "quote_ms","quote_input_ms","result_to_submit_ms","purchase_response_ms","result_to_finish_ms"}) do
    local m=d.timings[key]
    if m then out[#out+1]=key..": среднее "..string.format("%.2f",m.sum/m.count).." мс; макс "..string.format("%.2f",m.max).."; N="..m.count end
  end
  out[#out+1]="Причины (количество проверок/событий, не уникальных предметов):"
  local keys={};for key in pairs(d.reasons) do keys[#keys+1]=key end;table.sort(keys)
  for _,key in ipairs(keys) do out[#out+1]=key.." · "..(reasonLabels[key] or key)..": "..d.reasons[key] end
  out[#out+1]="Ожидания (сэмплы по кадрам, не чистый сетевой RTT):"
  keys={};for key in pairs(d.wait_ms) do keys[#keys+1]=key end;table.sort(keys)
  for _,key in ipairs(keys) do out[#out+1]=key..": "..string.format("%.2f с",d.wait_ms[key]/1000) end
  out[#out+1]="Последнее решение по каждому предмету:"
  local reportRows=0
  for _,target in ipairs(self:CrawlerTargets()) do
    if reportRows>=250 then out[#out+1]="В отчёте показаны первые 250 последних решений. Подробности сохранены в журнале.";break end
    local row=d.last_by_item[tostring(target.item_id)]
    if row then
      reportRows=reportRows+1
      local prices={};for _,level in ipairs(row.top or {}) do prices[#prices+1]=level.price.."c × "..level.quantity end
      out[#out+1]=(target.name or tostring(target.item_id)).." ["..target.item_id.."] · "..self:CrawlerReasonLabel(row.reason)..
        " · первые цены: "..table.concat(prices," / ").." · макс: "..tostring(row.configured_max).."c"..
        " · гэп: "..string.format("%.2f%%",row.gap or row.max_gap or 0).." · поиск: "..tostring(row.search_ms).." мс"..
        (row.detail and " · "..row.detail or "")
    end
  end
  return table.concat(out,"\n")
end
local logLabels={action_expired="Выкуп пропущен: Worker не исполнил команду вовремя",operation_busy="Выкуп пропущен: аукцион занят",
  context_or_age_changed="Выкуп пропущен: окно или данные изменились",buy_rejected="Игра не приняла команду выкупа",
  api_error="Игра отклонила покупку",unknown="Покупка не подтверждена; поиск продолжен",
  PRICE_ABOVE_LIMIT="Покупка отменена: цена выросла выше лимита",PRICE_UNAVAILABLE="Покупка отменена: предложение уже недоступно",
  NOT_ENOUGH_GOLD="Покупка отменена: недостаточно золота",MANUAL_PRIORITY="Покупка отменена: ручная операция",
  search_timeout="Аукцион не ответил на поиск",search_timeout_blocked="Поиск прерван занятостью аукциона",
  missing_result_after_response="Аукцион подтвердил запрос без стакана — повторяю поиск",
  buy="Поиск и выкуп включены. Другие стратегии остановлены",monitor="Только поиск включён. Другие стратегии остановлены",
  stop="Краулер остановлен"}
local function logMoney(n)
  n=n or 0;local gold=math.floor(n/10000);local silver=math.floor(n/100)%100;local copper=n%100
  local tail=math.abs(copper-math.floor(copper+.5))<.001 and tostring(math.floor(copper+.5)) or string.format("%.2f",copper)
  return (gold>0 and gold.." з. " or "")..(silver>0 and silver.." с. " or "")..tail.." м."
end
function T:CrawlerLogText()
  local entries=self.db.crawler.log.entries;local out={}
  for i=#entries,1,-1 do
    local row=entries[i];local stamp=date and date("%H:%M:%S",row.at) or tostring(row.at)
    local entry=row.item_id and self.db.crawler.limits[tostring(row.item_id)]
    local name=row.item_id and (entry and entry.name or C.Items:Name(row.item_id))
    local text
    if row.kind=="bought" then
      text="КУПЛЕНО · "..(name or tostring(row.item_id)).." × "..row.quantity.." · за ед. "..logMoney(row.cost/math.max(1,row.quantity))
      if row.quantity>1 then text=text.." · всего "..logMoney(row.cost) end
    else
      text=((row.kind=="mode" or row.reason=="worker_ready") and "" or "ВНИМАНИЕ · ")..(row.message or logLabels[row.reason] or reasonLabels[row.reason] or row.reason or row.kind)
      if name then text=text.." · "..name end
      if (row.repeats or 1)>1 then text=text.." · повторов: "..row.repeats end
    end
    out[#out+1]=stamp.."  "..text
  end
  return #out>0 and table.concat(out,"\n\n") or "Покупок пока нет. Здесь появятся подтверждённые покупки и важные сообщения. Обычные проверки без гэпа в лог не попадают."
end
function T:RefreshCrawlerLog()
  local p=self.crawlerLogPanel;if not p then return end
  local log=self.db.crawler.log
  if p.revision==log.revision or p.text:HasFocus() then return end
  local text=self:CrawlerLogText();local _,lines=text:gsub("\n","")
  local scroll=p.scroll:GetVerticalScroll();p.text:SetText(text)
  p.text:SetHeight(math.max(316,(lines+1)*18+math.ceil(#text/90)*18));p.scroll:UpdateScrollChildRect()
  p.scroll:SetVerticalScroll(scroll);p.revision=log.revision
end
function T:ShowCrawlerLog()
  local p=self.crawlerLogPanel
  if not p then
    p=S.MakePanel(780,440);self.crawlerLogPanel=p;p.cennikKeepOnAuctionTab=true;p.elapsed=0
    S.MakeText(p,"Лог краулера · последние 200 событий · новые сверху",18,-18,740)
    p.scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate");p.scroll:SetPoint("TOPLEFT",22,-58);p.scroll:SetSize(712,316)
    p.text=S.MakeInput(p.scroll,"",0,0,700,true);p.text:SetMaxLetters(200000);p.scroll:SetScrollChild(p.text)
    p.text:SetScript("OnEscapePressed",function() p.text:ClearFocus() end)
    p.onUserClose=function() p.text:ClearFocus() end
    S.MakeButton(p,"Скопировать",18,-390,160,function() p.text:SetFocus();p.text:HighlightText() end)
    S.MakeButton(p,"Закрыть",612,-390,140,function() p.text:ClearFocus();p:Hide() end)
    p:SetScript("OnUpdate",function(_,elapsed) p.elapsed=p.elapsed+elapsed;if p.elapsed>=.5 then p.elapsed=0;T:RefreshCrawlerLog() end end)
  end
  self:RefreshCrawlerLog();self:FitWindows();S:OpenWindow(p)
end
function T:ShowCrawlerTransfer()
  local p=self.crawlerTransfer
  if not p then
    p=S.MakePanel(630,390);self.crawlerTransfer=p;p.cennikKeepOnAuctionTab=true;p.opened=false
    S.MakeText(p,"Краулер · импорт / экспорт лимитов",18,-18,560)
    local help=S.MakeText(p,"Название или ID;макс. цена за штуку в золоте. Новые названия уточняются автоматически на аукционе. Импорт заменяет список целиком.",18,-53,582);help:SetHeight(40)
    p.scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate");p.scroll:SetPoint("TOPLEFT",22,-104);p.scroll:SetSize(558,184)
    p.text=S.MakeInput(p.scroll,"",0,0,548,true);p.text:SetHeight(184);p.text:SetMaxLetters(200000);p.scroll:SetScrollChild(p.text)
    p.text:SetScript("OnEscapePressed",function() p.text:ClearFocus() end)
    p.text:SetScript("OnCursorChanged",function(_,x,y,width,height)
      local top=-y;local current=p.scroll:GetVerticalScroll();local view=p.scroll:GetHeight()
      if top<current then p.scroll:SetVerticalScroll(math.max(0,top))
      elseif top+height>current+view then p.scroll:SetVerticalScroll(math.max(0,top+height-view)) end
    end)
    p.message=S.MakeText(p,"",18,-297,580);p.message:SetHeight(38)
    p.textDirty=false;p.elapsed=0
    p.text:SetScript("OnTextChanged",function() p.textDirty=true end)
    p:SetScript("OnUpdate",function(_,elapsed)
      p.elapsed=p.elapsed+elapsed;if p.elapsed<.1 then return end;p.elapsed=0
      if p.textDirty then
        p.textDirty=false;local lines=1;for _ in p.text:GetText():gmatch("\n") do lines=lines+1 end
        local height=math.max(184,lines*18+12)
        if p.text:GetHeight()~=height then p.text:SetHeight(height);p.scroll:UpdateScrollChildRect() end
      end
    end)
    p.apply=S.MakeButton(p,"Применить список",18,-342,178,function()
      local ok,reason=T:CrawlerImport(p.text:GetText());p.message:SetText(reason)
      if ok then p.message:SetTextColor(.5,.9,.6);p.text:ClearFocus();p:Hide();if T.crawlerPanel then S:OpenWindow(T.crawlerPanel) end else p.message:SetTextColor(1,.4,.35) end
      if T.crawlerPanel then T.crawlerPanel.error=not ok and reason or false end
      T:RefreshCrawler()
    end)
    p.export=S.MakeButton(p,"Экспортировать",210,-342,178,function()
      p.text:SetText(T:CrawlerExport());p.text:SetFocus();p.text:HighlightText();p.message:SetText("Скопируйте выделенный текст: Ctrl+C")
    end)
    S.MakeButton(p,"Закрыть",402,-342,178,function() p.text:ClearFocus();p:Hide() end)
  end
  if not p.opened then
    p.opened=true
    if next(self.db.crawler.limits) or next(self.db.crawler.unresolved) then p.text:SetText(self:CrawlerExport()) else
      p.text:SetText("# Пример формата. Строки с # не импортируются.\n# Runecloth;0.0505\n# Mageweave Cloth;0.0485")
    end
  end
  p.message:SetText("Ctrl+A / Ctrl+C — скопировать; Ctrl+V — вставить список")
  self:FitWindows();S:OpenWindow(p)
end
function T:ShowCrawler()
  if self.db and self.scope~=self:Scope() and not C.db.pending then self:Initialize() end
  if not self.db then return end
  if self.panel then self:SaveFormDraft();self.panel:Hide() end
  local p=self.crawlerPanel
  if not p then
    p=S.MakePanel(820,670);self.crawlerPanel=p;p.cennikKeepOnAuctionTab=true;p.elapsed=0;p.error=false
    p.onUserClose=function() T:MetricsClock() end
    S.MakeText(p,"Cennik · Краулер",18,-17,540)
    p.settingsTransfer=S.MakeButton(p,"Импорт / экспорт",590,-12,186,function() T:ShowSettingsTransfer() end)
    for i,entry in ipairs({{"trap","Ловушка"},{"sell","Продажа"},{"snipe","Снайп"}}) do
      S.MakeButton(p,entry[2],18+(i-1)*112,-52,104,function() p:Hide();T:Show(entry[1]) end)
    end
    local tab=S.MakeButton(p,"Краулер",354,-52,104,function() end);tab:SetEnabled(false)
    S.MakeButton(p,"Статистика",528,-52,132,function() T:ShowStats() end)
    p.log=S.MakeButton(p,"Лог",670,-52,132,function() T:ShowCrawlerLog() end)
    p.monitor=S.MakeButton(p,"",18,-93,166,function()
      local ok,reason=T:CrawlerSetMonitoring(true);p.error=not ok and reason or false;T:RefreshCrawler()
    end)
    p.buy=S.MakeButton(p,"",194,-93,186,function()
      local ok,reason=T:CrawlerSetAutoBuy(true);p.error=not ok and reason or false;T:RefreshCrawler()
    end)
    p.stop=S.MakeButton(p,"Стоп",390,-93,100,function() T:CrawlerStop();p.error=false;T:RefreshCrawler() end)
    p.transfer=S.MakeButton(p,"Список · импорт / экспорт",500,-93,190,function() T:ShowCrawlerTransfer() end)
    p.settings=S.MakeButton(p,"Настройки",700,-93,102,function() T:ShowCrawlerSettings() end)
    p.phase=S.MakeText(p,"",18,-136,784);p.phase:SetHeight(30)
    p.summary=S.MakeText(p,"",18,-173,784);p.summary:SetHeight(22)
    p.timings=S.MakeText(p,"",18,-199,784);p.timings:SetHeight(50)
    p.verdict=S.MakeText(p,"",18,-253,784);p.verdict:SetHeight(30)
    for _,column in ipairs({{"Предмет",0,250},{"Макс. покупка",262,125},{"Рынок",397,120},{"Работа",527,235}}) do
      S.MakeText(p,column[1],18+column[2],-289,column[3])
    end
    p.scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate");p.scroll:SetPoint("TOPLEFT",18,-314);p.scroll:SetSize(758,242);p.scroll:SetClipsChildren(true)
    p.body=C.Fonts:CreateFrame("Frame",nil,p.scroll);p.body:SetSize(758,242);p.scroll:SetScrollChild(p.body)
    p.rows={};p.cells={};p.choose={};p.visibleRows=7;p.rowHeight=46
    p.empty=S.MakeText(p.body,"Добавьте список предметов и цен кнопкой «Список».\n«Только поиск» показывает находки. «Поиск + выкуп» покупает их.",4,-14,710);p.empty:SetHeight(45)
    p.scroll:HookScript("OnVerticalScroll",function() T:RefreshCrawler() end)
    p.flow=S.MakeText(p,"",18,-570,784)
    S.MakeText(p,"За одну покупку, шт.",18,-609,150);p.units=S.MakeInput(p,100,166,-601,60)
    p.save=S.MakeButton(p,"Применить",236,-601,100,function()
      local units=tonumber(p.units:GetText())
      if not C:Integer(units) or units>1000000 then p.error="Укажите целое количество от 1 до 1 000 000"
      else T:CrawlerDropAction("CRAWLER_SETTINGS_CHANGED");T.db.crawler.max_units=units;p.units:ClearFocus();p.error=false end
      T:RefreshCrawler()
    end)
    p.yes=S.MakeButton(p,"Операция прошла",350,-601,140,function() T:Reconcile(true);T:RefreshCrawler() end)
    p.no=S.MakeButton(p,"Не прошла",498,-601,140,function() T:Reconcile(false);T:RefreshCrawler() end)
    p.mail=S.MakeText(p,"Купленное — на почте. Автопродажа отключена.",350,-609,450)
    p.status=S.MakeText(p,"",18,-641,784);p.status:SetHeight(16)
    p:SetScript("OnUpdate",function(_,elapsed)
      p.elapsed=p.elapsed+elapsed;if p.elapsed>=.2 then p.elapsed=0;T:RefreshCrawler() end
    end)
  end
  p.units:SetText(self.db.crawler.max_units)
  self:RefreshCrawler();S:OpenWindow(p)
end
function T:RefreshCrawler()
  local p=self.crawlerPanel;if not p or not self.db then return end
  self:FitWindows()
  local d,state=self.db.crawler,self.crawler;local targets=self:CrawlerTargets()
  local running=self:CrawlerRunning()
  p.flow:SetText("Гэп от "..self:CrawlerGap().."% → "..self:CrawlerWatchSeconds().." с после нового гэпа / подходящего выставления"..(self:CrawlerJorka() and " · Жорка ВКЛ" or ""))
  p.monitor:SetText(running and not d.auto_buy and "Только поиск · ВКЛ" or "Только поиск")
  p.buy:SetText(running and d.auto_buy and "Поиск + выкуп · ВКЛ" or "Поиск + выкуп")
  p.monitor:SetEnabled(not running or d.auto_buy);p.buy:SetEnabled(not running or not d.auto_buy)
  p.stop:SetEnabled(running or not d.resolve_paused)
  local list,unresolved={},{}
  for _,target in ipairs(targets) do list[#list+1]={item_id=target.item_id,entry=d.limits[tostring(target.item_id)]} end
  for key,entry in pairs(d.unresolved) do unresolved[#unresolved+1]={pending=true,key=key,entry=entry} end
  table.sort(unresolved,function(a,b) return a.key<b.key end)
  for _,row in ipairs(unresolved) do list[#list+1]=row end
  local focus=self:CrawlerHotWindow()
  local diag=state.diagnostic
  p.summary:SetText("В списке: "..#list.." · Проверок: "..diag.checks.." · Гэпов: "..diag.gaps.." · Попыток выкупа: "..diag.attempts.." · Куплено в прогоне: "..diag.bought)
  local lastRound=diag.round_history[#diag.round_history]
  p.timings:SetText("Полных кругов: "..diag.rounds.." · Текущий: "..(diag.covered or 0).." / "..#targets..
    " · Последний: "..(lastRound and string.format("%.1f с",(lastRound.duration_ms or 0)/1000) or "—")..
    " · Скорость: "..string.format("%.0f / мин",diag.checks*60000/math.max(1,diag.running_ms))..
    "\nОтвет: "..timing(diag,"search_ms").." · Анализ: "..timing(diag,"analysis_ms").." · До следующего поиска: "..timing(diag,"result_to_next_search_ms")..
    "\nГотовность AH: "..timing(diag,"ready_ms").." · Worker: "..timing(diag,"worker_ms").." · Котировка: "..timing(diag,"quote_ms").." · До отправки выкупа: "..timing(diag,"result_to_submit_ms").." · До результата: "..timing(diag,"result_to_finish_ms"))
  p.verdict:SetText("Причины: нет гэпа "..(diag.reasons.no_gap or 0).." · выше лимита "..(diag.reasons.above_max_price or 0)..
    " · Q1/Q2 >20% "..(diag.reasons.depth_ratio or 0).." · владелец неизвестен "..(diag.reasons.ownership_unknown or 0).." · Worker не готов "..(diag.reasons.worker_not_ready or 0).." · покупки и ошибки — в логе")
  local pending=C.db.pending;local unknown=pending and pending.stage=="unknown"
  local phase
  if state.probe then
    local test=state.probe;local row=test.report.phases[test.phase]
    phase="Тест скорости · "..row.mode.." · ответов "..row.responses.." · покупки выключены"
  elseif d.review_required then phase="Старый пример заблокирован. Замените его своим списком предметов"
  elseif unknown then phase="Требуется уточнить результат операции — повтор заблокирован"
  elseif pending then phase=pending.crawler_sale and "Жду результат ранее начатой операции…" or "Выкупаю предложение — жду подтверждения игры…"
  elseif focus then
    local entry=d.limits[tostring(focus.item_id)];local name=entry and entry.name or C.Items:Name(focus.item_id)
    local seconds=math.max(0,(focus.hot_until or 0)-GetTime())
    phase=name.." · гэп найден · частый поиск ещё "..string.format("%.1f",seconds).." с"
  elseif not running and #list>0 then phase="Остановлено. «Только поиск» — без покупок; «Поиск + выкуп» — покупать находки"
  elseif state.name_catalog and not state.name_ready then phase="Готовлю каталог без остановки игры: "..state.name_cursor.." / "..state.name_count
  elseif self:CrawlerRunning() and not state.current_item and state.key_targets and (state.keys_ready or 0)<#targets then
    phase="Загружаю данные предметов: "..(state.keys_ready or 0).." / "..#targets.." · готовые проверяю сразу"
  elseif state.current_item and self:CrawlerRunning() then
    local entry=d.limits[tostring(state.current_item)]
    phase="Обход списка: "..(entry and entry.name or tostring(state.current_item)).."  ·  круг "..(diag.rounds+1)
  elseif #list>0 then phase="Список готов: "..#list.." предметов. Нажмите «Только поиск» или «Поиск + выкуп»"
  else phase="Добавьте свой список и выберите режим работы" end
  p.phase:SetText(phase)
  if p.error or d.review_required then p.phase:SetTextColor(1,.5,.4) elseif focus then p.phase:SetTextColor(.5,.9,.7) else p.phase:SetTextColor(.85,.9,1) end
  local offset=math.floor((p.scroll:GetVerticalScroll() or 0)/p.rowHeight)
  if #list==0 then p.empty:Show() else p.empty:Hide() end
  for slot=1,p.visibleRows do
    local index=offset+slot;local row=list[index];local text=p.rows[slot]
    if not text then
      text=S.MakeText(p.body,"",4,0,246);text:SetHeight(38);p.rows[slot]=text
      p.cells[slot]={S.MakeText(p.body,"",262,0,125),S.MakeText(p.body,"",397,0,120),S.MakeText(p.body,"",527,0,225)}
      for _,cell in ipairs(p.cells[slot]) do cell:SetHeight(38) end
      p.choose[slot]=S.MakeButton(p.body,"Выбрать…",650,0,100,function() T:ShowCrawlerChoices(p.choose[slot].entry) end)
    end
    local choose=p.choose[slot];choose:Hide()
    if row then
      local y=-(index-1)*p.rowHeight-5
      text:ClearAllPoints();text:SetPoint("TOPLEFT",4,y);text:SetText(row.entry.name);text:Show()
      local cells=p.cells[slot]
      for i,x in ipairs({262,397,527}) do cells[i]:ClearAllPoints();cells[i]:SetPoint("TOPLEFT",x,y);cells[i]:Show() end
      cells[1]:SetText(money(row.entry.price))
      local book=not row.pending and state.books[row.item_id];local position=not row.pending and d.positions[tostring(row.item_id)]
      cells[2]:SetText(book and book.market and C:Now()-book.at<=30 and money(book.market) or "—")
      local status
      if d.review_required then status="Старый пример · заблокирован"
      elseif row.pending then
        status=row.entry.status or "Уточняю название…"
        if row.entry.choices and #row.entry.choices>0 then
          choose.entry=row.entry;choose:ClearAllPoints();choose:SetPoint("TOPLEFT",650,y-8);choose:Show();status="Уточните предмет"
        end
      elseif focus and focus.item_id==row.item_id then
        status="Частый поиск "..string.format("%.1f",focus.hot_until-GetTime()).." с"
        local decision=diag.last_by_item[tostring(row.item_id)]
        if decision then status=status.."\n"..self:CrawlerReasonLabel(decision.reason) end
      elseif position and (position.remaining or 0)>0 and not (diag.last_by_item[tostring(row.item_id)] and
        (position.buy_session~=diag.id or diag.last_by_item[tostring(row.item_id)].id>(position.buy_decision_sequence or 0))) then
        status="Куплено "..(position.last_buy_quantity or position.bought or position.remaining).." шт. · "..(running and "жду новой проверки" or "остановлено")
      elseif diag.last_by_item[tostring(row.item_id)] then
        local decision=diag.last_by_item[tostring(row.item_id)]
        status=self:CrawlerReasonLabel(decision.reason).." · "..string.format("%.1f%%",decision.gap or decision.max_gap or 0)
      else status=self:CrawlerRunning() and "Ещё не проверено" or "В вашем списке" end
      cells[3]:SetText(status)
    else
      text:Hide();for _,cell in ipairs(p.cells[slot]) do cell:Hide() end
    end
  end
  local height=math.max(242,#list*p.rowHeight)
  if p.body:GetHeight()~=height then p.body:SetHeight(height);p.scroll:UpdateScrollChildRect() end
  local function show(widget,value) if value then widget:Show() else widget:Hide() end end
  show(p.mail,not unknown)
  show(p.yes,unknown and pending.crawler_sale);show(p.no,unknown and pending.crawler_sale)
  local status=p.error
  if not status then
    if d.review_required then status="Строки старого примера заблокированы. Импортируйте свой список"
    elseif not C.Adapter:Open() then status=#unresolved>0 and "Список сохранён: откройте аукцион для уточнения названий" or "Откройте аукцион у NPC"
    elseif #unresolved>0 then status="Список сохранён · уточняю названия: "..#unresolved
    elseif not self:CrawlerRunning() then status="Остановлено. Выберите режим кнопкой сверху"
    elseif d.auto_buy then status="Выкуп ВКЛ · другие стратегии остановлены · покупки и цены — в логе"
    else status="Только поиск: находки видны в таблице, покупки выключены" end
  end
  p.status:SetText(status)
end

function T:ShowCrawlerChoices(entry)
  if not entry then return end
  local p=self.crawlerChoices
  if not p then
    p=S.MakePanel(620,420);self.crawlerChoices=p;p.cennikKeepOnAuctionTab=true
    p.title=S.MakeText(p,"",18,-18,560);p.title:SetHeight(36)
    p.note=S.MakeText(p,"",18,-62,560);p.note:SetHeight(36)
    p.scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate");p.scroll:SetPoint("TOPLEFT",18,-110);p.scroll:SetSize(558,270)
    p.body=C.Fonts:CreateFrame("Frame",nil,p.scroll);p.body:SetSize(558,270);p.scroll:SetScrollChild(p.body);p.rows={}
  end
  p.title:SetText("Уточнить предмет: "..entry.name)
  p.note:SetText("Выберите подходящий результат поиска. Максимальная цена сохранится: "..money(entry.price))
  for i,choice in ipairs(entry.choices or {}) do
    local b=p.rows[i]
    if not b then b=S.MakeButton(p.body,"",0,-(i-1)*38,546,function()
      local ok,reason=T:CrawlerChooseItem(p.entry,p.rows[i].itemID)
      if ok then p:Hide();T:RefreshCrawler() else p.note:SetText(reason) end
    end);b:SetHeight(34);p.rows[i]=b end
    b.itemID=choice.item_id;b:SetText((choice.name or C.Items:Name(choice.item_id)).." · #"..choice.item_id);b:Show()
  end
  p.entry=entry
  for i=#(entry.choices or {})+1,#p.rows do p.rows[i]:Hide() end
  p.body:SetHeight(math.max(270,#(entry.choices or {})*38));p.scroll:UpdateScrollChildRect()
  self:FitWindows();S:OpenWindow(p)
end
