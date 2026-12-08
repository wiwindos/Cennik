local _,C=...
local T,S=C.Trading,C.Sniper
local names={snipe="Снайп",trap="Ловушка",sell="Продажа",crawler="Краулер"}
local function number(raw,emptyZero)
  if type(raw)=="number" then return raw end
  if type(raw)~="string" then return end
  raw=raw:match("^%s*(.-)%s*$"):gsub(",",".")
  if raw=="" and emptyZero then return 0 end
  return tonumber(raw)
end
local function value(box) return number(box:GetText()) end
local function visible(widget,show) if show then widget:Show() else widget:Hide() end end
local function makePanel(width,height)
  local p=S.MakePanel(width,height)
  p.cennikKeepOnAuctionTab=true
  return p
end
local formKeys={"item","gold","silver","copper","quantity","portion","total","keep","max_active","cooldown","sale_cooldown"}
function T:CaptureCardDraft()
  local p=self.panel
  if not p or p.changing or self.editMode=="snipe" or not p.goalID or not self.db.strategies[p.goalID] then return end
  local draft={kind=self.editMode,item_id=p.itemID or self.db.strategies[p.goalID].item_id,
    umo=self.editMode=="trap" and p.umo:GetChecked()==true,unlimited=self.editMode=="trap" and p.unlimited:GetChecked()==true,smart=self.editMode=="trap" and p.smart:GetChecked()==true,smart_ladder=self.editMode=="trap" and p.ladder:GetChecked()==true,fast=p.form_fast,confirm_immediate=p.form_confirm,fields={},smart_options={},sell_options={}}
  for _,key in ipairs(formKeys) do draft.fields[key]=p[key]:GetText() end
  for key in pairs(self.smartDefaults) do draft.smart_options[key]=p.smartInputs[key]:GetText() end
  for key in pairs(self.saleDefaults) do draft.sell_options[key]=p.saleInputs[key]:GetText() end
  self.db.card_drafts[p.goalID]=draft
end
function T:CommitCardDraft(id)
  local draft=self.db.card_drafts[id];if not draft then return true end
  local f=draft.fields
  local item=draft.item_id or tonumber(f.item) or tonumber(f.item:match("item:(%d+)"))
  if not item and self.db.strategies[id] then item=self.db.strategies[id].item_id end
  local gold,silver,copper=number(f.gold,true),number(f.silver,true),number(f.copper,true)
  if draft.smart then gold,silver,copper=0,0,0 end
  if not C:Integer(gold,true) or not C:Integer(silver,true) or not C:Integer(copper,true) or silver>99 or copper>99 then return false,"Проверьте цену карточки" end
  local def={umo=draft.umo==true,kind=draft.kind,item_id=item,price=gold*10000+silver*100+copper,smart=draft.smart,smart_ladder=draft.smart_ladder==true,smart_options={},
    unlimited=draft.unlimited==true,total=number(draft.kind=="sell" and f.total or f.quantity) or (draft.unlimited and 1000),keep=draft.kind=="sell" and 0 or number(f.keep),portion=number(f.portion),
    max_active=draft.kind=="sell" and 0 or tonumber(f.max_active),cooldown=number(draft.kind=="sell" and (f.sale_cooldown or f.cooldown) or f.cooldown),fast=draft.fast,confirm_immediate=draft.confirm_immediate,
    sell_options={}}
  def.sell_from_bags=draft.kind=="sell" and def.total==0
  if def.sell_from_bags then
    local existing=self.db.strategies[id]
    def.total=existing and existing.sell_from_bags and existing.total or self:SaleInventoryCount(item)
    if def.total==0 then return false,"В сумках нет этого предмета для продажи" end
  end
  for key,default in pairs(self.saleDefaults) do
    local raw=draft.sell_options and draft.sell_options[key]
    local n=default;if raw~=nil then n=number(raw) end
    if draft.kind=="sell" and not n then return false,"Проверьте числа в настройках продажи" end
    def.sell_options[key]=n
  end
  for key in pairs(self.smartDefaults) do
    def.smart_options[key]=tonumber(draft.smart_options[key])
    if draft.kind=="trap" and not def.smart_options[key] then return false,"Проверьте числа в настройках карточки" end
  end
  local ok,result=self:SaveStrategy(def,id)
  if ok and self.panel and self.panel.goalID==id then self.panel.formError=false end
  return ok,result
end
function T:FlushCardDrafts(kind)
  kind=kind or "trap"
  if self.panel and self.editMode==kind then self:CaptureCardDraft() end
  for id in pairs(C:Clone(self.db.card_drafts)) do
    local s=self.db.strategies[id]
    if s and s.kind==kind and s.batch_selected then
      local ok,reason=self:CommitCardDraft(id)
      if not ok then return false,C.Items:Name(s.item_id)..": "..reason end
    end
  end
  return true
end
function T:ChooseMode(mode,id)
  if mode=="crawler" then self:ShowCrawler();return end
  local p=self.panel
  if p.goalID and self.editMode~="snipe" then self:CommitCardDraft(p.goalID) end
  p.draftRevision=p.draftRevision+1
  if self.panel then self.panel.detailsOpen=false end
  if self.saleSettings then self.saleSettings:Hide() end
  self.editMode=mode or "snipe";p.goalID=id or false;p.changing=true;p.itemID=false;p.formError=false
  p.item:SetText("");p.gold:SetText("0");p.silver:SetText("0");p.copper:SetText("0")
  p.unlimited:SetChecked(self.editMode=="trap")
  p.quantity:SetText(self.editMode=="trap" and "1000" or "1");p.portion:SetText("1");p.total:SetText("0")
  p.keep:SetText("1");p.max_active:SetText("20");p.cooldown:SetText("1")
  p.sale_cooldown:SetText("0")
  for key,default in pairs(self.saleDefaults) do p.saleInputs[key]:SetText(default) end
  p.form_fast=true;p.form_confirm=true
  p.smart:SetChecked(false)
  p.ladder:SetChecked(false);p.umo:SetChecked(false)
  for key,default in pairs(self.smartDefaults) do p.smartInputs[key]:SetText(default) end
  if id then
    local row
    if mode=="snipe" then local r=C.db.sniper.rules[id];row=r and {item_id=r.definition.item_id,price=r.definition.unit_limit_copper,total=r.definition.quantity}
    else local saved=self.db.strategies[id];row=saved and (saved.pending_settings or saved) end
    if row then
      p.itemID=row.item_id;p.item:SetText(C.Items:Name(row.item_id))
      local price=row.price or 0
      p.gold:SetText(math.floor(price/10000));p.silver:SetText(math.floor(price/100)%100);p.copper:SetText(price%100)
      p.unlimited:SetChecked(row.unlimited==true)
      p.quantity:SetText(row.total or 1);p.total:SetText(row.sell_from_bags and 0 or row.total or 0);p.portion:SetText(row.portion or 1)
      p.keep:SetText(row.keep or 1);p.max_active:SetText(row.max_active or 20);p.cooldown:SetText(row.cooldown or 1)
      p.sale_cooldown:SetText(row.cooldown or 0)
      for key,default in pairs(self.saleDefaults) do p.saleInputs[key]:SetText(row.sell_options and row.sell_options[key] or default) end
      p.smart:SetChecked(row.smart==true)
      if row.fast~=nil then p.form_fast=row.fast end
      if row.confirm_immediate~=nil then p.form_confirm=row.confirm_immediate end
      p.ladder:SetChecked(row.smart_ladder==true);p.umo:SetChecked(row.umo==true)
      for key,default in pairs(self.smartDefaults) do p.smartInputs[key]:SetText(row.smart_options and row.smart_options[key] or default) end
    end
  end
  local draft=id and self.db.card_drafts[id]
  if draft and mode~="snipe" then
    for _,key in ipairs(formKeys) do if draft.fields[key]~=nil then p[key]:SetText(draft.fields[key]) end end
    for key,default in pairs(self.saleDefaults) do p.saleInputs[key]:SetText(draft.sell_options and draft.sell_options[key] or default) end
    p.itemID=draft.item_id or self.db.strategies[id] and self.db.strategies[id].item_id
    if draft.unlimited~=nil then p.unlimited:SetChecked(draft.unlimited==true) end
    p.smart:SetChecked(draft.smart);p.ladder:SetChecked(draft.smart_ladder==true);p.umo:SetChecked(draft.umo==true)
    if draft.fast~=nil then p.form_fast=draft.fast end
    if draft.confirm_immediate~=nil then p.form_confirm=draft.confirm_immediate end
    for key in pairs(self.smartDefaults) do p.smartInputs[key]:SetText(draft.smart_options[key]) end
  end
  if id then self.db.selected_goals[self.editMode]=id end
  p.changing=false;self:RefreshPanel()
end
function T:FormSignature()
  local p=self.panel;local fields={self.editMode,p.goalID or ""}
  for _,key in ipairs(formKeys) do fields[#fields+1]=p[key]:GetText() end
  for _,key in ipairs({"gap_percent","analysis_seconds","bait_wait_seconds","drop_wait_seconds"}) do fields[#fields+1]=p.saleInputs[key]:GetText() end
  fields[#fields+1]=p.unlimited:GetChecked() and "unlimited" or "finite"
  fields[#fields+1]=p.smart:GetChecked() and "smart" or "normal"
  fields[#fields+1]=p.ladder:GetChecked() and "ladder" or "direct"
  fields[#fields+1]=p.umo:GetChecked() and "umo" or "standard"
  fields[#fields+1]=p.form_fast and "fast" or "normal";fields[#fields+1]=p.form_confirm and "immediate" or "worker"
  for _,key in ipairs({"discount","fast_count","pause_minutes","pause_factor","max_pause_minutes"}) do fields[#fields+1]=p.smartInputs[key]:GetText() end
  return table.concat(fields,"|")
end
function T:ShowGoalSpeed(id)
  if id and self.panel.goalID~=id then self:ChooseMode("trap",id) end
  self:OpenDetails()
end
function T:RefreshGoalSpeed() if self.panel then self:RefreshPanel() end end
function T:FitWindows()
  local width=tonumber(UIParent and UIParent:GetWidth()) or 0
  local height=tonumber(UIParent and UIParent:GetHeight()) or 0
  for _,entry in ipairs({{self.panel,740,500},{self.statsPanel,1040,600},{self.crawlerPanel,820,670},{self.crawlerLogPanel,780,440},{self.crawlerTransfer,630,390},{self.crawlerChoices,620,420},{self.crawlerSettings,520,420},{self.settingsTransfer,740,440}}) do
    local window=entry[1]
    if window then
      local scale=math.min(1,width>32 and (width-32)/entry[2] or 1,height>40 and (height-40)/entry[3] or 1)
      if window.cennikTradeScale~=scale then window.cennikTradeScale=scale;window:SetScale(scale) end
    end
  end
end
function T:Submit(saveOnly)
  local p=self.panel
  p.formError=false
  local focus=GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus()
  if focus and focus.ClearFocus then focus:ClearFocus() end
  if not saveOnly and self:GoalRunning(self.editMode,p.goalID) then
    self:StopGoal(self.editMode,p.goalID)
    self:RefreshPanel();return
  end
  local smart=self.editMode=="trap" and p.smart:GetChecked()==true
  local gold,silver,copper=number(p.gold:GetText(),true),number(p.silver:GetText(),true),number(p.copper:GetText(),true)
  if smart then gold,silver,copper=0,0,0 end
  if not C:Integer(gold,true) or not C:Integer(silver,true) or not C:Integer(copper,true) or silver>99 or copper>99 then p.formError="Введите цену: серебро и медь от 0 до 99";self:Notice(p.formError);return end
  local price=gold*10000+silver*100+copper
  if not C:Integer(price,smart or self.editMode=="sell") then p.formError="Укажите положительную цену за штуку";self:Notice(p.formError);return end
  if smart then price=0 end
  local mode=self.editMode;local signature=self:FormSignature();local id=p.goalID
  local unlimited=mode=="trap" and p.unlimited:GetChecked()==true
  local values={umo=mode=="trap" and p.umo:GetChecked()==true,unlimited=unlimited,price=price,portion=value(p.portion),total=(mode=="sell" and value(p.total) or value(p.quantity)) or (unlimited and 1000),
    keep=mode=="sell" and 0 or value(p.keep),max_active=mode=="sell" and 0 or value(p.max_active),cooldown=mode=="sell" and value(p.sale_cooldown) or value(p.cooldown),smart=smart,
    smart_ladder=p.ladder:GetChecked()==true,smart_options={}}
  values.sell_from_bags=mode=="sell" and values.total==0
  if mode=="trap" then values.fast=p.form_fast;values.confirm_immediate=p.form_confirm end
  if mode=="sell" then
    values.sell_options={}
    for key in pairs(self.saleDefaults) do
      values.sell_options[key]=value(p.saleInputs[key])
      if not values.sell_options[key] then p.formError="Проверьте числа в настройках продажи";T:RefreshPanel();return end
    end
  end
  for key in pairs(self.smartDefaults) do
    values.smart_options[key]=value(p.smartInputs[key])
    if mode=="trap" and not values.smart_options[key] then p.formError="Проверьте числа в настройках ловушки";self:Notice(p.formError);return end
  end
  local function start(item)
    if signature~=T:FormSignature() then T:Notice("Форма изменилась. Нажмите «Запустить» снова");return end
    values.item_id=item
    p.itemID=item
    if mode=="sell" and values.total==0 then
      values.total=T:SaleInventoryCount(item)
      if values.total==0 then p.formError="В сумках нет этого предмета для продажи";T:RefreshPanel();return end
    end
    local ok,result
    if saveOnly then values.kind=mode;ok,result=T:SaveStrategy(values,id)
    else ok,result=T:StartGoal(mode,values,id) end
    if ok or (result and ((mode=="snipe" and C.db.sniper.rules[result]) or T.db.strategies[result])) then p.goalID=result end
    if not ok and type(result)=="string" and not p.goalID then T:Notice(result) end
    if not ok and result~=p.goalID then p.formError=result;T:Notice(result) end
    if ok and saveOnly then T:Notice("Карточка сохранена"..(T.db.strategies[result].pending_settings and "; применится при следующем безопасном заходе" or "")) end
    T:RefreshPanel()
  end
  local item=p.itemID or tonumber(p.item:GetText()) or tonumber(p.item:GetText():match("item:(%d+)"))
  if item then start(item);return end
  local ok,reason=S:Lookup(p.item:GetText(),function(rows)
    if #rows==1 then start(rows[1].item_id)
    elseif #rows>1 then S:ShowPicker(rows,start)
    else T:Notice("Предмет не найден. Перетащите его из сумок или вставьте ссылку") end
  end)
  if not ok then self:Notice(reason) end
end
function T:DefaultGoal(mode)
  local selected
  for id,s in pairs(self.db.strategies) do if s.kind==mode and s.enabled then
    if selected then return nil end
    selected=id
  end end
  return selected
end
local function place(widget,x,y,width,height)
  widget:ClearAllPoints();widget:SetPoint("TOPLEFT",x,y)
  if width then widget:SetWidth(width) end;if height then widget:SetHeight(height) end
end
local function money(n)
  if n==nil then return "—" end
  local sign=n<0 and "−" or "";n=math.floor(math.abs(n)+.5)
  if n>=10000 then return sign..math.floor(n/10000).."з "..math.floor(n/100)%100 .."с" end
  if n>=100 then return sign..math.floor(n/100).."с "..n%100 .."м" end
  return sign..n.."м"
end
function T:OpenDetails()
  local p=self.panel;p.detailsOpen=not p.detailsOpen
  self:RefreshPanel()
end
function T:DraftChanged()
  local p=self.panel;if not p or p.changing then return end
  self:CaptureCardDraft();p.draftRevision=(p.draftRevision or 0)+1
  local revision=p.draftRevision;local id=p.goalID
  C_Timer.After(.35,function()
    if p.draftRevision~=revision or p.goalID~=id or not id or T.editMode=="snipe" then return end
    local ok,reason=T:CommitCardDraft(id);p.formError=not ok and reason or false
    T:RefreshPanel()
  end)
end
function T:SaveFormDraft()
  local p=self.panel;if not p or p.changing then return end
  self:CaptureCardDraft()
  if p.goalID and self.editMode~="snipe" then
    local ok,reason=self:CommitCardDraft(p.goalID);p.formError=not ok and reason or false
  end
  self:RefreshPanel()
end
function T:MarkFormInputs()
  local p=self.panel
  local checks={{p.gold,0,10000000,true},{p.silver,0,99,true},{p.copper,0,99,true},
    {p.quantity,1,1000000,true},{p.portion,1,1000000,true},{p.total,0,1000000,true},{p.keep,0,1000000,true},
    {p.smartInputs.discount,0,99.99,false},{p.smartInputs.fast_count,1,1000,true},
    {p.smartInputs.pause_minutes,1,1440,false},{p.smartInputs.pause_factor,1,10,false},
    {p.smartInputs.max_pause_minutes,1,1440,false},{p.saleInputs.gap_percent,1,90,false},
    {p.saleInputs.analysis_seconds,0,60,false},{p.saleInputs.bait_wait_seconds,1,300,false},
    {p.saleInputs.drop_wait_seconds,0,30,false},{p.sale_cooldown,0,3600,true}}
  for _,check in ipairs(checks) do
    local box,min,max,integer=unpack(check);local n=tonumber(box:GetText())
    local valid=box==p.quantity and self.editMode=="trap" and p.unlimited:GetChecked() or n and n>=min and n<=max and (not integer or math.floor(n)==n)
    local note=not valid and ((integer and "Целое число" or "Число").." от "..min.." до "..max) or false
    if box.validationNote~=note then
      box.validationNote=note
      if note then box:SetTextColor(1,.4,.35) else box:SetTextColor(.92,.94,.96) end
    end
  end
end
function T:SetFormItem(item,name)
  local p=self.panel
  if p.goalID and self.editMode~="snipe" then
    local saved=self.db.strategies[p.goalID]
    if saved and saved.item_id~=item then p.formError="Для другого предмета нажмите «+ Цель»";self:RefreshPanel();return end
  end
  p.changing=true;p.item:SetText(name or C.Items:Name(item));p.itemID=item;p.changing=false
  p.item:ClearFocus();self:DraftChanged()
end
function T:ResolveFormItem()
  local p=self.panel
  local ok,reason=S:Lookup(p.item:GetText(),function(rows)
    if #rows==1 then T:SetFormItem(rows[1].item_id,rows[1].name)
    elseif #rows>1 then S:ShowPicker(rows,function(item) T:SetFormItem(item) end)
    else p.formError="Предмет не найден: вставьте ссылку или перетащите из сумки";T:RefreshPanel() end
  end)
  if not ok then p.formError=reason;self:RefreshPanel() end
end
function T:Show(mode)
  if mode=="crawler" then self:ShowCrawler();return end
  if self.crawlerPanel then self.crawlerPanel:Hide() end
  mode=mode or self.editMode or "trap"
  if self.db and self.scope~=self:Scope() and not C.db.pending then self:Initialize() end
  if not self.db then return end
  local selected=mode=="snipe" and S.selected or self.db.selected_goals[mode or "snipe"] or self:DefaultGoal(mode)
  if selected and mode~="snipe" and not self.db.strategies[selected] then selected=nil end
  local p=self.panel
  if not p then
    p=makePanel(740,500);self.panel=p;p.formWidth=310;p.draftRevision=0;p.elapsed=0
    S.MakeText(p,"Cennik · Торговля · "..C.VERSION,18,-16,450)
    p.settingsTransfer=S.MakeButton(p,"Импорт / экспорт",510,-12,186,function() T:ShowSettingsTransfer() end)
    p.tabs={};for i,key in ipairs({"trap","sell","snipe"}) do
      p.tabs[key]=S.MakeButton(p,names[key],18+(i-1)*112,-52,104,function() T:ChooseMode(key) end)
    end
    p.crawler=S.MakeButton(p,"Краулер",354,-52,104,function() T:ShowCrawler() end)
    p.flow=S.MakeButton(p,"Цикл",466,-52,104,function() C.TradingFlow:Show() end)
    p.statistics=S.MakeButton(p,"Статистика",588,-52,132,function() T:ShowStats() end)
    p.editor=C.Fonts:CreateFrame("Frame",nil,p);p.editor:SetAllPoints(p)
    p.heading=S.MakeText(p.editor,"",18,-93,310)
    p.item=S.MakeInput(p.editor,"",18,-123,310)
    p.item:SetScript("OnTextChanged",function(_,user) if not p.changing then
      p.itemID=tonumber(p.item:GetText()) or tonumber(p.item:GetText():match("item:(%d+)")) or false
      if user then T:DraftChanged() end
    end end)
    p.item:SetScript("OnReceiveDrag",function()
      if p.goalID then T:Notice("Для другого предмета нажмите «+ Цель»");return end
      if GetCursorInfo then local kind,id,link=GetCursorInfo();if kind=="item" then p.item:SetText(link or tostring(id));p.itemID=id;ClearCursor() end end
    end)
    p.item:SetScript("OnEnterPressed",function() T:ResolveFormItem() end)
    p.item:SetScript("OnEscapePressed",function() p.item:ClearFocus() end)
    if not self.linkHook then hooksecurefunc("HandleModifiedItemClick",function(link)
      if p:IsShown() and p.item:HasFocus() then p.item:SetText(link);p.itemID=tonumber(link:match("item:(%d+)")) end
    end);self.linkHook=true end
    p.smart=C.Fonts:CreateFrame("CheckButton",nil,p.editor,"UICheckButtonTemplate");p.smart:SetSize(24,24);p.smart:SetPoint("TOPLEFT",18,-166)
    p.smartLabel=S.MakeText(p.editor,"Цена от рынка, %",46,-173,190)
    p.smart:SetScript("OnClick",function() T:SaveFormDraft() end)
    p.priceLabel=S.MakeText(p.editor,"",18,-207,310)
    p.gold=S.MakeInput(p.editor,0,18,-230,72);p.goldUnit=S.MakeText(p.editor,"з",94,-237,14)
    p.silver=S.MakeInput(p.editor,0,120,-230,65);p.silverUnit=S.MakeText(p.editor,"с",189,-237,14)
    p.copper=S.MakeInput(p.editor,0,215,-230,65);p.copperUnit=S.MakeText(p.editor,"м",284,-237,14)
    p.smartInputs={};p.smartInputs.discount=S.MakeInput(p.editor,18,227,-230,80)
    p.smartPrice=S.MakeText(p.editor,"",18,-264,310);p.smartPrice:SetHeight(34)
    p.labels={}
    for _,entry in ipairs({{"quantity","Купить, шт.",1000,-303},{"portion","Порция продажи, шт.",1,-303},
      {"total","Всего продать · 0 = сумки",0,-337},{"keep","Приманка, шт.",1,-337}}) do
      p.labels[entry[1]]=S.MakeText(p.editor,entry[2],18,entry[4]-6,212)
      p[entry[1]]=S.MakeInput(p.editor,entry[3],238,entry[4],90)
    end
    p.labels.quantity:SetWidth(150)
    p.unlimited=C.Fonts:CreateFrame("CheckButton",nil,p.editor,"UICheckButtonTemplate");p.unlimited:SetSize(24,24);p.unlimited:SetPoint("TOPLEFT",178,-299)
    p.unlimitedLabel=S.MakeText(p.editor,"∞",206,-306,24)
    p.unlimited:SetScript("OnClick",function() T:SaveFormDraft() end)
    p.save=S.MakeButton(p.editor,"Добавить",18,-374,148,function() T:Submit(true) end)
    p.run=S.MakeButton(p.editor,"Запустить",176,-374,152,function() T:Submit() end)
    p.advancedButton=S.MakeButton(p.editor,"Дополнительно…",18,-409,310,function() T:OpenDetails() end)
    p.hint=S.MakeText(p,"",18,-447,310);p.hint:SetHeight(42)
    p.details=C.Fonts:CreateFrame("Frame",nil,p);p.details:SetPoint("TOPLEFT",18,-94);p.details:SetSize(310,344);p.details:Hide()
    p.groups={};for _,key in ipairs({"trap","sell","snipe"}) do
      local group=C.Fonts:CreateFrame("Frame",nil,p.details);group:SetAllPoints(p.details);group:Hide();group.cennikKeepOnAuctionTab=true;p.groups[key]=group
    end
    self.smartSettings=p.groups.trap;self.speedPanel=p.groups.trap;self.saleSettings=p.groups.sell;self.advanced=p.groups.snipe
    local trap=p.groups.trap
    for i,entry in ipairs({{"fast_count","Приманок в серии"},{"pause_minutes","Первая пауза, мин."},{"pause_factor","Множитель паузы"},{"max_pause_minutes","Максимум паузы, мин."}}) do
      S.MakeText(trap,entry[2],0,-13-(i-1)*37,215)
      p.smartInputs[entry[1]]=S.MakeInput(trap,T.smartDefaults[entry[1]],228,-7-(i-1)*37,78)
    end
    local function speed(field)
      local form=field=="fast" and "form_fast" or "form_confirm";p[form]=not p[form]
      if p.goalID then T:SetGoalSpeed(p.goalID,field,p[form]) end
      T:DraftChanged();T:RefreshPanel()
    end
    p.fast=S.MakeButton(trap,"",0,-162,310,function() speed("fast") end)
    p.confirm=S.MakeButton(trap,"",0,-197,310,function() speed("confirm_immediate") end)
    trap.fast=p.fast;trap.confirm=p.confirm
    p.ladder=C.Fonts:CreateFrame("CheckButton",nil,trap,"UICheckButtonTemplate");p.ladder:SetPoint("TOPLEFT",0,-239);p.ladder:SetSize(24,24)
    S.MakeText(trap,"Лесенка до цены ловушки",28,-246,278)
    p.ladder:SetScript("OnClick",function() T:SaveFormDraft() end)
    p.umo=C.Fonts:CreateFrame("CheckButton",nil,trap,"UICheckButtonTemplate");p.umo:SetPoint("TOPLEFT",0,-271);p.umo:SetSize(24,24)
    S.MakeText(trap,"Умом · 2 с поиска без приманки",28,-278,278)
    p.umo:SetScript("OnClick",function() T:SaveFormDraft() end)
    local n=S.MakeText(trap,"Серия и паузы работают при любой цене.",0,-299,310);n:SetHeight(14)
    p.saleInputs={};for i,entry in ipairs({{"gap_percent","Подозрительный гэп, %"},{"analysis_seconds","Первичный анализ, с"},
      {"bait_wait_seconds","Проверка приманки, с"},{"drop_wait_seconds","Ожидание снижения, с"}}) do
      S.MakeText(p.groups.sell,entry[2],0,-14-(i-1)*42,220)
      p.saleInputs[entry[1]]=S.MakeInput(p.groups.sell,T.saleDefaults[entry[1]],228,-8-(i-1)*42,78)
    end
    S.MakeText(p.groups.sell,"Пауза выставления, с",0,-187,220)
    p.sale_cooldown=S.MakeInput(p.groups.sell,0,228,-181,78)
    local n2=S.MakeText(p.groups.sell,"В круге: проверка или выставление → следующая цель. Каждый круг — проверка конкурентов. Новая порция — после выкупа или по прежним условиям.",0,-230,310);n2:SetHeight(62)
    p.advancedLabels={};for _,key in ipairs({"max_active","cooldown"}) do
      p[key]=S.MakeInput(p.groups.snipe,key=="max_active" and 20 or 1,0,-40,80);p[key]:Hide()
      p.advancedLabels[key]=S.MakeText(p.groups.snipe,"",0,-40,200);p.advancedLabels[key]:Hide()
    end
    S.MakeText(p.groups.snipe,"Подходящая котировка подтверждается сразу. Цена и количество задаются на основной форме.",0,-16,310)
    p.back=S.MakeButton(p.details,"← К цели",0,-315,310,function()
      if p.goalID then T:CaptureCardDraft();local ok,reason=T:CommitCardDraft(p.goalID);if not ok then p.formError=reason end end
      p.detailsOpen=false;T:RefreshPanel()
    end)
    self.smartDone=p.back;self.saleDone=p.back
    p.goalsTitle=S.MakeText(p,"Мои цели",356,-97,200)
    p.new=S.MakeButton(p,"+ Цель",566,-90,96,function() T:ChooseMode(T.editMode) end)
    p.allTraps=C.Fonts:CreateFrame("CheckButton",nil,p,"UICheckButtonTemplate");p.allTraps:SetSize(24,24);p.allTraps:SetPoint("TOPLEFT",676,-91)
    p.allTraps:SetScript("OnClick",function() T:SetAllBatchSelected(p.allTraps:GetChecked()==true,T.editMode);T:RefreshPanel() end)
    p.allTraps:SetScript("OnEnter",function()
      if GameTooltip then GameTooltip:SetOwner(p.allTraps,"ANCHOR_RIGHT");GameTooltip:SetText(T.editMode=="sell" and "Выбрать / снять все продажи в очереди" or "Выбрать / снять все ловушки в списке");GameTooltip:Show() end
    end)
    p.allTraps:SetScript("OnLeave",function() if GameTooltip then GameTooltip:Hide() end end)
    p.scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate");p.scroll:SetPoint("TOPLEFT",356,-125);p.scroll:SetSize(346,260);p.scroll:SetClipsChildren(true)
    p.body=C.Fonts:CreateFrame("Frame",nil,p.scroll);p.body:SetSize(346,260);p.scroll:SetScrollChild(p.body);p.rows={}
    p.empty=S.MakeText(p.body,"Здесь пока нет целей.\nНажмите «+ Цель», чтобы добавить предмет.",0,-12,320);p.empty:SetHeight(45)
    p.resetSelected=S.MakeButton(p,"Сброс",356,-399,80,function() if p.goalID then local ok,reason=T:ResetGoalCounters(T.editMode,p.goalID);if not ok then p.formError=reason end;T:RefreshPanel() end end)
    p.deleteSelected=S.MakeButton(p,"Удалить",446,-399,90,function() if p.goalID then
      local ok,reason=T:DeleteGoal(T.editMode,p.goalID);if ok then T:ChooseMode(T.editMode) else p.formError=reason;T:RefreshPanel() end
    end end)
    p.startAll=S.MakeButton(p,"Начать все · по кругу",356,-433,214,function()
      local ok,reason
      if T.editMode=="sell" then ok,reason=T:StartSaleQueue() else ok,reason=T:StartAllTraps() end;if not ok then p.formError=reason else p.formError=false end;T:RefreshPanel()
    end)
    p.stopAll=S.MakeButton(p,"Остановить всё",580,-433,140,function() T:StopAll();T:RefreshPanel() end)
    p.yes=S.MakeButton(p,"Выставление было",356,-433,174,function() T:Reconcile(true);T:RefreshPanel() end)
    p.no=S.MakeButton(p,"Не было",540,-433,180,function() T:Reconcile(false);T:RefreshPanel() end)
    self.statusText=S.MakeText(p,"",356,-465,364);self.statusText:SetHeight(30)
    for _,key in ipairs(formKeys) do if key~="item" then p[key]:HookScript("OnTextChanged",function(_,user) if user then T:DraftChanged() end end) end end
    for _,inputs in ipairs({p.smartInputs,p.saleInputs}) do for _,box in pairs(inputs) do box:HookScript("OnTextChanged",function(_,user) if user then T:DraftChanged() end end) end end
    local boxes={};for _,key in ipairs(formKeys) do if key~="item" then boxes[#boxes+1]=p[key] end end
    for _,inputs in ipairs({p.smartInputs,p.saleInputs}) do for _,box in pairs(inputs) do boxes[#boxes+1]=box end end
    for _,box in ipairs(boxes) do
      local edit=box
      edit:SetScript("OnEditFocusLost",function() T:SaveFormDraft() end)
      edit:SetScript("OnEnterPressed",function() edit:ClearFocus();T:SaveFormDraft() end)
      edit:HookScript("OnEnter",function()
        if edit.validationNote and GameTooltip then GameTooltip:SetOwner(edit,"ANCHOR_RIGHT");GameTooltip:SetText(edit.validationNote);GameTooltip:Show() end
      end)
      edit:HookScript("OnLeave",function() if GameTooltip then GameTooltip:Hide() end end)
    end
    p:SetScript("OnUpdate",function(_,elapsed) p.elapsed=(p.elapsed or 0)+elapsed;if p.elapsed>=.3 then p.elapsed=0;T:RefreshPanel() end end)
  end
  p.onUserClose=function() T:MetricsClock();T:SaveFormDraft() end
  self:ChooseMode(mode or "trap",selected);self:FitWindows();self:MetricsClock();S:OpenWindow(p)
end
function T:RefreshPanel()
  local p=self.panel;if not p or not self.db then return end
  local mode=self.editMode or "trap";local smart=mode=="trap" and p.smart:GetChecked();local rotation=self.db.rotation
  self:MarkFormInputs()
  p.goalsTitle:SetText(mode=="trap" and "Мои цели · ✓ в круге" or mode=="sell" and "Продажи · ✓ в очереди" or "Мои цели · "..names[mode])
  for key,button in pairs(p.tabs) do button:SetEnabled(key~=mode) end
  p.heading:SetText(p.goalID and (names[mode].." · настройка цели") or "Новая цель · название, ID или ссылка")
  p.priceLabel:SetText(smart and "Снижение от рынка, %" or mode=="sell" and "Мин. цена за штуку · 0 = без минимума" or "Максимальная цена за штуку")
  for _,key in ipairs({"gold","silver","copper","goldUnit","silverUnit","copperUnit"}) do visible(p[key],not smart) end
  visible(p.smart,mode=="trap");visible(p.smartLabel,mode=="trap");visible(p.smartInputs.discount,smart)
  visible(p.smartPrice,smart)
  for _,key in ipairs({"quantity","portion","total","keep"}) do
    local show=key=="quantity" and mode~="sell" or key=="portion" and mode=="sell" or key=="total" and mode=="sell" or key=="keep" and mode=="trap"
    visible(p[key],show and not (key=="quantity" and mode=="trap" and p.unlimited:GetChecked()));visible(p.labels[key],show)
  end
  visible(p.unlimited,mode=="trap");visible(p.unlimitedLabel,mode=="trap")
  local running=self:GoalRunning(mode,p.goalID)
  p.run:SetText(running and "Остановить" or ((rotation.running and mode=="trap") or (self.db.sale_queue.running and mode=="sell")) and "Запустить отдельно" or "Запустить")
  p.run:SetEnabled(not C.db.pending or running)
  visible(p.save,mode~="snipe" and not p.goalID)
  place(p.run,(p.goalID or mode=="snipe") and 18 or 176,-374,(p.goalID or mode=="snipe") and 310 or 152)
  visible(p.editor,not p.detailsOpen);visible(p.details,p.detailsOpen)
  for key,group in pairs(p.groups) do visible(group,p.detailsOpen and key==mode) end
  p.fast:SetText(p.form_fast and "Поиск: сразу после готовности аукциона" or "Поиск: обычный")
  p.confirm:SetText(p.form_confirm and "Выкуп: сразу" or "Выкуп: отдельным нажатием Worker")
  local s=p.goalID and self.db.strategies[p.goalID]
  if smart then
    local state=s and s.smart_state
    p.smartPrice:SetText(state and state.base and ("Рынок "..money(state.market_minimum).."  →  ловушка "..money(s.price)) or
      s and s.price_pending and "Получаю свежую цену для этого захода…" or "Цена рассчитается по свежему рынку")
  end
  local hint=p.formError or (p.goalID and "Изменения сохраняются автоматически" or "Введите предмет и параметры, затем запустите цель")
  if not p.formError and s then
    if s.kind=="sell" then hint="Рабочая цена: "..money(s.sale_state and s.sale_state.selected_price).." · Продано "..self:SaleCycleSold(s).."/"..s.total..". "..(s.wait_reason or "")
    elseif s.smart_state then hint="Серия "..(s.smart_state.series_posts or 0).."/"..s.smart_options.fast_count.." · "..(rotation.running and (rotation.current==s.id and "Сейчас в круге" or "Ожидает своего захода") or (s.wait_reason or "Наблюдение рынка")) end
  end
  p.hint:SetText(hint)
  if p.formError then p.hint:SetTextColor(1,.4,.35) else p.hint:SetTextColor(.84,.87,.9) end
  local list={};for _,goal in ipairs(self:Goals()) do if goal.kind==mode then list[#list+1]=goal end end
  visible(p.empty,#list==0)
  local selected=0;for _,goal in ipairs(list) do if goal.batch_selected==true then selected=selected+1 end end
  visible(p.allTraps,mode=="trap" or mode=="sell");p.allTraps:SetEnabled(#list>0);p.allTraps:SetChecked(#list>0 and selected==#list)
  for i,goal in ipairs(list) do
    local row=p.rows[i]
    if not row then
      row={};p.rows[i]=row
      row.select=S.MakeButton(p.body,"",0,-(i-1)*40,316,function() T:ChooseMode(row.kind,row.id) end);row.select:SetHeight(37)
      local font=row.select:GetFontString();if font then font:SetWordWrap(false);font:SetJustifyH("LEFT") end
      row.check=C.Fonts:CreateFrame("CheckButton",nil,p.body,"UICheckButtonTemplate");row.check:SetPoint("TOPLEFT",320,-(i-1)*40-6);row.check:SetSize(24,24)
      row.check:SetScript("OnClick",function() T:SetBatchSelected(row.id,row.check:GetChecked());T:RefreshPanel() end)
    end
    row.id=goal.id;row.kind=goal.kind
    local state=self:GoalRunning(goal.kind,goal.id) and "Работает" or "Стоп"
    if goal.enabled and mode=="trap" and rotation.running then state=rotation.current==goal.id and "Сейчас" or "В очереди" end
    if goal.enabled and mode=="sell" and self.db.sale_queue.running then state=self.db.sale_queue.current==goal.id and "Сейчас" or "В очереди" end
    if goal.resource_pause then state=goal.resource_pause=="NO_BAIT" and "Нет приманки" or "Нет золота" end
    if goal.kind=="sell" and goal.enabled then
      local labels={SALE_BELOW_MINIMUM="Ниже минимума",SALE_ANALYSIS="Анализ цены",SALE_FRESH_PRICE="Жду свежую цену",SALE_NO_PRICE="Нет цены рынка",
        SALE_BAIT_WAIT="Проверка приманки",SALE_SETTLING="Проверка снижения",NO_STOCK="Нет товара в сумках",NOT_ENOUGH_DEPOSIT="Нет залога",
        SALE_WAITING_COMPETITOR="Жду конкурента / выкупа",SALE_ALL_POSTED="Всё выставлено",SALE_OWNERSHIP_PENDING="Уточняю свои лоты",SALE_COMPLETE="Продано всё"}
      state=labels[goal.wait_code] or state
    end
    local price=goal.kind=="sell" and goal.sale_state and goal.sale_state.selected_price or goal.price
    local priceText=goal.price_pending and "получаю цену" or money(price)
    row.select:SetText((p.goalID==goal.id and "› " or "")..C.Items:Name(goal.item_id).."\n"..priceText.." · "..(mode=="sell" and (goal.sold or 0) or (goal.bought or 0)).." шт. · "..(goal.unlimited and "∞ · " or "")..state)
    row.select:SetWidth((mode=="trap" or mode=="sell") and 316 or 342);row.select:Show()
    visible(row.check,mode=="trap" or mode=="sell");row.check:SetChecked(goal.batch_selected==true)
  end
  for i=#list+1,#p.rows do p.rows[i].select:Hide();p.rows[i].check:Hide() end
  p.body:SetHeight(math.max(260,#list*40));p.scroll:UpdateScrollChildRect()
  p.resetSelected:SetEnabled(p.goalID and mode~="snipe" and not C.db.pending)
  visible(p.resetSelected,mode~="snipe")
  p.deleteSelected:SetEnabled(p.goalID)
  local pending=C.db.pending;local unknown=pending and pending.stage=="unknown"
  visible(p.yes,unknown and pending.trading);visible(p.no,unknown and pending.trading)
  p.startAll:SetText(mode=="sell" and "Начать по очереди" or "Начать все · по кругу")
  visible(p.startAll,(mode=="trap" or mode=="sell") and not unknown);visible(p.stopAll,not unknown)
  p.startAll:SetEnabled(not pending)
  self.statusText:SetText(self:Status())
end
function T:ShowStats()
  local p=self.statsPanel
  if not p then
    p=makePanel(1040,600);self.statsPanel=p;p.period="session";p.filter="all";p.tabs={};p.filters={};p.rows={};p.elapsed=0;p.selected=false
    p.onUserClose=function() T:MetricsClock();S:FocusWindow(T.panel) end
    S.MakeText(p,"Торговля · статистика",18,-17,980)
    S.MakeButton(p,"Новая сессия",838,-14,160,function() T:MetricsBegin();p.period="session";T:RefreshStats() end)
    for i,entry in ipairs({{"session","Сессия"},{"today","Сегодня"},{"week","7 дней"},{"all","Всё"}}) do
      local key=entry[1];p.tabs[key]=S.MakeButton(p,entry[2],18+(i-1)*111,-53,103,function() p.period=key;T:RefreshStats() end)
    end
    for i,entry in ipairs({{"all","Все"},{"trap","Ловушки"},{"sell","Продажи"},{"snipe","Снайп"},{"crawler","Краулер"}}) do
      local key=entry[1];p.filters[key]=S.MakeButton(p,entry[2],464+(i-1)*86,-53,82,function() p.filter=key;T:RefreshStats() end)
    end
    p.columns={{"Предмет",210,"name"},{"Приманки\nкупили",95,"bait_sold"},{"Куплено /\nв учёте",110,"bought"},
      {"Средняя цена\nпокупки",125,"average_purchase"},{"Средняя цена\nпродажи",125,"average_sale"},{"Прибыль",160,"entry_profit"},{"ГПХ",155,"entry_gph"}}
    local ui=self.db.metrics.ui or {sort="name",descending=false};self.db.metrics.ui=ui;p.headers={}
    local x=18;for _,column in ipairs(p.columns) do
      local key=column[3]
      local button=S.MakeButton(p,column[1],x,-90,column[2]-3,function()
        local settings=T.db.metrics.ui or {sort="name",descending=false};T.db.metrics.ui=settings
        if settings.sort==key then settings.descending=not settings.descending else settings.sort=key;settings.descending=key~="name" end
        T:RefreshStats()
      end)
      button:SetHeight(32);p.headers[key]=button;x=x+column[2]
      if key=="bought" then
        button:SetScript("OnEnter",function()
          if GameTooltip then GameTooltip:SetOwner(button,"ANCHOR_RIGHT");GameTooltip:SetText("Куплено — подтверждённые покупки за выбранный период. В учёте — купленные единицы, ещё не проданные и не использованные в приманках. Покупки на почте тоже входят.");GameTooltip:Show() end
        end)
        button:SetScript("OnLeave",function() if GameTooltip then GameTooltip:Hide() end end)
      end
    end
    p.scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate");p.scroll:SetPoint("TOPLEFT",18,-125);p.scroll:SetSize(984,265);p.scroll:SetClipsChildren(true)
    p.body=C.Fonts:CreateFrame("Frame",nil,p.scroll);p.body:SetSize(984,265);p.scroll:SetScrollChild(p.body)
    p.summaryCards={};local cardX=18
    for _,config in ipairs({{"profit","Итоговая прибыль",300,23},{"gph","ГПХ · по прибыли",250,21},{"bought","Куплено, шт.",180,26},{"bait","Потери приманок",218,20}}) do
      local card=C.Fonts:CreateFrame("Frame",nil,p);card:SetPoint("TOPLEFT",cardX,-402);card:SetSize(config[3],76);cardX=cardX+config[3]+12
      local bg=card:CreateTexture(nil,"BACKGROUND");bg:SetAllPoints(card)
      if bg.SetColorTexture then bg:SetColorTexture(.025,.055,.075,1) else bg:SetTexture("Interface\\Buttons\\WHITE8X8");bg:SetVertexColor(.025,.055,.075,1) end
      card.title=S.MakeText(card,config[2],12,-9,config[3]-24);C.Fonts:Set(card.title,12)
      card.value=S.MakeText(card,"",12,-32,config[3]-24);card.value:SetHeight(34);card.value:SetWordWrap(false);C.Fonts:Set(card.value,config[4],"OUTLINE")
      p.summaryCards[config[1]]=card
    end
    p.total=S.MakeText(p,"",18,-490,984);p.total:SetHeight(32);C.Fonts:Set(p.total,14)
    p.note=S.MakeText(p,"",18,-532,984);p.note:SetHeight(56)
    p:SetScript("OnUpdate",function(_,elapsed) p.elapsed=(p.elapsed or 0)+elapsed;if p.elapsed>=1 then p.elapsed=0;T:RefreshStats() end end)
  end
  self:RefreshStats();self:FitWindows();S:OpenWindow(p)
end
function T:RefreshStats()
  local p=self.statsPanel;if not p then return end
  local rows,total,seconds=self:MetricsReport(p.period,p.filter)
  local ui=self.db.metrics.ui or {sort="name",descending=false};self.db.metrics.ui=ui
  if not p.headers[ui.sort] then ui.sort="name";ui.descending=false end
  self:MetricsSort(rows,ui.sort,ui.descending)
  local function exactMoney(n)
    if n==nil then return "—" end
    local sign=n<0 and "−" or "";n=math.floor(math.abs(n)+.5)
    return sign..(n>=10000 and math.floor(n/10000).."з " or "")..(n>=100 and math.floor(n/100)%100 .."с " or "")..n%100 .."м"
  end
  local function resultMoney(value,complete) return exactMoney(value)..(complete==false and "*" or "") end
  local function averageMoney(value) return exactMoney(value) end
  for _,column in ipairs(p.columns) do
    p.headers[column[3]]:SetText(column[1]..(ui.sort==column[3] and (ui.descending and " ↓" or " ↑") or ""))
  end
  for i,data in ipairs(rows) do
    local row=p.rows[i]
    if not row then
      row=C.Fonts:CreateFrame("Button",nil,p.body);p.rows[i]=row;row:SetPoint("TOPLEFT",0,-(i-1)*29);row:SetSize(984,28);row.cells={}
      row:SetHighlightTexture("Interface\\QuestFrame\\UI-QuestTitleHighlight")
      local x=0;for j,column in ipairs(p.columns) do row.cells[j]=S.MakeText(row,"",x,-4,column[2]-5);row.cells[j]:SetWordWrap(false);row.cells[j]:SetHeight(20);x=x+column[2] end
      row:SetScript("OnClick",function() p.selected=row.data.key;T:RefreshStats() end)
    end
    row.data=data;local v=data.values
    local cells={C.Items:Name(data.item_id)..(data.kind~="all" and " · "..names[data.kind] or ""),v.bait_sold or 0,
      (v.bought or 0).." / "..math.max(0,v.inventory or 0),averageMoney(data.average_purchase),resultMoney(data.average_sale,data.average_sale_complete),
      resultMoney(data.entry_profit,data.entry_complete),resultMoney(data.entry_gph,data.entry_complete)}
    local amounts={[6]=data.entry_profit,[7]=data.entry_gph}
    for j,text in ipairs(cells) do
      row.cells[j]:SetText(text);local n=amounts[j]
      if n and n<0 then row.cells[j]:SetTextColor(1,.4,.35)
      elseif n and n>0 then row.cells[j]:SetTextColor(.5,.88,.6)
      else row.cells[j]:SetTextColor(.86,.9,.93) end
    end;row:Show()
  end
  for i=#rows+1,#p.rows do p.rows[i]:Hide() end
  p.body:SetHeight(math.max(265,#rows*29));p.scroll:UpdateScrollChildRect()
  local elapsed=string.format("%02d:%02d:%02d",math.floor(seconds/3600),math.floor(seconds/60)%60,math.floor(seconds)%60)
  p.summaryCards.profit.value:SetText(resultMoney(total.entry_profit,total.entry_complete))
  p.summaryCards.gph.value:SetText(resultMoney(total.entry_gph,total.entry_complete))
  p.summaryCards.bought.value:SetText(tostring(total.bought))
  p.summaryCards.bait.value:SetText(resultMoney(total.entry_bait_loss,total.bait_complete))
  for _,key in ipairs({"profit","gph"}) do
    local f=p.summaryCards[key].value
    if total.entry_profit<0 then f:SetTextColor(1,.36,.32) elseif total.entry_profit>0 then f:SetTextColor(.4,.92,.6) else f:SetTextColor(.9,.93,.96) end
  end
  p.summaryCards.bought.value:SetTextColor(.8,.9,1)
  p.summaryCards.bait.value:SetTextColor(total.entry_bait_loss>0 and 1 or .86,total.entry_bait_loss>0 and .5 or .9,total.entry_bait_loss>0 and .35 or .93)
  p.total:SetText("В учёте "..math.max(0,total.inventory).." шт. · средняя покупка "..averageMoney(total.average_purchase).." · продажа "..resultMoney(total.average_sale,total.average_sale_complete).." · время "..elapsed)
  local detail
  for _,row in ipairs(rows) do if row.key==p.selected then
    local age=row.price_age and (row.price_age<86400 and math.floor(row.price_age/60).." мин." or math.floor(row.price_age/86400).." д.") or "давность неизвестна"
    if row.price_source=="Auctionator" and row.price_age==0 then age="сегодня" end
    local v=row.values
    detail=C.Items:Name(row.item_id)..": оценено "..(v.entry_priced_qty or 0).." из "..(v.bought or 0).." купленных шт."..
      "\nПотери выкупленных приманок: "..resultMoney(row.entry_bait_loss,row.bait_complete)..". Прибыль и ГПХ учитывают эти потери.\nВ учёте — купленное, ещё не проданное и не использованное в приманках, включая почту."
  end end
  local method=p.filter=="crawler" and "Краулер: прибыль покупок после комиссии; расходов на приманки нет." or "Ловушки: прибыль покупок после комиссии минус потери от подтверждённого выкупа приманок. Краулер учитывает только свои покупки."
  p.note:SetText(detail or (method.."\nСредняя продажа — цена вне приманок на момент покупки до комиссии. В учёте — оставшееся купленное, включая почту.\n* — часть исходных цен неизвестна; старые потери учтены по сохранённой сумме. Исчезновение лота без подтверждения продажи не списывается."))

  for key,b in pairs(p.tabs) do b:SetEnabled(key~=p.period) end;for key,b in pairs(p.filters) do b:SetEnabled(key~=p.filter) end
end


function T:ShowSettingsTransfer()
  if not self.db or self.scope~=self:Scope() then self:Initialize() end
  if self.panel then self:SaveFormDraft() end
  local p=self.settingsTransfer
  if not p then
    p=S.MakePanel(740,440);self.settingsTransfer=p;p.cennikKeepOnAuctionTab=true
    S.MakeText(p,"Перенос настроек Cennik",18,-18,680)
    local help=S.MakeText(p,"Экспорт → Ctrl+C. На другом персонаже: вставьте Ctrl+V → Проверить → Импортировать. Переносятся карточки торговли, цели снайпера, список и параметры краулера.",18,-55,690);help:SetHeight(42)
    local policy=S.MakeText(p,"Карточки добавляются / обновляются, список краулера заменяется. Остальные цели и история сохраняются. После импорта всё остановлено. Подключение Worker настраивается отдельно.",18,-104,690);policy:SetHeight(42)
    p.scroll=C.Fonts:CreateFrame("ScrollFrame",nil,p,"UIPanelScrollFrameTemplate")
    p.scroll:SetPoint("TOPLEFT",20,-160);p.scroll:SetSize(672,148);p.scroll:SetClipsChildren(true)
    p.text=S.MakeInput(p.scroll,"",0,0,666);p.text:SetMultiLine(true);p.text:SetHeight(148);p.text:SetMaxLetters(400000);p.scroll:SetScrollChild(p.text)
    p.text:SetScript("OnEscapePressed",function() p.text:ClearFocus() end)
    p.text:SetScript("OnCursorChanged",function(_,_,y,_,height)
      local top=math.abs(y);local current=p.scroll:GetVerticalScroll();local view=p.scroll:GetHeight()
      if top<current then p.scroll:SetVerticalScroll(top) elseif top+height>current+view then p.scroll:SetVerticalScroll(top+height-view) end
    end)
    p.message=S.MakeText(p,"",18,-322,690);p.message:SetHeight(45)
    p.text:SetScript("OnTextChanged",function()
      p.checked=nil;p.apply:SetEnabled(false);p.message:SetText("Проверьте вставленный профиль перед импортом")
    end)
    local function showText(text,reason)
      if not text then p.message:SetText(reason);return end
      p.text:SetText(text);p.text:SetFocus();p.text:HighlightText();p.message:SetText("Профиль выделен. Ctrl+C — скопировать и сохранить в текстовый файл.")
    end
    p.export=S.MakeButton(p,"Экспорт",18,-383,140,function() showText(C:SettingsExport()) end)
    p.check=S.MakeButton(p,"Проверить",168,-383,140,function()
      local text=p.text:GetText();local preview,reason=C:SettingsPreview(text)
      p.checked=preview and text or nil;p.apply:SetEnabled(preview~=nil);p.message:SetText(preview and preview.summary..". После импорта запуск выключен." or reason)
      p.text:ClearFocus()
    end)
    p.apply=S.MakeButton(p,"Импортировать",318,-383,160,function()
      if not p.checked or p.checked~=p.text:GetText() then return end
      local ok,reason=C:SettingsApply(p.checked);p.message:SetText(reason)
      if ok then p.checked=nil;p.apply:SetEnabled(false);p.text:ClearFocus() end
    end)
    p.backup=S.MakeButton(p,"До импорта",488,-383,140,function() showText(C.db.settings_backup,"Сохранённой копии ещё нет") end)
    S.MakeButton(p,"Закрыть",638,-383,84,function() p.text:ClearFocus();p:Hide() end)
    p.onUserClose=function() p.text:ClearFocus() end
  end
  p.apply:SetEnabled(false);p.checked=nil;p.message:SetText("Нажмите «Экспорт» или вставьте сохранённый профиль. «До импорта» — предыдущая копия настроек.")
  self:FitWindows();S:OpenWindow(p)
end
