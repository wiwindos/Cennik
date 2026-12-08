local _, C = ...
function C:Import()
  local imported = CennikImport
  if type(imported)=="table" and imported.format_version==2 then
    local envelope=imported
    imported=(imported.routes and imported.routes[C:RealmName() .. ":" .. C:CharacterName()]) or imported.discovery
    if imported and envelope.worker_agent_id then
      imported=C:Clone(imported);imported.worker_discovery=true
      for key,value in pairs(envelope.shared or {}) do if imported[key]==nil then imported[key]=value end end
    end
    CennikImport=imported
    if not imported then self.db.current_run=nil;self.db.queue={}; print("Cennik: этому персонажу не назначен маршрут импорта"); return end
  end
  if type(imported) ~= "table" or imported.format_version ~= 1 then return end
  if imported.collector_only then imported.packages={} end
  if imported.client_id and self.db.client_id~=imported.client_id then
    if self.db.pending then print("Cennik: сначала разрешите результат покупки до подключения аккаунта"); return end
    self.db.client_id=imported.client_id
    -- New identities affect future events only; queued historical events retain IDs.
    self.db.device_id=imported.device_id
  end
  if imported.production and imported.production.client.role=="crafter" and #(imported.packages or {})==0 then self.db.current_run=nil;self.db.queue={} end
  if imported.device_id and imported.device_id ~= self.db.device_id then
    -- First load can happen before Bridge writes its device id. Adopt it only
    -- while no task, report or uncertain purchase has ever been created.
    if next(self.db.tasks)==nil and #self.db.events==0 and #self.db.history==0 and not self.db.pending then
      self.db.device_id,self.db.sequence=imported.device_id,0
    else
      print("Cennik: другой Bridge device_id. Используйте прежний state-файл Bridge.")
      return
    end
  end
  local acknowledged = {}
  for _, id in ipairs(imported.acknowledged_event_ids or {}) do acknowledged[id] = true end
  local remaining = {}
  for _, event in ipairs(self.db.events) do if not acknowledged[event.event_id] then table.insert(remaining,event) end end
  self.db.events = remaining
  local workspace=imported.market_collector and imported.market_collector.workspace_id
  if type(workspace)=="string" and workspace~=self.db.workspace_id then
    if self.db.pending then
      print("Cennik: сначала уточните результат прежней покупки; переключение рабочего пространства отложено")
      return
    end
    -- Keep old tasks/reports for audit, but never execute an old profile's queue.
    self.db.workspace_id=workspace
    self.db.current_run=nil
    self.db.queue={}
  end
  for _, package in ipairs(imported.packages or {}) do
    if package.format_version == 1 and type(package.tasks) == "table" and C:Integer(package.max_budget_copper) then
      self.db.current_market, self.db.current_run = package.market, package.run_id
      self.db.packages[package.package_id] = self.db.packages[package.package_id] or {budget=package.max_budget_copper,spent=0}
      for _, task in ipairs(package.tasks) do
        if (task.format_version == 1 or task.format_version == 2 or task.format_version == 3 or task.format_version == 4) and task.market == package.market and task.run_id == package.run_id
          and type(task.task_id) == "string" and C:Integer(task.expires_at_epoch) and type(task.lines) == "table" then
          -- Imports never reset purchases, unknown operations or locally amended limits.
          if not self.db.tasks[task.task_id] and not (self.db.deleted_tasks and self.db.deleted_tasks[task.task_id]) then
            task.package_id, task.state, task.bought, task.spent = package.package_id,"pending_scan",{},0
            task.scans, task.selected_keys = {},{}
            self.db.tasks[task.task_id] = task
          elseif self.db.tasks[task.task_id] then
            local old=self.db.tasks[task.task_id]
            if old.run_id==task.run_id and old.market==task.market and old.opportunity_id==task.opportunity_id then
              old.expires_at_epoch,old.expires_at=task.expires_at_epoch,task.expires_at
            end
          end
        end
      end
    end
  end
end


-- Portable user preferences only. Never evaluate imported text or copy identities,
-- pending operations, automation tickets, counters or market observations.
local SETTINGS_HEADER="CENNIK-SETTINGS-1:"
local SETTINGS_MAX=400000
local function settingsEncode(value)
  local kind=type(value)
  if kind=="boolean" then return value and "b1" or "b0" end
  if kind=="number" then assert(value==value and math.abs(value)<math.huge);return "d"..string.format("%.17g",value)..":" end
  if kind=="string" then return "s"..#value..":"..value end
  assert(kind=="table","Unsupported settings value")
  local keys={};for key in pairs(value) do keys[#keys+1]=key end
  table.sort(keys,function(a,b) if type(a)~=type(b) then return type(a)<type(b) end;return a<b end)
  local out={"t"..#keys..":"};for _,key in ipairs(keys) do out[#out+1]=settingsEncode(key);out[#out+1]=settingsEncode(value[key]) end
  return table.concat(out)
end
local function settingsDecode(text)
  assert(type(text)=="string" and #text<=SETTINGS_MAX,"Размер профиля: максимум 400 КБ")
  text=text:match("^%s*(.-)%s*$")
  assert(text:sub(1,#SETTINGS_HEADER)==SETTINGS_HEADER,"Нужен экспорт настроек CENNIK-SETTINGS-1")
  local pos,nodes=#SETTINGS_HEADER+1,0
  local function token()
    local stop=text:find(":",pos,true);assert(stop and stop-pos<=30,"Повреждён профиль")
    local raw=text:sub(pos,stop-1);pos=stop+1;return raw
  end
  local read
  read=function(depth)
    nodes=nodes+1;assert(depth<=12 and nodes<=40000,"Слишком сложный профиль")
    local kind=text:sub(pos,pos);pos=pos+1
    if kind=="b" then local v=text:sub(pos,pos);pos=pos+1;assert(v=="0" or v=="1","Неверный флаг");return v=="1" end
    if kind=="d" then local n=tonumber(token());assert(n and n==n and math.abs(n)<math.huge,"Неверное число");return n end
    assert(kind=="s" or kind=="t","Повреждён профиль")
    local raw=token();assert(raw:match("^%d+$"),"Неверная длина")
    local count=tonumber(raw);assert(count and count<=SETTINGS_MAX,"Слишком большой профиль")
    if kind=="s" then assert(pos+count-1<=#text,"Профиль обрезан");local v=text:sub(pos,pos+count-1);pos=pos+count;return v end
    assert(count<=5000,"Слишком много записей");local out={}
    for _=1,count do
      local key=read(depth+1);assert(type(key)=="string" or type(key)=="number" and key>=1 and key<=5000 and key==math.floor(key),"Неверный ключ")
      assert(out[key]==nil,"Повтор ключа");out[key]=read(depth+1)
    end
    return out
  end
  local value=read(0);assert(pos>#text,"Лишний текст после профиля");return value
end
local function settingsList(value,max)
  assert(type(value)=="table","Отсутствует список")
  local count=0;for key in pairs(value) do assert(type(key)=="number" and key>=1 and key==math.floor(key),"Неверный список");count=count+1 end
  assert(count==#value and count<=max,"Превышен размер списка");return value
end
local function settingsNumber(value,min,max,integer)
  assert(type(value)=="number" and value==value and value>=min and value<=max and (not integer or math.floor(value)==value),"Проверьте числовые настройки")
  return value
end
local function settingsPick(source,keys)
  local out={};for _,key in ipairs(keys) do if source[key]~=nil then out[key]=C:Clone(source[key]) end end;return out
end
local strategyKeys={"kind","item_id","price","portion","total","keep","max_active","cooldown","unlimited","smart","smart_options","smart_ladder","sell_options","sell_from_bags","fast","confirm_immediate","umo"}
local sniperKeys={"id","item_id","quantity","mode","unit_limit_copper","discount_bps","priority","use_bags","item_level","item_suffix","pet_id"}
local function strategyKey(def) return table.concat({def.kind,def.item_id,def.smart and "smart" or tostring(def.price)},"|") end
local function sniperKey(def)
  return table.concat({def.item_id,def.item_level or "",def.item_suffix or "",def.pet_id or "",def.mode,def.unit_limit_copper,def.discount_bps,tostring(def.use_bags)},"|")
end
function C:SettingsExport()
  local T,S=self.Trading,self.Sniper
  if not T.db or T.scope~=T:Scope() then return nil,"Профиль персонажа ещё не загружен" end
  local data={version=1,source={character=self:CharacterName(),realm=self:RealmName(),market=self.db.current_market},
    trading={fast=T.db.fast~=false,auto_confirm=T.db.auto_confirm~=false,strategies={}},
    crawler={jorka=T:CrawlerJorka(),gap=T:CrawlerGap(),second_price_units=T:CrawlerSecondPriceUnits(),watch_seconds=T:CrawlerWatchSeconds(),max_units=T.db.crawler.max_units,items={}},
    sniper={budget=self.db.sniper.budget_copper,rules={}},flow=self.TradingFlow and self:Clone(self.TradingFlow.db.config) or nil}
  local ids={};for id,s in pairs(T.db.strategies) do if not s.removed then ids[#ids+1]=id end end;table.sort(ids)
  for _,id in ipairs(ids) do
    local s=T.db.strategies[id];local clean=settingsPick(s.pending_settings or s,strategyKeys);clean.batch_selected=s.batch_selected~=false
    data.trading.strategies[#data.trading.strategies+1]=clean
  end
  for id,row in pairs(T.db.crawler.limits) do data.crawler.items[#data.crawler.items+1]={item_id=tonumber(id),name=row.name,price=row.price} end
  for _,row in pairs(T.db.crawler.unresolved) do data.crawler.items[#data.crawler.items+1]={name=row.name,price=row.price} end
  table.sort(data.crawler.items,function(a,b) return (a.name or tostring(a.item_id))<(b.name or tostring(b.item_id)) end)
  for _,rule in ipairs(S:Rules()) do data.sniper.rules[#data.sniper.rules+1]=settingsPick(rule.definition,sniperKeys) end
  local text=SETTINGS_HEADER..settingsEncode(data)
  if #text>SETTINGS_MAX then return nil,"Профиль превышает 400 КБ" end
  return text
end
function C:SettingsPreview(text)
  local ok,result=pcall(function()
    local data=settingsDecode(text);assert(type(data)=="table" and data.version==1,"Неизвестная версия профиля")
    local T,S=self.Trading,self.Sniper;assert(T.db and T.scope==T:Scope(),"Профиль персонажа ещё не загружен")
    assert(type(data.trading)=="table" and type(data.crawler)=="table" and type(data.sniper)=="table","Неполный профиль")
    assert(type(data.trading.fast)=="boolean" and type(data.trading.auto_confirm)=="boolean","Неверные настройки скорости")
    local out={trading={fast=data.trading.fast,auto_confirm=data.trading.auto_confirm,strategies={}},crawler={},sniper={rules={}}}
    for _,def in ipairs(settingsList(data.trading.strategies,200)) do
      assert(type(def)=="table","Неверная карточка")
      local clean,why=T:ValidateStrategy(settingsPick(def,strategyKeys));assert(clean,why)
      assert(clean.item_id<=2147483647 and clean.price<=9007199254740991,"Слишком большая цена или ID")
      clean.batch_selected=def.batch_selected~=false;out.trading.strategies[#out.trading.strategies+1]=clean
    end
    local d=out.crawler
    assert(data.crawler.jorka==nil or type(data.crawler.jorka)=="boolean","Неверный режим Жорка")
    d.jorka=data.crawler.jorka==true
    d.gap=settingsNumber(data.crawler.gap,1,99);d.watch_seconds=settingsNumber(data.crawler.watch_seconds,1,600,true)
    d.second_price_units=settingsNumber(data.crawler.second_price_units==nil and 50 or data.crawler.second_price_units,1,1000000,true)
    d.max_units=settingsNumber(data.crawler.max_units,1,1000000,true);d.limits={};d.unresolved={}
    local seen={}
    for index,row in ipairs(settingsList(data.crawler.items,2000)) do
      assert(type(row)=="table" and type(row.name)=="string" and #row.name>0 and #row.name<=200,"Неверное название предмета")
      local name=S:NameSortKey(row.name);assert(not seen[name],"Повтор предмета краулера");seen[name]=true
      local entry={name=row.name,price=settingsNumber(row.price,1,9007199254740991,true),line=index}
      if row.item_id~=nil then local id=tostring(settingsNumber(row.item_id,1,2147483647,true));assert(not d.limits[id],"Повтор ID краулера");d.limits[id]=entry
      else d.unresolved[name]=entry end
    end
    out.crawler_count=#data.crawler.items
    out.sniper.budget=settingsNumber(data.sniper.budget,1,9007199254740991,true)
    for index,def in ipairs(settingsList(data.sniper.rules,500)) do
      assert(type(def)=="table","Неверная цель снайпера")
      local clean=settingsPick(def,sniperKeys);clean.id="transfer_"..index;clean.market=self.db.current_market
      local valid,why=S:Validate(clean);assert(valid,why)
      assert(valid.unit_limit_copper<=9007199254740991,"Слишком большая цена")
      out.sniper.rules[#out.sniper.rules+1]=valid
    end
    if data.flow~=nil and self.TradingFlow then local config,why=self.TradingFlow:Validate(data.flow,false);assert(config,why);out.flow=config end
    out.summary="Карточек: "..#out.trading.strategies.." · целей снайпера: "..#out.sniper.rules.." · предметов краулера: "..out.crawler_count
    return out
  end)
  if not ok then return nil,tostring(result):gsub("^.-:%d+: ","") end
  return result
end
function C:SettingsApply(text)
  if self.TradingFlow and self.TradingFlow.db and self.TradingFlow.db.receiving then return false,"Дождитесь получения вложения и обновления сумок перед импортом" end
  if self.TradingFlow and self.TradingFlow.db and self.TradingFlow.db.intent then return false,"Сначала сверьте незавершённую отправку почты" end
  local T,S=self.Trading,self.Sniper
  if self.db.pending then return false,"Сначала завершите или уточните текущую операцию" end
  if T.search or S.current or self.Scanner.active or T:ManualBusy() then return false,"Дождитесь завершения поиска или ручной операции" end
  if T.CrawlerProbeActive and T:CrawlerProbeActive() then return false,"Дождитесь завершения проверки скорости" end
  local preview,why=self:SettingsPreview(text);if not preview then return false,why end
  -- Stage all cards before any mutation. Identical imports reuse existing cards
  -- and their progress; unrelated cards and accounting remain intact.
  local strategies=self:Clone(T.db.strategies);local sequence=T.db.sequence;local byKey={};local count=0
  for id,s in pairs(strategies) do count=count+1;if not s.removed then local key=strategyKey(s);byKey[key]=byKey[key] or {};table.insert(byKey[key],id) end end
  for _,ids in pairs(byKey) do table.sort(ids) end
  for _,clean in ipairs(preview.trading.strategies) do
    local ids=byKey[strategyKey(clean)];local id=ids and table.remove(ids,1)
    local s=id and strategies[id]
    if not s then
      count=count+1;if count>200 then return false,"После импорта будет больше 200 карточек" end
      repeat sequence=sequence+1;id="trade_"..sequence until not strategies[id]
      s={id=id,market=self.db.current_market,bought=0,posted=0,sold=0,listings={},needs_post=true};strategies[id]=s
    end
    for key,value in pairs(clean) do s[key]=self:Clone(value) end
    s.pending_settings=nil;s.smart_state=nil
  end
  local snipes={};local n=0
  local existing={};for id,r in pairs(self.db.sniper.rules) do if not r.removed then existing[sniperKey(r.definition)]=id end end
  for _,def in ipairs(preview.sniper.rules) do
    local key=sniperKey(def);local id=existing[key]
    if not id then repeat n=n+1;id="transfer_"..n until not self.db.sniper.rules[id];existing[key]=id end
    local row=self:Clone(def);row.id=id;snipes[#snipes+1]=row
  end
  local backup,backupWhy=self:SettingsExport();if not backup then return false,backupWhy end
  local ok,reason=S:Apply({budget=preview.sniper.budget,rules=snipes});if not ok then return false,reason end
  T:StopAll();S:Pause()
  for _,s in pairs(strategies) do s.enabled=false end
  self.db.settings_backup=backup
  T.db.strategies=strategies;T.db.sequence=sequence;T.db.card_drafts={};T.db.selected_goals={}
  T.db.fast=preview.trading.fast;T.db.auto_confirm=preview.trading.auto_confirm
  local d=T.db.crawler
  for _,key in ipairs({"gap","watch_seconds","second_price_units","jorka","max_units","limits","unresolved"}) do d[key]=preview.crawler[key] end
  d.list_revision=d.list_revision+1;d.structure_revision=d.structure_revision+1;d.import_version=2;d.review_required=false;d.resolve_paused=true;d.watch=nil
  if preview.flow then T.db.flow=T.db.flow or {};T.db.flow.config=self:Clone(preview.flow) end
  T:Initialize();T:Record("settings_imported",{cards=#preview.trading.strategies,crawler=preview.crawler_count,sniper=#snipes})
  if T.panel then T:ChooseMode("trap") end
  if T.crawlerPanel then T.crawlerPanel.units:SetText(d.max_units);T:RefreshCrawler() end
  if T.crawlerTransfer then T.crawlerTransfer.opened=false end
  if T.crawlerSettings then T.crawlerSettings:Hide() end
  return true,"Настройки перенесены. Запуск выключен. "..preview.summary
end
