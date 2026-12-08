local _,C=...
local F,S=C.TradingFlow,C.Sniper
local mainFields={
  {"raw_item","Что покупать","", "Название, ID или ссылка на сырьё"},
  {"output_item","Что отправлять после крафта","", "Название, ID или ссылка на готовый предмет"},
  {"price","Не дороже за 1 штуку",0,"Максимальная цена сырья на аукционе",money=true},
  {"craft_key","Клавиша макроса крафта","F1","Ваш макрос должен создавать выбранный готовый предмет"},
  {"idle_seconds","На почту после паузы покупок, сек.",10,"Новая покупка начинает отсчёт заново"},
  {"send_stacks","Отправлять, когда готово стаков",10,"Считаются полные стаки; размер берётся из игры"},
  {"recipient","Кому отправлять готовое","","Имя персонажа-получателя"},
  {"reserve","Оставлять денег на персонаже",1000,"Этот запас не тратится на закупку",money=true}}
local extraFields={
  {"batch","Не больше штук за одну покупку",100,"Лимит одной сделки, не всего цикла: затем покупаем снова"},
  {"auctioneer","Имя аукциониста","Auctioneer Jaxon","Точное имя NPC, к которому вы стоите лицом"},
  {"min_free","На почту, если свободных ячеек осталось",2,"При заполнении сумок отправляем готовое раньше порога"},
  {"delivery_seconds","Ждать купленные предметы на почте, сек.",120,"После этого времени — остановка с понятной причиной"},
  {"auction_key","Запасная клавиша выбора аукциониста","","Необязательно: ваш макрос /targetexact на F1–F12"},
  {"vendor","Имя торговца возле твинка","","Точное имя NPC. Твинк стоит между ним и почтой"},
  {"action_delay","Пауза между действиями оборота, сек.",1,"От 1 до 10; ожидание ответа игры добавляется автоматически"}}
local fields={};for _,row in ipairs(mainFields) do fields[#fields+1]=row end;for _,row in ipairs(extraFields) do fields[#fields+1]=row end
local function trim(value) return tostring(value or ""):match("^%s*(.-)%s*$") end
function F:ReadForm()
  local cfg={turnover=self.panel.turnover:GetChecked()==true}
  for _,row in ipairs(fields) do
    if row.money then
      local boxes=self.panel.money[row[1]];local parts={}
      for _,key in ipairs({"gold","silver","copper"}) do
        local raw=trim(boxes[key]:GetText());local n=raw=="" and 0 or tonumber(raw)
        if not C:Integer(n,true) or key~="gold" and n>99 then
          return nil,row[2]..": введите целые золото, серебро и медь; серебро и медь от 0 до 99"
        end
        parts[key]=n
      end
      cfg[row[1]]=parts.gold*10000+parts.silver*100+parts.copper
    else cfg[row[1]]=trim(self.panel.inputs[row[1]]:GetText()) end
  end
  return cfg
end
function F:LoadForm()
  self.panel.turnover:SetChecked(self.db.config.turnover==true)
  for _,row in ipairs(fields) do
    local value=self.db.config[row[1]]
    if row.money then
      local boxes=self.panel.money[row[1]]
      boxes.gold:SetText(tostring(math.floor(value/10000)));boxes.silver:SetText(tostring(math.floor(value/100)%100));boxes.copper:SetText(tostring(value%100))
    else self.panel.inputs[row[1]]:SetText(value==0 and (row[1]=="raw_item" or row[1]=="output_item") and "" or value) end
  end
end
function F:ClearFormFocus()
  for _,box in pairs(self.panel.inputs) do box:ClearFocus() end
  for _,boxes in pairs(self.panel.money) do for _,box in pairs(boxes) do box:ClearFocus() end end
end
function F:SaveForm()
  local c,why=self:ReadForm();local ok
  if c then ok,why=self:Configure(c) end
  self:ClearFormFocus()
  self.panel.message:SetText(ok and "Настройки сохранены. Для работы нажмите «Запустить цикл»" or why)
  self:Refresh();return ok,why
end
local function makeField(parent,row,x,y,width,p)
  S.MakeText(parent,row[2],x,y,width)
  if row.money then
    local boxes={};p.money[row[1]]=boxes
    local labels={"|cffffd700з|r","|cffc7c7cfс|r","|cffd99a62м|r"}
    for i,key in ipairs({"gold","silver","copper"}) do
      local left=x+(i-1)*110;boxes[key]=S.MakeInput(parent,"0",left,y-20,80)
      boxes[key]:SetNumeric(true);S.MakeText(parent,labels[i],left+85,y-25,22)
    end
  else
    local find=row[1]=="raw_item" or row[1]=="output_item"
    p.inputs[row[1]]=S.MakeInput(parent,row[3],x,y-20,find and width-80 or width)
    if find then p.finders[#p.finders+1]=S.MakeButton(parent,"Найти",x+width-72,y-20,72,function() F:ResolveField(row[1]) end) end
  end
  local hint=S.MakeText(parent,row[4],x,y-47,width);hint:SetTextColor(.65,.75,.8);hint:SetHeight(16);p.hints[row[1]]=hint
end
function F:ShowAdvanced()
  S:OpenWindow(self.advancedPanel)
end
function F:ResolveField(key)
  local p=self.panel;local text=tostring(p.inputs[key]:GetText())
  local ok,why=S:Lookup(text,function(rows)
    if #rows==1 then p.inputs[key]:SetText(rows[1].item_id);p.message:SetText(rows[1].name or C.Items:Name(rows[1].item_id))
    elseif #rows>1 then S:ShowPicker(rows,function(id) p.inputs[key]:SetText(id) end)
    else p.message:SetText("Предмет не найден. Вставьте ссылку или ID") end
  end)
  if not ok then p.message:SetText(why) end
end
function F:ShowLog()
  if not self.logPanel then
    local p=S.MakePanel(750,440);self.logPanel=p
    S.MakeText(p,"Цикл · покупки, получение, отправка и остановки",18,-18,700)
    local scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate");scroll:SetPoint("TOPLEFT",18,-55);scroll:SetSize(690,330)
    local body=C.Fonts:CreateFrame("EditBox",nil,scroll);body:SetMultiLine(true);body:SetAutoFocus(false);body:SetSize(680,330)
    body:SetFontObject("GameFontHighlightSmall");scroll:SetScrollChild(body);p.text=body
    S.MakeButton(p,"Закрыть",570,-395,150,function() p:Hide() end)
  end
  local kinds={bought="Куплено",received="Получено",sent="Отправлено",phase="Этап",started="Запуск",craft_started="Крафт начался",craft_finished="Крафт завершён",delivery_wait="Ждём доставку",craft_retry="Повтор запуска крафта",mail_due="Пора на почту",inventory_wait="Обновление сумок",finished="Цикл завершён",reserve_reached="Резерв денег",reserve_replenished="Баланс пополнен",
    turnover_resume="Оборот продолжен",turnover_error="Оборот остановлен",character_switch="Смена персонажа",vendor_sold="Продано торговцу",money_sent="Деньги отправлены",money_received="Деньги получены",product_received="Твинк получил продукцию",turnover_round="Новый оборот",
    money_prepared="Денежное письмо подготовлено",money_submitted="Денежное письмо: ожидаю ответ",money_error="Ошибка денежного письма",money_game_error="Сообщение игры о денежном письме",
    receipt_retry="Повтор получения с почты",receipt_error="Ответ игры при получении"}
  local lines={}
  for i=#(self.db.log or {}),1,-1 do
    local row=self.db.log[i]
    lines[#lines+1]=date("%H:%M:%S",row.at).." · "..(kinds[row.kind] or row.kind)..(row.phase and " · "..(self.phaseNames[row.phase] or row.phase) or "")
      ..(row.quantity and " · "..row.quantity.." шт." or "")..(row.cost and " · "..GetMoneyString(row.cost,true) or "")
      ..(row.recipient and " → "..row.recipient or "")..(row.reason and " · "..row.reason or "")
  end
  self.logPanel.text:SetText(table.concat(lines,"\n"));S:OpenWindow(self.logPanel)
end
function F:Refresh()
  local p=self.panel;if not p then return end
  p.status:SetText(self:Status())
  p.interaction:SetText(self:InteractionDescription())
  local a=C.Automation and C.Automation.config or {}
  local key=trim(p.inputs.craft_key:GetText()):upper()
  local conflict=key==a.trade_key or key==a.interact_key or key==a.reload_key
  p.hints.craft_key:SetText(conflict and key.." занята Worker. Выберите другую клавишу крафта" or "Ваш макрос должен создавать выбранный готовый предмет")
  p.hints.craft_key:SetTextColor(conflict and 1 or .65,conflict and .5 or .75,conflict and .3 or .8)
  p.help:SetText("Клавиши Worker: покупка "..(a.trade_key or "—").." · взаимодействие "..(a.interact_key or "—").." · /reload "..(a.reload_key or "—")..". Для крафта используйте отдельную клавишу со своим макросом. Крафт и закупка работают одновременно")
  local s=self.db.stats
  p.counters:SetText("Куплено: "..(s.bought or 0).." · Получено: "..(s.received or 0).." · Скрафчено: "..(s.crafted or 0).." · Отправлено: "..(s.sent or 0))
  local raw=self:Bag(self.db.config.raw_item);local output=self:Bag(self.db.config.output_item)
  local stack=self:StackSize();local target=stack and stack*self.db.config.send_stacks
  p.hints.send_stacks:SetText(target and "Порог отправки: "..target.." шт.; при заполнении сумок — раньше" or "Жду размер стака из игры")
  p.inventory:SetText("В сумках: сырьё "..raw..", готовое "..output.." / "..(target or "…").." · Ожидает почты: "..(self.db.undelivered or 0).." · Расход: "..GetMoneyString(s.spent or 0,true))
  p.start:SetText(self:Running() and "Остановить цикл" or C.TradingTurnover and C.TradingTurnover:CanResume() and "Продолжить оборот" or "Запустить цикл")
  p.save:SetEnabled(not self:Running() and not self.db.intent)
  for _,b in ipairs(p.finders or {}) do b:SetEnabled(not self:Running()) end
  local turnover=C.TradingTurnover and C.TradingTurnover:State()
  p.reconcile:SetEnabled(not self:Running() and (self.db.intent~=nil or turnover and turnover.intent~=nil))
end
function F:Show()
  if not self.db or self.scope~=C.Trading:Scope() then self:Initialize() end
  if not self.panel then
    local p=S.MakePanel(860,650);self.panel=p;p.cennikKeepOnAuctionTab=true;p.inputs={};p.money={};p.finders={};p.hints={}
    S.MakeText(p,"Закупка → крафт → почта",18,-18,500)
    S.MakeButton(p,"Импорт / экспорт настроек",580,-12,240,function() C.Trading:ShowSettingsTransfer() end)
    p.status=S.MakeText(p,"",18,-56,820);p.status:SetHeight(36)
    p.counters=S.MakeText(p,"",18,-99,820);p.counters:SetHeight(24)
    p.inventory=S.MakeText(p,"",18,-124,820);p.inventory:SetHeight(28)
    for i,row in ipairs(mainFields) do
      makeField(p,row,18+((i-1)%2)*420,-167-math.floor((i-1)/2)*64,394,p)
    end
    p.interaction=S.MakeText(p,"",18,-430,820);p.interaction:SetHeight(36)
    p.help=S.MakeText(p,"",18,-477,820);p.help:SetHeight(34)
    p.advanced=S.MakeButton(p,"Дополнительные настройки",18,-523,265,function() F:ShowAdvanced() end)
    p.message=S.MakeText(p,"",300,-519,525);p.message:SetHeight(42)
    p.save=S.MakeButton(p,"Сохранить",18,-580,140,function() F:SaveForm() end)
    p.start=S.MakeButton(p,"Запустить цикл",170,-580,200,function()
      if F:Running() then F:Stop();F:Refresh();return end
      local ok,why=F:SaveForm()
      if ok then ok,why=F:Start() end
      p.message:SetText(ok and "Цикл запущен" or why);F:Refresh()
    end)
    S.MakeButton(p,"Лог",382,-580,100,function() F:ShowLog() end)
    p.reconcile=S.MakeButton(p,"Почта проверена вручную",494,-580,330,function()
      if F:ReconcileMail() then p.message:SetText("Результат проверен. Можно снова запустить цикл") end
      F:Refresh()
    end)
    S.MakeText(p,"Сохранение настроек не запускает покупки. Цикл работает только после нажатия «Запустить цикл».",18,-620,820)
    local extra=S.MakePanel(860,490);self.advancedPanel=extra;extra.cennikKeepOnAuctionTab=true
    S.MakeText(extra,"Цикл · дополнительные настройки",18,-18,800)
    for i,row in ipairs(extraFields) do makeField(extra,row,18+((i-1)%2)*420,-62-math.floor((i-1)/2)*72,390,p) end
    p.turnover=CreateFrame("CheckButton",nil,extra,"UICheckButtonTemplate");p.turnover:SetPoint("TOPLEFT",18,-365)
    S.MakeText(extra,"Возвращать деньги через твинка и продолжать закупку",54,-372,760)
    S.MakeText(extra,"Твинк — получатель готового, сразу под основным в списке персонажей. Вход: ↓ / ↑ и Enter. Оба стоят у почты и своего NPC.",18,-403,810)
    S.MakeButton(extra,"Готово",18,-445,180,function() extra:Hide();S:FocusWindow(p) end)
    S.MakeText(extra,"Применяются кнопкой «Сохранить» в основном окне",210,-451,610)
  end
  self:LoadForm();self:Refresh();S:OpenWindow(self.panel)
end
