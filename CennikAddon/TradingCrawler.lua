local _,C=...
local T,S=C.Trading,C.Sniper
local function trim(s) return (s or ""):match("^%s*(.-)%s*$") end
local MAX_PRICE=9007199254740991
function T:CrawlerInitialize()
  self.db.crawler=self.db.crawler or {}
  local d=self.db.crawler
  if d.monitoring==nil then d.monitoring=false end
  if d.auto_buy==nil then d.auto_buy=false end
  d.jorka=d.jorka==true
  d.min_sales=nil;d.max_units=d.max_units or 100
  if not C:Integer(d.second_price_units) or d.second_price_units>1000000 then d.second_price_units=50 end
  if type(d.gap)~="number" or d.gap<1 or d.gap>99 then d.gap=18 end
  if type(d.watch_seconds)~="number" or d.watch_seconds<1 or d.watch_seconds>600 or d.watch_seconds~=math.floor(d.watch_seconds) then d.watch_seconds=30 end
  d.unresolved=d.unresolved or {}
  for _,row in pairs(d.unresolved) do row.retry_at=0;row.status=nil;row.local_generation=nil end
  d.positions=d.positions or {};d.listings=d.listings or {};d.posted=d.posted or 0;d.sold=d.sold or 0
  for _,position in pairs(d.positions) do
    position.hot_until=GetTime()+math.min(d.watch_seconds,math.max(0,d.watch_seconds-(C:Now()-(position.last_buy_at or 0))));position.checked=nil
  end
  d.structure_revision=d.structure_revision or 0
  d.list_revision=d.list_revision or 0
  d.gap_observations=d.gap_observations or {}
  d.limits=d.limits or {};d.bought=d.bought or 0;d.spent=d.spent or 0
  for id,previous in pairs(d.gap_observations) do if not d.limits[id] or previous.list_revision~=d.list_revision then d.gap_observations[id]=nil end end
  if not d.import_version and self:CrawlerLegacyExample(d) then
    d.review_required=true;d.auto_buy=false;d.monitoring=false;d.resolve_paused=true
  end
  self.crawler={rules={},results={},books={},cursor=0,scanned=0,round=0,next_at=0}
  self:CrawlerDiagnosticInit()
  self:CrawlerLogInit()
  local watch=d.watch
  if watch and d.monitoring and d.limits[tostring(watch.item_id)] and watch.list_revision==d.list_revision then
    local remaining=math.min(d.watch_seconds,d.watch_seconds-math.max(0,C:Now()-(watch.reset_at or 0)))
    if remaining>0 then self.crawler.watch=C:Clone(watch);self.crawler.watch.hot_until=GetTime()+remaining
    else d.watch=nil end
  else d.watch=nil end
end
function T:CrawlerWatchSeconds() return self.db.crawler.watch_seconds or 30 end
function T:CrawlerGap() return self.db.crawler.gap or 18 end
function T:CrawlerSecondPriceUnits() return self.db.crawler.second_price_units or 50 end
function T:CrawlerJorka() return self.db.crawler.jorka==true end
function T:CrawlerSaveSettings(seconds,gap,secondUnits,jorka)
  if secondUnits==nil then secondUnits=self:CrawlerSecondPriceUnits() end
  if jorka==nil then jorka=self:CrawlerJorka() end
  if type(jorka)~="boolean" then return false,"Режим «Жорка»: включите или снимите галочку" end
  if type(seconds)~="number" or seconds<1 or seconds>600 or seconds~=math.floor(seconds) then return false,"Укажите время от 1 до 600 секунд, целым числом" end
  if type(gap)~="number" or gap<1 or gap>99 then return false,"Укажите гэп от 1 до 99%" end
  if not C:Integer(secondUnits) or secondUnits>1000000 then return false,"Порог второй цены: целое число от 1 до 1 000 000 шт." end
  if C.db.pending then return false,"Дождитесь завершения текущей покупки" end
  local previous=self:CrawlerWatchSeconds();local watch=self:CrawlerHotWindow()
  self:CrawlerDropAction("CRAWLER_SETTINGS_CHANGED")
  if self.db.crawler.gap~=gap or self:CrawlerSecondPriceUnits()~=secondUnits then self.db.crawler.gap_observations={} end
  self.db.crawler.watch_seconds=seconds;self.db.crawler.gap=gap;self.db.crawler.second_price_units=secondUnits;self.db.crawler.jorka=jorka
  if watch then watch.hot_until=watch.hot_until+seconds-previous end
  self.crawler.results={};self:CrawlerHotWindow()
  self:Record("crawler_settings_changed",{watch_seconds=seconds,gap=gap,second_price_units=secondUnits,jorka=jorka})
  return true
end
-- Only gap appearance or new eligible supply renews the focused window.
function T:CrawlerHotWindow()
  local watch=self.crawler.watch
  if watch and (GetTime()>=watch.hot_until or not self.db.crawler.limits[tostring(watch.item_id)]
    or watch.list_revision~=self.db.crawler.list_revision) then
    self:CrawlerEvidence("watch_finished",{item_id=watch.item_id})
    self.crawler.watch=nil;self.db.crawler.watch=nil;watch=nil
  end
  return self:CrawlerRunning() and watch or nil
end
function T:CrawlerWatch(item,key,commodity,renew,reason)
  if not self:CrawlerRunning() or not self.db.crawler.limits[tostring(item)] then return end
  local current=self:CrawlerHotWindow()
  if current and (current.item_id~=item or not renew) then return current end
  local watch={item_id=item,key=C:Clone(key),commodity=commodity,hot_until=GetTime()+self:CrawlerWatchSeconds(),
    reset_at=C:Now(),list_revision=self.db.crawler.list_revision}
  self.crawler.watch=watch;self.db.crawler.watch=C:Clone(watch);self.db.crawler.watch.hot_until=nil
  self:CrawlerEvidence(current and "watch_reset" or "watch_started",{item_id=item,seconds=self:CrawlerWatchSeconds(),reason=reason or "gap"})
  return watch
end
-- Keep a small, persisted baseline per item. Decreasing depth, group-ID
-- churn and a higher reference price cannot masquerade as incoming cheap lots.
function T:CrawlerObserveGap(item,key,commodity,rows,finding,assessment,audit)
  if not audit.result_after_call then return end
  if not finding and (assessment.unknown_owner_rows or 0)>0 then return end
  local d=self.db.crawler;local configured=d.limits[tostring(item)]
  if not configured then return end
  local snapshot={key=key and S:Key(key) or tostring(item),active=finding~=nil,list_revision=d.list_revision,gap=self:CrawlerGap(),quantities={},ids={}}
  local quantities={}
  for _,row in ipairs(rows) do
    if row.item_id and row.item_id~=item or row.item_key and row.item_key.itemID~=item then return end
    local n=row.available_quantity or row.quantity or 0
    if row.ownership_known and not row.owned and n>0 and C:Integer(row.unit_price) and row.unit_price<=configured.price then quantities[row.unit_price]=(quantities[row.unit_price] or 0)+n end
  end
  local prices={};for price in pairs(quantities) do prices[#prices+1]=price end;table.sort(prices)
  snapshot.complete=#prices<=128
  for i=1,math.min(#prices,128) do local price=prices[i];snapshot.quantities[price]=quantities[price];snapshot.max_price=price end
  if commodity==false then
    local count=0
    for _,row in ipairs(rows) do
      if row.ownership_known and not row.owned and row.auction_id and snapshot.quantities[row.unit_price] and (row.available_quantity or row.quantity or 0)>0 then
        local id=tostring(row.auction_id)
        if not snapshot.ids[id] then
          count=count+1
          if count<=128 then snapshot.ids[id]=row.unit_price else snapshot.ids_truncated=true end
        end
      end
    end
  end
  local previous=d.gap_observations[tostring(item)]
  if previous and (previous.key~=snapshot.key or previous.list_revision~=d.list_revision or previous.gap~=snapshot.gap) then previous=nil end
  d.gap_observations[tostring(item)]=snapshot
  if not finding then return end
  local current=self:CrawlerHotWindow();local reason
  if not previous then
    -- A reload of an existing watch only seeds the baseline, retaining its
    -- original deadline. An expired response must not rearm the same gap.
    if not current or current.item_id~=item then reason="gap_appeared" end
  elseif not previous.active then reason="gap_appeared"
  elseif assessment.depth_allowed==true and (assessment.q1 or 0)>(self:CrawlerJorka() and 1 or 0) then
    -- The first gap still opens a window. Only incoming supply that passes
    -- the buy-side volume filter may renew it; rejected books still update
    -- the baseline above so they cannot rearm themselves after expiry.
    local limit=math.min(configured.price,finding.ceiling,assessment.depth_price1 or 0)
    for price,n in pairs(snapshot.quantities) do
      local tracked=previous.complete or previous.max_price and price<=previous.max_price
      if price<=limit and tracked and n>(previous.quantities[price] or 0) then reason="new_cheap_depth";break end
    end
    if not reason and commodity==false and not previous.ids_truncated then
      for id,price in pairs(snapshot.ids) do if price<=limit and not previous.ids[id] then reason="new_cheap_auction";break end end
    end
  end
  if reason then self:CrawlerWatch(item,key,commodity,true,reason) end
end
-- Purchases survive the diagnostic ring; routine market checks never enter this log.
function T:CrawlerLog(kind,fields)
  local log=self.db.crawler.log;if not log then return end
  fields=C:Clone(fields or {});local now=fields.at or C:Now()
  for i=#log.entries,1,-1 do
    local old=log.entries[i]
    if fields.attempt_id and old.attempt_id==fields.attempt_id and old.kind==kind then return end
    if kind~="bought" and old.kind==kind and old.reason==fields.reason and now-old.at<60 then
      old.repeats=(old.repeats or 1)+1;old.last_at=now;log.revision=log.revision+1;return
    end
  end
  log.sequence=log.sequence+1;log.revision=log.revision+1
  fields.id=log.sequence;fields.kind=kind;fields.at=now
  log.entries[#log.entries+1]=fields
  if #log.entries>200 then table.remove(log.entries,1) end
end
function T:CrawlerLogInit()
  if self.db.crawler.log then return end
  self.db.crawler.log={schema=1,sequence=0,revision=0,entries={}}
  -- Import confirmed transactions only, never infer purchases from current stock.
  for _,row in ipairs(C.db.sniper and C.db.sniper.history or {}) do
    if row.kind=="purchase" and row.state=="bought" and type(row.rule_id)=="string" and row.rule_id:match("^crawler_") then
      self:CrawlerLog("bought",{at=row.at,item_id=row.item_id,quantity=row.quantity,cost=row.cost_copper,attempt_id=row.attempt_id})
    end
  end
end
function T:CrawlerExclusive()
  local changed=false
  for _,s in pairs(self.db.strategies) do if s.enabled then s.enabled=false;changed=true end end
  for _,r in pairs(C.db.sniper and C.db.sniper.rules or {}) do if r.enabled then r.enabled=false;changed=true end end
  if next(self.db.auto_rules) then changed=true end
  self.db.auto_rules={}
  self.db.sale_queue={running=false}
  local rotation=self.db.rotation
  if rotation then rotation.running=false;rotation.current=nil;rotation.advance=nil end
  self.followupSearch=nil;self.followupResult=nil;self.urgentSearch=nil
  if self.action and not self.action.crawler then self.action=nil end
  if self.search and not self.search.crawler and not self.search.crawler_lookup then self.search=nil end
  if S.current then S:CancelSearch("Аукцион занят краулером") end
  if changed then self:CrawlerLog("mode",{reason="exclusive",message="Другие стратегии остановлены: аукцион занят только краулером"}) end
end
-- Bounded, persisted evidence; no complete order books or per-frame event log.
local function elapsedMS(at) if at then return math.max(0,math.floor((GetTime()-at)*1000+.5)) end end
function T:CrawlerProfileMS() return debugprofilestop and debugprofilestop() or GetTime()*1000 end
function T:CrawlerDiagnosticInit()
  local root=self.db.crawler.diagnostics
  if not root or root.schema~=1 then root={schema=1,sessions={}};self.db.crawler.diagnostics=root end
  root.session_sequence=(root.session_sequence or 0)+1
  local d={id=tostring(C:Now())..":"..tostring(root.session_sequence),addon=C.VERSION,started_at=C:Now(),updated_at=C:Now(),
    checks=0,gaps=0,queued=0,attempts=0,bought=0,failed_searches=0,rounds=0,running_ms=0,
    reasons={},wait_ms={},timings={},recent={},sequence=0,last_by_item={},last_item_order={},last_item_sequence=0,round_history={}}
  root.sessions[#root.sessions+1]=d
  while #root.sessions>3 do table.remove(root.sessions,1) end
  self.crawler.diagnostic=d
end
function T:CrawlerTiming(name,value)
  if type(value)~="number" or value<0 then return end
  local d=self.crawler.diagnostic;local m=d.timings[name] or {count=0,sum=0,max=0}
  d.timings[name]=m;m.count=m.count+1;m.sum=m.sum+value;m.max=math.max(m.max,value);m.last=value
end
function T:CrawlerEvidence(kind,fields)
  local d=self.crawler.diagnostic;d.sequence=d.sequence+1;d.updated_at=C:Now()
  fields=fields or {};fields.id=d.sequence;fields.kind=kind;fields.at=C:Now()
  -- A ring avoids shifting hundreds of rows on every market response.
  d.recent[(d.sequence-1)%400+1]=fields
  return fields
end
function T:CrawlerWaitReason()
  local p=C.db.pending
  if p then return p.stage=="unknown" and "unknown_operation" or p.stage=="quoted" and "quote_input"
    or p.stage=="await_quote" and "quote_response" or "purchase_response" end
  if self.action then return self.action.published_at and "worker_input" or "auction_readiness" end
  if not C.Adapter:Open() then return "auction_closed" end
  if C.Automation and (C.Automation.quiescing or C.Automation.db and C.Automation.db.local_pause) then return "local_pause" end
  if self:ManualBusy() or GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus() then return "manual_input" end
  if C.MarketCollector:WantsTurn() or C.Scanner.active or C.Adapter.fullScan then return "full_scan" end
  if self.search then return self.search.crawler and "search_response" or self.search.crawler_lookup and "name_lookup" or "other_strategy" end
  if not C_AuctionHouse.IsThrottledMessageSystemReady() then return "server_throttle" end
  if GetTime()<(S.pauseUntil or 0) or GetTime()<(C.Adapter.externalUntil or 0) then return "backoff" end
  if Auctionator.AH.Queue and Auctionator.AH.Queue.queue and #Auctionator.AH.Queue.queue>0 then return "auction_queue" end
  if self.crawler.key_targets and (self.crawler.keys_ready or 0)<#self.crawler.key_targets then return "item_loading" end
  return "dispatch"
end
function T:CrawlerSample()
  local state=self.crawler;local d=state.diagnostic;local now=GetTime()
  if state.sample_at and state.sample_running then
    local ms=math.max(0,(now-state.sample_at)*1000)
    d.running_ms=d.running_ms+ms
    local reason=state.sample_reason or "dispatch";d.wait_ms[reason]=(d.wait_ms[reason] or 0)+ms
    d.frame_gap_max_ms=math.max(d.frame_gap_max_ms or 0,ms)
  end
  state.sample_at=now;state.sample_running=self:CrawlerRunning()
  state.sample_reason=state.sample_running and self:CrawlerWaitReason() or "stopped"
  if state.sample_running then
    d.updated_at=C:Now()
    local waiting=self.db.crawler.auto_buy and self:WorkerStatus()
    if waiting then
      state.worker_wait_at=state.worker_wait_at or now
      if now-state.worker_wait_at>=5 and not state.worker_wait_logged then
        self:CrawlerLog("connection",{reason="worker_not_ready",message=waiting});state.worker_wait_logged=true
      end
    else
      if state.worker_wait_logged then self:CrawlerLog("connection",{reason="worker_ready",message="Worker подключён: выкуп доступен"}) end
      state.worker_wait_at=nil;state.worker_wait_logged=nil
    end
  end
end
function T:CrawlerCoverage(item)
  if not self.db.crawler.limits[tostring(item)] then return end
  local targets=self:CrawlerTargets()
  local state=self.crawler;local d=state.diagnostic
  state.coverage_started=state.coverage_started or GetTime()
  state.coverage=state.coverage or {};state.coverage_count=state.coverage_count or 0
  if not state.coverage[item] then state.coverage[item]=true;state.coverage_count=state.coverage_count+1 end
  d.covered=state.coverage_count;d.targets=#targets
  if d.targets>0 and d.covered>=d.targets then
    local ms=elapsedMS(state.coverage_started)
    d.rounds=d.rounds+1;state.round=d.rounds
    self:CrawlerTiming("round_ms",ms)
    local row={round=d.rounds,at=C:Now(),duration_ms=ms,targets=d.targets,checks=d.checks,
      gaps=d.gaps-(state.round_gaps or 0),queued=d.queued-(state.round_queued or 0)}
    d.round_history[#d.round_history+1]=row
    if #d.round_history>20 then table.remove(d.round_history,1) end
    state.round_gaps=d.gaps;state.round_queued=d.queued
    self:CrawlerEvidence("round_complete",C:Clone(row))
    state.coverage={};state.coverage_count=0;state.coverage_started=nil;d.covered=0
  end
end
function T:CrawlerSearchFailed(q,reason)
  if q.crawler_diagnosed then return end;q.crawler_diagnosed=true
  local d=self.crawler.diagnostic;d.failed_searches=d.failed_searches+1
  d.reasons[reason]=(d.reasons[reason] or 0)+1
  if reason~="stopped" then self:CrawlerLog("search_error",{reason=reason,item_id=q.strategy.item_id}) end
  self:CrawlerEvidence("search_failed",{item_id=q.strategy.item_id,request_id=q.ticket and q.ticket.row.id,
    reason=reason,search_ms=elapsedMS(q.started),pages=q.pages})
end
function T:CrawlerDecision(item,assessment,finding,reason,audit,profileStarted,detail)
  local state=self.crawler;local d=state.diagnostic;local configured=self.db.crawler.limits[tostring(item)]
  local analysis=math.max(0,self:CrawlerProfileMS()-profileStarted)+(audit.extract_ms or 0)
  local row={item_id=item,request_id=audit.request_id,list_revision=self.db.crawler.list_revision,reason=reason,
    detail=detail,rows=assessment.rows,considered_lots=assessment.considered_lots,scope=assessment.scope,
    levels=assessment.level_count,top=assessment.top,raw_top=assessment.raw_top,
    unknown_owner_rows=assessment.unknown_owner_rows,owned_rows=assessment.owned_rows,
    max_gap=assessment.max_gap,lowest=assessment.lowest,reference_source=assessment.reference_source,
    second_price_quantity=assessment.second_price_quantity,second_price_units=assessment.second_price_units,ignored_third=assessment.ignored_third,analysis_skipped=assessment.analysis_skipped,configured_max=configured and configured.price,
    jorka=self:CrawlerJorka(),reserve=self:CrawlerJorka() and 1 or 0,q1=assessment.q1,q2=assessment.q2,depth_price1=assessment.depth_price1,depth_price2=assessment.depth_price2,depth_allowed=assessment.depth_allowed,
    reference=finding and finding.reference or assessment.reference,gap=finding and finding.gap,gap_lower=assessment.gap_lower,
    ceiling=finding and finding.ceiling,candidate_quantity=finding and finding.quantity or 0,
    effective_limit=finding and configured and math.min(finding.ceiling,configured.price,assessment.depth_price1 or finding.ceiling),
    prepared_quantity=reason=="queued" and self.action and self.action.lot and self.action.lot.quantity,
    search_ms=audit.elapsed_ms,wire_ms=audit.wire_response_ms,analysis_ms=analysis,visit=audit.crawler_visit,
    money=GetMoney(),round=d.rounds+1}
  d.checks=d.checks+1;if finding then d.gaps=d.gaps+1 end
  if reason=="queued" then d.queued=d.queued+1 end
  d.reasons[reason]=(d.reasons[reason] or 0)+1
  row=self:CrawlerEvidence("decision",row)
  local itemKey=tostring(item)
  if not d.last_by_item[itemKey] then
    local slot=d.last_item_sequence%1024+1;local previous=d.last_item_order[slot]
    if previous then d.last_by_item[previous]=nil end
    d.last_item_order[slot]=itemKey;d.last_item_sequence=d.last_item_sequence+1
  end
  d.last_by_item[itemKey]=row
  self:CrawlerTiming("search_ms",audit.elapsed_ms);self:CrawlerTiming("analysis_ms",analysis)
  state.last_result_at=GetTime()
  self:CrawlerCoverage(item)
end
function T:CrawlerActionRejected(a,reason,detail)
  if not a or not a.crawler or a.kind~="buy" then return end
  local d=self.crawler.diagnostic;d.reasons[reason]=(d.reasons[reason] or 0)+1
  if reason~="mode_changed" then self:CrawlerLog("input_error",{item_id=a.lot.item_id,reason=reason,message=detail}) end
  self:CrawlerEvidence("input_rejected",{item_id=a.lot.item_id,reason=reason,detail=detail,
    decision_id=a.lot.crawler_trace and a.lot.crawler_trace.decision_id,worker_ms=elapsedMS(a.created)})
end
function T:CrawlerPurchaseStage(p,stage,detail)
  if p and p.crawler and stage=="unknown" then self:CrawlerLog("purchase_error",{item_id=p.item_id,reason="unknown",message=detail,attempt_id=p.attempt_id}) end
  local trace=p and p.crawler_trace;local d=self.crawler.diagnostic
  if not p or not p.crawler then return end
  if not trace or trace.session~=d.id then
    self:CrawlerEvidence(stage,{item_id=p.item_id,attempt_id=p.attempt_id,detail=detail,restored=true});return
  end
  if trace[stage] then return end;trace[stage]=GetTime()
  local row={item_id=p.item_id,attempt_id=p.attempt_id,decision_id=trace.decision_id,detail=detail,
    quantity=p.quantity,cost=p.cost}
  if stage=="purchase_started" then d.attempts=d.attempts+1
  elseif stage=="quote_received" then
    row.quote_ms=elapsedMS(p.started_monotonic);self:CrawlerTiming("quote_ms",row.quote_ms)
  elseif stage=="buy_confirmed" then
    row.quote_input_ms=elapsedMS(p.quoted_monotonic);row.result_to_submit_ms=elapsedMS(trace.result_at)
    self:CrawlerTiming("quote_input_ms",row.quote_input_ms);self:CrawlerTiming("result_to_submit_ms",row.result_to_submit_ms)
  elseif stage=="bought" or stage=="cancelled" or stage=="api_error" or stage=="not_bought" then
    row.reason=p.cancel_reason
    if not trace.unknown then
      row.buy_total_ms=elapsedMS(p.started_monotonic);row.result_to_finish_ms=elapsedMS(trace.result_at)
      self:CrawlerTiming("buy_total_ms",row.buy_total_ms);self:CrawlerTiming("result_to_finish_ms",row.result_to_finish_ms)
      if trace.buy_confirmed then row.purchase_response_ms=elapsedMS(trace.buy_confirmed);self:CrawlerTiming("purchase_response_ms",row.purchase_response_ms) end
    end
    if stage=="bought" then d.bought=d.bought+p.quantity end
  end
  self:CrawlerEvidence(stage,row)
end
function T:CrawlerLegacyExample(d)
  local entries={};for _,row in pairs(d.limits or {}) do entries[#entries+1]=row end
  if #entries~=2 then return false end
  table.sort(entries,function(a,b) return (a.line or 0)<(b.line or 0) end)
  return entries[1].line==2 and entries[1].price==12500 and entries[2].line==3 and entries[2].price==25000
end
-- Resale stays unavailable until purchased mail can be delivered to bags.
function T:CrawlerResaleEnabled() return false end
function T:CrawlerRunning() return self.db and self.db.crawler and self.db.crawler.monitoring==true end
function T:CrawlerDropAction(reason)
  if self.action and self.action.crawler then self:CrawlerActionRejected(self.action,"mode_changed",reason);self.action=nil end
  for _,r in pairs(self.crawler.rules) do r.enabled=false end
  local p=C.db.pending
  if p and p.crawler_sale and p.stage=="post_warning" then
    if self.action and self.action.kind=="post_confirm" then self.action=nil end
    self:CrawlerCancelWarning(p,reason or "CRAWLER_STOPPED")
  elseif p and p.crawler and (p.stage=="await_quote" or p.stage=="quoted") then S:StopPurchase(reason or "CRAWLER_STOPPED") end
end
function T:CrawlerStop()
  if not self.db or not self.db.crawler then return end
  self:CrawlerSample()
  self.db.crawler.monitoring=false;self.db.crawler.auto_buy=false;self.db.crawler.resolve_paused=true
  self.crawler.watch=nil;self.db.crawler.watch=nil
  self.crawler.sample_running=false;self.crawler.diagnostic.mode="stopped"
  self:CrawlerLog("mode",{reason="stop"})
  self:CrawlerDropAction()
  if self.search and (self.search.crawler or self.search.crawler_lookup) then
    if self.search.crawler then self:CrawlerSearchFailed(self.search,"stopped") end
    self.search=nil
  end
end
function T:CrawlerSetMonitoring(enabled,withBuying)
  if enabled and C.TradingFlow and C.TradingFlow:Running() then return false,"Сначала остановите производственный цикл" end
  if enabled and self.db.crawler.review_required then return false,"Заблокированы строки старого примера. Импортируйте свой список предметов" end
  if enabled and (C.db.pending or not C:MarketBindingMatches(C.db.current_market)) then return false,"Завершите операцию и подтвердите рынок" end
  if not withBuying then self.db.crawler.auto_buy=false;self:CrawlerDropAction("CRAWLER_MONITOR_ONLY") end
  if enabled and not self.db.crawler.monitoring then self.db.crawler.gap_observations={} end
  self.db.crawler.monitoring=enabled==true
  if not enabled then
    self.crawler.watch=nil;self.db.crawler.watch=nil
    self:CrawlerDropAction()
    if self.search and self.search.crawler then self:CrawlerSearchFailed(self.search,"stopped");self.search=nil end
  else
    S.manualHold=nil;S.manualHoldSource=nil;S.foreignTab=false
    self:CrawlerExclusive()
    self.crawler.next_at=0;self.db.crawler.resolve_paused=false
  end
  self:CrawlerSample()
  self.crawler.diagnostic.mode=enabled and (self.db.crawler.auto_buy and "buy" or "monitor") or "stopped"
  self:CrawlerLog("mode",{reason=enabled and (withBuying and "buy" or "monitor") or "stop"})
  self:Record("crawler_monitor",{enabled=enabled==true});return true
end
function T:CrawlerSetAutoBuy(enabled)
  if enabled and C.TradingFlow and C.TradingFlow:Running() then return false,"Сначала остановите производственный цикл" end
  if enabled then
    if self.db.crawler.review_required then return false,"Заблокированы строки старого примера. Импортируйте свой список предметов" end
    if not next(self.db.crawler.limits) and not next(self.db.crawler.unresolved) then return false,"Сначала импортируйте максимальные цены" end
    if not self:Enable(true) then return false,self.message end
    self.db.crawler.auto_buy=true
    self:CrawlerSetMonitoring(true,true)
  else self.db.crawler.auto_buy=false;self:CrawlerDropAction("CRAWLER_MONITOR_ONLY") end
  self:Record("crawler_auto_buy",{enabled=enabled==true});return true
end
function T:CrawlerCatalog()
  local catalog=S:Catalog()
  return catalog.items or {},catalog
end
function T:CrawlerTargets()
  local state,d=self.crawler,self.db.crawler
  if state.targets and state.targets_revision==d.structure_revision and state.targets_source==d.limits then return state.targets end
  local targets={}
  for id,row in pairs(d.limits) do
    local item=tonumber(id)
    if C:Integer(item) then targets[#targets+1]={item_id=item,name=row.name} end
  end
  table.sort(targets,function(a,b) return a.item_id<b.item_id end)
  state.coverage={};state.coverage_count=0;state.coverage_started=nil
  if state.diagnostic then state.diagnostic.last_by_item={};state.diagnostic.last_item_order={};state.diagnostic.last_item_sequence=0;state.diagnostic.covered=0 end
  state.targets=targets;state.targets_revision=d.structure_revision;state.targets_source=d.limits
  return targets
end
function T:CrawlerNames()
  local rows,catalog=self:CrawlerCatalog();local state=self.crawler
  if state.name_catalog~=catalog or state.name_count~=#rows then
    state.name_catalog=catalog;state.name_count=#rows;state.name_cursor=0;state.name_index={};state.name_ready=false
    state.name_revision=(state.name_revision or 0)+1
    self:CrawlerIndexStep()
  end
  return state.name_index,state.name_ready
end
function T:CrawlerIndexStep()
  local state=self.crawler
  if not state or state.name_ready or not state.name_catalog then return end
  local rows=state.name_catalog.items or {};local last=math.min(#rows,(state.name_cursor or 0)+80)
  local function add(id,name)
    if not C:Integer(id) or type(name)~="string" or name=="" then return end
    local key=S:NameSortKey(name);local old=state.name_index[key]
    if old==nil then state.name_index[key]=id elseif old~=id then state.name_index[key]=false end
  end
  for i=state.name_cursor+1,last do
    local row=rows[i]
    if type(row)=="table" then
      add(row.item_id,row.name)
      for _,alias in ipairs(type(row.aliases)=="table" and row.aliases or {}) do add(row.item_id,alias) end
    end
  end
  state.name_cursor=last;state.name_ready=last>=#rows
end
function T:CrawlerCanMonitor(resolve)
  return (self:CrawlerRunning() or resolve and next(self.db.crawler.unresolved)~=nil) and not self.db.crawler.review_required and self.scope==self:Scope() and not C.collectorOnly
    and C.Adapter:Open() and C:MarketBindingMatches(C.db.current_market) and not self:ManualBusy()
    and not (C.Automation and (C.Automation.quiescing or C.Automation.db and C.Automation.db.local_pause))
    and not (InCombatLockdown and InCombatLockdown())
    and not (GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus())
    and not C.db.pending and not self.action and not S.current and not C.Scanner.active
    and not (C.Bulk and C.Bulk.active) and not C.MarketCollector:WantsTurn()
end
-- Search APIs may silently ignore keys whose item info is still loading.
-- Prime a bounded batch for the entire allowlist, independently of search replies.
function T:CrawlerWarmKeys()
  local state=self.crawler
  if not self:CrawlerRunning() or not C.Adapter:Open() then return end
  local targets=self:CrawlerTargets()
  if state.key_targets~=targets then
    state.key_targets=targets;state.key_info={};state.key_cursor=0;state.keys_ready=0
    state.key_started=GetTime();state.key_wait_logged=nil;state.keys_ready_logged=nil
  end
  for _=1,math.min(16,#targets) do
    state.key_cursor=state.key_cursor%#targets+1
    local item=targets[state.key_cursor].item_id;local row=state.key_info[item]
    if not row then row={key=C_AuctionHouse.MakeItemKey(item),next_at=0};state.key_info[item]=row end
    if not row.info and GetTime()>=row.next_at then
      row.info=C_AuctionHouse.GetItemKeyInfo(row.key);row.next_at=GetTime()+.5
      if row.info then state.keys_ready=state.keys_ready+1
      else
        if not state.key_wait_logged then
          state.key_wait_logged=true;self:Record("crawler_key_loading",{item_id=item,targets=#targets})
        end
        if C_Item and C_Item.RequestLoadItemDataByID then C_Item.RequestLoadItemDataByID(item) end
      end
    end
  end
  if #targets>0 and state.keys_ready==#targets and not state.keys_ready_logged then
    state.keys_ready_logged=true
    self:Record("crawler_keys_ready",{targets=#targets,elapsed_ms=math.floor((GetTime()-state.key_started)*1000)})
  end
end
function T:CrawlerKeyReady(item)
  local row=self.crawler.key_info and self.crawler.key_info[item]
  return row and row.info~=nil
end
function T:CrawlerSelectTarget()
  local state,d=self.crawler,self.db.crawler;local targets=self:CrawlerTargets()
  local watch=self:CrawlerHotWindow()
  if watch then
    -- Reserve every available API turn for the same book; no background alternation.
    if not self:CrawlerKeyReady(watch.item_id) then return end
    return {item_id=watch.item_id,key=watch.key,visit="hot",position=d.positions[tostring(watch.item_id)]}
  end
  local due
  if self:CrawlerResaleEnabled() then
    for _,position in pairs(d.positions) do
      if (position.remaining or 0)>0 and GetTime()>=(position.hot_until or 0)
        and GetTime()>=(position.retry_at or 0) and self:CrawlerKeyReady(position.item_id)
        and (not due or (position.checked or -100)<(due.checked or -100)) then due=position end
    end
  end
  if due then return {item_id=due.item_id,position=due,visit="sell"} end
  for offset=1,#targets do
    local cursor=(state.cursor+offset-1)%#targets+1
    local target=targets[cursor];local position=d.positions[tostring(target.item_id)]
    if self:CrawlerKeyReady(target.item_id) and (not position or (position.remaining or 0)==0 or not self:CrawlerResaleEnabled()) then
      return {item_id=target.item_id,visit="background",cursor=cursor,new_round=state.cursor==0 or cursor<=state.cursor}
    end
  end
end
function T:CrawlerTick()
  self:CrawlerSample()
  self:CrawlerWarmKeys()
  if self.crawler.name_catalog and not self.crawler.name_ready then self:CrawlerIndexStep() end
  if self.search and self.search.crawler_lookup then
    if self:CrawlerCanMonitor(true) then self:SearchTick()
    elseif GetTime()-self.search.started>10 then self:CrawlerLookupFailed(self.search,"Нет ответа аукциона; повторю автоматически");self.search=nil end
    return true
  end
  if self.search and self.search.crawler then
    if not self:CrawlerRunning() then self:CrawlerSearchFailed(self.search,"stopped");self.search=nil;return false end
    if self:CrawlerCanMonitor() then self:SearchTick()
    elseif GetTime()-self.search.started>10 then self:CrawlerSearchFailed(self.search,"search_timeout_blocked");self.search=nil end
    return true
  end
  if self.search or not self:CrawlerCanMonitor() or GetTime()<self.crawler.next_at then
    if not self.search then return self:CrawlerResolveTick() end
    return false
  end
  local targets=self:CrawlerTargets()
  -- Resolve names between market reads, without delaying an active ten-second window.
  local active=self:CrawlerHotWindow()~=nil
  if not active and self:CrawlerResaleEnabled() then
    for _,position in pairs(self.db.crawler.positions) do if (position.remaining or 0)>0 then active=true;break end end
  end
  if not active and (self.lastSearchSource~="crawler_lookup" or #targets==0) and self:CrawlerResolveTick() then return true end
  local target=self:CrawlerSelectTarget();if not target then return false end
  local strategy={id="crawler_"..target.item_id,item_id=target.item_id,crawler=true,kind="crawler",fast=true}
  if not S:CanSend(true,strategy) then return false end
  local state=self.crawler
  if self:CrawlerResaleEnabled() and target.visit=="background" and next(self.db.crawler.listings) and C_AuctionHouse.QueryOwnedAuctions and self:OwnRefreshDue() then
    self.ownedAsked=GetTime();self.search={kind="owned",started=GetTime()};
    local ok=C.Adapter:Call("QueryOwnedAuctions",{});if not ok then self.search=nil end
    return true
  end
  local key=target.key or target.position and target.position.key or C_AuctionHouse.MakeItemKey(target.item_id)
  local info=C_AuctionHouse.GetItemKeyInfo(key)
  if not info then
    local cached=state.key_info and state.key_info[target.item_id]
    if cached then
      if cached.info then state.keys_ready=math.max(0,state.keys_ready-1) end
      cached.info=nil;cached.next_at=GetTime()+.5
    end
    return false
  end
  local commodity=self.searchTypes[S:Key(key)]
  if commodity==nil and info and type(info.isCommodity)=="boolean" then commodity=info.isCommodity end
  local q={kind="detail",crawler=true,strategy=strategy,key=key,started=GetTime(),pages=0,
    api="SendSearchQuery",commodity=commodity,in_call=true,crawler_visit=target.visit}
  self.search=q;self.lastSearchSource="crawler";S.lastSend=GetTime();strategy.last_search_at=GetTime()
  if target.cursor then state.cursor=target.cursor end
  self:CrawlerTiming("send_interval_ms",elapsedMS(state.last_send_at))
  self:CrawlerTiming("result_to_next_search_ms",elapsedMS(state.last_result_at))
  state.last_send_at=GetTime();state.last_result_at=nil
  state.coverage_started=state.coverage_started or GetTime()
  state.current_item=target.item_id;state.current_visit=target.visit
  if target.position then target.position.checked=GetTime() end
  state.next_at=GetTime()
  local ok,_,ticket=C.Adapter:Call("SendSearchQuery",key,{{sortOrder=Enum.AuctionHouseSortOrder.Price,reverseSort=false}},true)
  q.in_call=false;q.ticket=ticket
  if ticket then ticket.row.item_info_ready=true end
  if not ok then self:CrawlerSearchFailed(q,"search_api_error");self.search=nil;state.next_at=GetTime()+.25 end
  return true
end
function T:CrawlerDepth(item,book)
  local meta={}
  if not book or not book.rows or C:Now()-book.at>2 then return false,"depth_stale",meta end
  if not book.key or book.key.itemID~=item then return false,"item_identity_mismatch",meta end
  local levels={};local prices={};local seen={}
  for _,row in ipairs(book.rows) do
    if row.item_id~=item or row.item_key and row.item_key.itemID~=item then return false,"item_identity_mismatch",meta end
    local price=row.unit_price
    local quantity=row.ownership_known and (row.available_quantity or row.quantity or 0) or (row.search_quantity or row.quantity or 0)
    if C:Integer(price) and quantity>0 and not row.owned then
      local id=row.auction_id and tostring(row.auction_id)
      if not id or not seen[id] then
        if id then seen[id]=true end
        if not levels[price] then levels[price]={quantity=0};prices[#prices+1]=price end
        local level=levels[price];level.quantity=level.quantity+quantity
        if not row.ownership_known then level.unknown=true end
      end
    end
  end
  table.sort(prices)
  meta.price1=prices[1];meta.price2=prices[2]
  local first=levels[prices[1]];local second=levels[prices[2]]
  meta.q1=first and first.quantity or 0;meta.q2=second and second.quantity or 0
  if not first or not second or first.unknown or second.unknown or meta.q2<=0 then return false,"depth_unknown",meta end
  if meta.q1*5>meta.q2 then return false,"depth_ratio",meta end
  return true,nil,meta
end
function T:CrawlerAssess(rows)
  -- Exactly three cheapest actual offers, including duplicate prices. Filtering
  -- owners must never pull a fourth, expensive offer into the reference window.
  local cheapest={}
  for _,row in ipairs(rows) do
    local quantity=row.search_quantity or row.available_quantity or row.quantity or 0
    if C:Integer(row.unit_price) and quantity>0 then
      local index=#cheapest+1
      while index>1 and row.unit_price<cheapest[index-1].unit_price do index=index-1 end
      if index<=3 then
        table.insert(cheapest,index,row)
        if #cheapest>3 then table.remove(cheapest,4) end
      end
    end
  end
  local levels,map={},{}
  local meta={rows=#rows,considered_lots=#cheapest,scope="cheapest_three_lots",
    unknown_owner_rows=0,owned_rows=0,max_gap=0,top={},raw_top={}}
  for _,row in ipairs(cheapest) do
    local n=row.available_quantity or row.quantity or 0
    meta.raw_top[#meta.raw_top+1]={price=row.unit_price,quantity=n,ownership_known=row.ownership_known==true,
      owned=row.owned==true,owner_quantity=row.owner_quantity or 0,item_id=row.item_id}
    if not row.ownership_known then meta.unknown_owner_rows=meta.unknown_owner_rows+1 end
    if row.owned then meta.owned_rows=meta.owned_rows+1 end
    if row.ownership_known and not row.owned and n>0 then
      if not map[row.unit_price] then map[row.unit_price]=0;levels[#levels+1]=row.unit_price end
      map[row.unit_price]=map[row.unit_price]+n
    end
  end
  table.sort(levels);meta.level_count=#levels;meta.lowest=levels[1]
  for i,price in ipairs(levels) do meta.top[i]={price=price,quantity=map[price]} end
  if #levels<2 then return nil,meta end
  local low,reference=levels[1],levels[#levels]
  local selectedLevels=levels
  meta.second_price_quantity=map[levels[2]];meta.second_price_units=self:CrawlerSecondPriceUnits()
  meta.reference_source="cheapest_three"
  if meta.second_price_quantity>meta.second_price_units then
    reference=levels[2];selectedLevels={levels[1],levels[2]}
    meta.reference_source="second_price_volume";meta.ignored_third=#levels>2
  end
  meta.reference=reference
  meta.max_gap=(reference-low)*100/reference
  if low*100>reference*(100-self:CrawlerGap()) then return nil,meta end
  meta.gap_lower=low
  return {reference=reference,gap=meta.max_gap,ceiling=math.floor(reference*(100-self:CrawlerGap())/100),levels=selectedLevels,reference_source=meta.reference_source},meta
end
function T:CrawlerInvalidateOpportunity(item,reason)
  local rule=self.crawler.rules["crawler_"..item];if rule then rule.valid=false end
  local action=self.action
  if action and action.crawler and action.kind=="buy" and action.lot.item_id==item then
    self:CrawlerActionRejected(action,reason);self.action=nil
  end
  local pending=C.db.pending
  if pending and pending.crawler and pending.item_id==item and (pending.stage=="await_quote" or pending.stage=="quoted") then S:StopPurchase(reason) end
end
function T:CrawlerObserve(item,rows,key,commodity,audit)
  local profileStarted=self:CrawlerProfileMS()
  audit=audit or {}
  local state,d=self.crawler,self.db.crawler;state.scanned=state.scanned+1
  self:CrawlerTargets()
  local position=d.positions[tostring(item)]
  if not self:CrawlerRunning() or not d.limits[tostring(item)] and not position then return end
  local configured=d.limits[tostring(item)]
  if configured and audit.result_after_call then
    local lowest
    for _,row in ipairs(rows) do
      local quantity=row.available_quantity or row.quantity or 0
      if C:Integer(row.unit_price) and quantity>0 and not row.owned then lowest=math.min(lowest or row.unit_price,row.unit_price) end
    end
    if lowest and lowest>configured.price then
      self:CrawlerInvalidateOpportunity(item,"above_max_price")
      state.results[item]=nil;state.books[item]=nil;d.gap_observations[tostring(item)]=nil
      if state.watch and state.watch.item_id==item then
        self:CrawlerEvidence("watch_finished",{item_id=item,reason="above_max_price"});state.watch=nil;d.watch=nil
      end
      state.next_at=GetTime()
      self:CrawlerDecision(item,{rows=#rows,considered_lots=0,scope="price_cap_prefilter",level_count=0,top={},raw_top={},
        unknown_owner_rows=0,owned_rows=0,max_gap=0,lowest=lowest,analysis_skipped=true},nil,"above_max_price",audit,profileStarted)
      return
    end
  end
  local book={item_id=item,rows=rows,key=C:Clone(key),commodity=commodity,at=C:Now(),audit=C:Clone(audit)}
  book.market=self:CrawlerSalePrice(book)
  if book.market and self.db.metrics then self.db.metrics.prices=self.db.metrics.prices or {};self.db.metrics.prices[tostring(item)]={price=book.market,at=book.at} end
  state.books=state.books or {};state.books[item]=book
  local finding,assessment=self:CrawlerAssess(rows)
  local depthOK,depthReason,depth
  if finding then
    depthOK,depthReason,depth=self:CrawlerDepth(item,book)
    assessment.depth_price1=depth.price1;assessment.depth_price2=depth.price2
    assessment.q1=depth.q1;assessment.q2=depth.q2;assessment.depth_allowed=depthOK
    if not depthOK and audit.result_after_call then self:CrawlerInvalidateOpportunity(item,depthReason) end
  end
  self:CrawlerObserveGap(item,book.key,commodity,rows,finding,assessment,audit)
  if finding then
    finding.item_id=item;finding.at=book.at;finding.key=book.key;finding.commodity=commodity
    finding.rows=rows;finding.audit=book.audit;finding.quantity=0;finding.owners={}
    finding.crawler_trace={session=state.diagnostic.id,decision_id=state.diagnostic.sequence+1,
      search_at=audit.search_started,result_at=audit.result_monotonic or GetTime()}
    for _,row in ipairs(rows) do if row.ownership_known and not row.owned and row.unit_price==depth.price1 and row.unit_price<=finding.ceiling then
      finding.quantity=finding.quantity+(row.available_quantity or row.quantity or 0)
      if row.owners_signature and row.owners_signature~="" then finding.owners[row.owners_signature]=true end
    end end
    if self:CrawlerJorka() then finding.quantity=math.max(0,finding.quantity-1) end
    state.results[item]=finding
  else
    state.results[item]=nil
    if audit.result_after_call then self:CrawlerInvalidateOpportunity(item,"no_gap") end
  end
  local reason,detail
  if not finding then
    reason=assessment.rows==0 and "empty_book" or assessment.unknown_owner_rows>0 and "ownership_unknown" or
      assessment.level_count==0 and "no_foreign_lots" or assessment.level_count<2 and "insufficient_levels" or "no_gap"
  elseif not depthOK then reason=depthReason
  elseif self:CrawlerJorka() and depth.q1<=1 then reason="jorka_reserve"
  elseif not d.auto_buy then reason="monitor_only"
  elseif not self:CrawlerCanMonitor() then reason="operation_busy";detail=self:CrawlerWaitReason()
  elseif not self:Active() then reason=self:WorkerStatus() and "worker_not_ready" or "trading_inactive";detail=self:WorkerStatus() or self:Status()
  else
    local prepared;prepared,reason,detail=self:CrawlerPrepare(finding)
    if prepared then reason="queued" end
  end
  self:CrawlerDecision(item,assessment,finding,reason or "not_prepared",audit,profileStarted,detail)
  if reason=="queued" then return end
  if d.auto_buy and self:CrawlerCanMonitor() and self:Active() and position and (position.remaining or 0)>0 and GetTime()>=(position.hot_until or 0) then self:CrawlerPrepareSale(position,book) end
end
function T:CrawlerRule(id)
  local r=self.crawler and self.crawler.rules[id]
  local p=C.db.pending
  if not r and self.crawler and p and p.crawler and p.rule_id==id then
    -- Reload retains an unknown financial operation, never a live search book.
    r={definition={id=id,item_id=p.item_id,market=C.db.current_market,mode="limit",unit_limit_copper=p.limit},
      stock=0,goal=p.quantity,bought=0,spent=0,own_bought=0,own_spent=0,enabled=false,at=0,ceiling=p.limit}
    self.crawler.rules[id]=r
  end
  if not r then return end
  local item=r.definition.item_id;local limit=self.db.crawler.limits[tostring(item)]
  local enabled=r.valid~=false and self:CrawlerRunning() and self.db.crawler.auto_buy and limit and not self.db.crawler.review_required and r.list_revision==self.db.crawler.list_revision and C:Now()-r.at<=2
  r.enabled=not not enabled
  r.definition.unit_limit_copper=math.min(r.ceiling,limit and limit.price or 0)
  return r
end
function T:CrawlerPrepare(f)
  local d=self.db.crawler;local configured=d.limits[tostring(f.item_id)]
  if not configured then return false,"not_in_list" end
  if not f.audit or not f.audit.result_after_call then return false,"unverified_result" end
  if C:Now()-f.at>2 then return false,"stale_result" end
  local book=self.crawler.books[f.item_id]
  if not book or not book.audit or not book.audit.result_after_call then return false,"unverified_result" end
  local allowed,reason,depth=self:CrawlerDepth(f.item_id,book)
  if not allowed then return false,reason end
  local reserve=self:CrawlerJorka() and 1 or 0
  local available=math.max(0,depth.q1-reserve)
  if available==0 then return false,"jorka_reserve" end
  local limit=math.min(configured.price,f.ceiling,depth.price1);local quantity,cost,maxPrice=0,0,0;local selected
  local rows=C:Clone(f.rows);table.sort(rows,function(a,b) return a.unit_price<b.unit_price end)
  local blocked="above_max_price"
  for _,row in ipairs(rows) do
    if row.item_id~=f.item_id or not row.item_key or row.item_key.itemID~=f.item_id then return false,"item_identity_mismatch" end
    if row.unit_price<=limit then
      -- A commodity API buys the cheapest prefix; it cannot skip uncertain owners.
      if f.commodity and not row.ownership_known then return false,"ownership_unknown" end
      if f.commodity and (row.owned or (row.owner_quantity or 0)>0) then return false,"own_lot_in_prefix" end
      blocked=not row.ownership_known and "ownership_unknown" or row.owned and "own_lots" or row.unit_price>GetMoney() and "not_enough_gold" or not f.commodity and not row.auction_id and "missing_auction_id" or "no_quantity"
      if row.ownership_known and not row.owned then
        if f.commodity then
          local n=math.min(row.available_quantity or row.quantity or 0,d.max_units-quantity,available-quantity,math.floor(math.max(0,GetMoney()-cost)/row.unit_price))
          if n>0 then quantity=quantity+n;cost=cost+n*row.unit_price;maxPrice=row.unit_price;selected=row end
          if quantity>=d.max_units or n<(row.available_quantity or row.quantity or 0) then break end
        elseif row.auction_id and row.unit_price<=GetMoney() then
          selected=row;quantity=1;cost=row.unit_price;maxPrice=row.unit_price;break
        end
      end
    end
  end
  if not selected or quantity==0 then return false,blocked end
  local id="crawler_"..f.item_id
  self.crawler.rules[id]={definition={id=id,item_id=f.item_id,market=C.db.current_market,mode="limit",unit_limit_copper=limit},
    stock=0,goal=quantity,bought=0,spent=0,own_bought=0,own_spent=0,enabled=true,at=f.at,ceiling=limit,gap_ceiling=f.ceiling,list_revision=d.list_revision}
  local resaleReference
  for _,price in ipairs(f.levels or {}) do if price>f.ceiling then resaleReference=price;break end end
  local lot={resale_reference=resaleReference,reference_at=f.at,reference_source="gap",identity=id..":"..tostring(selected.auction_id or self.db.request),rule_id=id,item_id=f.item_id,key=C:Clone(selected.item_key or f.key),
    commodity=f.commodity,auction_id=selected.auction_id,quantity=quantity,cost=cost,unit_price=maxPrice,limit=limit,at=f.at,crawler=true,crawler_jorka=self:CrawlerJorka(),crawler_list_revision=d.list_revision,crawler_trace=C:Clone(f.crawler_trace)}
  self:Queue({kind="buy",crawler=true,rule_id=id,lot=lot,label="Краулер: "..C.Items:Name(f.item_id).." × "..quantity})
  return true
end
function T:CrawlerAuthorize(lot,ruleID)
  local d=self.db and self.db.crawler
  local item=lot and lot.item_id
  local entry=d and item and d.limits[tostring(item)]
  local r=self.crawler and self.crawler.rules[ruleID]
  if not d or d.review_required or not d.auto_buy or not self:CrawlerRunning() or not entry or not r or r.valid==false
    or ruleID~="crawler_"..tostring(item) or r.definition.item_id~=item
    or not lot.key or lot.key.itemID~=item then return false,"CRAWLER_ITEM_NOT_ALLOWED" end
  if lot.crawler_list_revision~=d.list_revision or r.list_revision~=d.list_revision then return false,"CRAWLER_LIST_CHANGED" end
  if not C:Integer(lot.unit_price) or not C:Integer(lot.quantity) or lot.quantity>d.max_units
    or lot.unit_price>math.min(entry.price,r.ceiling) then return false,"CRAWLER_PRICE_OR_QUANTITY_CHANGED" end
  if (lot.crawler_jorka==true)~=self:CrawlerJorka() then return false,"CRAWLER_SETTINGS_CHANGED" end
  local book=self.crawler.books[item]
  if not book or not book.audit or not book.audit.result_after_call then return false,"CRAWLER_DEPTH_UNVERIFIED" end
  local allowed,reason,depth=self:CrawlerDepth(item,book)
  if not allowed then return false,"CRAWLER_"..string.upper(reason) end
  if self:CrawlerJorka() and lot.quantity>math.max(0,depth.q1-1) then return false,"CRAWLER_JORKA_RESERVE" end
  if lot.unit_price~=depth.price1 or lot.quantity>depth.q1 or lot.cost>lot.quantity*depth.price1 then return false,"CRAWLER_FIRST_LEVEL_CHANGED" end
  return true
end
function T:CrawlerExecute(a)
  local trace=a.lot.crawler_trace
  self:CrawlerTiming("worker_ms",elapsedMS(a.published_at or a.created))
  self:CrawlerEvidence("buy_input",{item_id=a.lot.item_id,decision_id=trace and trace.decision_id,
    worker_ms=elapsedMS(a.published_at or a.created),ready_ms=a.ready_ms,result_to_input_ms=trace and elapsedMS(trace.result_at)})
  local allowed,reason=self:CrawlerAuthorize(a.lot,a.rule_id)
  if not allowed then self:CrawlerActionRejected(a,reason);self:Record("crawler_buy_blocked",{item_id=a.lot and a.lot.item_id,reason=reason});return false,reason end
  local r=self:CrawlerRule(a.rule_id)
  if not r or not r.enabled or a.lot.unit_price>r.definition.unit_limit_copper or a.lot.quantity>self.db.crawler.max_units then self:CrawlerActionRejected(a,"conditions_changed");return false end
  a.lot.limit=r.definition.unit_limit_copper;S.alerts[a.rule_id]=a.lot
  a.lot.crawler_bag_before=self:CrawlerBagCount(a.lot.item_id)
  local ok,reason,code=S:Buy(a.rule_id,true)
  if not ok then S.alerts[a.rule_id]=nil;r.enabled=false;self:CrawlerActionRejected(a,"buy_rejected",code or reason) end
  return ok,reason
end
function T:CrawlerPurchaseFinished(p,state)
  self:CrawlerPurchaseStage(p,state,p.unknown_reason)
  local d=self.db.crawler
  if state=="bought" then
    self:CrawlerLog("bought",{item_id=p.item_id,quantity=p.quantity,cost=p.cost,resale_reference=p.resale_reference,attempt_id=p.attempt_id})
  elseif state=="api_error" or state=="not_bought" or state=="cancelled" then
    self:CrawlerLog("purchase_error",{item_id=p.item_id,reason=p.cancel_reason or state,attempt_id=p.attempt_id})
  end
  if state=="bought" then
    d.bought=d.bought+p.quantity;d.spent=d.spent+p.cost
    local id=tostring(p.item_id);local position=d.positions[id]
    if not position or (position.remaining or 0)==0 then
      position={item_id=p.item_id,remaining=0,inventory_base=p.crawler_bag_before or self:CrawlerBagCount(p.item_id),
        key=C:Clone(p.key),commodity=p.commodity,bought=0,posted=0};d.positions[id]=position
    end
    position.remaining=position.remaining+p.quantity;position.bought=position.bought+p.quantity
    local watch=self:CrawlerHotWindow()
    position.last_buy_at=C:Now();position.hot_until=watch and watch.item_id==p.item_id and watch.hot_until or GetTime();position.phase="hot";position.retry_at=nil
    position.buy_decision_sequence=self.crawler.diagnostic.sequence;position.buy_session=self.crawler.diagnostic.id
    position.last_buy_quantity=p.quantity
    self:Record("crawler_purchase",{item_id=p.item_id,quantity=p.quantity,remaining=position.remaining,resale_reference=p.resale_reference})
  end
  local r=self.crawler.rules[p.rule_id];if r then r.at=0;r.enabled=false end
  self.crawler.results[p.item_id]=nil;self.crawler.next_at=GetTime()
end
function T:CrawlerResolve(name)
  local id=tonumber(name) or tonumber(name:match("item:(%d+)"))
  if C:Integer(id) then return id end
  local needle=S:NameSortKey(name);local state=self.crawler
  if state.limit_names_source~=self.db.crawler.limits then
    state.limit_names_source=self.db.crawler.limits;state.limit_names={}
    for item,row in pairs(self.db.crawler.limits) do if type(row.name)=="string" then
      local key=S:NameSortKey(row.name);local old=state.limit_names[key]
      state.limit_names[key]=old==nil and tonumber(item) or old==tonumber(item) and old or false
    end end
  end
  if C:Integer(state.limit_names[needle]) then return state.limit_names[needle] end
  local index,ready=self:CrawlerNames();local found=index[needle]
  if C:Integer(found) and ready then return found end
  if found==false then return nil end
  if ready then
    local get=C_Item and C_Item.GetItemInfo or GetItemInfo
    if get then local _,link=get(name);return link and tonumber(link:match("item:(%d+)")) end
  end
end
function T:CrawlerImport(text)
  self.crawler.limit_names_source=nil
  if #text>200000 then return false,"Список слишком большой" end
  text=text:gsub("^\239\187\191", ""):gsub("\r\n","\n"):gsub("\r","\n")
  local limits,unresolved,seen={},{},{};local count,lineNumber=0,0
  for line in (text.."\n"):gmatch("([^\n]*)\n") do
    lineNumber=lineNumber+1;line=trim(line)
    if line~="" and line:sub(1,1)~="#" then
      local name,raw=line:match("^(.-);%s*([%d%.,]+)%s*$")
      local gold=raw and tonumber((raw:gsub(",",".")));local price=gold and math.floor(gold*10000+.5)
      name=name and trim(name)
      if not name or name=="" or #name>200 then return false,"Строка "..lineNumber..": нужен предмет;макс. цена" end
      if not price or price<1 or price>MAX_PRICE then return false,"Строка "..lineNumber..": неверная максимальная цена: "..line end
      local nameKey=S:NameSortKey(name);local item=self:CrawlerResolve(name)
      if seen[nameKey] or item and limits[tostring(item)] then return false,"Строка "..lineNumber..": повтор предмета: "..name end
      seen[nameKey]=true
      local row={name=name,price=price,line=lineNumber}
      if item then limits[tostring(item)]=row else unresolved[nameKey]=row end
      count=count+1
    end
  end
  if count==0 then return false,"Добавьте хотя бы один предмет" end
  self:CrawlerDropAction("CRAWLER_LIMITS_CHANGED")
  if self.search and self.search.crawler_lookup then self.search=nil end
  self.db.crawler.gap_observations={}
  self.db.crawler.limits=limits;self.db.crawler.unresolved=unresolved;self.db.crawler.resolve_paused=false
  self.db.crawler.import_version=2;self.db.crawler.list_revision=self.db.crawler.list_revision+1;self.db.crawler.review_required=false
  self.db.crawler.structure_revision=self.db.crawler.structure_revision+1
  self.crawler.results={}
  S.manualHold=nil;S.manualHoldSource=nil;S.foreignTab=false
  local pending=0;for _ in pairs(unresolved) do pending=pending+1 end
  local ids={};for id in pairs(limits) do ids[#ids+1]=tonumber(id) end;table.sort(ids)
  self:Record("crawler_import",{count=count,pending=pending,list_revision=self.db.crawler.list_revision,item_ids=ids})
  return true,"Сохранено: "..count..(pending>0 and " · уточняю названия: "..pending or "")
end
function T:CrawlerLookupFailed(q,reason)
  local row=self.db.crawler.unresolved[q.name_key]
  if row~=q.entry then return end
  row.status=reason;row.retry_at=GetTime()+60
end
function T:CrawlerResolveTick()
  if self:CrawlerHotWindow() then return false end
  if self.db.crawler.resolve_paused or not next(self.db.crawler.unresolved) then return false end
  local _,ready=self:CrawlerNames();if not ready then return false end
  local selected,key;local budget=32
  for nameKey,row in pairs(self.db.crawler.unresolved) do
    local item
    if row.local_generation~=self.crawler.name_revision and budget>0 then
      row.local_generation=self.crawler.name_revision;item=self:CrawlerResolve(row.name);budget=budget-1
    end
    if item and not self.db.crawler.limits[tostring(item)] then
      self.db.crawler.limits[tostring(item)]={name=row.name,price=row.price};self.db.crawler.unresolved[nameKey]=nil
      self.db.crawler.structure_revision=self.db.crawler.structure_revision+1
    elseif row.local_generation==self.crawler.name_revision and GetTime()>=(row.retry_at or 0)
      and (not selected or (row.line or 0)<(selected.line or 0)) then selected=row;key=nameKey end
  end
  if not selected or not self:CrawlerCanMonitor(true) or GetTime()<self.crawler.next_at then return false end
  if self.lastSearchSource=="crawler_lookup" and (self:CrawlerRunning() and #self:CrawlerTargets()>0 or self:Active() and self:SearchDue()) then return false end
  if not C_AuctionHouse.SendBrowseQuery or not C_AuctionHouse.GetBrowseResults then
    selected.status="Поиск имён недоступен в клиенте";selected.retry_at=GetTime()+60;return false
  end
  local strategy={crawler=true,fast=true}
  if not S:CanSend(true,strategy) then return false end
  local q={kind="crawler_lookup",strategy=strategy,crawler_lookup=true,name_key=key,entry=selected,started=GetTime(),pages=0,in_call=true}
  self.search=q;self.lastSearchSource="crawler_lookup";S.lastSend=GetTime();self.crawler.next_at=GetTime()+math.max(.65,S.interval)
  selected.status="Уточняю название на аукционе…";selected.retry_at=GetTime()+30
  local ok,_,ticket=C.Adapter:Call("SendBrowseQuery",{searchString=selected.name,sorts={},filters={},itemClassFilters={}})
  q.in_call=false;q.ticket=ticket
  if not ok then self:CrawlerLookupFailed(q,"Аукцион занят; повторю автоматически");self.search=nil end
  return true
end
function T:CrawlerLookupEvent(event)
  local q=self.search
  if not q or not q.crawler_lookup then return false end
  if event=="AUCTION_HOUSE_BROWSE_FAILURE" then
    self:CrawlerLookupFailed(q,"Предмет пока не найден; повторю автоматически");self.search=nil;return true
  end
  if event~="AUCTION_HOUSE_BROWSE_RESULTS_UPDATED" and event~="AUCTION_HOUSE_BROWSE_RESULTS_ADDED" then return false end
  if q.in_call then return true end
  if C_AuctionHouse.HasFullBrowseResults and not C_AuctionHouse.HasFullBrowseResults() then
    if q.pages>=10 then self:CrawlerLookupFailed(q,"Неполный поиск; повторю автоматически");self.search=nil
    else q.more="RequestMoreBrowseResults" end
    return true
  end
  self.search=nil
  if self.db.crawler.unresolved[q.name_key]~=q.entry then return true end
  local candidates,loading,choices,seenChoices={},{},{},{}
  local needle=S:NameSortKey(q.entry.name)
  for _,result in ipairs(C_AuctionHouse.GetBrowseResults() or {}) do
    local key=result.itemKey;local item=key and key.itemID
    if C:Integer(item) then
      local info=C_AuctionHouse.GetItemKeyInfo(key)
      local cached=C.Items:Read(item)
      local name=info and info.itemName
      if not name or name=="" then name=cached and cached.name or result.name end
      if name=="" then name=nil end
      if not seenChoices[item] then choices[#choices+1]={item_id=item,name=name};seenChoices[item]=true end
      if name and S:NameSortKey(name)==needle then candidates[item]=true
      elseif not name then loading[item]=true end
    end
  end
  local function finish()
    if T.db.crawler.unresolved[q.name_key]~=q.entry then return end
    local item,count=nil,0;for id in pairs(candidates) do item=id;count=count+1 end
    if count==1 and not T.db.crawler.limits[tostring(item)] then
      T.db.crawler.limits[tostring(item)]={name=q.entry.name,price=q.entry.price};T.db.crawler.unresolved[q.name_key]=nil
      T.db.crawler.structure_revision=T.db.crawler.structure_revision+1
      T:Record("crawler_name_resolved",{item_id=item,name=q.entry.name})
    else
      q.entry.choices=choices
      T:CrawlerLookupFailed(q,count>1 and "Найдено несколько разных предметов с этим названием" or count==1 and "Этот предмет уже есть в списке под другим именем" or "Пока нет точного совпадения на аукционе; повторю автоматически")
    end
  end
  local pending=0;for _ in pairs(loading) do pending=pending+1 end
  if pending==0 then finish() else
    q.entry.status="Загружаю данные найденного предмета…"
    local scope=self.scope
    for item in pairs(loading) do C.Items:Load(item,function(info)
      if T.scope~=scope or T.db.crawler.unresolved[q.name_key]~=q.entry then return end
      if info and S:NameSortKey(info.name)==needle then candidates[item]=true end
      pending=pending-1;if pending==0 then finish() end
    end) end
  end
  return true
end
function T:CrawlerChooseItem(entry,item)
  local key=S:NameSortKey(entry.name)
  if self.db.crawler.unresolved[key]~=entry then return false,"Список уже изменён" end
  local offered,label=false,nil
  for _,choice in ipairs(entry.choices or {}) do if choice.item_id==item then offered=true;label=choice.name end end
  if not offered then return false,"Дождитесь результатов поиска" end
  if self.db.crawler.limits[tostring(item)] then return false,"Этот предмет уже есть в списке" end
  self.db.crawler.limits[tostring(item)]={name=label or C.Items:Name(item),imported_name=entry.name,price=entry.price,explicit_id=true};self.db.crawler.unresolved[key]=nil
  self.db.crawler.structure_revision=self.db.crawler.structure_revision+1
  self:Record("crawler_name_selected",{name=entry.name,item_id=item});return true
end
function T:CrawlerExport()
  if self.db.crawler.review_required then
    local lines={"# Старый демонстрационный список заблокирован. Вставьте свой список."}
    for _,row in pairs(self.db.crawler.limits) do lines[#lines+1]="# "..row.name..";"..string.format("%.4f",row.price/10000) end
    return table.concat(lines,"\n")
  end
  local lines={"# Название или ID;максимальная цена за штуку в золоте"};local ids={}
  for id in pairs(self.db.crawler.limits) do ids[#ids+1]=id end
  table.sort(ids,function(a,b) return tonumber(a)<tonumber(b) end)
  for _,id in ipairs(ids) do local row=self.db.crawler.limits[id]
    -- Preserve readable names; an explicit disambiguation retains its chosen ID.
    lines[#lines+1]="# "..row.name
    local name=row.explicit_id and id or row.name
    lines[#lines+1]=name..";"..string.format("%.4f",row.price/10000)
  end
  local pending={};for _,row in pairs(self.db.crawler.unresolved) do pending[#pending+1]=row end
  table.sort(pending,function(a,b) return S:NameSortKey(a.name)<S:NameSortKey(b.name) end)
  for _,row in ipairs(pending) do lines[#lines+1]=row.name..";"..string.format("%.4f",row.price/10000) end
  return table.concat(lines,"\n")
end


-- Inventory and sale operations use the same single financial-operation slot as buys.
function T:CrawlerBagCount(item)
  local count=0
  if not C_Container or not C_Container.GetContainerNumSlots or not C_Container.GetContainerItemInfo then return count end
  for bag=0,(NUM_BAG_SLOTS or 4)+1 do
    for slot=1,(C_Container.GetContainerNumSlots(bag) or 0) do
      local info=C_Container.GetContainerItemInfo(bag,slot)
      if info and info.itemID==item and not info.isLocked and not info.isBound then count=count+(info.stackCount or 1) end
    end
  end
  return count
end
function T:CrawlerSalePrice(book)
  local levels,depth={},{}
  for _,row in ipairs(book.rows) do
    if row.item_id~=book.item_id or not row.item_key or row.item_key.itemID~=book.item_id then return end
    local quantity=row.available_quantity or row.quantity or 0
    if row.ownership_known and not row.owned and C:Integer(row.unit_price) and quantity>0 then
      if not depth[row.unit_price] then depth[row.unit_price]=0;levels[#levels+1]=row.unit_price end
      depth[row.unit_price]=depth[row.unit_price]+quantity
    end
  end
  table.sort(levels);if #levels==0 then return end
  local lower=depth[levels[1]]
  for i=2,#levels do
    if levels[i-1]*100<=levels[i]*(100-self:CrawlerGap()) then
      local upper=0;for n=i,math.min(#levels,i+2) do upper=upper+depth[levels[n]] end
      -- A thin low cluster can be bait. An isolated expensive tail cannot define the market.
      if lower<=upper then return levels[i] else return levels[1] end
    end
    lower=lower+depth[levels[i]]
  end
  return levels[1]
end
function T:CrawlerSaleStock(position)
  local count=self:CrawlerBagCount(position.item_id)
  local available=math.min(position.remaining or 0,math.max(0,count-(position.inventory_base or 0)))
  local location,stack=self:Bag(position.item_id)
  if not location or available<=0 then return end
  if C_AuctionHouse.GetItemKeyFromItem then
    local key=C_AuctionHouse.GetItemKeyFromItem(location)
    if not key or key.itemID~=position.item_id or not position.commodity and not C.Adapter:KeyEqual(key,position.key) then return end
  end
  if not position.commodity then available=math.min(available,stack or 1,1) end
  if C_AuctionHouse.GetAvailablePostCount then available=math.min(available,C_AuctionHouse.GetAvailablePostCount(location) or 0) end
  return location,available
end
function T:CrawlerPrepareSale(position,book)
  if not self:CrawlerResaleEnabled() then return false end
  if C.db.pending or self.action or not self.db.crawler.auto_buy or not self:Active() then return false end
  if (position.remaining or 0)<=0 or GetTime()<(position.hot_until or 0) or GetTime()<(position.retry_at or 0) then return false end
  if not book.audit or not book.audit.result_after_call or C:Now()-book.at>2 then return false end
  local price=self:CrawlerSalePrice(book)
  if not price then position.phase="wait_market";position.retry_at=GetTime()+1;return false end
  local location,quantity=self:CrawlerSaleStock(position)
  if not location or quantity<=0 then
    position.phase="wait_stock";position.retry_at=GetTime()+1
    return false
  end
  if C_AuctionHouse.IsSellItemValid and not C_AuctionHouse.IsSellItemValid(location,false) then position.phase="not_auctionable";position.retry_at=GetTime()+5;return false end
  local kind=C_AuctionHouse.GetItemCommodityStatus and C_AuctionHouse.GetItemCommodityStatus(location)
  if not Enum.ItemCommodityStatus or kind==nil then position.phase="wait_item";position.retry_at=GetTime()+1;return false end
  local commodity=kind==Enum.ItemCommodityStatus.Commodity
  if commodity~=position.commodity then position.phase="wait_item";position.retry_at=GetTime()+1;return false end
  local synthetic={kind="crawler",item_id=position.item_id}
  local deposit=self:PostDeposit(synthetic,commodity,location,quantity)
  if not deposit then position.phase="wait_deposit";position.retry_at=GetTime()+1;return false end
  position.phase="ready_sale";position.sale_price=price
  return self:Queue({kind="crawler_post",crawler=true,item_id=position.item_id,quantity=quantity,price=price,
    commodity=commodity,location=location,position=position,book_at=book.at,label="Краулер · продажа: "..C.Items:Name(position.item_id).." × "..quantity})
end
function T:CrawlerPost(a)
  if not self:CrawlerResaleEnabled() then return false,"CRAWLER_RESALE_DISABLED" end
  local d=self.db.crawler;local position=d.positions[tostring(a.item_id)]
  local book=self.crawler.books and self.crawler.books[a.item_id]
  if not d.auto_buy or not self:CrawlerRunning() or not self:Active() or position~=a.position or C.db.pending
    or self.search or S.current or not C.Adapter:Ready("sniper") then return false end
  if not book or C:Now()-book.at>2 or GetTime()<(position.hot_until or 0) or self:CrawlerSalePrice(book)~=a.price then return false end
  local location,available=self:CrawlerSaleStock(position)
  if not location or a.quantity>available or a.quantity>position.remaining then return false end
  if C_AuctionHouse.IsSellItemValid and not C_AuctionHouse.IsSellItemValid(location,false) then return false end
  local synthetic={kind="crawler",item_id=a.item_id};local deposit=self:PostDeposit(synthetic,a.commodity,location,a.quantity)
  if not deposit then return false end
  local p={trading=true,crawler_sale=true,stage="posting",item_id=a.item_id,quantity=a.quantity,price=a.price,
    commodity=a.commodity,deposit=deposit,location=location,sent=GetTime(),context=a.context}
  C.db.pending=p;position.phase="posting"
  local ok,warning
  if a.commodity then ok,warning=C.Adapter:Call("PostCommodity",location,1,a.quantity,a.price)
  else ok,warning=C.Adapter:Call("PostItem",location,1,a.quantity,nil,a.price) end
  if not ok then self:Unknown("Нет подтверждения выставления краулера");return false end
  if warning==true then p.stage="post_warning" end
  return true
end
function T:CrawlerCancelWarning(p,reason)
  if p~=C.db.pending or not p.crawler_sale or p.stage~="post_warning" then return false end
  if C_AuctionHouse.CancelSell and C.Adapter:Call("CancelSell") then
    C.db.pending=nil;self.action=nil
    local position=self.db.crawler.positions[tostring(p.item_id)]
    if position then position.phase="sell";position.retry_at=GetTime()+.1 end
    self:Record("crawler_post_cancelled",{item_id=p.item_id,reason=reason});return true
  end
  self:Unknown("Выставление краулера не подтверждено; требуется уточнить результат")
  return false
end
function T:CrawlerConfirmPost()
  local p=C.db.pending
  if not self:CrawlerResaleEnabled() then
    if p then self:CrawlerCancelWarning(p,"CRAWLER_RESALE_DISABLED") end
    return false
  end
  if not p or not p.crawler_sale or p.stage~="post_warning" or not self:Active() or not self.db.crawler.auto_buy
    or not C.AuctionContext:Matches(p.context) or not C.Adapter:Ready("sniper") or GetTime()-p.sent>15 then return false end
  local book=self.crawler.books[p.item_id]
  if not book or C:Now()-book.at>2 or self:CrawlerSalePrice(book)~=p.price then
    self:CrawlerCancelWarning(p,"STALE_SALE_PRICE")
    return false
  end
  p.stage="posting"
  local ok
  if p.commodity then ok=C.Adapter:Call("ConfirmPostCommodity",p.location,1,p.quantity,p.price)
  else ok=C.Adapter:Call("ConfirmPostItem",p.location,1,p.quantity,nil,p.price) end
  if not ok then self:Unknown("Не подтверждено выставление краулера") end
  return ok
end
function T:CrawlerRecordPosted(p,id,manual)
  local d=self.db.crawler;local position=d.positions[tostring(p.item_id)]
  if not position then return false end
  position.remaining=math.max(0,position.remaining-p.quantity);position.posted=(position.posted or 0)+p.quantity
  position.phase=position.remaining>0 and "sell" or "listed";position.retry_at=position.remaining>0 and GetTime()+.1 or nil
  d.posted=d.posted+p.quantity
  local listing={item_id=p.item_id,remaining=p.quantity,original_quantity=p.quantity,price=p.price,
    created_at=C:Now(),bait=false,manual=manual==true}
  local key=id and tostring(id) or "manual:"..self.db.request
  d.listings[key]=listing
  self:MetricsPost({kind="crawler",item_id=p.item_id},p,listing)
  self:Record("crawler_posted",{item_id=p.item_id,auction_id=id,quantity=p.quantity,price=p.price,manually_confirmed=manual==true})
  C.db.pending=nil;self.action=nil;self.crawler.books[p.item_id]=nil
  self:InvalidateOwn("crawler_posted")
  if position.remaining>0 then self.crawler.followup=p.item_id end
  return true
end
function T:CrawlerPostCreated(id)
  local p=C.db.pending
  if not p or not p.crawler_sale or p.external_conflict or p.stage~="posting" then return end
  if not C:Integer(id) then self:Unknown("Игра не вернула AuctionID продажи краулера");return end
  return self:CrawlerRecordPosted(p,id)
end
function T:CrawlerReconcile(posted)
  local p=C.db.pending
  if not p or not p.crawler_sale or p.stage~="unknown" then return false end
  if posted then return self:CrawlerRecordPosted(p,nil,true) end
  local position=self.db.crawler.positions[tostring(p.item_id)]
  if position then position.phase="sell";position.retry_at=GetTime()+.1 end
  self:Record("crawler_post_reconciled",{item_id=p.item_id,posted=false});C.db.pending=nil;self.action=nil
  return true
end
function T:CrawlerOwnChanged(rows,foreverClient)
  for id,listing in pairs(self.db.crawler.listings) do
    local info=rows[id];local sold
    if info then
      local complete=Enum and Enum.AuctionStatus and info.status==Enum.AuctionStatus.Sold
      local remaining=complete and 0 or info.quantity
      if type(remaining)=="number" and remaining>=0 and remaining<listing.remaining then sold=listing.remaining-remaining;listing.remaining=remaining end
    elseif foreverClient and listing.removal_ready and not self:CancelWasRequested(id) then sold=listing.remaining;listing.remaining=0 end
    if sold and sold>0 then
      self.db.crawler.sold=self.db.crawler.sold+sold
      self:MetricsSold({kind="crawler",item_id=listing.item_id},listing,listing.original_quantity-listing.remaining,false)
      self:Record("crawler_sold",{item_id=listing.item_id,auction_id=id,quantity=sold})
      if listing.remaining==0 then self.db.crawler.listings[id]=nil end
    end
  end
end
function T:CrawlerAuctionRemoved(event,ref,confirmedReturn)
  local id=ref and tostring(ref);local listing=id and self.db.crawler.listings[id]
  if not listing then return false end
  if event=="AUCTION_CANCELED" and not confirmedReturn and not self:CancelWasRequested(id) then
    local scope=self.scope
    C_Timer.After(0,function()
      if T.scope~=scope or T.db.crawler.listings[id]~=listing then return end
      if T:CancelWasRequested(id) then T:CrawlerAuctionRemoved(event,id,true)
      else listing.removal_ready=true;T:InvalidateOwn("crawler_sale_removed") end
    end)
  else
    self:MetricsReturn({kind="crawler",item_id=listing.item_id},listing)
    self:Record("crawler_listing_returned",{item_id=listing.item_id,auction_id=id,quantity=listing.remaining})
    self.db.crawler.listings[id]=nil
  end
  return true
end

-- Bounded diagnostic search experiment; inactive unless a local one-shot request exists.
CennikCrawlerProbeRequest=nil
local _,C=...
local T=C.Trading
local transport={AUCTION_HOUSE_THROTTLED_MESSAGE_QUEUED="queued",AUCTION_HOUSE_THROTTLED_MESSAGE_SENT="sent",
  AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED="wire",AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED="dropped"}
function T:CrawlerProbeActive()
  if self.crawler and self.crawler.probe then return true end
  local request=CennikCrawlerProbeRequest
  return self.db and request and request.id and request.character==C:CharacterName() and request.realm==C:RealmName()
    and request.market==C.db.current_market and self.db.crawler.probe_consumed_id~=request.id or false
end
function T:CrawlerProbeStart(id)
  if not self.db or self.crawler.probe or C.db.pending or self:ManualBusy() or self.search or not C.Adapter:ReadyContext("trading") then return false end
  local targets=self:CrawlerTargets();if #targets<2 then return false end
  local previous={monitoring=self.db.crawler.monitoring,auto_buy=self.db.crawler.auto_buy}
  if not self:CrawlerSetMonitoring(true) then return false end
  if self.search then return false end
  self.crawler.watch=nil;self.db.crawler.watch=nil
  self.crawler.sample_running=false;self.crawler.sample_at=nil
  local report={id=id,addon=C.VERSION,started_at=C:Now(),state="running",previous=previous,phases={
    {mode="normal",duration=20,requests=0,responses=0,queued=0,sent=0,wire=0,dropped=0,early=0,latency_sum_ms=0},
    {mode="early",duration=30,requests=0,responses=0,queued=0,sent=0,wire=0,dropped=0,early=0,latency_sum_ms=0},
    {mode="normal",duration=20,requests=0,responses=0,queued=0,sent=0,wire=0,dropped=0,early=0,latency_sum_ms=0}}}
  self.db.crawler.speed_probe=report;self.db.crawler.probe_consumed_id=id
  self.crawler.probe={report=report,phase=1,cursor=0,targets=C:Clone(targets),started=GetTime()}
  self:CrawlerLog("mode",{reason="speed_probe_started",message="Тест скорости: покупки выключены, обычный → ранний → обычный поиск"})
  return true
end
function T:CrawlerProbeFinish(reason,restore)
  local p=self.crawler.probe;if not p then return end
  local row=p.report.phases[p.phase]
  if row.started and not row.elapsed_ms then row.elapsed_ms=math.floor((GetTime()-row.started)*1000+.5);row.rate=row.responses*60000/math.max(1,row.elapsed_ms) end
  local r=p.report;r.state=reason or "completed";r.finished_at=C:Now();r.elapsed_ms=math.floor((GetTime()-p.started)*1000+.5)
  if p.search and p.search.ticket then C.AHDiagnostics:Safe("Finish",p.search.ticket,"probe_stopped") end
  self.crawler.probe=nil;self.crawler.next_at=GetTime();self.crawler.books={};self.crawler.results={}
  if restore and not C.db.pending and not self:ManualBusy() then
    if r.previous.auto_buy then self:CrawlerSetAutoBuy(true)
    elseif not r.previous.monitoring then self:CrawlerStop() end
  end
  r.restored=restore and self.db.crawler.auto_buy==r.previous.auto_buy and self.db.crawler.monitoring==r.previous.monitoring or false
  self:CrawlerSample()
  self:CrawlerLog("mode",{reason="speed_probe_finished",message="Тест скорости завершён: "..r.state..". Результат сохранён; прежний режим "..(r.restored and "восстановлен" or "не восстановлен")})
end
function T:CrawlerProbeTick()
  local p=self.crawler.probe;if not p then return end
  local now=GetTime();local row=p.report.phases[p.phase]
  self:CrawlerWarmKeys()
  if not C.Adapter:Open() or self:ManualBusy() or GetCurrentKeyBoardFocus and GetCurrentKeyBoardFocus() then p.stop_reason=p.stop_reason or "manual_or_closed" end
  if now-p.started>95 then p.stop_reason=p.stop_reason or "total_timeout" end
  if p.search and now-p.search.started>5 then
    row.timeouts=(row.timeouts or 0)+1;p.stop_reason="search_timeout"
    if p.search.ticket then C.AHDiagnostics:Safe("Finish",p.search.ticket,"probe_timeout") end
    p.search=nil
  end
  if p.stop_reason then
    p.stopping_at=p.stopping_at or now
    if not p.search and C_AuctionHouse.IsThrottledMessageSystemReady() then self:CrawlerProbeFinish(p.stop_reason,true)
    elseif now-p.stopping_at>10 then self:CrawlerProbeFinish(p.stop_reason,false) end
    return
  end
  if p.search then return end
  if row.started and now-row.started>=row.duration then
    row.elapsed_ms=math.floor((now-row.started)*1000+.5);row.rate=row.responses*60000/math.max(1,row.elapsed_ms)
    -- Drain the previous search before beginning the next measurement phase.
    if not C_AuctionHouse.IsThrottledMessageSystemReady() then return end
    if p.phase==#p.report.phases then self:CrawlerProbeFinish("completed",true);return end
    p.phase=p.phase+1;row=p.report.phases[p.phase]
  end
  if not C.Adapter:ReadyContext("trading") or C.db.pending or C.Sniper.current or self.search or self.action then return end
  if Auctionator.AH.Queue and Auctionator.AH.Queue.queue and #Auctionator.AH.Queue.queue>0 then return end
  local ready=C_AuctionHouse.IsThrottledMessageSystemReady()
  if row.mode=="normal" and not ready then return end
  local selected
  for _=1,math.min(16,#p.targets) do
    p.cursor=p.cursor%#p.targets+1
    if self:CrawlerKeyReady(p.targets[p.cursor].item_id) then selected=p.targets[p.cursor];break end
  end
  if not selected then return end
  local key=C_AuctionHouse.MakeItemKey(selected.item_id);local info=C_AuctionHouse.GetItemKeyInfo(key)
  if not info then return end
  row.started=row.started or now
  local q={item_id=selected.item_id,key=key,commodity=info.isCommodity,started=now,in_call=true}
  p.search=q;row.requests=row.requests+1;if not ready then row.early=row.early+1 end
  local ok,_,ticket=C.Adapter:Call("SendSearchQuery",key,{{sortOrder=Enum.AuctionHouseSortOrder.Price,reverseSort=false}},true)
  q.in_call=false;q.ticket=ticket
  if ticket then ticket.row.probe_id=p.report.id;ticket.row.probe_phase=p.phase;ticket.row.probe_ready=ready end
  if not ok then row.api_errors=(row.api_errors or 0)+1;p.search=nil;p.stop_reason="api_error" end
end
function T:CrawlerProbeComplete()
  local p=self.crawler and self.crawler.probe;local q=p and p.search
  if not q or not q.result_at or not q.wire_at or q.result_at+.05<q.wire_at then return end
  local row=p.report.phases[p.phase]
  row.responses=row.responses+1;row.latency_sum_ms=row.latency_sum_ms+math.floor((GetTime()-q.started)*1000+.5)
  p.search=nil
end
function T:CrawlerProbeEvent(event,ref)
  local p=self.crawler and self.crawler.probe;if not p then return end
  local row=p.report.phases[p.phase];local q=p.search
  if transport[event] and q then
    local kind=transport[event];row[kind]=row[kind]+1
    if kind=="wire" then q.wire_at=GetTime();self:CrawlerProbeComplete() end
    if kind=="dropped" then p.stop_reason="message_dropped";p.search=nil end
    return
  end
  if not q or q.in_call then return end
  if event=="COMMODITY_SEARCH_RESULTS_UPDATED" and ref==q.item_id then
    if not C_AuctionHouse.HasFullCommoditySearchResults(ref) then row.partial=(row.partial or 0)+1;p.stop_reason="incomplete_results";p.search=nil;return end
  elseif event=="ITEM_SEARCH_RESULTS_UPDATED" and C.Adapter:KeyEqual(ref,q.key) then
    if not C_AuctionHouse.HasFullItemSearchResults(ref) then row.partial=(row.partial or 0)+1;p.stop_reason="incomplete_results";p.search=nil;return end
  else return end
  q.result_at=GetTime();row.result_events=(row.result_events or 0)+1
  if not q.wire_at then row.results_before_wire=(row.results_before_wire or 0)+1 end
  self:CrawlerProbeComplete()
end
local frame=C.Fonts:CreateFrame("Frame");local elapsed=0
for _,event in ipairs({"COMMODITY_SEARCH_RESULTS_UPDATED","ITEM_SEARCH_RESULTS_UPDATED","AUCTION_HOUSE_THROTTLED_MESSAGE_QUEUED",
  "AUCTION_HOUSE_THROTTLED_MESSAGE_SENT","AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED","AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED"}) do frame:RegisterEvent(event) end
frame:SetScript("OnEvent",function(_,event,ref) T:CrawlerProbeEvent(event,ref) end)
frame:SetScript("OnUpdate",function(_,dt)
  elapsed=elapsed+dt;if elapsed<.2 then return end;elapsed=0
  local request=CennikCrawlerProbeRequest
  if T.db and request and request.id and request.character==C:CharacterName() and request.realm==C:RealmName() and request.market==C.db.current_market and T.db.crawler.probe_consumed_id~=request.id and not T.crawler.probe then T:CrawlerProbeStart(request.id) end
end)
