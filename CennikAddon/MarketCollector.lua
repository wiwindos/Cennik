local _, C = ...
local M = {elapsed=0,interval=15*60,responseTimeout=10*60,maxQueue=3,maxBytes=48000000,maxTotalBytes=128000000,maxRows=2000000,maxVariants=300000}
C.MarketCollector=M

local function stringBytes(value)
  local text=value or ""
  local _,escaped=text:gsub('[%z\1-\31\\"]','')
  return #text+escaped*5+2
end
local function variantBytes(v)
  return stringBytes(v.link)+stringBytes(v.name)+stringBytes(v.base_name)+128
end
function M:ScanBytes(scan)
  if scan.packed_bytes then return scan.packed_bytes end
  self.sizes=self.sizes or setmetatable({},{__mode="k"})
  if not self.sizes[scan] then
    local bytes=#(scan.data or "")+4096
    for _,v in ipairs(scan.variants or {}) do bytes=bytes+variantBytes(v) end
    self.sizes[scan]=bytes
  end
  return self.sizes[scan]
end
function M:QueuedBytes()
  local bytes=0
  for _,scan in ipairs(C.db.market_scans or {}) do
    bytes=bytes+self:ScanBytes(scan)
  end
  return bytes
end

function M:Notice(message)
  self.message=message
  if C.UI and C.UI.section=="Market" then C:Refresh() end
end
function M:Failed(code, detail, reported)
  self.cacheOwner=nil;self.cacheRows=nil;self.response_received_at=nil;self.expected_count=nil
  self.auctionatorStarting=nil
  if self.manualFlight then
    self.manualRequested=true;self.manualFlight=nil
    self.manualRetryAt=GetTime()+math.max(5,(C.db.collector.next_at or C:Now())-C:Now())
  end
  C.db.collector.last_scan={full=false,count=0,reported_count=reported or 0,code=code,
    error=detail or (C.CollectorStatus.codes[code] or {})[2] or code}
  if C.CollectorStatus then C.CollectorStatus:Set(code,detail) end
end
function M:Reserve(bytes, includeCount)
  -- Keep the newest observations, within both count and byte bounds.
  while #C.db.market_scans>0 and ((includeCount and #C.db.market_scans>=self.maxQueue) or self:QueuedBytes()+bytes>self.maxTotalBytes) do
    table.remove(C.db.market_scans,1)
    C.db.collector.rotated=(C.db.collector.rotated or 0)+1
  end
end
function M:SetAutoScan(enabled)
  local state=C.db.collector
  state.enabled=enabled==true
  if self.preferenceKey then
    state.auto_scan_choices=state.auto_scan_choices or {}
    state.auto_scan_choices[self.preferenceKey]=state.enabled
  end
  if state.enabled and C.CollectorStatus and C.CollectorStatus.db then C.CollectorStatus.db.paused=false end
  self:Notice(state.enabled and "Автоскан включён: запрос при открытом аукционе раз в 15 минут" or "Автоскан выключен. Сканы Auctionator и другие наблюдения продолжают собираться; для отправки выполните /reload")
  if C.CollectorUI then C.CollectorUI:Refresh() end
end
function M:Initialize()
  C.db.market_scans=C.db.market_scans or {}
  C.db.collector=C.db.collector or {enabled=false,next_at=0,sequence=0}
  self.openedAt=C.Adapter:Open() and GetTime() or nil
  local imported=CennikImport or {}
  self.preferenceKey=nil
  local ack={}
  for _,id in ipairs(imported.acknowledged_scan_ids or {}) do ack[id]=true end
  local pending={}
  for _,scan in ipairs(C.db.market_scans) do if not ack[scan.scan_id] then table.insert(pending,scan) end end
  C.db.market_scans=pending
  if C.db.collector.last_scan and ack[C.db.collector.last_scan.scan_id] then C.db.collector.last_scan.saved=true end
  if type(imported.market_collector)=="table" then
    local config=imported.market_collector
    if type(config.market)=="string" then
      C.db.collector.market=config.market
      local signature=tostring(config.workspace_id) .. ":" .. config.market .. ":" .. tostring(config.auto_scan)
      if C.db.collector.applied_config~=signature then
        C.db.collector.enabled=config.auto_scan==true
        C.db.collector.applied_config=signature
      end
      C.db.collector.workspace_id=config.workspace_id
      C.db.current_market=C.db.current_market or config.market
    end
  end
  if imported.worker_discovery or imported.collector_only then
    local character=UnitGUID and UnitGUID("player") or (C:RealmName() .. ":" .. C:CharacterName())
    self.preferenceKey=tostring(C.db.collector.market) .. ":" .. character
    C.db.collector.auto_scan_choices=C.db.collector.auto_scan_choices or {}
    C.db.collector.enabled=C.db.collector.auto_scan_choices[self.preferenceKey]==true
  end
  self:Notice("Снимков ожидает записи/подтверждения: " .. #pending)
  local bus=Auctionator and Auctionator.EventBus
  local events=Auctionator and Auctionator.FullScan and Auctionator.FullScan.Events
  if not self.listening and bus and events and type(bus.Register)=="function" then
    self.listening=true
    self.completeEvent,self.failedEvent,self.progressEvent,self.startEvent=events.ScanComplete,events.ScanFailed,events.ScanProgress,events.ScanStart
    local names={self.completeEvent,self.failedEvent}
    if self.progressEvent then names[#names+1]=self.progressEvent end
    if self.startEvent then names[#names+1]=self.startEvent end
    bus:Register(self,names)
  end
  if not self.hooked and C_AuctionHouse and C_AuctionHouse.ReplicateItems then
    self.hooked=true
    hooksecurefunc(C_AuctionHouse,"ReplicateItems",function()
      if not C.db or not C.db.collector then return end
      local started=M.auctionatorStarting;M.auctionatorStarting=nil
      if not (C.CollectorStatus and C.CollectorStatus:IsEnabled()) and not C.db.collector.enabled and not M.ownRequest then return end
      M.requestObserved=true
      if M.packing then
        C.db.collector.next_at=C:Now()+M.interval
        if M.packing.source then
          M.auctionatorStarting=nil
          M:Notice("Другой полный запрос начался во время упаковки; завершаем предыдущий снимок из готового кэша")
          return
        end
        M.packing.error="Другой полный запрос изменил API во время обработки; сохранена прочитанная часть"
        M:Finish()
      end
      local context=C.AuctionContext:Snapshot()
      if not context then
        if C.CollectorStatus then C.CollectorStatus:Set("AUCTION_CONTEXT_UNKNOWN") end
        return
      end
      M.auction_context=context
      M.manualRequested=nil;M.manualRetryAt=nil
      local scanner=Auctionator and Auctionator.State and Auctionator.State.FullScanFrameRef
      M.cacheOwner=started==scanner and M:CanReuseScanner(scanner) and scanner.inProgress and scanner or nil
      M.cacheRows=nil;M.response_received_at=nil;M.expected_count=nil
      C.db.collector.next_at=C:Now()+M.interval
      M.requested_at=C:Now()
      M.emptyResponse=nil
      M.requestCode=M.ownRequest and "REQUESTED" or "SHARED_SCAN"
      if C.CollectorStatus then C.CollectorStatus:Set(M.requestCode) end
      M:Notice("Ожидание массового ответа сервера")
    end)
  end
end
function M:CanReuseScanner(scanner)
  return self.listening and self.startEvent and self.progressEvent and scanner
    and type(scanner.CacheScanData)=="function" and type(scanner.ProcessBatch)=="function"
    and type(scanner.EndProcessing)=="function"
end
function M:ScannerCanStart(scanner)
  if scanner.inProgress then return false end
  local ok,ready=pcall(scanner.CanInitiate,scanner)
  return ok and ready
end
function M:WantsTurn()
  if C.TradingFlow and C.TradingFlow:Running() then return false end
  local state=C.db and C.db.collector
  if not state or self.requested_at or self.packing or not C.Adapter:Open() then return false end
  if self.manualRequested and GetTime()<(self.manualRetryAt or 0) then return false end
  if not self.manualRequested and (not state.enabled or C:Now()<(state.next_at or 0)) then return false end
  if C.Automation and C.Automation.quiescing then return false end
  if not C:MarketBindingMatches(state.market or C.db.current_market) or not C.AuctionContext:Check("collect") then return false end
  local scanner=Auctionator and Auctionator.State and Auctionator.State.FullScanFrameRef
  return scanner and type(scanner.CanInitiate)=="function" and self:ScannerCanStart(scanner)
    and C_AuctionHouse.IsThrottledMessageSystemReady()
end
function M:Available(manual)
  manual=manual==true
  if C.Automation and C.Automation.quiescing then return false,"Подготовка безопасного сохранения","BUSY" end
  local state=C.db.collector
  if not state or not C:MarketBindingMatches(state.market or C.db.current_market) then return false,"Подтвердите рынок персонажа","UNBOUND" end
  if not C.Adapter:Open() then return false,"Откройте аукцион","WAIT_AUCTION" end
  local contextOK,contextReason,contextCode=C.AuctionContext:Check("collect")
  if not contextOK then return false,contextReason,contextCode end
  if self.requested_at or self.packing or C.Adapter.fullScan or C.Adapter.shopping or C.Scanner.active or C.db.pending then return false,"Аукцион занят","BUSY" end
  if C.Trading and (C.Trading.manualFinancial or C.Trading.manual) then return false,"Жду завершения вашей операции аукциона","BUSY" end
  if not manual and C:Now()<(state.next_at or 0) then return false,"Следующий запрос через " .. math.ceil((state.next_at-C:Now())/60) .. " мин","COOLDOWN" end
  local scanner=Auctionator and Auctionator.State and Auctionator.State.FullScanFrameRef
  if not scanner or type(scanner.InitiateScan)~="function" or type(scanner.CanInitiate)~="function" then return false,"Auctionator не предоставляет совместимый полный скан","UNSUPPORTED" end
  if manual and C_AuctionHouse and type(C_AuctionHouse.IsThrottledMessageSystemReady)=="function" and not C_AuctionHouse.IsThrottledMessageSystemReady() then return false,"Жду разрешения игрового сервера; точное время ожидания неизвестно","SCAN_REJECTED" end
  if not self:ScannerCanStart(scanner) then
    return false,manual and "Жду разрешения сервера / Auctionator на полный скан; запущу автоматически" or "Auctionator ещё не готов к полному скану",manual and "SCAN_REJECTED" or "BUSY"
  end
  if not C.Adapter:Ready("collector") then return false,"Аукцион занят поиском или другой операцией. Дождитесь её завершения","BUSY" end
  return true,scanner
end
function M:StartManual()
  if self.requested_at or self.packing or C.Adapter.fullScan then
    if self.requested_at or self.packing then self.manualFlight=true end
    self:Notice("Полный скан уже идёт; повторный запрос не нужен");return true
  end
  self.manualRequested=true;self.manualRetryAt=nil
  if self:Start(true) then return true end
  return false,self.message
end
function M:Start(manual)
  manual=manual==true
  local ok,scanner,code=self:Available(manual)
  if not ok then
    if self.manualRequested then scanner="Скан поставлен в очередь: " .. scanner;code="SCAN_QUEUED" end
    self:Notice(scanner)
    if C.CollectorStatus then C.CollectorStatus:Set(code,scanner) end
    return false,scanner
  end
  -- Prepared tickets are reversible. Sent financial operations were excluded by Available.
  if C.Trading then C.Trading.action=nil;C.Trading.prices={};C.Trading.urgentSearch=nil end
  local previousNext=C.db.collector.next_at
  self.requested_at=C:Now()
  self.emptyResponse=nil
  self.requestCode="REQUESTED"
  self.auction_context=C.AuctionContext:Snapshot()
  C.db.collector.next_at=C:Now()+self.interval
  self.ownRequest=true
  self.manualFlight=manual
  self.requestObserved=false
  local sending=C.Adapter.sending;C.Adapter.sending=true
  local success,reason=pcall(scanner.InitiateScan,scanner)
  C.Adapter.sending=sending
  self.ownRequest=false
  if manual and not self.requestObserved then
    C.db.collector.next_at=previousNext
  end
  if not success then
    self.requested_at=nil;self.manualFlight=nil;self.manualRetryAt=GetTime()+5
    self:Notice("Ошибка Auctionator: " .. tostring(reason));self:Failed("SCAN_FAILED",tostring(reason));return false,reason
  end
  if manual and not self.requestObserved then
    self.requested_at=nil
    self.manualFlight=nil
    local detail="Auctionator не отправил полный запрос: дождусь разрешения и повторю автоматически"
    self.manualRetryAt=GetTime()+5
    self:Notice(detail);if C.CollectorStatus then C.CollectorStatus:Set("SCAN_QUEUED",detail) end
    return false,detail
  end
  self.manualRequested=nil;self.manualRetryAt=nil
  self:Notice("Общий массовый запрос Auctionator / Cennik отправлен")
  return true
end
function M:ReceiveEvent(event, data)
  if event==self.startEvent then
    self.auctionatorStarting=Auctionator and Auctionator.State and Auctionator.State.FullScanFrameRef
    return
  end
  if not self.requested_at or not self.cacheOwner or self.packing then return end
  if event==self.progressEvent then
    if type(data)=="number" and data>=.2 and data<.99 then
      self:Receive()
      if self.cacheOwner and type(self.cacheOwner.scanData)=="table" then self.cacheRows=self.cacheOwner.scanData end
    end
  elseif event==self.failedEvent then
    self.requested_at=nil
    self:Failed(C.Adapter:Open() and "SCAN_FAILED" or "SCAN_INTERRUPTED","Auctionator не завершил полный скан")
  elseif event==self.completeEvent then self:ReceiveAuctionator(data) end
end
function M:ReceiveAuctionator(data)
  if not self.requested_at or not self.cacheOwner or self.packing or not C.Adapter:Open() then return end
  if not C.AuctionContext:Matches(self.auction_context) then
    self.requested_at=nil;self:Failed("AUCTION_CONTEXT_UNKNOWN","Аукцион изменился во время обработки Auctionator")
    return
  end
  if not self.response_received_at then self:Receive() end
  if not self.expected_count then return end
  if type(data)~="table" or #data>self.maxRows then
    self.requested_at=nil;self:Failed("UNSUPPORTED","Auctionator не передал совместимый список лотов")
    return
  end
  if #data>0 then
    -- The complete event has no request ID. Match row identity against the
    -- current scan's cache so a late callback from an older scan is ignored.
    local matched=self.cacheRows and self.cacheRows[1]==data[1]
    if not matched and self.cacheRows then
      for _,row in pairs(self.cacheRows) do if row==data[1] then matched=true;break end end
    end
    if not matched then return end
  elseif self.cacheRows and next(self.cacheRows)~=nil then return
  end
  local count,expected=#data,self.expected_count
  self.packing={index=0,count=count,reported_count=expected,observed_at=self.response_received_at,
    requested_at=self.requested_at,source=data,original=self.cacheRows,parts={},chunks={},rows=0,keys={},variants={},itemFacts={},
    owner=C:CharacterName(),skipped=math.max(0,expected-count),bytes=0,limit=self.maxBytes-4096}
  if count~=expected then
    self.packing.error=string.format("Auctionator передал %d из %d исходных строк; снимок неполный",count,expected)
  end
  self.cacheRows=nil
  if C.CollectorStatus then C.CollectorStatus:Set("PACKING","Упаковываем готовые лоты Auctionator: " .. count .. " / " .. expected) end
  self:Pack()
end
function M:Pack()
  local p=self.packing
  if not p then return end
  if not C.Adapter:Open() then p.error="Аукцион закрыт во время обработки"; self:Finish(); return end
  if not C.AuctionContext:Matches(self.auction_context) then
    self.packing=nil;self.requested_at=nil
    self:Failed("AUCTION_CONTEXT_UNKNOWN","Контекст изменился во время обработки; результат не используется",p.count)
    return
  end
  local ok,reason=pcall(function()
    local clock=GetTimePreciseSec or GetTime
    local deadline=clock()+.004
    local stop=math.min(p.index+(p.source and 2000 or 500),p.count)
    for index=p.index,stop-1 do
      local cached=p.source and p.source[index+1]
      if p.source and p.count==p.reported_count and cached~=p.original[index+1] then error("Лоты Auctionator не соответствуют исходному снимку; результат неполный") end
      local info=p.source and (type(cached)=="table" and type(cached.replicateInfo)=="table" and cached.replicateInfo or {}) or {C_AuctionHouse.GetReplicateItemInfo(index)}
      local item,quantity,buyout,bid=info[17],info[3],info[10] or 0,info[11] or 0
      if C:Integer(item) and C:Integer(quantity) and C:Integer(buyout,true) and C:Integer(bid,true) then
        local link
        if p.source then link=cached.itemLink else link=C_AuctionHouse.GetReplicateItemLink(index) end
        local variantKey=link or ("unknown:" .. item)
        local variant=p.keys[variantKey]
        if not variant then
          if #p.variants>=self.maxVariants then error("Слишком много вариантов предметов; сохранена прочитанная часть") end
          variant=#p.variants+1; p.keys[variantKey]=variant
          local get=C_Item and C_Item.GetItemInfo or GetItemInfo
          local itemFacts=p.itemFacts and p.itemFacts[item]
          if not itemFacts then
            local key=C_AuctionHouse.MakeItemKey(item)
            local keyInfo=C_AuctionHouse.GetItemKeyInfo(key)
            itemFacts={base_name=type(get)=="function" and get(item) or nil,divisible=keyInfo and keyInfo.isCommodity}
            if p.itemFacts then p.itemFacts[item]=itemFacts end
          end
          local facts=type(get)=="function" and {get(link or item)} or {}
          p.variants[variant]={link=link,name=info[1] or facts[1],base_name=itemFacts.base_name,
            divisible=itemFacts.divisible,vendor_sell=facts[11]}
          p.bytes=p.bytes+variantBytes(p.variants[variant])
        end
        local remaining=p.source and (cached.timeLeft or 0) or C_AuctionHouse.GetReplicateItemTimeLeft(index) or 0
        local owner=info[14]
        local ownership=type(owner)=="string" and owner~="" and (owner==(p.owner or C:CharacterName()) and 1 or 2) or 0
        local row=string.format("%.0f:%.0f:%.0f:%.0f:%.0f:%d:%d",item,quantity,buyout,bid,remaining,variant,ownership)
        p.bytes=p.bytes+#row+1
        if p.bytes>p.limit then error("Скан превышает размер поддерживаемой очереди; сохранена прочитанная часть") end
        table.insert(p.parts,row)
        p.rows=p.rows+1
        if #p.parts>=2000 then self:FlushRows(p) end
      else p.skipped=p.skipped+1 end
      p.index=index+1
      if clock()>=deadline then break end
    end
  end)
  if not ok then p.error=tostring(reason); self:Finish(); return end
  if p.index>=p.count then self:Finish()
  else
    if not p.progress_at or GetTime()-p.progress_at>=.5 then
      p.progress_at=GetTime()
      if C.CollectorStatus then C.CollectorStatus:Set("PACKING",string.format("%d / %d строк · %.1f%% · %.1f МБ",p.index,p.count,100*p.index/p.count,p.bytes/1000000)) end
    end
    C_Timer.After(0,function() if M.packing==p then M:Pack() end end)
  end
end
function M:FlushRows(p)
  p.chunks=p.chunks or {}
  if #p.parts>0 then p.chunks[#p.chunks+1]=table.concat(p.parts,";");p.parts={} end
end
function M:Finish()
  local p=self.packing
  if not p then return end
  C.db.collector.sequence=(C.db.collector.sequence or 0)+1
  local rows=p.rows or #p.parts
  self:FlushRows(p)
  p.keys=nil
  local _,build=GetBuildInfo()
  local scan={format_version=1,scan_id=C.db.device_id .. ":market:" .. C:Now() .. ":" .. C.db.collector.sequence,
    market=self.auction_context and self.auction_context.auction_type=="neutral" and (C.db.collector.market or C.db.current_market):gsub("%.alliance%.",".neutral."):gsub("%.horde%.",".neutral.") or C.db.collector.market or C.db.current_market,
    realm=C:RealmName(),faction=string.lower(UnitFactionGroup("player") or ""),locale=C:ClientLocale(),
    observed_at=p.observed_at,requested_at=p.requested_at or self.requested_at,received_at=p.observed_at,build=build,
    count=rows,reported_count=p.reported_count or p.count,skipped=p.skipped,full=not p.error and p.skipped==0 and rows==(p.reported_count or p.count),
    error=p.error,variants=p.variants,data=table.concat(p.chunks,";"),packed_bytes=(p.bytes or 0)+4096,workspace_id=C.db.collector.workspace_id,
    auction_context=C:Clone(self.auction_context)}
  if scan.full then self:Reserve((p.bytes or 0)+4096,true) end
  if scan.full or (#C.db.market_scans<self.maxQueue and self:QueuedBytes()+(p.bytes or 0)+4096<=self.maxTotalBytes) then
    table.insert(C.db.market_scans,scan)
  else
    C.db.collector.skipped_partial=(C.db.collector.skipped_partial or 0)+1
  end
  if C.CollectorStatus then C.CollectorStatus:Finished(scan,p.code) end
  C.db.collector.last_scan={scan_id=scan.scan_id,full=scan.full,count=scan.count,reported_count=scan.reported_count,error=scan.error,
    code=not scan.full and C.CollectorStatus.db.current.code or nil}
  self.packing=nil; self.requested_at=nil
  if self.manualFlight and not scan.full then
    self.manualRequested=true;self.manualRetryAt=GetTime()+math.max(5,(C.db.collector.next_at or C:Now())-C:Now())
  end
  self.manualFlight=nil
  self.cacheOwner=nil;self.cacheRows=nil;self.response_received_at=nil;self.expected_count=nil
  self.emptyResponse=nil
  self:Notice((scan.full and "Полный снимок готов: " or "НЕПОЛНЫЙ снимок: ") .. scan.count .. " / " .. scan.reported_count .. " строк. " ..
    (scan.full and "Можно записать / reload" or "Не заменяет цены рынка; требуется повторный полный скан") ..
    (scan.error and (". " .. scan.error) or ""))
  print("Cennik: " .. self.message)
end
function M:Receive()
  if not self.requested_at or self.packing or not C.Adapter:Open() or not C.db.collector or not C:MarketBindingMatches(C.db.collector.market or C.db.current_market) then return end
  if not C.AuctionContext:Matches(self.auction_context) then
    self.requested_at=nil;self:Failed("AUCTION_CONTEXT_UNKNOWN","Ответ относится к другому или неподтверждённому аукциону")
    return
  end
  local count=C_AuctionHouse.GetNumReplicateItems()
  if not C:Integer(count,true) then self:Notice("API не сообщил количество строк"); return end
  if count==0 then
    if not self.emptyResponse then self:Notice("Пустое событие API; ожидаем данные. Оно не считается полным сканом") end
    self.emptyResponse=true
    return
  end
  if count>self.maxRows then
    self.requested_at=nil
    self:Failed("SCAN_TOO_LARGE",tostring(count) .. " строк: превышен предел 2 млн. Предыдущие полные снимки сохранены",count)
    return
  end
  if self.cacheOwner then
    if not self.response_received_at then
      self.response_received_at=C:Now();self.expected_count=count
      self:Notice("Ответ сервера получен: " .. count .. " строк. Ждём готовые лоты Auctionator")
    end
    if C.CollectorStatus then C.CollectorStatus:Set("AUCTIONATOR_PROCESSING",count .. " исходных строк; повторно API лотов не читаем") end
    return
  end
  self.packing={index=0,count=count,observed_at=C:Now(),parts={},chunks={},rows=0,keys={},variants={},skipped=0,bytes=0,limit=self.maxBytes-4096}
  if C.CollectorStatus then C.CollectorStatus:Set("PACKING",tostring(count) .. " строк") end
  self:Pack()
end
function M:Tick(elapsed)
  self.elapsed=self.elapsed+elapsed
  if self.elapsed<1 then return end
  self.elapsed=0
  if not C.db or not C.db.collector then return end
  if self.requested_at and not self.packing then
    local waited=C:Now()-(self.response_received_at or self.requested_at)
    if waited>self.responseTimeout then
      local reason=self.response_received_at and string.format("Auctionator не завершил обработку за %d секунд после получения ответа сервера",self.responseTimeout) or string.format("API не вернул строки за %d секунд; пустой ответ не подтверждает пустой рынок",self.responseTimeout)
      if self.emptyResponse then
        self.packing={count=0,parts={},variants={},skipped=0,observed_at=C:Now(),error=reason,code="SCAN_TIMEOUT"}
        self:Finish()
      else
        self.requested_at=nil;self:Notice(self.response_received_at and "Auctionator не завершил обработку полученного ответа. Повтор после разрешённого интервала" or "Ответ сервера не пришёл. Соблюдаем срок следующего запроса")
        self:Failed("SCAN_TIMEOUT",reason)
      end
    elseif C.CollectorStatus then
      C.CollectorStatus:Set(self.response_received_at and "AUCTIONATOR_PROCESSING" or self.requestCode or "REQUESTED",self.response_received_at and string.format("Сервер ответил; Auctionator обрабатывает %d строк: %d сек. Не закрывайте аукцион",self.expected_count or 0,waited) or string.format("Ожидаем ответ сервера: %d / %d сек. Не закрывайте аукцион и не делайте /reload",waited,self.responseTimeout))
    end
  end
  if self.manualRequested and not self.requested_at and not self.packing then
    if GetTime()>=(self.manualRetryAt or 0) then self:Start(true) end
  elseif C.db.collector.enabled and not self.requested_at then
    if C.Adapter:Open() and not self.openedAt then self.openedAt=GetTime() end
    local available,reason,code=self:Available()
    if C.Adapter:Open() and GetTime()-(self.openedAt or GetTime())<3 then
      if C.CollectorStatus then C.CollectorStatus:Set("OPEN_DELAY") end
    elseif available then self:Start()
    elseif C.CollectorStatus then
      local current=C.CollectorStatus.db and C.CollectorStatus.db.current
      if not current or current.level~="error" or C:Now()-current.at>10 then
        if code=="COOLDOWN" then
          local latest=C.db.collector.last_scan or C.db.market_scans[#C.db.market_scans]
          if latest and latest.full then C.CollectorStatus:Set(latest.saved and "SCAN_SAVED" or "READY")
          elseif latest then C.CollectorStatus:Set(latest.code or "SCAN_PARTIAL",tostring(latest.count or 0) .. " / " .. tostring(latest.reported_count or 0) .. " строк. " .. (latest.error or "Неполное покрытие"))
          elseif not current or current.level~="error" then C.CollectorStatus:Set(code,reason) end
        else C.CollectorStatus:Set(code,reason) end
      end
    end
  elseif not C.db.collector.enabled and not self.requested_at and C.CollectorStatus then
    local current=C.CollectorStatus.db and C.CollectorStatus.db.current
    if not current or (current.level~="error" and current.code~="READY" and current.code~="SCAN_SAVED") or C:Now()-current.at>10 then
      C.CollectorStatus:Set(C.CollectorStatus:IsEnabled() and "PASSIVE" or "DISABLED")
    end
  end
  if C.CollectorUI then C.CollectorUI:Refresh() end
end
local frame=CreateFrame("Frame")
frame:RegisterEvent("REPLICATE_ITEM_LIST_UPDATE")
frame:RegisterEvent("AUCTION_HOUSE_CLOSED")
frame:RegisterEvent("AUCTION_HOUSE_SHOW")
frame:RegisterEvent("AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED")
frame:SetScript("OnUpdate",function(_,elapsed) M:Tick(elapsed) end)
frame:SetScript("OnEvent",function(_,event)
  if not C.db or not C.db.collector then return end
  if event=="AUCTION_HOUSE_SHOW" then M.openedAt=GetTime();if C.CollectorStatus then C.CollectorStatus:Set("OPEN_DELAY") end
  elseif event=="REPLICATE_ITEM_LIST_UPDATE" then M:Receive()
  elseif event=="AUCTION_HOUSE_CLOSED" then
    M.openedAt=nil
    if M.packing or M.requested_at then
      M:Failed("SCAN_INTERRUPTED")
      if M.packing then M.packing.error="Аукцион закрыт во время обработки"; M:Finish() end
      M.requested_at=nil;M.emptyResponse=nil
    end
  elseif event=="AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED" and M.requested_at and not M.response_received_at and not M.packing then M.requested_at=nil; M:Notice("Сервер отклонил запрос. Повтор после разрешённого интервала");M:Failed("SCAN_REJECTED") end
end)
