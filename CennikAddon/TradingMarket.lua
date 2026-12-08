local _,C=...
local T=C.Trading
local function priceKey(row) return tostring(row.unit_price) .. ":" .. tostring(row.available_quantity or row.quantity) .. ":" .. tostring(row.auction_id or 0) .. ":" .. (row.owners_signature or "") end
T.saleDefaults={gap_percent=10,analysis_seconds=5,bait_wait_seconds=10,drop_wait_seconds=2}
function T:SaleInventoryCount(item)
  local get=C_Item and C_Item.GetItemCount or GetItemCount
  if get then return math.max(0,get(item,false,false) or 0) end
  local quantity=0
  if C_Container and C_Container.GetContainerNumSlots and C_Container.GetContainerItemInfo then
    for bag=0,5 do for slot=1,C_Container.GetContainerNumSlots(bag) do
      local info=C_Container.GetContainerItemInfo(bag,slot)
      if info and info.itemID==item then quantity=quantity+(info.stackCount or 0) end
    end end
  end
  return quantity
end
function T:SaleConfig(def)
  local out={}
  for key,default in pairs(self.saleDefaults) do
    local n=def.sell_options and def.sell_options[key]
    if n==nil then n=default end
    if type(n)~="number" or n~=n then return nil,"Проверьте настройки продажи" end
    out[key]=n
  end
  if out.gap_percent<1 or out.gap_percent>90 or out.analysis_seconds<0 or out.analysis_seconds>60
    or out.bait_wait_seconds<1 or out.bait_wait_seconds>300 or out.drop_wait_seconds<0 or out.drop_wait_seconds>30 then
    return nil,"Гэп: 1–90%; анализ: 0–60 с; приманка: 1–300 с; снижение: 0–30 с"
  end
  return out
end
-- One fresh check or one confirmed post per card; repeat until all targets sell.
function T:StartSaleQueue()
  if C.TradingFlow and C.TradingFlow:Running() then return false,"Сначала остановите производственный цикл" end
  if self:CrawlerRunning() then return false,"Сначала остановите краулер" end
  if C.db.pending then return false,"Дождитесь результата текущей операции" end
  if self.search or C.Sniper.current then return false,"Дождитесь завершения текущего поиска" end
  if self.FlushCardDrafts then local ok,why=self:FlushCardDrafts("sell");if not ok then return false,why end end
  local goals={}
  for _,row in ipairs(self:Goals()) do
    local s=self.db.strategies[row.id]
    if s and s.kind=="sell" and s.batch_selected then self:SalePrepareStart(s) end
    if s and s.kind=="sell" and s.batch_selected and not s.removed and s.market==C.db.current_market and self:SaleCycleSold(s)<s.total then
      for _,other in pairs(self.db.strategies) do
        if other.enabled and other.kind~="sell" and other.item_id==s.item_id then return false,"Остановите другую стратегию этого предмета" end
      end
      goals[#goals+1]=s
    end
  end
  if #goals==0 then return false,"Отметьте галочками невыполненные продажи" end
  if not self:Enable(true) then return false,self.message end
  self.db.sale_queue={running=true};self.action=nil;self.urgentSearch=nil;self.followupSearch=nil;self.followupResult=nil
  for _,s in pairs(self.db.strategies) do if s.kind=="sell" then s.enabled=false end end
  for _,s in ipairs(goals) do s.enabled=true;self:ResetSaleObservation(s,true) end
  self:SaleQueueTick();self:SaleRecord("sale_queue_started",{goals=#goals})
  return true
end
function T:SaleQueueActive(s)
  local q=self.db.sale_queue
  return q and q.running and s and s.kind=="sell" and q.current==s.id
end
function T:SaleFreshCheck(s,book)
  local q=self.db.sale_queue;local a=book and book.audit
  return self:SaleQueueActive(s) and q.checked and book and book==self.prices[s.item_id]
    and C:Now()-book.at<=2 and a and a.result_after_call==true and a.sale_visit==q.visit
    and book.api=="SendSearchQuery" and book.key and book.key.itemID==s.item_id
end
function T:SaleCheckResult(s,book,outcome)
  local q=self.db.sale_queue
  if not self:SaleQueueActive(s) then return end
  local row={strategy=s.id,item_id=s.item_id,visit=q.visit,request_id=book.audit and book.audit.request_id,
    price=s.sale_state and s.sale_state.selected_price,minimum=book.minimum,verified=self:SaleFreshCheck(s,book)==true,
    outcome=outcome,reason=s.wait_code,detail=s.wait_reason,elapsed_ms=book.audit and book.audit.elapsed_ms}
  s.sale_check=C:Clone(row);s.sale_check.at=C:Now();self:SaleRecord("sale_check",row)
end
function T:SaleQueueAdvance(s,reason)
  local q=self.db.sale_queue
  if q and q.running and s and s.kind=="sell" and q.current==s.id then q.advance=reason end
end
function T:SaleQueueTick()
  local q=self.db.sale_queue
  if not q or not q.running or not self.db.enabled or C.db.pending or self.action or self.search or C.Sniper.current then return end
  local current=q.current and self.db.strategies[q.current]
  if current and current.enabled and current.batch_selected and current.market==C.db.current_market and self:SaleCycleSold(current)<current.total and not q.advance then return end
  local selected;local first;local after=tonumber(q.current and q.current:match("_(%d+)$")) or 0
  for _,row in ipairs(self:Goals()) do
    local s=self.db.strategies[row.id]
    if s and s.kind=="sell" and s.enabled and s.batch_selected and not s.removed and s.market==C.db.current_market and self:SaleCycleSold(s)<s.total then
      first=first or s
      if (tonumber(s.id:match("_(%d+)$")) or 0)>after then selected=s;break end
    end
  end
  selected=selected or first
  local previous=q.current;local reason=q.advance
  if not selected then
    self.db.sale_queue={running=false}
    for _,s in pairs(self.db.strategies) do if s.kind=="sell" then s.enabled=false end end
    local any=next(self.db.auto_rules)~=nil
    for _,s in pairs(self.db.strategies) do if s.enabled then any=true end end
    if not any then self:Enable(false) end
    self:SaleRecord("sale_queue_finished",{});self:Notice("Очередь продаж завершена")
    return
  end
  q.current=selected.id;q.advance=nil;q.checked=nil;q.visit=(q.visit or 0)+1
  self:ApplySavedSettings(selected,true)
  if not selected.sale_state then self:ResetSaleObservation(selected) end
  selected.checked=nil
  self.prices[selected.item_id]=nil;self.urgentSearch=selected.id;self.nextSearch=GetTime()
  self:SaleRecord("sale_queue_enter",{strategy=selected.id,previous=previous,item_id=selected.item_id,reason=reason,visit=q.visit})
  self:Notice("Очередь продаж: "..C.Items:Name(selected.item_id).." · получаю свежую цену")
end
function T:SaleRecord(kind,fields)
  self:Record(kind,fields)
  self.db.sale_history=self.db.sale_history or {}
  local row=C:Clone(fields or {});row.kind=kind;row.at=C:Now()
  self.db.sale_history[#self.db.sale_history+1]=row
  if #self.db.sale_history>500 then table.remove(self.db.sale_history,1) end
end
function T:EnsureSaleCycle(s,start,force)
  local cycle=s.sale_cycle
  if not cycle or force or start and (cycle.total~=s.total or cycle.sold>=cycle.total) then
    s.sale_cycle_sequence=math.max(s.sale_cycle_sequence or 0,tonumber(cycle and cycle.id) or 0)+1
    cycle={id=s.sale_cycle_sequence,total=s.total,posted=0,sold=0,returned=0,active_quantity=0,missing_quantity=0,started_at=C:Now()}
    s.sale_cycle=cycle;s.sale_state=nil;s.last_price=nil;s.last_post=nil;s.needs_post=true
    self:SaleRecord("sale_cycle_started",{strategy=s.id,item_id=s.item_id,cycle=cycle.id,total=s.total,
      historical_posted=s.posted or 0,historical_sold=s.sold or 0})
  end
  return cycle
end
-- A changed target belongs to a new party; old listing IDs remain tracked
-- for historical receipts, never counted toward the new party's quota.
function T:SaleRebaseTarget(s)
  local old=s.sale_cycle
  if not old or old.total==s.total then return false end
  local recover=not s.enabled and s.wait_code=="SALE_COMPLETE"
  self:EnsureSaleCycle(s,true)
  s.wait_code=nil;s.wait_reason=nil
  if recover and self.db.sale_queue.running and s.batch_selected then s.enabled=true end
  self:SaleRecord("sale_target_rebased",{strategy=s.id,item_id=s.item_id,old_cycle=old.id,old_total=old.total,
    old_posted=old.posted,old_sold=old.sold,cycle=s.sale_cycle.id,total=s.total})
  return true
end
function T:SalePrepareStart(s)
  self:SaleRebaseTarget(s)
  if not s.sale_cycle then return end
  local stock=self:SaleInventoryCount(s.item_id)
  if s.sell_from_bags and stock>0 and (self:SaleCycleSold(s)>=s.total or self:Committed(s)>=s.total) then
    local old=s.sale_cycle;s.total=stock
    self:EnsureSaleCycle(s,true,true);s.wait_code=nil;s.wait_reason=nil
    self:SaleRecord("sale_bags_restarted",{strategy=s.id,item_id=s.item_id,old_cycle=old.id,old_total=old.total,
      old_posted=old.posted,old_sold=old.sold,cycle=s.sale_cycle.id,total=s.total})
  elseif stock>0 and self:Committed(s)>=s.total and self:SaleCycleSold(s)<s.total then
    -- An explicit Start may retry the unsold amount physically back in bags.
    -- A fresh owned response must first exclude still-active old listings.
    s.sale_restart_requested=math.min(stock,s.total-self:SaleCycleSold(s))
    if s.enabled and self.ownReady and self.ownedUpdated and GetTime()-self.ownedUpdated<=2 then self:SaleRetryMissing(s) end
  end
end
function T:SaleRetryMissing(s)
  local requested=s.sale_restart_requested
  if not requested or C.db.pending then return end
  if not s.enabled or self.db.sale_queue.running and not s.batch_selected then s.sale_restart_requested=nil;return end
  local old=s.sale_cycle
  if not old or (old.active_quantity or 0)>0 or (old.missing_quantity or 0)==0 then s.sale_restart_requested=nil;return end
  local quantity=math.min(requested,self:SaleInventoryCount(s.item_id),math.max(0,s.total-old.sold))
  s.sale_restart_requested=nil
  if quantity<=0 then return end
  s.total=quantity;self:EnsureSaleCycle(s,true,true);self:ResetSaleObservation(s)
  s.wait_code=nil;s.wait_reason=nil;self.prices[s.item_id]=nil
  if self.action and self.action.strategy_id==s.id then self.action=nil end
  self:SaleRecord("sale_missing_restarted",{strategy=s.id,item_id=s.item_id,old_cycle=old.id,old_total=old.total,
    old_posted=old.posted,old_sold=old.sold,old_missing=old.missing_quantity,cycle=s.sale_cycle.id,total=s.total})
end
function T:SaleCycleSold(s) return s.sale_cycle and s.sale_cycle.sold or 0 end
function T:SaleListingInCycle(s,listing)
  return s.sale_cycle and listing.sale_cycle_id==s.sale_cycle.id
end
function T:SaleFrontQuantity(s)
  local state=s.sale_state;local quantity=0
  for _,listing in pairs(s.listings) do
    if not listing.returned and listing.sale_front_id==state.front_id then quantity=quantity+(listing.remaining or 0) end
  end
  return quantity
end
function T:SaleQueuePortion(s,reason)
  local state=s.sale_state
  s.sale_front_sequence=(s.sale_front_sequence or 0)+1
  state.front_id=s.sale_front_sequence;state.front_target=math.min(s.portion,math.max(0,s.total-self:Committed(s)))
  state.batch_quantity=state.front_target;state.refill_quantity=0;state.reason=reason;s.needs_post=true
  if self.action and self.action.kind=="post" and self.action.strategy_id==s.id then self.action=nil end
  self:SaleRecord("sale_front_started",{strategy=s.id,cycle=s.sale_cycle.id,front=state.front_id,
    quantity=s.portion,price=state.selected_price,reason=reason})
end
function T:ResetSaleObservation(s,resume)
  self:EnsureSaleCycle(s)
  s.sell_options=self:SaleConfig(s) or C:Clone(self.saleDefaults)
  local state=s.sale_state or {batch_quantity=self:Committed(s)==0 and s.portion or 0,refill_quantity=0,reason="initial"}
  s.sale_state=state
  if not state.front_id then
    -- Migrate the current portion, not the old unbounded refill backlog. Missing
    -- owned rows retain their expected remainder until a result proves otherwise.
    s.sale_front_sequence=(s.sale_front_sequence or 0)+1
    state.front_id=s.sale_front_sequence;state.front_target=s.portion
    state.batch_quantity=0;state.refill_quantity=0
    local latest;local latestID
    for id,listing in pairs(s.listings) do
      if self:SaleListingInCycle(s,listing) and not listing.returned and (listing.remaining or 0)>0
        and listing.price==s.last_price and (not latest or (listing.created_at or 0)>(latest.created_at or 0)
          or listing.created_at==latest.created_at and (tonumber(id) or 0)>(tonumber(latestID) or 0)) then
        latest=listing;latestID=id
      end
    end
    if latest then
      latest.sale_front_id=state.front_id
      state.front_target=math.min(s.portion,latest.original_quantity or latest.remaining)
      state.refill_quantity=0 -- A partial fill is not a completed portion.
    elseif self:Committed(s)==self:SaleCycleSold(s) and self:Committed(s)<s.total then
      state.batch_quantity=s.portion;state.reason="resume"
    end
  end
  if self:SaleFrontQuantity(s)>0 and (state.batch_quantity or 0)==0 then state.refill_quantity=0 end
  -- Explicit Start can rearm a cancelled/expired front. Reload alone never
  -- creates another portion while existing listings are being reconciled.
  if resume and self:SaleFrontQuantity(s)==0 and math.max(state.batch_quantity or 0,state.refill_quantity or 0)==0
    and self:Committed(s)<s.total then self:SaleQueuePortion(s,"restart") end
  state.started=nil;state.samples={};state.sample_count=0;state.snapshot=nil;state.ready=false;state.selected_price=nil
  state.seen_auction_ids={};state.seen_auction_order={}
  state.phase="analysis";state.bait_wait=nil;state.observed_bait=nil;state.settle_until=nil;state.settle_price=nil;state.last_observed=nil;state.accepted_bait_price=nil
  s.max_active=0 -- Gradual selling has no simultaneous-listing cap.
end
function T:SaleLevels(book)
  -- Forever may expose several commodity auction IDs at one price. This proves
  -- these are separate lots rather than a replaceable representative of a bucket.
  local seen={};local item=book.key and book.key.itemID;local knownOwn={}
  for id in pairs(self.own or {}) do knownOwn[tostring(id)]=true end
  for _,strategy in pairs(self.db.strategies) do
    for id in pairs(strategy.listings or {}) do knownOwn[tostring(id)]=true end
  end
  self.saleIndividualCommodityIDs=self.saleIndividualCommodityIDs or {}
  for _,row in ipairs(book.rows) do if row.commodity and row.auction_id then
    local price=row.unit_price;local id=tostring(row.auction_id)
    if item and seen[price] and seen[price]~=id then self.saleIndividualCommodityIDs[item]=true end
    seen[price]=id
  end end
  local separate=item and self.saleIndividualCommodityIDs[item]
  local levels={}
  for _,row in ipairs(book.rows) do
    local quantity=row.available_quantity or row.quantity or 0
    if row.ownership_known and not row.owned and quantity>0 and not (row.auction_id and knownOwn[tostring(row.auction_id)]) then
      local price=row.unit_price
      local level=levels[price] or {price=price,quantity=0,individual={},auction_ids={},owners={},individual_complete=true}
      levels[price]=level;level.quantity=level.quantity+quantity
      -- Group IDs can change merely because the first auction in a bucket sold.
      -- Only individual item rows provide evidence of a new auction at equal depth.
      if row.auction_id then
        local id=tostring(row.auction_id);level.auction_ids[id]=true
        if separate and row.commodity or not row.commodity and (row.search_quantity or quantity)==1 then level.individual[id]=true
        else level.individual_complete=false end
      else level.individual_complete=false end
      for owner in (row.owners_signature or ""):gmatch("[^;]+") do level.owners[owner]=true end
    end
  end
  local sorted={};for _,level in pairs(levels) do sorted[#sorted+1]=level end
  table.sort(sorted,function(a,b) return a.price<b.price end)
  return sorted,levels
end
function T:SalePrice(s,book)
  local levels,map=self:SaleLevels(book)
  local top={};local first=1
  -- Compare adjacent levels only at the very front, never a far expensive tail.
  for i=1,math.min(3,#levels) do
    local level=levels[i];local previous=levels[i-1]
    top[i]={price=level.price,quantity=level.quantity}
    if previous then
      top[i].gap_percent=(level.price-previous.price)*100/level.price
      if previous.price*100<=level.price*(100-s.sell_options.gap_percent) then first=i end
    end
  end
  -- A persistent cheap level accepted after the configured observation window
  -- remains market evidence on later visits, including floor recovery checks.
  if top[1] and s.sale_state and s.sale_state.accepted_bait_price==top[1].price then first=1 end
  local skipped={}
  for i=1,first-1 do skipped[#skipped+1]={price=top[i].price,quantity=top[i].quantity,next_price=top[first].price} end
  return top[first] and top[first].price,map,top,skipped
end
function T:SaleDrop(s,price,previousPrice)
  local state=s.sale_state
  local old=previousPrice or state.selected_price or s.last_price
  state.phase="settling";state.settle_price=price;state.selected_price=price
  state.settle_until=GetTime()+s.sell_options.drop_wait_seconds
  self:SaleQueuePortion(s,"price_drop")
  if self.action and self.action.strategy_id==s.id and self.action.kind=="post" then self.action=nil end
  self:SaleRecord("sale_drop_wait",{strategy=s.id,item_id=s.item_id,previous_price=old,price=price,
    wait_ms=math.floor(s.sell_options.drop_wait_seconds*1000)})
  self:Wait(s,"SALE_SETTLING","Цена снизилась; жду "..s.sell_options.drop_wait_seconds.." с перед выставлением")
end
function T:SaleBegin(s,price,reason)
  local state=s.sale_state
  state.phase="watch";state.selected_price=price;state.bait_wait=nil
  s.wait_code=nil;s.wait_reason=nil
  if reason=="floor_recovered" then
    self:SaleRecord("sale_floor_recovered",{strategy=s.id,price=price,minimum=s.price})
  elseif s.last_price and price<s.last_price then
    self:SaleDrop(s,price,s.last_price)
  elseif self:Committed(s)==0 then
    self:SaleQueuePortion(s,reason or "initial")
  end
end
function T:SaleAssess(s,book,price,snapshot,top,skipped,reason)
  local state=s.sale_state
  if not price then self:Wait(s,"SALE_NO_PRICE","Жду рыночные предложения для выбора цены продажи");return end
  state.ready=true;state.snapshot=snapshot
  if #skipped>0 then
    local minimum=top[1].price
    local observed=state.observed_bait
    if not observed or observed.reference~=price then observed=nil end
    state.phase="bait_wait";state.selected_price=price
    local quantities={}
    for _,level in ipairs(skipped) do quantities[level.price]=level.quantity end
    state.bait_wait={started=observed and observed.started or GetTime(),price=observed and observed.price or minimum,
      quantity=observed and observed.quantity or top[1].quantity,reference=price,
      quantities=observed and observed.quantities or quantities}
    state.observed_bait=nil
    self:SaleRecord("sale_bait_wait",{strategy=s.id,item_id=s.item_id,price=minimum,quantity=top[1].quantity,
      reference_price=price,skipped=skipped,top=top,wait_seconds=s.sell_options.bait_wait_seconds})
    self:Wait(s,"SALE_BAIT_WAIT","Жду исчезновения дешёвой приманки перед продажей")
  else self:SaleBegin(s,price,reason or "initial") end
end
function T:SaleObserve(s,book)
  if not s.sale_state then self:ResetSaleObservation(s) end
  local state=s.sale_state
  local price,snapshot,top,skipped=self:SalePrice(s,book)
  state.current_market_price=price
  local now=GetTime();state.last_observed=now
  -- A previously seen ID returning after a partial/manual/stale snapshot is not
  -- a new auction. Keep this memory separately from the last book's depth.
  state.seen_auction_ids=state.seen_auction_ids or {};state.seen_auction_order=state.seen_auction_order or {}
  local newIDs={}
  for _,level in pairs(snapshot) do for id in pairs(level.auction_ids) do
    if not state.seen_auction_ids[id] then
      newIDs[id]=true;state.seen_auction_ids[id]=true
      state.seen_auction_order[#state.seen_auction_order+1]=id
      if #state.seen_auction_order>4096 then state.seen_auction_ids[table.remove(state.seen_auction_order,1)]=nil end
    end
  end end
  state.started=state.started or GetTime()
  if not state.ready then
    state.sample_count=state.sample_count+1
    state.snapshot=snapshot
    if #skipped>0 then
      local observed=state.observed_bait
      if not observed or observed.reference~=price then
        local quantities={};for _,level in ipairs(skipped) do quantities[level.price]=level.quantity end
        state.observed_bait={started=now,price=top[1].price,quantity=top[1].quantity,reference=price,quantities=quantities}
      end
    else state.observed_bait=nil end
    if GetTime()-state.started<s.sell_options.analysis_seconds then
      self:Wait(s,"SALE_ANALYSIS","Анализ рынка: "..math.max(0,math.ceil(s.sell_options.analysis_seconds-(GetTime()-state.started))).." с")
      return
    end
    if not price then
      self:Wait(s,"SALE_NO_PRICE","Жду рыночные предложения для выбора цены продажи");return
    end
    self:SaleRecord("sale_market_ready",{strategy=s.id,item_id=s.item_id,price=price,samples=state.sample_count,
      analysis_ms=math.floor((now-state.started)*1000),gap_percent=s.sell_options.gap_percent,skipped=skipped,top=top})
    self:SaleAssess(s,book,price,snapshot,top,skipped)
    if state.phase~="bait_wait" then return end
  end
  local previous=state.snapshot or {};state.snapshot=snapshot
  local minimum=top[1] and top[1].price
  if state.floor_blocked and price and price>=s.price then
    state.floor_blocked=nil
    self:SaleAssess(s,book,price,snapshot,top,skipped,"floor_recovered")
    return
  end
  if state.phase=="bait_wait" then
    local wait=state.bait_wait
    local remaining=false;local growingPrice;local growingQuantity;local previousQuantity
    for baitPrice,quantity in pairs(wait.quantities) do
      local current=snapshot[baitPrice] and snapshot[baitPrice].quantity or 0
      if current>0 then remaining=true end
      if current>quantity then growingPrice=baitPrice;growingQuantity=current;previousQuantity=quantity end
    end
    if not remaining then
      self:SaleRecord("sale_bait_cleared",{strategy=s.id,item_id=s.item_id,price=wait.price,
        elapsed_ms=math.floor((now-wait.started)*1000)})
      state.bait_wait=nil
      if minimum then self:SaleAssess(s,book,price,snapshot,top,skipped)
      else self:SaleBegin(s,wait.reference,"bait_cleared") end
    elseif now-wait.started>=s.sell_options.bait_wait_seconds then
      if minimum then
        local moved=minimum<wait.price or growingPrice~=nil
        local reason=moved and "bait_market_move" or "bait_timeout"
        self:SaleRecord(moved and "sale_bait_market_move" or "sale_bait_timeout",{strategy=s.id,item_id=s.item_id,price=minimum,
          previous_price=wait.price,previous_quantity=previousQuantity or wait.quantity,quantity=growingQuantity,
          growing_price=growingPrice,
          reason=minimum<wait.price and "lower_price" or growingPrice and "growing_depth" or "persistent_level",
          elapsed_ms=math.floor((now-wait.started)*1000),top=top})
        state.accepted_bait_price=minimum;state.current_market_price=minimum
        local previousFront=state.front_id
        self:SaleBegin(s,minimum,reason)
        if state.phase~="settling" and state.front_id==previousFront then self:SaleQueuePortion(s,reason) end
      end
    end
    return
  end
  if self:SaleQueueActive(s) and #skipped>0 and minimum and state.selected_price and minimum<state.selected_price then
    self:SaleAssess(s,book,price,snapshot,top,skipped,"new_bait");return
  end
  if state.phase=="settling" then
    if minimum and minimum<state.settle_price then self:SaleDrop(s,minimum)
    elseif now>=state.settle_until then
      if not price then return end
      state.phase="watch";state.selected_price=snapshot[state.settle_price] and state.settle_price or price;state.settle_until=nil;state.settle_price=nil
      s.wait_code=nil;s.wait_reason=nil
      self:SaleRecord("sale_drop_ready",{strategy=s.id,item_id=s.item_id,price=state.selected_price,top=top})
    end
    return
  end
  if self:SaleQueueActive(s) and not price then
    self:Wait(s,"SALE_NO_PRICE","Жду подтверждённую рыночную цену; выставление пропущено");return
  end
  -- Active selling follows a new lower market only after the per-card delay.
  if minimum and state.selected_price and minimum<state.selected_price then self:SaleDrop(s,minimum);return end
  -- A disappearing/partially purchased foreign auction is not a new competitor.
  -- Only new individual auction IDs, growing depth, or newly visible owners count.
  if s.last_price and state.selected_price then
    for candidate,level in pairs(snapshot) do if candidate==state.selected_price then
      local old=previous[candidate]
      local added=not old or level.quantity>old.quantity
      local ids={};local evidence="depth"
      if level.individual_complete then
        added=false;evidence="new_auction_id"
        for id in pairs(level.individual) do if newIDs[id] then added=true;if #ids<8 then ids[#ids+1]=id end end end
      elseif old then
        if level.quantity>=old.quantity then
          for owner in pairs(level.owners) do if not old.owners[owner] then added=true;evidence="new_owner" end end
        end
      end
      if added then
        self:SaleQueuePortion(s,"competitor")
        s.needs_post=true
        self:SaleRecord("sale_competitor",{strategy=s.id,item_id=s.item_id,price=candidate,
          previous_quantity=old and old.quantity or 0,quantity=level.quantity,selected_price=state.selected_price,evidence=evidence,new_auction_ids=ids})
        break
      end
    end end
  end
end
function T:SaleSold(s,quantity,id,listing)
  if not self:SaleListingInCycle(s,listing) then
    self:SaleRecord("sale_prior_cycle_fill",{strategy=s.id,item_id=s.item_id,auction_id=id,quantity=quantity});return
  end
  s.sale_cycle.sold=s.sale_cycle.sold+quantity
  if not s.sale_state then self:ResetSaleObservation(s) end
  local state=s.sale_state
  if listing.sale_front_id~=state.front_id then
    self:SaleRecord("sale_fill",{strategy=s.id,item_id=s.item_id,auction_id=id,quantity=quantity,
      sold=s.sale_cycle.sold,cycle=s.sale_cycle.id,refill_quantity=state.refill_quantity or 0,refill=false,reason="older_front"})
    return
  end
  local remaining=self:SaleFrontQuantity(s)
  local complete=remaining==0 and (state.batch_quantity or 0)==0
  -- Only the latest portion may replace itself, and only after its last unit
  -- sold. Older fronts never accumulate a catch-up queue.
  if complete then
    state.refill_quantity=math.min(state.front_target or s.portion,s.portion)
    state.batch_quantity=state.refill_quantity;state.reason="refill"
    s.needs_post=true;s.wait_code=nil;s.wait_reason=nil
    self.urgentSearch=s.id;self.nextSearch=GetTime()
  end
  self:SaleRecord("sale_fill",{strategy=s.id,item_id=s.item_id,auction_id=id,quantity=quantity,
    refill_quantity=state.refill_quantity,sold=s.sale_cycle.sold,cycle=s.sale_cycle.id,front=state.front_id,
    remaining=remaining,refill=complete,reason=complete and "portion_sold" or "partial_portion"})
end
function T:SalePlan(s,book)
  local state=s.sale_state
  local round=self:SaleQueueActive(s)
  if round and not self:SaleFreshCheck(s,book) then self:Wait(s,"SALE_FRESH_PRICE","Жду полный свежий ответ цены для этого захода");return end
  if not state or not state.ready then
    if round and s.wait_code~="SALE_NO_PRICE" then self:Wait(s,"SALE_ANALYSIS","Первичный анализ рынка ещё не завершён") end
    return
  end
  if round and not state.current_market_price then self:Wait(s,"SALE_NO_PRICE","Жду подтверждённую рыночную цену; выставление пропущено");return end
  if state.phase=="bait_wait" then
    self:Wait(s,"SALE_BAIT_WAIT","Жду исчезновения дешёвой приманки перед продажей");return
  end
  if state.phase=="settling" then
    self:Wait(s,"SALE_SETTLING",GetTime()<(state.settle_until or 0) and "Цена снизилась; наблюдаю новый уровень перед выставлением" or "Проверяю свежий рынок после ожидания")
    return
  end
  if self:Committed(s)>=s.total then
    if s.sale_cycle and s.sale_cycle.missing_quantity>0 then
      self:Wait(s,"SALE_OWNERSHIP_PENDING","Уточняю свои лоты: "..s.sale_cycle.missing_quantity.." шт. отсутствуют в списке; результат ещё не подтверждён")
    else self:Wait(s,"SALE_ALL_POSTED","Весь объём выставлен; жду продажи оставшихся лотов") end
    return
  end
  local due=math.max(state.batch_quantity or 0,state.refill_quantity or 0)
  if due<=0 then
    if round then self:Wait(s,"SALE_WAITING_COMPETITOR","Проверка завершена: жду выкупа порции, нового конкурента или подтверждённого изменения цены") end
    return
  end
  -- Both solo and circle preserve the sale triggers. A new visit alone
  -- never creates a portion or raises the selected batch price.
  local price=state.selected_price or s.last_price or self:SalePrice(s,book)
  if not price then self:Wait(s,"SALE_NO_PRICE","Жду цену рынка для продажи");return end
  if price<s.price then state.floor_blocked=true;self:Wait(s,"SALE_BELOW_MINIMUM","Рынок ниже минимума; слежу за восстановлением цены");return end
  local quantity=math.min(s.portion,due,s.total-self:Committed(s))
  if quantity<=0 then self:Wait(s,"SALE_ALL_POSTED","Весь объём выставлен; жду продажи оставшихся лотов");return end
  local action=self:PostPlan(s,quantity,price,false)
  if action then
    action.sale_reason=(state.batch_quantity or 0)>0 and (state.reason or "competitor") or "refill"
    action.sale_front_id=state.front_id
    if round then action.sale_visit=self.db.sale_queue.visit;action.sale_request_id=book.audit.request_id end
    s.wait_code=nil;s.wait_reason=nil
  end
  return action
end
function T:SalePosted(s,p)
  if not self:SaleListingInCycle(s,p) then
    self:SaleRecord("sale_prior_cycle_posted",{strategy=s.id,item_id=s.item_id,auction_id=p.auction_id,quantity=p.quantity});return
  end
  s.sale_cycle.posted=s.sale_cycle.posted+p.quantity
  if p.auction_id then s.sale_cycle.active_quantity=s.sale_cycle.active_quantity+p.quantity end
  local state=s.sale_state
  if not state then return end
  if p.sale_front_id==state.front_id then
    state.batch_quantity=math.max(0,(state.batch_quantity or 0)-p.quantity)
    state.refill_quantity=math.max(0,(state.refill_quantity or 0)-p.quantity)
    state.selected_price=p.price
  end
  s.needs_post=math.max(state.batch_quantity,state.refill_quantity)>0
  self:SaleRecord("sale_posted",{strategy=s.id,item_id=s.item_id,auction_id=p.auction_id,quantity=p.quantity,
    price=p.price,reason=p.sale_reason,posted=s.sale_cycle.posted,total=s.total,cycle=s.sale_cycle.id,front=p.sale_front_id})
end
-- A separate epoch deliberately starts at zero. Legacy statistics/history are
-- retained, never replayed into this accounting or used as an acquisition cost.
function T:MetricsInit()
  if not self.db.metrics then
    self.db.metrics={version=2,since=C:Now(),session=1,rows={},pool={},seconds=0,days={},sessions={}}
  elseif self.db.metrics.version==1 then
    -- Preserve collected transactions. New listings use the revised economics;
    -- old in-flight listings settle by the method under which they were opened.
    self.db.metrics.version=2;self.db.metrics.method_since=C:Now()
    for _,row in pairs(self.db.metrics.rows) do
      local buckets={row.all};for _,bucket in pairs(row.days) do buckets[#buckets+1]=bucket end
      for _,bucket in pairs(row.sessions) do buckets[#buckets+1]=bucket end
      for _,bucket in ipairs(buckets) do if (bucket.uncertain or 0)>0 then
        bucket.legacy_unverified_realized=bucket.realized or 0;bucket.legacy_unverified=bucket.uncertain
      end end
    end
  end
  self:MetricsBackfillEntryReferences()
  self.metricsLast=GetTime()
end
function T:MetricsBackfillEntryReferences()
  local m=self.db.metrics;if m.entry_reference_schema then return end
  -- Recover only complete historical purchase snapshots still present in the
  -- acquisition pool. Never infer an old gross price from today's AH fee.
  local recovered={}
  local function add(bucket,quantity,value)
    if not bucket then return end
    local r=recovered[bucket] or {quantity=0,value=0};recovered[bucket]=r
    r.quantity=r.quantity+quantity;r.value=r.value+value
  end
  for _,lots in pairs(m.pool or {}) do for _,lot in ipairs(lots) do
    local row=m.rows[lot.key]
    if row and C:Integer(lot.resale_reference) and C:Integer(lot.quantity) then
      local value=lot.quantity*lot.resale_reference
      add(row.all,lot.quantity,value);add(row.days[lot.day],lot.quantity,value);add(row.sessions[lot.session],lot.quantity,value)
    end
  end end
  for _,row in pairs(m.rows) do
    local buckets={row.all};for _,bucket in pairs(row.days) do buckets[#buckets+1]=bucket end
    for _,bucket in pairs(row.sessions) do buckets[#buckets+1]=bucket end
    for _,bucket in ipairs(buckets) do if bucket.entry_reference_qty==nil then
      local r=recovered[bucket]
      local complete=r and r.quantity==(bucket.entry_priced_qty or 0)
      bucket.entry_reference_qty=complete and r.quantity or 0;bucket.entry_reference_value=complete and r.value or 0
    end end
  end
  m.entry_reference_schema=1
end
function T:MetricsBegin()
  self:MetricsClock();local m=self.db.metrics;m.session=m.session+1;self.metricsLast=GetTime()
end
function T:MetricsClock()
  local m=self.db.metrics;if not m then return end
  local now=GetTime();local dt=math.max(0,now-(self.metricsLast or now));self.metricsLast=now
  local function shown(panel) return panel and panel:IsShown() end
  if not shown(self.panel) and not shown(self.statsPanel) and not shown(self.crawlerPanel) then return end
  local day=tostring(math.floor((C:Now()+18000)/86400));local session=tostring(m.session)
  m.seconds=m.seconds+dt;m.days[day]=(m.days[day] or 0)+dt;m.sessions[session]=(m.sessions[session] or 0)+dt
end
function T:MetricsKey(kind,item)
  local key=kind..":"..item;local m=self.db.metrics
  if not m.rows[key] then m.rows[key]={kind=kind,item_id=item,all={},days={},sessions={}} end
  return key
end
function T:MetricsAdd(key,field,n,day,session)
  local m=self.db.metrics;local row=m.rows[key];if not row then return end
  day=day or tostring(math.floor((C:Now()+18000)/86400));session=session or tostring(m.session)
  row.days[day]=row.days[day] or {};row.sessions[session]=row.sessions[session] or {}
  for _,bucket in ipairs({row.all,row.days[day],row.sessions[session]}) do bucket[field]=(bucket[field] or 0)+n end
end
function T:MetricsPurchase(p)
  if not self.db.metrics or not p.item_id or not p.quantity or p.quantity<=0 or not p.cost then return end
  local s=p.trade_strategy_id and self.db.strategies[p.trade_strategy_id]
  local m=self.db.metrics;local key=self:MetricsKey(p.crawler and "crawler" or s and s.kind or "snipe",p.item_id)
  local day=tostring(math.floor((C:Now()+18000)/86400));local session=tostring(m.session)
  for field,n in pairs({bought=p.quantity,spent=p.cost,inventory=p.quantity,inventory_cost=p.cost}) do self:MetricsAdd(key,field,n) end
  local reference=p.resale_reference
  if C:Integer(reference) then
    local proceeds=p.quantity*reference*self:MetricsCut()
    self:MetricsAdd(key,"entry_reference_qty",p.quantity)
    self:MetricsAdd(key,"entry_reference_value",p.quantity*reference)
    self:MetricsAdd(key,"entry_priced_qty",p.quantity)
    self:MetricsAdd(key,"entry_proceeds",proceeds)
    self:MetricsAdd(key,"entry_profit",proceeds-p.cost)
  end
  local item=tostring(p.item_id);m.pool[item]=m.pool[item] or {}
  table.insert(m.pool[item],{quantity=p.quantity,cost=p.cost,key=key,day=day,session=session,resale_reference=reference})
end
function T:MetricsPrice(item)
  local m=self.db.metrics;local cached=m.prices and m.prices[tostring(item)]
  if cached and C:Now()-cached.at<=120 then return cached.price,"стакан",C:Now()-cached.at end
  local api=Auctionator and Auctionator.API and Auctionator.API.v1
  if api and type(api.GetAuctionPriceByItemID)=="function" then
    local ok,price=pcall(api.GetAuctionPriceByItemID,"Cennik",item)
    if ok and type(price)=="number" and price>0 then
      local age
      if type(api.GetAuctionAgeByItemID)=="function" then local good,n=pcall(api.GetAuctionAgeByItemID,"Cennik",item);if good then age=n end end
      return price,"Auctionator",age and age*86400 or nil
    end
  end
  if cached then return cached.price,"сохранённый стакан",C:Now()-cached.at end
end
function T:MetricsCut()
  local rate=Auctionator and Auctionator.Constants and Auctionator.Constants.AfterAHCut
  return type(rate)=="number" and rate>=0 and rate<=1 and rate or .95
end
function T:MetricsPost(s,p,listing)
  local m=self.db.metrics;local key=self:MetricsKey(s.kind,s.item_id)
  listing.metrics_epoch=m.since;listing.metrics_key=key;listing.metrics_lots={};listing.metrics_sold=0
  listing.metrics_policy=2;listing.metrics_rate=self:MetricsCut();listing.metrics_deposit=p.deposit or 0
  m.listing_sequence=(m.listing_sequence or 0)+1;listing.metrics_id=tostring(m.listing_sequence)
  listing.metrics_day=tostring(math.floor((C:Now()+18000)/86400));listing.metrics_session=tostring(m.session)
  local market=self:MetricsPrice(s.item_id)
  if p.bait and p.bait_reference_checked then market=p.bait_reference end
  listing.metrics_bait_reference=p.bait and market or nil
  listing.metrics_reference=market and market*listing.metrics_rate or nil
  self:MetricsAdd(key,"posted",p.quantity)
  if p.bait then self:MetricsAdd(key,"bait_posted",p.quantity) end
  local remaining=p.quantity;local pool=m.pool[tostring(s.item_id)] or {}
  while remaining>0 and #pool>0 do
    local lot=pool[1];local quantity=math.min(remaining,lot.quantity);local cost=lot.cost*quantity/lot.quantity
    listing.metrics_lots[#listing.metrics_lots+1]={quantity=quantity,cost=cost,key=lot.key,day=lot.day,session=lot.session}
    lot.quantity=lot.quantity-quantity;lot.cost=lot.cost-cost;remaining=remaining-quantity
    if lot.quantity==0 then table.remove(pool,1) end
  end
  if remaining>0 then
    local reference=p.bait and listing.metrics_reference
    listing.metrics_lots[#listing.metrics_lots+1]={quantity=remaining,cost=reference and remaining*reference or nil,bait=p.bait}
  end
  if p.bait then for _,lot in ipairs(listing.metrics_lots) do
    if lot.key then
      self:MetricsAdd(lot.key,"inventory",-lot.quantity,lot.day,lot.session)
      self:MetricsAdd(lot.key,"inventory_cost",-lot.cost,lot.day,lot.session)
    end
    if lot.cost then self:MetricsAdd(key,"pending_profit",lot.quantity*p.price*listing.metrics_rate-lot.cost)
    else self:MetricsAdd(key,"pending_unknown",lot.quantity) end
    if listing.metrics_reference then self:MetricsAdd(key,"pending_bait_loss",lot.quantity*(listing.metrics_reference-p.price*listing.metrics_rate)) end
  end end
end
function T:MetricsSoldLegacy(s,listing,total,uncertain)
  local m=self.db.metrics
  if not m or listing.metrics_epoch~=m.since then return end
  local quantity=math.max(0,total-(listing.metrics_sold or 0));if quantity==0 then return end
  listing.metrics_sold=total
  local key=listing.metrics_key;local remaining=quantity;local rate=self:MetricsCut()
  if uncertain then self:MetricsAdd(key,"uncertain",quantity)
  else
    self:MetricsAdd(key,"sold",quantity);self:MetricsAdd(key,"revenue",quantity*listing.price*rate)
    if listing.bait then self:MetricsAdd(key,"bait_sold",quantity) end
    self:MetricsAdd(key,"fees",-(listing.metrics_deposit or 0)*quantity/(listing.original_quantity or total))
  end
  for _,lot in ipairs(listing.metrics_lots or {}) do if remaining>0 and lot.quantity>0 then
    local n=math.min(remaining,lot.quantity);local cost=lot.cost and lot.cost*n/lot.quantity
    if lot.key then
      self:MetricsAdd(lot.key,"inventory",-n,lot.day,lot.session)
      self:MetricsAdd(lot.key,"inventory_cost",-cost,lot.day,lot.session)
    end
    if cost then
      self:MetricsAdd(key,"realized",(uncertain and 0 or n*listing.price*rate)-cost)
      if uncertain then self:MetricsAdd(key,"legacy_unverified_realized",-cost);self:MetricsAdd(key,"legacy_unverified",n) end
    else self:MetricsAdd(key,"unpriced",n) end
    lot.quantity=lot.quantity-n;if cost then lot.cost=lot.cost-cost end;remaining=remaining-n
  end end
end
function T:MetricsReturnLegacy(s,listing)
  local m=self.db.metrics;if not m or listing.metrics_epoch~=m.since or listing.metrics_returned then return end
  listing.metrics_returned=true;local item=tostring(s.item_id);m.pool[item]=m.pool[item] or {}
  for _,lot in ipairs(listing.metrics_lots or {}) do if lot.key and lot.quantity>0 then
    table.insert(m.pool[item],C:Clone(lot));lot.quantity=0;lot.cost=0
  end end
end
function T:MetricsReleaseBait(listing,lot,n)
  local key=listing.metrics_key;local cost=lot.cost and lot.cost*n/lot.quantity
  local net=n*listing.price*listing.metrics_rate
  if cost then self:MetricsAdd(key,"pending_profit",-(net-cost),listing.metrics_day,listing.metrics_session)
  else self:MetricsAdd(key,"pending_unknown",-n,listing.metrics_day,listing.metrics_session) end
  if listing.metrics_reference then self:MetricsAdd(key,"pending_bait_loss",-n*(listing.metrics_reference-listing.price*listing.metrics_rate),listing.metrics_day,listing.metrics_session) end
end
function T:MetricsResolveUncertain(listing,n)
  local delta=math.min(n,listing.metrics_uncertain or 0)
  if delta>0 then
    self:MetricsAdd(listing.metrics_key,"uncertain",-delta,listing.metrics_uncertain_day,listing.metrics_uncertain_session)
    listing.metrics_uncertain=listing.metrics_uncertain-delta
  end
end
function T:MetricsSold(s,listing,total,uncertain)
  local m=self.db.metrics;if not m or listing.metrics_epoch~=m.since or listing.metrics_returned then return end
  if listing.metrics_policy~=2 then return self:MetricsSoldLegacy(s,listing,total,uncertain) end
  local quantity=math.max(0,math.min(total,listing.original_quantity or total)-(listing.metrics_sold or 0))
  if quantity==0 then return end
  local key=listing.metrics_key
  if uncertain then
    local delta=math.max(0,quantity-(listing.metrics_uncertain or 0))
    if delta>0 then
      listing.metrics_uncertain_day=listing.metrics_uncertain_day or tostring(math.floor((C:Now()+18000)/86400))
      listing.metrics_uncertain_session=listing.metrics_uncertain_session or tostring(m.session)
      self:MetricsAdd(key,"uncertain",delta,listing.metrics_uncertain_day,listing.metrics_uncertain_session)
      listing.metrics_uncertain=(listing.metrics_uncertain or 0)+delta
      m.unresolved=m.unresolved or {}
      m.unresolved[listing.metrics_id]={item_id=s.item_id,listing=C:Clone(listing)}
    end
    return -- Keep the reserve in forecast; absence alone is not a realized loss.
  end
  self:MetricsResolveUncertain(listing,quantity)
  listing.metrics_sold=(listing.metrics_sold or 0)+quantity
  self:MetricsAdd(key,"sold",quantity);self:MetricsAdd(key,"revenue",quantity*listing.price*listing.metrics_rate)
  if listing.bait then
    self:MetricsAdd(key,"bait_sold",quantity)
    local coveredNet=listing.metrics_reference and quantity*(listing.metrics_reference-listing.price*listing.metrics_rate) or 0
    if listing.metrics_reference then self:MetricsAdd(key,"bait_loss",coveredNet) end
    -- The displayed trap loss follows the requested gross price difference.
    -- Preserve the separate realized ledger and its original fee treatment.
    local reference=listing.metrics_bait_reference
    if not reference and listing.metrics_reference and listing.metrics_rate>0 then reference=math.floor(listing.metrics_reference/listing.metrics_rate+.5) end
    self:MetricsAdd(key,"entry_bait_covered_net",coveredNet)
    if C:Integer(reference) then
      self:MetricsAdd(key,"entry_bait_loss",quantity*math.max(0,reference-listing.price))
      self:MetricsAdd(key,"entry_bait_priced_qty",quantity)
    else self:MetricsAdd(key,"entry_bait_unknown_qty",quantity) end
  end
  local remaining=quantity
  for _,lot in ipairs(listing.metrics_lots) do if remaining>0 and lot.quantity>0 then
    local n=math.min(remaining,lot.quantity);local cost=lot.cost and lot.cost*n/lot.quantity
    if listing.bait then self:MetricsReleaseBait(listing,lot,n)
    elseif lot.key then
      self:MetricsAdd(lot.key,"inventory",-n,lot.day,lot.session)
      self:MetricsAdd(lot.key,"inventory_cost",-cost,lot.day,lot.session)
    end
    if cost then self:MetricsAdd(key,"realized",n*listing.price*listing.metrics_rate-cost)
    else self:MetricsAdd(key,"unpriced",n) end
    lot.quantity=lot.quantity-n;if cost then lot.cost=lot.cost-cost end;remaining=remaining-n
  end end
  if m.unresolved then
    m.unresolved[listing.metrics_id]=(listing.metrics_uncertain or 0)>0 and {item_id=s.item_id,listing=C:Clone(listing)} or nil
  end
end
function T:MetricsReturn(s,listing)
  local m=self.db.metrics;if not m or listing.metrics_epoch~=m.since or listing.metrics_returned then return end
  if listing.metrics_policy~=2 then return self:MetricsReturnLegacy(s,listing) end
  listing.metrics_returned=true
  local item=tostring(s.item_id);m.pool[item]=m.pool[item] or {};local returned=0
  for _,lot in ipairs(listing.metrics_lots) do if lot.quantity>0 then
    returned=returned+lot.quantity
    if listing.bait then self:MetricsReleaseBait(listing,lot,lot.quantity) end
    if lot.key then
      table.insert(m.pool[item],C:Clone(lot))
      if listing.bait then
        self:MetricsAdd(lot.key,"inventory",lot.quantity,lot.day,lot.session)
        self:MetricsAdd(lot.key,"inventory_cost",lot.cost,lot.day,lot.session)
      end
    end
    lot.quantity=0;if lot.cost then lot.cost=0 end
  end end
  self:MetricsResolveUncertain(listing,returned)
  if m.unresolved then m.unresolved[listing.metrics_id]=nil end
  self:MetricsAdd(listing.metrics_key,"fees",(listing.metrics_deposit or 0)*returned/(listing.original_quantity or returned))
end
function T:MetricsReport(period,filter)
  self:MetricsClock()
  local m=self.db.metrics;local day=math.floor((C:Now()+18000)/86400);local seconds=0
  if period=="all" then seconds=m.seconds
  elseif period=="session" then seconds=m.sessions[tostring(m.session)] or 0
  else for offset=0,(period=="week" and 6 or 0) do seconds=seconds+(m.days[tostring(day-offset)] or 0) end end
  local keys={};for key,row in pairs(m.rows) do if filter=="all" or row.kind==filter then keys[key]=row end end
  for _,s in pairs(self.db.strategies) do if filter=="all" or s.kind==filter then
    local key=s.kind..":"..s.item_id;keys[key]=keys[key] or {kind=s.kind,item_id=s.item_id,all={},days={},sessions={}}
  end end
  for _,rule in ipairs(C.Sniper:Rules()) do if filter=="all" or filter=="snipe" then
    local item=rule.definition.item_id;local key="snipe:"..item;keys[key]=keys[key] or {kind="snipe",item_id=item,all={},days={},sessions={}}
  end end
  local result={};local totals={bought=0,inventory=0,sold=0,bait_posted=0,bait_sold=0,bait_loss=0,spent=0,revenue=0,
    forecast=0,actual=0,unpriced=0,uncertain=0,entry_profit=0,entry_priced_qty=0,entry_reference_qty=0,entry_reference_value=0,entry_bait_loss=0,bait_complete=true}
  for key,row in pairs(keys) do
    local values={};local buckets={}
    if period=="all" then buckets={row.all}
    elseif period=="session" then buckets={row.sessions[tostring(m.session)] or {}}
    else for offset=0,(period=="week" and 6 or 0) do buckets[#buckets+1]=row.days[tostring(day-offset)] or {} end end
    for _,bucket in ipairs(buckets) do for field,n in pairs(bucket) do values[field]=(values[field] or 0)+n end end
    local price,source,age=self:MetricsPrice(row.item_id)
    local qty=math.max(0,values.inventory or 0)
    local closed=(values.realized or 0)-(values.fees or 0)
    local actual=closed-(values.legacy_unverified_realized or 0)
    local forecast=closed+(values.pending_profit or 0)
    local actualComplete=(values.unpriced or 0)==0 and (values.legacy_unverified or 0)==0
    local forecastComplete=(values.unpriced or 0)==0 and (qty==0 or price~=nil) and (values.pending_unknown or 0)==0
    if price then forecast=forecast+qty*price*self:MetricsCut()-(values.inventory_cost or 0) end
    local trap=row.kind=="trap"
    local legacyBait=trap and math.max(0,(values.bait_sold or 0)-(values.entry_bait_priced_qty or 0)-(values.entry_bait_unknown_qty or 0)) or 0
    -- Old confirmed losses remain deductible at their saved net amount; mark
    -- them partial because their original gross price cannot be reconstructed.
    local baitLoss=trap and ((values.entry_bait_loss or 0)+math.max(0,(values.bait_loss or 0)-(values.entry_bait_covered_net or 0))) or 0
    local baitComplete=not trap or legacyBait==0 and (values.entry_bait_unknown_qty or 0)==0 and (values.uncertain or 0)==0
    local r={key=key,kind=row.kind,item_id=row.item_id,values=values,price=price,price_source=source,price_age=age,
      entry_bait_loss=baitLoss,bait_complete=baitComplete,
      forecast_value=forecast,actual_value=actual,forecast_complete=forecastComplete,actual_complete=actualComplete,
      bait_loss=(values.bait_loss or 0)+(values.pending_bait_loss or 0),seconds=seconds}
    result[#result+1]=r
    for _,field in ipairs({"bought","inventory","sold","bait_posted","bait_sold","spent","revenue","unpriced","uncertain","entry_priced_qty","entry_reference_qty","entry_reference_value"}) do totals[field]=totals[field]+(values[field] or 0) end
    totals.entry_profit=totals.entry_profit+(values.entry_profit or 0)-baitLoss;totals.entry_bait_loss=totals.entry_bait_loss+baitLoss
    totals.bait_complete=totals.bait_complete and baitComplete
    totals.forecast=totals.forecast+forecast;totals.actual=totals.actual+actual;totals.bait_loss=totals.bait_loss+r.bait_loss
    if not forecastComplete then totals.incomplete=true end
    if not actualComplete then totals.actual_incomplete=true end
  end
  if filter=="all" then
    local positions={}
    for _,r in ipairs(result) do
      local p=positions[r.item_id]
      if not p then
        p={key="all:"..r.item_id,kind="all",item_id=r.item_id,values={},price=r.price,price_source=r.price_source,price_age=r.price_age,
          forecast_value=0,actual_value=0,bait_loss=0,entry_bait_loss=0,bait_complete=true,forecast_complete=true,actual_complete=true,seconds=seconds}
        positions[r.item_id]=p
      end
      for field,n in pairs(r.values) do p.values[field]=(p.values[field] or 0)+n end
      p.forecast_value=p.forecast_value+r.forecast_value;p.actual_value=p.actual_value+r.actual_value;p.bait_loss=p.bait_loss+r.bait_loss
      p.entry_bait_loss=p.entry_bait_loss+r.entry_bait_loss;p.bait_complete=p.bait_complete and r.bait_complete
      p.forecast_complete=p.forecast_complete and r.forecast_complete;p.actual_complete=p.actual_complete and r.actual_complete
    end
    result={};for _,r in pairs(positions) do result[#result+1]=r end
  end
  for _,r in ipairs(result) do
    -- Preserve the known result even when an older sale has no cost basis.
    -- Completeness flags drive the table's explicit partial-result markers.
    r.forecast=r.forecast_value;r.actual=r.actual_value
    r.forecast_gph=r.forecast and seconds>=1 and r.forecast*3600/seconds or nil
    r.actual_gph=r.actual and seconds>=1 and r.actual*3600/seconds or nil
    r.profit=r.forecast;r.gph=r.forecast_gph -- Legacy accounting remains available outside the table.
    r.average_purchase=(r.values.bought or 0)>0 and (r.values.spent or 0)/r.values.bought or nil
    r.average_sale=(r.values.entry_reference_qty or 0)>0 and r.values.entry_reference_value/r.values.entry_reference_qty or nil
    r.average_sale_complete=(r.values.entry_reference_qty or 0)>=(r.values.bought or 0)
    r.entry_profit=(r.values.entry_profit or 0)-(r.entry_bait_loss or 0)
    r.entry_complete=(r.values.entry_priced_qty or 0)>=(r.values.bought or 0) and r.bait_complete
    r.entry_gph=seconds>=1 and r.entry_profit*3600/seconds or nil
  end
  self:MetricsSort(result,"name",false)
  totals.forecast_gph=seconds>=1 and totals.forecast*3600/seconds or nil
  totals.actual_gph=seconds>=1 and totals.actual*3600/seconds or nil
  totals.profit=totals.forecast;totals.gph=totals.forecast_gph
  totals.entry_complete=totals.entry_priced_qty>=totals.bought and totals.bait_complete
  totals.entry_gph=seconds>=1 and totals.entry_profit*3600/seconds or nil
  totals.average_purchase=totals.bought>0 and totals.spent/totals.bought or nil
  totals.average_sale=totals.entry_reference_qty>0 and totals.entry_reference_value/totals.entry_reference_qty or nil
  totals.average_sale_complete=totals.entry_reference_qty>=totals.bought
  return result,totals,seconds
end
function T:MetricsSort(rows,key,descending)
  local function name(row)
    local text=C.Items:Name(row.item_id)
    return C.Sniper.NameSortKey and C.Sniper:NameSortKey(text) or text
  end
  local function value(row)
    if key=="name" then return name(row) end
    if key=="entry_profit" or key=="entry_gph" or key=="average_purchase" or key=="average_sale" or key=="bait_loss" or key=="forecast" or key=="actual" or key=="forecast_gph" or key=="actual_gph" then return row[key] end
    return row.values[key] or 0
  end
  table.sort(rows,function(a,b)
    local av,bv=value(a),value(b)
    if av==nil and bv~=nil then return false elseif bv==nil and av~=nil then return true end
    if av~=bv then if descending then return av>bv else return av<bv end end
    local an,bn=name(a),name(b);if an~=bn then return an<bn end
    return a.key<b.key
  end)
end
T.smartDefaults={discount=18,fast_count=5,pause_minutes=1,pause_factor=2,max_pause_minutes=30}
function T:SmartConfig(def)
  local out={}
  for key,default in pairs(self.smartDefaults) do
    local n=def.smart_options and def.smart_options[key] or default
    if type(n)~="number" or n~=n or n<0 or n>100000 then return nil,"Проверьте настройки защиты" end
    out[key]=n
  end
  if out.discount>=100 or math.abs(math.floor(out.discount*100+.5)-out.discount*100)>.000001
    or not C:Integer(out.fast_count) or out.fast_count>1000 or out.pause_minutes<1
    or out.max_pause_minutes<out.pause_minutes or out.max_pause_minutes>1440
    or out.pause_factor<1 or out.pause_factor>10 then return nil,"Проверьте процент, число приманок и паузы" end
  return out
end
function T:CycleBought(s) return math.max(0,(s.bought or 0)-(s.cycle_start_bought or 0)) end
function T:DisplayBought(s) return math.max(0,(s.bought or 0)-(s.display_start_bought or s.cycle_start_bought or 0)) end
function T:RemainingGoal(s)
  if s.kind=="trap" and s.unlimited then return math.huge end
  return math.max(0,s.total-self:CycleBought(s))
end
local statsFields={"bait_posts","bait_units","bait_sold","bait_gross","uncertain_bait","bought_qty","bought_cost"}
function T:StatsSession(s)
  self.db.statistics=self.db.statistics or {since=C:Now(),goals={}}
  local stats=self.db.statistics.goals[s.id]
  if not stats then stats={item_id=s.item_id,totals={},days={}};self.db.statistics.goals[s.id]=stats end
  stats.session={started_at=C:Now()}
end
function T:StatsAdd(s,key,n)
  if not s or s.kind~="trap" or not C:Integer(n,true) then return end
  self.db.statistics=self.db.statistics or {since=C:Now(),goals={}}
  if not self.db.statistics.goals[s.id] then self:StatsSession(s) end
  local stats=self.db.statistics.goals[s.id]
  local day=math.floor((C:Now()+18000)/86400);local dayKey=tostring(day)
  stats.days[dayKey]=stats.days[dayKey] or {}
  for _,bucket in ipairs({stats.totals,stats.days[dayKey],stats.session}) do bucket[key]=(bucket[key] or 0)+n end
  for old in pairs(stats.days) do if tonumber(old) and tonumber(old)<day-31 then stats.days[old]=nil end end
end
function T:StatsTotals(period,id)
  local result={};for _,key in ipairs(statsFields) do result[key]=0 end
  local day=math.floor((C:Now()+18000)/86400)
  for goal,stats in pairs(self.db.statistics and self.db.statistics.goals or {}) do if not id or goal==id then
    local buckets={}
    if period=="session" then buckets={stats.session}
    elseif period=="all" then buckets={stats.totals}
    else
      for offset=0,(period=="week" and 6 or 0) do buckets[#buckets+1]=stats.days[tostring(day-offset)] or {} end
    end
    for _,bucket in ipairs(buckets) do for _,key in ipairs(statsFields) do result[key]=result[key]+(bucket[key] or 0) end end
  end end
  return result
end
-- Optional two-second pursuit after a confirmed sale of our own bait.
-- Windows live only in this runtime; reload never replays an old sale receipt.
function T:UmoWindow(s)
  local w=s and self.umoWindows and self.umoWindows[s.id]
  if not w then return end
  if not s.umo or not s.enabled or not self.db.enabled or self:CrawlerRunning()
    or self.db.rotation.running and self.db.rotation.current~=s.id
    or w.context and not C.AuctionContext:Matches(w.context) then self.umoWindows[s.id]=nil;return end
  local pending=C.db.pending;local action=self.action
  local inFlight=pending and pending.umo_token==w.token and pending.trade_strategy_id==s.id
    or action and action.lot and action.lot.umo_token==w.token and action.strategy_id==s.id
  if (w.phase=="search" or w.phase=="buy" and not inFlight) and GetTime()>=w.deadline then self:UmoRestore(s,"timeout") end
  return w
end
function T:UmoRestore(s,reason)
  local w=s and self.umoWindows and self.umoWindows[s.id]
  if not w or w.phase=="restore" then return end
  w.phase="restore";self.prices[s.item_id]=nil;s.checked=nil;self.nextSearch=GetTime();self.urgentSearch=s.id
  if self.followupSearch==s.id then self.followupSearch=nil;self.followupResult=nil end
  self:Record("umo_restore",{strategy=s.id,item_id=s.item_id,reason=reason,elapsed_ms=math.floor((GetTime()-w.started)*1000)})
end
function T:UmoGoal()
  local selected
  for id in pairs(self.umoWindows or {}) do
    local s=self.db.strategies[id];local w=self:UmoWindow(s)
    if w and self:StrategyEnabled(s) and (not selected
      or w.phase~="restore" and self.umoWindows[selected.id].phase=="restore"
      or (w.phase=="restore")==(self.umoWindows[selected.id].phase=="restore") and w.started<self.umoWindows[selected.id].started) then selected=s end
  end
  return selected
end
function T:UmoBaitSold(s,listing)
  if s.kind~="trap" or not s.umo or not listing.bait or not C:Integer(listing.price) or not self.db.enabled or not s.enabled
    or self:CrawlerRunning() or self.db.rotation.running and self.db.rotation.current~=s.id
    or s.resource_pause and s.resource_pause~="NO_BAIT" then return end
  if listing.umo_receipt then return end
  for id,row in pairs(s.listings) do if row==listing and self:CancelWasRequested(id) then return end end
  listing.umo_receipt=true
  -- The owned/market cache can notice our last bait disappearing before the
  -- sale receipt arrives. That stock-only pause must not suppress pursuit.
  if s.resource_pause=="NO_BAIT" then
    s.resource_pause=nil;s.no_bait_verified_empty=nil;s.wait_code=nil;s.wait_reason=nil
    if self.db.rotation.advance=="NO_BAIT" then self.db.rotation.advance=nil end
  end
  -- A notification is a receipt, unlike ordinary cache absence/cancellation.
  local remaining=listing.remaining or 0
  listing.remaining=0;s.sold=(s.sold or 0)+remaining
  for id,row in pairs(s.listings) do if row==listing then self.own[id]=nil end end
  if self:UmoWindow(s) then return end -- duplicate/another unit never resets the deadline
  self.umoWindows=self.umoWindows or {};self.umoSequence=(self.umoSequence or 0)+1
  self.umoWindows[s.id]={token=self.smartSession..":"..self.umoSequence,context=C.AuctionContext:Snapshot(),phase="search",price=listing.price,started=GetTime(),deadline=GetTime()+2}
  if self.action and self.action.strategy_id==s.id and self.action.kind=="post" then self.action=nil end
  self.prices[s.item_id]=nil;s.checked=nil;self.urgentSearch=s.id;self.nextSearch=GetTime()
  self:Record("umo_started",{strategy=s.id,item_id=s.item_id,price=listing.price,seconds=2})
end
function T:UmoAuthorize(lot,s)
  if not lot.umo_token then return true end
  local w=self:UmoWindow(s)
  if not w or w.token~=lot.umo_token or w.phase~="buy" or not self:StrategyEnabled(s)
    or lot.item_id~=s.item_id or not lot.key or lot.key.itemID~=s.item_id
    or not C:Integer(lot.unit_price) or not C:Integer(lot.quantity)
    or lot.unit_price>math.min(w.price,s.price) or lot.cost>lot.quantity*math.min(w.price,s.price) or lot.quantity>self:RemainingGoal(s)
    or not lot.started_monotonic and GetTime()>=w.deadline then return false,"UMO_WINDOW_CHANGED" end
  return true
end
function T:UmoPlan(s,book)
  local w=self:UmoWindow(s)
  if not w or w.phase=="buy" then return end
  if not book or C:Now()-book.at>2 or not book.audit or not book.audit.result_after_call
    or book.audit.umo_token~=w.token or not book.key or book.key.itemID~=s.item_id then return end
  if w.phase=="restore" then
    -- A live bait at our price or lower already attracts supply. Hand the book
    -- back to ordinary buying (and its reserve), never post on top of it.
    if self:BaitPresent(s,book) then
      self.umoWindows[s.id]=nil;s.wait_code=nil;s.wait_reason=nil;self.followupResult=s.id;return
    end
    local own=self:BaitQuantity(s)
    if own and own>=s.keep then self.umoWindows[s.id]=nil;return end
    if own and self:SmartPostingAllowed(s) then
      local price,quantity=s.price,math.max(0,s.keep-own)
      if s.smart or s.smart_ladder then price,quantity=self:SmartLadderPlan(s,book) end
      local a=price and self:PostPlan(s,quantity,price,true)
      if a then a.umo_restore=w.token;return true end
    end
    return
  end
  local limit=math.min(w.price,s.price);local quantity,cost,maxPrice=0,0,0;local selected
  local rows=C:Clone(book.rows);table.sort(rows,function(a,b) return a.unit_price<b.unit_price end)
  for _,row in ipairs(rows) do
    if row.item_id~=s.item_id or not row.item_key or row.item_key.itemID~=s.item_id then return end
    if row.unit_price<=limit and (row.search_quantity or row.quantity or 0)>0 then
      if row.commodity and (not row.ownership_known or row.owned or (row.owner_quantity or 0)>0) then return end
      if row.ownership_known and not row.owned then
        if row.commodity then
          local n=math.min(row.available_quantity or row.quantity or 0,self:RemainingGoal(s)-quantity,math.floor(math.max(0,GetMoney()-cost)/row.unit_price))
          if n>0 then quantity=quantity+n;cost=cost+n*row.unit_price;maxPrice=row.unit_price;selected=row end
        elseif row.auction_id and row.unit_price<=GetMoney() then selected=row;quantity=1;cost=row.unit_price;maxPrice=row.unit_price;break end
      end
    end
  end
  if not selected or quantity<=0 then
    s.wait_code="UMO_SEARCH";s.wait_reason="Умом: 2 с поиска после выкупа приманки";return
  end
  local lot={resale_reference=self:PurchaseResaleReference(s,book),reference_at=book.at,reference_source="above_bait",
    identity=s.id..":"..tostring(selected.auction_id or self.db.request),rule_id=s.id,item_id=s.item_id,key=C:Clone(selected.item_key),
    commodity=selected.commodity,auction_id=selected.auction_id,quantity=quantity,cost=cost,unit_price=maxPrice,limit=limit,at=book.at,umo_token=w.token}
  w.phase="buy"
  self:Queue({kind="buy",rule_id=s.id,strategy_id=s.id,lot=lot,label="Умом: выкуп после приманки × "..quantity})
  return true
end
function T:StatsSale(s,listing,total)
  self:MetricsSold(s,listing,total)
  local delta=math.max(0,total-(listing.stats_sold or 0))
  if delta==0 then return end
  listing.stats_sold=total
  self:StatsAdd(s,"bait_sold",delta);self:StatsAdd(s,"bait_gross",delta*listing.price)
  if total>=(listing.original_quantity or total) then self:UmoBaitSold(s,listing) end
end
function T:SmartReset(s,reason)
  if not s then return end
  s.smart_state=s.smart_state or {}
  local state=s.smart_state
  state.fast_count=0;state.rapid_posts=0;state.series_posts=0;state.level_posts={};state.pause_level=0;state.bait_units=0;state.bought_units=0
  if not state.pause_until or state.pause_until<=C:Now() then
    state.pause_until=nil;state.phase="watch";state.probe_posted=false
  end
  self:Record("smart_counters_reset",{strategy=s.id,reason=reason,price=s.price,pause_until=state.pause_until})
end
function T:ResetGoalCounters(mode,id)
  local s=self.db.strategies[id]
  if not s or s.kind~=mode then return false,"Карточка не найдена" end
  if C.db.pending then return false,"Дождитесь результата текущей операции перед сбросом" end
  self:StopGoal(mode,id)
  self:Record("goal_state_reset",{strategy=s.id,bought=s.bought or 0,posted=s.posted or 0,sold=s.sold or 0,
    cycle=s.sale_cycle and s.sale_cycle.id})
  for _,key in ipairs({"smart_state","resource_pause","resource_price","no_bait_verified_empty","bait_draining",
    "price_probe","last_purchase","last_search_at","last_action","last_post","last_price","last_market",
    "wait_code","wait_reason","checked","load_after","window","price_pending","rotation_entered_at"}) do s[key]=nil end
  s.needs_post=true
  if self.urgentSearch==id then self.urgentSearch=nil end
  if self.followupSearch==id then self.followupSearch=nil;self.followupResult=nil end
  self.prices[s.item_id]=nil
  if mode=="sell" then
    s.sale_cycle=nil;s.sale_state=nil
    self:EnsureSaleCycle(s);self:ResetSaleObservation(s)
  else
    s.cycle_start_bought=s.bought or 0;s.display_start_bought=s.bought or 0
    self.trapRules[id]=nil;self:PurchaseRule(id)
  end
  self:Notice("Карточка сброшена и остановлена. Настройки, история и статистика сохранены")
  return true
end
-- Series and posting pauses apply to every trap; only price calculation is
-- optional. Fixed-price cards get the same guard without changing their price.
function T:TrapState(s)
  if not s or s.kind~="trap" then return end
  if not s.smart and not (s.smart_state and s.smart_state.base) then
    local state=s.smart_state or {};s.smart_state=state
    self.db.smart_generation=(self.db.smart_generation or 0)+1
    state.base=s.price;state.generation=self.db.smart_generation;state.phase=state.phase or "watch"
  end
  return s.smart_state
end
function T:SmartProbeStatus(s)
  local state=s.smart_state
  if state and state.phase=="probe" and state.probe_posted and C:Now()-(state.last_bait_at or C:Now())>10 then
    local book=self.prices[s.item_id]
    for _,row in ipairs(book and C:Now()-book.at<=2 and book.rows or {}) do
      if row.unit_price==state.probe_price and (row.owner_quantity or 0)>0 then
        state.phase="watch";state.probe_posted=false;state.fast_count=0;state.rapid_posts=0;state.level_posts={}
        self:Record("smart_probe_survived",{strategy=s.id,price=state.probe_price});return
      end
    end
  end
end
function T:SmartPostingAllowed(s)
  if self:RotationActive(s) and self.db.rotation.advance then return false end
  local state=self:TrapState(s)
  if not state or not state.base then self:Wait(s,"SMART_PRICE_PENDING","Жду минимум рынка для расчёта цены");return false end
  self:SmartProbeStatus(s)
  if state.pause_until and C:Now()<state.pause_until then
    self:Wait(s,"SMART_PAUSE","Пауза приманки: " .. math.ceil((state.pause_until-C:Now())/60) .. " мин. Закупка продолжается")
    return false
  end
  if state.pause_until then
    local book=self.prices[s.item_id]
    if not book or book.at<state.pause_until or C:Now()-book.at>2 or not self:SmartObserve(s,book) then
      self:Wait(s,"SMART_REPRICE_PENDING","Пауза закончилась. Жду свежую чужую цену для пересчёта");return false
    end
  end
  if state.phase=="probe" and state.probe_posted then
    local book=self.prices[s.item_id]
    for _,row in ipairs(book and book.rows or {}) do
      if row.unit_price==state.probe_price and (row.search_quantity or (row.available_quantity or row.quantity or 0)+(row.owner_quantity or 0))>0 then
        self:Wait(s,"SMART_PROBE_WAIT","Наблюдаю проверочную приманку перед продолжением лесенки");return false
      end
    end
    self:SmartPause(s,"PROBE_NO_GAIN");return false
  end
  if (state.series_posts or 0)>=s.smart_options.fast_count then
    self:SmartPause(s,"BAIT_TAKEN_REPEATEDLY");return false
  end
  return true
end
function T:SmartPause(s,reason)
  local state=s.smart_state;local opts=s.smart_options
  if self:RotationActive(s) then
    state.pause_until=nil;state.phase="rotate_wait"
    self.db.rotation.advance=reason
    if self.action and self.action.strategy_id==s.id and self.action.kind=="post" then self.action=nil end
    if self.urgentSearch==s.id then self.urgentSearch=nil end
    self:Record("rotation_yield",{strategy=s.id,reason=reason,price=s.price})
    self:Wait(s,"ROTATION_NEXT","Серия приманок закончилась — перехожу к следующей карточке")
    return
  end
  if state.pause_until and C:Now()<state.pause_until then return end
  state.pause_level=(state.pause_level or 0)+1;state.phase="paused"
  local minutes=math.min(opts.max_pause_minutes,opts.pause_minutes*opts.pause_factor^math.min(30,state.pause_level-1))
  state.pause_until=C:Now()+math.ceil(minutes*60)
  if self.action and self.action.strategy_id==s.id and self.action.kind=="post" then self.action=nil end
  if self.urgentSearch==s.id then self.urgentSearch=nil end
  self:Record("smart_pause",{strategy=s.id,reason=reason,until_at=state.pause_until,level=state.pause_level,price=s.price})
  self:Wait(s,"SMART_PAUSE","Приманку быстро забирают — пауза " .. minutes .. " мин. Закупка продолжается")
end
function T:SmartPosted(s,quantity,price)
  local state=self:TrapState(s);if not state then return end
  state.series_posts=(state.series_posts or 0)+1
  state.bait_units=(state.bait_units or 0)+quantity
  -- Building distinct ladder levels is not evidence that previous bait was eaten.
  price=price or s.price;state.level_posts=state.level_posts or {}
  local previous=state.level_posts[tostring(price)]
  local count=previous and C:Now()-previous.at<=10 and previous.count+1 or 1
  state.level_posts[tostring(price)]={at=C:Now(),count=count}
  state.rapid_posts=0
  for level,info in pairs(state.level_posts) do
    if C:Now()-info.at>10 then state.level_posts[level]=nil
    else state.rapid_posts=math.max(state.rapid_posts,info.count) end
  end
  state.last_bait_at=C:Now()
  if state.phase=="probe" then state.probe_posted=true;state.probe_price=price end
end
function T:SmartPurchase(s,quantity)
  if s.kind~="trap" then return end
  local state=self:TrapState(s) or {};s.smart_state=state
  state.bought_units=(state.bought_units or 0)+quantity
  if state.bought_units>(state.bait_units or 0) then
    self:SmartReset(s,"productive_purchase")
    if not state.pause_until then state.phase="watch";state.probe_posted=false end
  end
end
function T:SmartFastSale(s,listing)
  if s.kind~="trap" or not self:StrategyEnabled(s) or listing.smart_counted or not listing.bait then return end
  listing.smart_counted=true
  local state=s.smart_state
  if not state or not state.base or listing.smart_session~=self.smartSession
    or listing.smart_generation~=(state.generation or 0) then return end
  local elapsed=GetTime()-(listing.created_uptime or -100)
  if elapsed<0 or elapsed>=1 then return end
  state.fast_count=(state.fast_count or 0)+1
  self:Record("smart_fast_sale",{strategy=s.id,elapsed_ms=math.floor(elapsed*1000),count=state.fast_count})
  if state.phase=="probe" or (state.series_posts or 0)>=s.smart_options.fast_count then self:SmartPause(s,"FAST_BAIT_SALES") end
end
function T:SmartSaleNotification(notification,text,id)
  if not Enum.AuctionHouseNotification or notification~=Enum.AuctionHouseNotification.AuctionSold then return end
  for _,s in pairs(self.db.strategies) do if s.kind=="trap" then
    local listing=id and s.listings[tostring(id)]
    if not id and type(text)=="string" then
      local item=tonumber(text:match("item:(%d+)"))
      if item==s.item_id or text==C.Items:Name(s.item_id) then
        local count=0
        for _,info in pairs(self.own) do if info.itemKey.itemID==s.item_id then count=count+1 end end
        local candidate,n=nil,0
        for _,row in pairs(s.listings) do if not row.returned then candidate=row;n=n+1 end end
        if n==1 and count<=1 then listing=candidate end
      end
    end
    local alreadySold=listing and (listing.stats_sold or 0)>=(listing.original_quantity or 1)
    if listing and listing.remaining==1 then
      self:StatsSale(s,listing,listing.original_quantity or 1)
      self:SmartFastSale(s,listing)
    end
    if listing and not alreadySold and (listing.original_quantity or 1)==1 then self:UmoBaitSold(s,listing) end
  end end
end
function T:SmartObserve(s,book)
  if s.kind~="trap" then return true end
  local state=self:TrapState(s) or {};s.smart_state=state
  self:SmartProbeStatus(s)
  local resumed=state.pause_until and C:Now()>=state.pause_until
  if not state.base or resumed or state.reprice then
    if resumed and book.at<state.pause_until then return false end
    local base=s.price
    if s.smart then
      if not book.minimum then self:Wait(s,"SMART_PRICE_PENDING","На рынке нет чужой цены для расчёта");return false end
      local bps=math.floor(s.smart_options.discount*100+.5)
      base=math.floor(book.minimum/10000)*(10000-bps)+math.ceil((book.minimum%10000)*(10000-bps)/10000)
      if base<1 then self:Wait(s,"SMART_PRICE_PENDING","Расчётная цена меньше одной меди; измените процент");return false end
    end
    state.base=base;state.market_minimum=book.minimum;state.cap=nil;s.price=base
    s.price_pending=nil
    self.db.smart_generation=(self.db.smart_generation or 0)+1
    state.generation=self.db.smart_generation
    if state.reprice and not resumed then
      state.reprice=nil;self:PurchaseRule(s.id)
      self:Record("smart_settings_reprice",{strategy=s.id,base=base,market_minimum=book.minimum});return true
    end
    state.reprice=nil;state.fast_count=0;state.rapid_posts=0;state.series_posts=0;state.level_posts={};state.bait_units=0;state.bought_units=0
    if not resumed then state.pause_level=0 end
    state.pause_until=nil;state.phase=resumed and "probe" or "watch";state.probe_posted=false
    self:PurchaseRule(s.id);self:Record(resumed and "smart_reprice" or "smart_base",{strategy=s.id,market_minimum=book.minimum,discount=s.smart_options.discount,base=base})
  end

  return true
end
-- Walk the observed book, using existing levels as bridges. Only the first
-- missing bridge is posted; a fresh search must confirm it before going lower.
function T:SmartLadderPlan(s,book)
  if not book or C:Now()-book.at>2 or not s.smart_state or not s.smart_state.base then return end
  if not s.smart_ladder then
    if not self:BaitPresent(s,book) then return s.price,s.keep end
    return
  end
  for _,row in ipairs(book.rows) do
    if row.unit_price<=s.price and not row.owned and (row.available_quantity or row.quantity or 0)>0 then return end
  end
  local cursor=book.minimum or s.smart_state.market_minimum
  if not cursor or cursor<s.price then return end
  if cursor==s.price then
    for _,row in ipairs(book.rows) do
      if row.unit_price==s.price and (row.search_quantity or (row.available_quantity or row.quantity or 0)+(row.owner_quantity or 0))>0 then return end
    end
    return s.price,s.keep
  end
  for _=1,192 do
    -- Intermediate bridges step by 5%; the final jump may be up to 19%.
    local nextPrice=s.price>=math.ceil(cursor*81/100) and s.price or math.ceil(cursor*95/100)
    if nextPrice>=cursor and nextPrice~=s.price then
      self:Wait(s,"LADDER_COPPER_LIMIT","Шаг в одну медь превышает 5%: ниже лесенку не выставляю");return
    end
    local bridge
    for _,row in ipairs(book.rows) do
      local quantity=row.search_quantity or (row.available_quantity or row.quantity or 0)+(row.owner_quantity or 0)
      if row.unit_price<cursor and row.unit_price>=nextPrice and quantity>0 then
        bridge=math.min(bridge or row.unit_price,row.unit_price)
      end
    end
    if not bridge then return nextPrice,s.keep end
    cursor=bridge
    if cursor<=s.price then return end
  end
  self:Wait(s,"LADDER_LIMIT","Слишком много ступеней: уменьшите снижение от рынка")
end
function T:SmartCompetitorPrice(s,book) return nil end
function T:Observe(item,rows,key,commodity,api,audit)
  local book={rows=C:Clone(rows),at=C:Now(),api=api,audit=C:Clone(audit),foreign=0,own=0,signature={},key=C:Clone(key or rows[1] and rows[1].item_key or C_AuctionHouse.MakeItemKey(item))}
  if commodity==nil and rows[1] then commodity=rows[1].commodity end
  if commodity~=nil then self.searchTypes[C.Sniper:Key(book.key)]=commodity end
  for _,row in ipairs(rows) do
    if row.ownership_known then
      book.own=book.own+(row.owner_quantity or 0)
      if not row.owned and (row.available_quantity or row.quantity)>0 then
        book.foreign=book.foreign+(row.available_quantity or row.quantity)
        book.minimum=math.min(book.minimum or row.unit_price,row.unit_price)
        book.signature[#book.signature+1]=priceKey(row)
      end
    end
  end
  table.sort(book.signature);book.signature=table.concat(book.signature,"|")
  self.prices[item]=book
  if book.minimum and self.db.metrics then
    self.db.metrics.prices=self.db.metrics.prices or {}
    self.db.metrics.prices[tostring(item)]={price=book.minimum,at=book.at}
  end
  for _,s in pairs(self.db.strategies) do if s.kind=="trap" and s.item_id==item and self:StrategyEnabled(s) then self:SmartObserve(s,book) end end
  for _,s in pairs(self.db.strategies) do if s.item_id==item and self:StrategyEnabled(s) then
    local snapshot={at=book.at,api=book.api,audit=C:Clone(book.audit),key=C:Clone(book.key),price=s.price,minimum=book.minimum,foreign=0,own=0,unknown=0,rows={}}
    for i,row in ipairs(book.rows) do
      if row.unit_price<=s.price then
        if not row.ownership_known then snapshot.unknown=snapshot.unknown+(row.search_quantity or row.quantity or 0)
        elseif not row.owned then snapshot.foreign=snapshot.foreign+(row.available_quantity or row.quantity or 0) end
      end
      if row.unit_price==s.price then snapshot.own=snapshot.own+(row.owner_quantity or 0) end
      if i<=12 then snapshot.rows[#snapshot.rows+1]={auction_id=row.auction_id,price=row.unit_price,
        quantity=row.available_quantity or row.quantity,owned=row.owned,ownership_known=row.ownership_known,owner_quantity=row.owner_quantity,
        account_present=row.account_present,commodity=row.commodity,search_quantity=row.search_quantity} end
    end
    local _,reserveOwn=self:MarketBait(s,book);snapshot.reserve_own=reserveOwn
    snapshot.reserve=math.max(0,(s.keep or 0)-reserveOwn)
    s.last_market=snapshot
  end end
  for _,s in pairs(self.db.strategies) do if self:StrategyEnabled(s) and s.kind=="sell" and s.item_id==item then
    self:SaleObserve(s,book)
    local q=self.db.sale_queue
    if q and q.running and q.current==s.id then
      q.checked=book.api=="SendSearchQuery" and book.audit and book.audit.result_after_call==true and book.audit.sale_visit==q.visit or false
    end
  end end
  self:ResourceTick(true)
end
function T:OwnsSearch()
  if not self.db or not self.db.enabled or not C.Adapter:Open() then return false end
  for _,s in pairs(self.db.strategies) do if self:StrategyEnabled(s) and (s.kind~="trap" or self:RemainingGoal(s)>0) then return true end end
  return false
end
function T:SearchDue()
  if not self:OwnsSearch() or not self:Active() or self.action or C.db.pending or self.search then return false end
  return GetTime()>=(self.nextSearch or 0)
end
function T:OwnRefreshDue()
  local now=GetTime()
  if not self.ownReady then return now-(self.ownedAsked or -100)>=2,"initial",0 end
  -- The first search after posting a bait must see competing supply before
  -- spending another request on a book we can also update from events.
  if self.urgentSearch or self:UmoGoal() then return false end
  if self.ownRefreshAfter and now>=self.ownRefreshAfter and now-(self.ownedAsked or -100)>=2 then
    return true,self.ownRefreshReason or "changed",0
  end
  local interval=30
  for _,s in pairs(self.db.strategies) do
    if s.kind=="sell" and self:StrategyEnabled(s) then interval=5;break end
  end
  local updated=math.max(self.ownedAsked or -100,self.ownedUpdated or -100)
  return now-updated>=interval,"periodic",interval
end
function T:InvalidateOwn(reason)
  self.ownRefreshAfter=math.min(self.ownRefreshAfter or math.huge,GetTime()+.5)
  self.ownRefreshReason=reason
end
function T:NoteAuctionCancel(id)
  if not id then return end
  self.cancelIntents=self.cancelIntents or {}
  for key,at in pairs(self.cancelIntents) do if GetTime()-at>120 then self.cancelIntents[key]=nil end end
  self.cancelIntents[tostring(id)]=GetTime()
  for _,s in pairs(self.db.strategies) do
    local listing=s.listings and s.listings[tostring(id)]
    if listing then listing.cancel_requested_at=C:Now() end
  end
  self:Record("auction_cancel_requested",{auction_id=tostring(id)})
end
function T:CancelWasRequested(id)
  for _,s in pairs(self.db.strategies) do
    local listing=s.listings and s.listings[tostring(id)]
    if listing and listing.cancel_requested_at and C:Now()-listing.cancel_requested_at<=120 then return true end
  end
  local at=self.cancelIntents and self.cancelIntents[tostring(id)]
  return at and GetTime()-at<=120 or false
end
function T:SaleServerRemoved(s,id,listing)
  local quantity=listing.remaining or 0
  if listing.returned or quantity<=0 then return end
  -- Forever emits AUCTION_CANCELED for a sale as well. Require both the
  -- unsolicited removal event and a fresh owned-book absence; never infer a
  -- sale merely from an ordinary missing cache row, or after local CancelAuction.
  listing.remaining=0;s.sold=(s.sold or 0)+quantity
  self:Record("sale_observed",{strategy=s.id,auction_id=id,quantity=quantity,verification="forever_server_removal"})
  self:SaleRecord("sale_removal_resolved",{strategy=s.id,auction_id=id,quantity=quantity,
    verification="forever_server_removal",cancel_requested=false})
  self:SaleSold(s,quantity,id,listing)
  self:StatsSale(s,listing,listing.original_quantity or quantity)
  s.listings[id]=nil
  if self:SaleCycleSold(s)>=s.total then
    s.enabled=false;self:Wait(s,"SALE_COMPLETE","Продажа завершена: "..self:SaleCycleSold(s).." шт.")
    self:SaleRecord("sale_complete",{strategy=s.id,item_id=s.item_id,sold=self:SaleCycleSold(s),total=s.total})
  end
end
function T:AuctionRemoved(event,ref,confirmedReturn)
  if self:CrawlerAuctionRemoved(event,ref,confirmedReturn) then return end
  local id=ref and tostring(ref)
  local owned=id and self.own[id]
  local affected={};local classification=owned and "owned" or "unrelated"
  if owned and owned.itemKey then affected[owned.itemKey.itemID]=true end
  local refresh=false
  for _,s in pairs(self.db.strategies) do
    local row=id and s.listings[id]
    if row then
      if classification=="unrelated" then classification=row.returned and "duplicate" or "owned" end
      if not row.returned then
        if s.kind=="sell" and event=="AUCTION_CANCELED" and not confirmedReturn and not self:CancelWasRequested(id) then
          affected[s.item_id]=true;classification="owned_removal_pending"
          if not row.removal_pending then
            row.removal_pending={at=GetTime(),ready=false}
            self:SaleRecord("sale_removal_pending",{strategy=s.id,auction_id=id,quantity=row.remaining,event=event})
            local scope=self.scope
            -- Secure hooks run after the API returns, so wait until the event
            -- batch ends before deciding whether a local cancel was requested.
            C_Timer.After(0,function()
              if T.scope~=scope or s.listings[id]~=row or row.returned then return end
              if T:CancelWasRequested(id) then row.removal_pending=nil;T:AuctionRemoved(event,id,true)
              else row.removal_pending.ready=true;T:InvalidateOwn("server_removed") end
            end)
          end
        else
        if s.kind=="sell" then
          s.returned_quantity=(s.returned_quantity or 0)+(row.remaining or 0)
          if self:SaleListingInCycle(s,row) then
            s.sale_cycle.returned=s.sale_cycle.returned+(row.remaining or 0)
            if not s.sale_state then self:ResetSaleObservation(s) end
            local state=s.sale_state
            if row.sale_front_id==state.front_id then
              state.front_target=math.max(0,(state.front_target or s.portion)-(row.remaining or 0))
              state.batch_quantity=0;state.refill_quantity=0
              self:SaleRecord("sale_front_cancelled",{strategy=s.id,cycle=s.sale_cycle.id,front=state.front_id,
                auction_id=id,quantity=row.remaining or 0,event=event})
            end
          end
          self:SaleRecord("sale_returned",{strategy=s.id,auction_id=id,quantity=row.remaining or 0,event=event,
            cycle=row.sale_cycle_id,current_cycle=self:SaleListingInCycle(s,row)==true})
        end
        self:MetricsReturn(s,row)
        row.returned=true;row.remaining=0;s.needs_post=true;affected[s.item_id]=true
        end
      end
    end
  end
  if owned then self.own[id]=nil end
  -- A cancellation for a visible foreign lot invalidates that item's book,
  -- not our complete list of auctions. Unrelated IDs need no request.
  if id then
    for item,book in pairs(self.prices) do
      for _,row in ipairs(book.rows) do if tostring(row.auction_id)==id then
        affected[item]=true
        if classification=="unrelated" then classification="market" end
        break
      end end
    end
  else
    classification="unidentified"
    for _,s in pairs(self.db.strategies) do if self:StrategyEnabled(s) then affected[s.item_id]=true end end
  end
  local activeItems={}
  for _,s in pairs(self.db.strategies) do if affected[s.item_id] and self:StrategyEnabled(s) then
    activeItems[s.item_id]=true;s.checked=nil
    if s.kind=="sell" then refresh=true
    elseif not self.urgentSearch then self.urgentSearch=s.id end
  end end
  for item in pairs(affected) do self.prices[item]=nil end
  if next(activeItems) then
    self.nextSearch=GetTime()
    local q=self.search
    if q and q.kind=="detail" and activeItems[q.strategy.item_id] then q.invalidated="auction_removed" end
    -- Submitted purchases/quotes retain their own result and price checks.
    -- Only an unsubmitted action built from the invalidated book is discarded.
    local action=self.action
    if action and not C.db.pending then
      local s=action.strategy_id and self.db.strategies[action.strategy_id]
      local item=action.item_id or action.lot and action.lot.item_id or s and s.item_id
      if activeItems[item] then self.action=nil end
    end
  end
  if refresh then self:InvalidateOwn(event=="AUCTION_CANCELED" and "cancelled_sale" or "expired_sale") end
  C.AHDiagnostics:Safe("OwnershipEvent",event,ref,classification,refresh)
end
function T:SearchTick()
  self:SaleQueueTick()
  if self.search then
    local q=self.search
    if C.TradingFlow and C.TradingFlow:Running() and C.TradingFlow.mail_requested and q.flow_token and q.more then
      if q.ticket then C.AHDiagnostics:Safe("Finish",q.ticket,"flow_mail_priority") end
      self.search=nil;return
    end
    if q.more and C.Sniper:CanSend(true,q.strategy) then
      local name,ref=q.more,q.ref;q.more=nil;q.pages=q.pages+1
      q.wire_response_ms=nil;q.response_at=nil;q.server_notice=nil;q.server_notice_ms=nil;q.pending_result=nil
      q.in_call=true;local ok,_,ticket=C.Adapter:Call(name,ref);q.in_call=false;q.ticket=ticket or q.ticket
      if not ok then self:SaleQueueAdvance(q.strategy,"search_not_sent");self.search=nil end
    end
    -- Forever can acknowledge a search without publishing its result update
    -- after a failed purchase. Do not trade from that cache or wait 10+2 s.
    -- Abandon this read and request a fresh book through the normal limiter.
    local missingResult=q.kind=="detail" and q.response_at and GetTime()-q.response_at>=.5
      and not q.pending_result and not q.more
    if self.search==q and (missingResult or GetTime()-q.started>10) then
      local reason=missingResult and "missing_result_after_response" or "search_timeout"
      if q.ticket then C.AHDiagnostics:Safe("Finish",q.ticket,reason) end
      if q.crawler then self:CrawlerSearchFailed(q,reason) end
      if q.crawler_lookup then self:CrawlerLookupFailed(q,"Нет ответа аукциона; повторю автоматически") end
      self:SaleQueueAdvance(q.strategy,reason)
      self.search=nil;self.nextSearch=GetTime()+((self.db.sale_queue.running or missingResult) and 0 or 2)
      if q.strategy then
        q.strategy.checked=nil;self.urgentSearch=q.strategy.id
        if q.priority=="after_purchase" then self.followupSearch=q.strategy.id end
      end
      self:Record("search_retry",{strategy=q.strategy and q.strategy.id,reason=reason,
        request_id=q.ticket and q.ticket.row.id,elapsed_ms=math.floor((GetTime()-q.started)*1000)})
      if not missingResult then self:Notice("Нет ответа на проверку стратегии") end
    end
    return
  end
  if C.MarketCollector:WantsTurn() then return end
  if not self:SearchDue() or C.Sniper.current then return end
  local selected
  for _,s in pairs(self.db.strategies) do
    if self:StrategyEnabled(s) and C.Sniper:CanSend(true,s) and (not selected or (s.checked or -100)<(selected.checked or -100)) then selected=s end
  end
  if not selected then return end
  local followup=self:FollowupGoal()
  if followup and C.Sniper:CanSend(true,followup) then selected=followup else followup=nil end
  local urgent=self.urgentSearch and self.db.strategies[self.urgentSearch]
  if not followup and urgent and self:StrategyEnabled(urgent) and C.Sniper:CanSend(true,urgent) then
    if self.lastUrgentSearch~=urgent.id or selected.id==urgent.id then selected=urgent end
  elseif not followup then self.urgentSearch=nil;urgent=nil end
  local umo=self:UmoGoal()
  if umo and C.Sniper:CanSend(true,umo) then selected=umo;followup=nil end
  if not followup and self:StrategyAction() then return end
  if self.db.sale_queue.running and self.db.sale_queue.advance then self:SaleQueueTick();return end
  if selected.kind=="sell" and not self:StrategyEnabled(selected) then return end
  local refresh,refreshReason,refreshInterval=self:OwnRefreshDue()
  if not followup and C_AuctionHouse.QueryOwnedAuctions and refresh then
    self.ownedAsked=GetTime();self.search={kind="owned",started=GetTime()}
    local ok,_,ticket=C.Adapter:Call("QueryOwnedAuctions",{})
    if ticket then ticket.row.refresh_reason=refreshReason;ticket.row.refresh_interval_ms=refreshInterval*1000 end
    if not ok then self.search=nil end
    return
  end
  local key=C_AuctionHouse.MakeItemKey(selected.item_id)
  local location=self:Bag(selected.item_id)
  if location and C_AuctionHouse.GetItemKeyFromItem then key=C_AuctionHouse.GetItemKeyFromItem(location) or key end
  self.search={kind="detail",strategy=selected,key=key,started=GetTime(),pages=0}
  if self:SaleQueueActive(selected) then self.search.sale_visit=self.db.sale_queue.visit end
  self.lastUrgentSearch=urgent and selected.id==urgent.id and urgent.id or nil
  if urgent and (not followup or selected.id==urgent.id) then self.urgentSearch=nil end
  selected.checked=GetTime();selected.last_search_at=GetTime();C.Sniper.lastSend=GetTime();self.nextSearch=GetTime()
  local commodity=self.searchTypes[C.Sniper:Key(key)]
  local info=C_AuctionHouse.GetItemKeyInfo(key)
  if commodity==nil and info and type(info.isCommodity)=="boolean" then commodity=info.isCommodity end
  -- Request the server explicitly, as Auctionator does. Same-call cache events
  -- are ignored; only a matching result after this API call can complete it.
  local q=self.search;q.api="SendSearchQuery";q.commodity=commodity;q.in_call=true
  local window=self:UmoWindow(selected);q.umo_token=window and window.token
  self.lastSearchSource="strategy"
  q.priority=followup and "after_purchase" or nil
  local previous=selected.last_purchase
  if previous and (not previous.first_search_ms or followup) then
    q.previous_purchase=previous;q.after_purchase_ms=math.floor((GetTime()-previous.at)*1000)
  end
  local ok,_,ticket=C.Adapter:Call("SendSearchQuery",key,{{sortOrder=Enum.AuctionHouseSortOrder.Price,reverseSort=false}},true)
  q.in_call=false;q.ticket=ticket
  if ticket then ticket.row.priority=q.priority end
  if ticket and q.previous_purchase then
    ticket.row.previous_purchase_attempt=q.previous_purchase.attempt_id
    ticket.row.after_purchase_ms=q.after_purchase_ms
    ticket.row.priority=followup and "after_purchase" or nil
  end
  if ok and q.previous_purchase and not q.previous_purchase.first_search_ms then q.previous_purchase.first_search_ms=q.after_purchase_ms end
  if ok and followup and self.followupSearch==selected.id then self.followupSearch=nil end
  if not ok then self:SaleQueueAdvance(selected,"search_not_sent");self.search=nil end
end
function T:OwnChanged()
  if not C_AuctionHouse.GetNumOwnedAuctions or not C_AuctionHouse.GetOwnedAuctionInfo then return end
  local rows={}
  local version=GetBuildInfo and GetBuildInfo()
  local foreverClient=type(version)=="string" and version:match("^1%.60%.")
  for i=1,C_AuctionHouse.GetNumOwnedAuctions() do
    local info=C_AuctionHouse.GetOwnedAuctionInfo(i)
    if info and info.auctionID and info.itemKey then rows[tostring(info.auctionID)]=C:Clone(info) end
  end
  self:CrawlerOwnChanged(rows,foreverClient)
  self.own=rows;self.ownReady=true;self.ownedUpdated=GetTime()
  self.ownRefreshAfter=nil;self.ownRefreshReason=nil
  for _,s in pairs(self.db.strategies) do
    for id,listing in pairs(s.listings) do
      local info=rows[id]
      if info then
        local sold=Enum and Enum.AuctionStatus and info.status==Enum.AuctionStatus.Sold
        local remaining=sold and 0 or info.quantity
        if type(remaining)=="number" and remaining>=0 and remaining<listing.remaining then
          local quantity=listing.remaining-remaining
          s.sold=s.sold+quantity;listing.remaining=remaining;s.needs_post=true
          self:Record("sale_observed",{strategy=s.id,auction_id=id,quantity=quantity})
          if s.kind=="sell" then
            self:SaleSold(s,quantity,id,listing)
            if self:SaleCycleSold(s)>=s.total then
              s.enabled=false;self:Wait(s,"SALE_COMPLETE","Продажа завершена: "..self:SaleCycleSold(s).." шт.")
              self:SaleRecord("sale_complete",{strategy=s.id,item_id=s.item_id,sold=self:SaleCycleSold(s),total=s.total})
            end
          end
          local original=listing.original_quantity or listing.remaining+quantity
          listing.original_quantity=original
          self:StatsSale(s,listing,original-remaining)
          if remaining==0 then self:SmartFastSale(s,listing) end
          if remaining==0 then s.listings[id]=nil end
        end
      elseif s.kind=="sell" and listing.removal_pending and listing.removal_pending.ready and not self:CancelWasRequested(id)
        and foreverClient then
        self:SaleServerRemoved(s,id,listing)
      elseif s.kind=="trap" and C:Now()-(listing.created_at or 0)>=3 then
        -- Absence from the refreshed owned book ends a bait listing, but does not prove a sale.
        local original=listing.original_quantity or listing.remaining
        self:StatsAdd(s,"uncertain_bait",math.max(0,original-math.max(listing.stats_sold or 0,original-listing.remaining)))
        self:MetricsSold(s,listing,original,true)
        listing.returned=true;listing.remaining=0;s.listings[id]=nil
        self:Record("bait_disappeared",{strategy=s.id,auction_id=id})
      end
    end
    if s.kind=="sell" and s.sale_cycle then
      local active,missing=0,0;local missingIDs={}
      for id,listing in pairs(s.listings) do if self:SaleListingInCycle(s,listing) and (listing.remaining or 0)>0 then
        local info=rows[id]
        if info and not (Enum and Enum.AuctionStatus and info.status==Enum.AuctionStatus.Sold) then
          active=active+math.min(listing.remaining,info.quantity or 0)
        elseif not info then
          missing=missing+listing.remaining;if #missingIDs<8 then missingIDs[#missingIDs+1]=id end
        end
      end end
      local cycle=s.sale_cycle
      if cycle.active_quantity~=active or cycle.missing_quantity~=missing then
        self:SaleRecord("sale_owned_sync",{strategy=s.id,cycle=cycle.id,active_quantity=active,missing_quantity=missing,missing_ids=missingIDs})
      end
      cycle.active_quantity=active;cycle.missing_quantity=missing
    end
  end
  for _,s in pairs(self.db.strategies) do if s.kind=="sell" and s.sale_restart_requested then self:SaleRetryMissing(s) end end
end
function T:OwnQuantity(s)
  if not self.ownReady then return nil end
  local quantity=0
  for _,info in pairs(self.own) do
    if info.itemKey.itemID==s.item_id and not (Enum and Enum.AuctionStatus and info.status==Enum.AuctionStatus.Sold) then quantity=quantity+(info.quantity or 0) end
  end
  -- Newly posted listings may not have reached the owned-auction cache yet.
  for id,row in pairs(s.listings) do if not self.own[id] and not row.returned then quantity=quantity+(row.remaining or 0) end end
  return quantity
end
function T:MarketBait(s,book)
  local quantity,owned=0,0
  for _,row in ipairs(book and book.rows or {}) do if row.unit_price<=s.price then
    quantity=quantity+(row.search_quantity or (row.available_quantity or row.quantity or 0)+(row.owner_quantity or 0))
    if row.ownership_known then owned=owned+(row.owner_quantity or 0) end
  end end
  return quantity,owned
end
function T:TrackedBait(s)
  for _,row in pairs(s.listings) do
    if not row.returned and (row.remaining or 0)>0 and row.price<=s.price then return true end
  end
  for _,row in pairs(self.own) do
    if row.itemKey.itemID==s.item_id and (row.unitPrice or row.buyoutAmount or math.huge)<=s.price
      and (row.quantity or 0)>0 and not (Enum and Enum.AuctionStatus and row.status==Enum.AuctionStatus.Sold) then return true end
  end
  return false
end
function T:BaitQuantity(s)
  if not self.ownReady then return nil end
  local quantity=0
  for _,info in pairs(self.own) do
    if info.itemKey.itemID==s.item_id and (info.unitPrice or info.buyoutAmount)==s.price
      and not (Enum and Enum.AuctionStatus and info.status==Enum.AuctionStatus.Sold) then quantity=quantity+(info.quantity or 0) end
  end
  for id,row in pairs(s.listings) do
    if not self.own[id] and not row.returned and row.price==s.price then quantity=quantity+(row.remaining or 0) end
  end
  local book=self.prices[s.item_id]
  if book and C:Now()-book.at<=2 then
    local observed=0
    for _,row in ipairs(book.rows) do if row.unit_price==s.price then observed=observed+(row.owner_quantity or 0) end end
    -- A completed detail search supersedes the older owned-auction cache.
    -- Otherwise a sold bait would remain a phantom reserve until the next poll.
    quantity=observed
  end
  return quantity
end
function T:BaitPresent(s,book)
  if not book or C:Now()-book.at>2 then return nil end
  local competitor=self:SmartCompetitorPrice(s,book)
  for _,row in ipairs(book.rows) do
    if s.smart then
      if not row.ownership_known and row.unit_price<=s.price and (row.search_quantity or row.quantity or 0)>0 then return true end
      if row.unit_price<=s.price and row.unit_price~=competitor and (row.available_quantity or row.quantity or 0)>0 and not row.owned then return true end
      if row.unit_price==s.price and (row.owner_quantity or 0)>0 then return true end
    elseif row.unit_price<=s.price and (row.search_quantity or (row.available_quantity or row.quantity or 0)+(row.owner_quantity or 0))>0 then return true end
  end
  return (self:BaitQuantity(s) or 0)>0
end
function T:Bag(item)
  if not C_Container or not ItemLocation or not ItemLocation.CreateFromBagAndSlot then return end
  for bag=0,(NUM_BAG_SLOTS or 4)+1 do
    local count=C_Container.GetContainerNumSlots(bag) or 0
    for slot=1,count do
      local info=C_Container.GetContainerItemInfo(bag,slot)
      if info and info.itemID==item and not info.isLocked and not info.isBound then
        return ItemLocation:CreateFromBagAndSlot(bag,slot),info.stackCount or 1
      end
    end
  end
end
function T:PostDeposit(s,commodity,location,quantity)
  local fn=commodity and C_AuctionHouse.CalculateCommodityDeposit or C_AuctionHouse.CalculateItemDeposit
  if not fn then self:Wait(s,"NO_DEPOSIT_API","Клиент не поддерживает расчёт залога для этого предмета");return end
  local ok,deposit=pcall(fn,commodity and s.item_id or location,1,quantity)
  if not ok or not C:Integer(deposit,true) then
    self:Wait(s,"DEPOSIT_PENDING","Игра ещё не вернула залог для предмета")
    if C_Item and C_Item.RequestLoadItemDataByID and GetTime()>=(s.load_after or 0) then
      s.load_after=GetTime()+1;C_Item.RequestLoadItemDataByID(s.item_id)
    end
    return
  end
  if deposit>GetMoney() then self:Wait(s,"NOT_ENOUGH_DEPOSIT",s.kind=="sell" and "Пауза продажи: недостаточно золота для залога" or "Недостаточно золота для залога приманки");return end
  return deposit
end
function T:PostStock(s,commodity,location,stack)
  if s.kind~="sell" or not commodity or not C_AuctionHouse.GetAvailablePostCount then return stack end
  local count=0
  for bag=0,(NUM_BAG_SLOTS or 4)+1 do
    for slot=1,(C_Container.GetContainerNumSlots(bag) or 0) do
      local info=C_Container.GetContainerItemInfo(bag,slot)
      if info and info.itemID==s.item_id and not info.isLocked and not info.isBound then count=count+(info.stackCount or 1) end
    end
  end
  -- PostCommodity takes an item location plus a total quantity across bags, as
  -- Auctionator does. GetAvailablePostCount remains the game's authoritative cap.
  return math.min(count,C_AuctionHouse.GetAvailablePostCount(location) or 0)
end
function T:PostPlan(s,quantity,price,bait)
  local own=self:OwnQuantity(s)
  if own==nil then self:Wait(s,"OWNED_PENDING","Проверяю свои лоты перед выставлением приманки");return end
  if not self:StrategyEnabled(s) or quantity<=0 then return end
  if bait and not self:SmartPostingAllowed(s) then return end
  if not bait and s.kind~="sell" and own+quantity>s.max_active then self:Wait(s,"POST_LIMIT","Достигнут максимум одновременно выставленных единиц");return end
  if not bait and C:Now()-(s.last_post or -10000)<s.cooldown then return end
  local location,stack=self:Bag(s.item_id)
  if not location then
    if s.kind=="trap" then self:ResourceTick(true)
    else self:Wait(s,"NO_STOCK","Пауза продажи: нет свободных предметов в сумках") end
    return
  end
  local book=self.prices[s.item_id]
  if not bait and C_AuctionHouse.GetItemKeyFromItem and book and not C.Adapter:KeyEqual(C_AuctionHouse.GetItemKeyFromItem(location),book.key) then return end
  if C_AuctionHouse.IsSellItemValid and not C_AuctionHouse.IsSellItemValid(location,false) then self:Wait(s,"NOT_AUCTIONABLE","Предмет из сумок нельзя выставить на аукцион");return end
  local status=C_AuctionHouse.GetItemCommodityStatus and C_AuctionHouse.GetItemCommodityStatus(location)
  if not Enum.ItemCommodityStatus or status==nil then self:Wait(s,"ITEM_TYPE_PENDING","Клиент ещё не сообщил тип выставляемого товара");return end
  local commodity=status==Enum.ItemCommodityStatus.Commodity
  quantity=math.min(quantity,self:PostStock(s,commodity,location,stack),commodity and quantity or 1)
  if C_AuctionHouse.GetAvailablePostCount then quantity=math.min(quantity,C_AuctionHouse.GetAvailablePostCount(location) or 0) end
  if quantity<=0 then self:Wait(s,"POST_UNAVAILABLE","Игра пока не разрешает выставить этот предмет");return end
  local deposit=self:PostDeposit(s,commodity,location,quantity)
  if not deposit then return end
  if bait and GetMoney()-deposit<s.price then self:Wait(s,"NO_PURCHASE_FUNDS","Приманка не выставляется: нет денег на выкуп одной единицы");return end
  s.wait_code=nil;s.wait_reason=nil
  return self:Queue({kind="post",strategy_id=s.id,item_id=s.item_id,quantity=quantity,price=price,
    commodity=commodity,bait=bait,location=location,label=(bait and "Выставить приманку: " or "Выставить порцию: ") .. C.Items:Name(s.item_id) .. " × " .. quantity})
end
function T:PurchaseResaleReference(s,book)
  if not book or C:Now()-book.at>2 then return end
  for _,row in ipairs(book.rows) do if row.item_id~=s.item_id or row.item_key and row.item_key.itemID~=s.item_id then return end end
  local finding=self:CrawlerAssess(book.rows)
  if finding then for _,price in ipairs(finding.levels) do if price>finding.ceiling and price>s.price then return price end end end
  local price=self:CrawlerSalePrice({item_id=s.item_id,rows=book.rows})
  if price and price>s.price then return price end
end
function T:StrategyAction(preferred)
  self:SaleQueueTick()
  self:ApplySavedSettings()
  if self.db.rotation.running and (self.db.rotation.advance or not self.db.rotation.current) then
    local current=self.db.strategies[self.db.rotation.current or ""];local w=self:UmoWindow(current)
    if not w or w.phase=="restore" then return end
  end
  if C.MarketCollector.requested_at or C.MarketCollector.packing or C.MarketCollector:WantsTurn() then return end
  local umo=self:UmoGoal()
  if umo then
    if self:UmoPlan(umo,self.prices[umo.item_id]) then return true end
    local w=self:UmoWindow(umo);if w and w.phase~="restore" then return end
  end
  preferred=preferred or self.followupResult;self.followupResult=nil
  local priority=preferred and self.db.strategies[preferred]
  if priority and self:StrategyEnabled(priority) and self:RemainingGoal(priority)>0 then
    local book=self.prices[priority.item_id]
    if not book or C:Now()-book.at>2 then
      self.followupSearch=priority.id;self.nextSearch=GetTime();return
    end
  else preferred=nil end
  local strategies={};for _,s in pairs(self.db.strategies) do strategies[#strategies+1]=s end
  table.sort(strategies,function(a,b)
    if preferred and (a.id==preferred)~=(b.id==preferred) then return a.id==preferred end
    return (a.last_action or 0)<(b.last_action or 0)
  end)
  for pass=1,2 do
  for _,s in ipairs(strategies) do if self:StrategyEnabled(s) and s.market==C.db.current_market then
    if s.price_probe and GetTime()>s.price_probe.until_time then s.price_probe=nil end
    local book=self.prices[s.item_id]
    local priced=not s.smart or s.smart_state and s.smart_state.base
    local umoWindow=self:UmoWindow(s)
    local ownAt=s.kind=="trap" and self:BaitQuantity(s)
    local paused=s.smart_state and s.smart_state.pause_until and C:Now()<s.smart_state.pause_until
    if pass==2 and not umoWindow and not paused and not s.bait_draining and not self.urgentSearch and s.kind=="trap" and priced and self:RemainingGoal(s)>0 and book and C:Now()-book.at<=2 then
      local price,quantity
      if s.smart or s.smart_ladder then price,quantity=self:SmartLadderPlan(s,book)
      elseif not self:BaitPresent(s,book) and (ownAt or 0)<s.keep then price=s.price;quantity=s.keep-(ownAt or 0) end
      if price and self:PostPlan(s,quantity,price,true) then return true end
    end
    if priced and book and C:Now()-book.at<=2 then
      if pass==1 and not umoWindow and s.kind=="trap" and self:RemainingGoal(s)>0 then
        local _,reserveOwn=self:MarketBait(s,book);ownAt=reserveOwn
        -- Commodity purchases select a quantity from the cheapest pool, not an AuctionID.
        local competitor=book.rows[1] and not book.rows[1].commodity and self:SmartCompetitorPrice(s,book)
        local available,total,maxPrice=0,0,0
        for _,row in ipairs(book.rows) do
          if row.ownership_known and not row.owned and row.unit_price<=s.price and row.unit_price~=competitor then available=available+(row.available_quantity or row.quantity) end
        end
        local take=math.min(math.max(0,available-math.max(0,s.keep-ownAt-(competitor and 1 or 0))),self:RemainingGoal(s),1000000)
        local probe=s.price_probe
        if probe then take=math.min(take,1) end
        if self:SmartCompetitorPrice(s,book) and available==1 then take=0 end
        local left=take;local chosen=0;local funds=GetMoney()
        for _,row in ipairs(book.rows) do
          if row.ownership_known and not row.owned and row.unit_price<=s.price and row.unit_price~=competitor and left>0 then
            local n=math.min(left,row.available_quantity or row.quantity,math.floor(math.max(0,funds-total)/row.unit_price))
            total=total+n*row.unit_price;chosen=chosen+n
            if n>0 then maxPrice=math.max(maxPrice,row.unit_price) end
            left=left-n
            if n<(row.available_quantity or row.quantity) and left>0 then break end
          end
        end
        take=chosen;left=0
        if take>0 and left==0 and book.rows[1] and not book.rows[1].commodity then
          for _,row in ipairs(book.rows) do
            if row.ownership_known and not row.owned and row.unit_price<=s.price and row.unit_price~=competitor and row.auction_id and row.unit_price<=GetMoney() then
              local lot={resale_reference=self:PurchaseResaleReference(s,book),reference_at=book.at,reference_source="above_bait",identity=s.id .. ":" .. row.auction_id,rule_id=s.id,item_id=s.item_id,key=C:Clone(row.item_key),
                commodity=false,auction_id=row.auction_id,quantity=1,cost=row.unit_price,unit_price=row.unit_price,limit=s.price,at=book.at}
              self:Queue({kind="buy",rule_id=s.id,strategy_id=s.id,lot=lot,label="Выкуп ловушки: 1 шт."});return true
            end
          end
        elseif take>0 and left==0 and total<=GetMoney() then
          local lot={resale_reference=self:PurchaseResaleReference(s,book),reference_at=book.at,reference_source="above_bait",identity=s.id .. ":" .. self.db.request,rule_id=s.id,item_id=s.item_id,key=C_AuctionHouse.MakeItemKey(s.item_id),
            commodity=true,quantity=take,cost=total,unit_price=maxPrice,limit=s.price,at=book.at,price_probe=probe~=nil}
          if book.rows[1] and book.rows[1].commodity then
            s.wait_code=nil;s.wait_reason=nil
            self:Queue({kind="buy",rule_id=s.id,strategy_id=s.id,lot=lot,label="Выкуп ловушки: " .. take .. " шт."});return true
          end
        end
        if take==0 and available>0 and GetMoney()<s.price then self:Wait(s,"NOT_ENOUGH_GOLD","Недостаточно золота для доступного объёма ловушки")
        elseif self:BaitPresent(s,book) or s.bait_draining then
          local reserve=math.max(0,s.keep-ownAt)
          local unknown=s.last_market and s.last_market.unknown or 0
          if unknown>0 then self:Wait(s,"OWNER_PENDING","Жду подтверждения владельцев лотов: " .. unknown .. " шт. Цена до " .. GetMoneyString(s.price,true))
          else self:Wait(s,"WAITING_SUPPLY","Чужих по цене до " .. GetMoneyString(s.price,true) .. ": " .. available .. " шт.; резерв: " .. reserve .. ". Жду новые предложения") end
        end
      elseif pass==2 and s.kind=="sell" and book and C:Now()-book.at<=2 then
        local q=self.db.sale_queue
        if not q.running or q.checked then
          if self:SalePlan(s,book) then self:SaleCheckResult(s,book,"post_ready");return true end
          self:SaleCheckResult(s,book,"skipped")
          self:SaleQueueAdvance(s,s.wait_code or "no_action")
        end
      end
    end
  end end
  end
end
function T:Post(a)
  local s=self.db.strategies[a.strategy_id]
  local own=s and self:OwnQuantity(s)
  local book=self.prices[a.item_id]
  if not self:StrategyEnabled(s) or own==nil then return false end
  if s.kind=="sell" and self:SaleQueueActive(s) then
    if not self:SaleFreshCheck(s,book) or a.sale_visit~=self.db.sale_queue.visit or a.sale_request_id~=book.audit.request_id
      or not s.sale_state.current_market_price then
      self:Wait(s,"SALE_FRESH_PRICE","Цена или заход изменились; выставление отменено до новой проверки");return false
    end
  end
  if s.kind=="sell" and (not s.sale_state or s.sale_state.phase~="watch" or a.price~=s.sale_state.selected_price
    or a.sale_front_id~=s.sale_state.front_id) then return false end
  if a.bait then
    if not self:SmartPostingAllowed(s) then return false end
    if not book or C:Now()-book.at>2 or self:RemainingGoal(s)==0 then return false end
    if s.smart or s.smart_ladder then
      local price,quantity=self:SmartLadderPlan(s,book)
      if a.price~=price or a.quantity>(quantity or 0) then return false end
    elseif self:BaitPresent(s,book) or a.price~=s.price or a.quantity>s.keep-(self:BaitQuantity(s) or 0) then return false end
    local w=self:UmoWindow(s)
    if w and (w.phase~="restore" or a.umo_restore~=w.token) or a.umo_restore and (not w or w.token~=a.umo_restore) then return false end
  elseif (s.kind~="sell" and own+a.quantity>s.max_active) or not book or C:Now()-book.at>2 or a.price<s.price or (not (s.kind=="trap" and s.unlimited) and self:Committed(s)+a.quantity>s.total) then return false end
  local location,stack=self:Bag(a.item_id)
  if not location or self:PostStock(s,a.commodity,location,stack)<a.quantity then
    self:Wait(s,"BAG_CHANGED",s.kind=="sell" and "Предметы переместились или заняты; повторно проверяю запас продажи" or "Приманка в сумках переместилась или занята. Повторно проверяю запас");return false
  end
  local duration=1
  local deposit=self:PostDeposit(s,a.commodity,location,a.quantity)
  if not deposit or a.bait and GetMoney()-deposit<s.price then return false end
  local p={trading=true,stage="posting",strategy_id=s.id,item_id=a.item_id,quantity=a.quantity,price=a.price,
    deposit=deposit,
    bait_reference=a.bait and self:PurchaseResaleReference(s,book) or nil,bait_reference_checked=a.bait==true,
    commodity=a.commodity,bait=a.bait,umo_restore=a.umo_restore,sale_reason=a.sale_reason,sale_front_id=a.sale_front_id,sale_cycle_id=s.kind=="sell" and s.sale_cycle.id or nil,
    sent=GetTime(),location=location,context=a.context}
  C.db.pending=p;s.last_action=C:Now()
  local ok,warning
  if a.commodity then ok,warning=C.Adapter:Call("PostCommodity",location,duration,a.quantity,a.price)
  else ok,warning=C.Adapter:Call("PostItem",location,duration,a.quantity,nil,a.price) end
  if not ok then self:Record("post_api_error",{strategy=s.id,error=tostring(warning)});self:Unknown("Ошибка вызова выставления");return false end
  if warning==true then p.stage="post_warning";self:Notice("Игра требует подтверждение выставления") end
  return true
end
function T:ConfirmPost()
  if C.db.pending and C.db.pending.crawler_sale then return self:CrawlerConfirmPost() end
  local p=C.db.pending
  if not p or not p.trading or p.stage~="post_warning" or not self:Active() or not C.AuctionContext:Matches(p.context)
    or not C.Adapter:Ready("sniper") or GetTime()-p.sent>15 then return false end
  p.stage="posting"
  local ok
  if p.commodity then ok=C.Adapter:Call("ConfirmPostCommodity",p.location,1,p.quantity,p.price)
  else ok=C.Adapter:Call("ConfirmPostItem",p.location,1,p.quantity,nil,p.price) end
  if not ok then self:Unknown("Подтверждение выставления отклонено") end
  return ok
end
function T:PostCreated(id)
  if C.db.pending and C.db.pending.crawler_sale then return self:CrawlerPostCreated(id) end
  local p=C.db.pending
  if not p or not p.trading or p.external_conflict or p.stage~="posting" then return end
  if not C:Integer(id) then self:Unknown("Игра не сообщила AuctionID выставленного лота");return end
  local s=self.db.strategies[p.strategy_id]
  if p.bait then self:TrapState(s) end
  s.listings[tostring(id)]={remaining=p.quantity,original_quantity=p.quantity,stats_sold=0,price=p.price,created_at=C:Now(),created_uptime=GetTime(),bait=p.bait,
    sale_cycle_id=p.sale_cycle_id,sale_front_id=p.sale_front_id,smart_session=self.smartSession,smart_generation=s.smart_state and s.smart_state.generation or 0};s.last_post=C:Now();s.last_price=p.price;s.needs_post=false
  self:MetricsPost(s,p,s.listings[tostring(id)])
  if not p.bait then s.posted=s.posted+p.quantity
  else self:StatsAdd(s,"bait_posts",1);self:StatsAdd(s,"bait_units",p.quantity);self:SmartPosted(s,p.quantity,p.price) end
  self:Record("posted",{strategy=s.id,auction_id=id,quantity=p.quantity,price=p.price,bait=p.bait,
    series=s.smart_state and s.smart_state.series_posts,series_limit=s.smart_options and s.smart_options.fast_count,
    generation=s.smart_state and s.smart_state.generation})
  if s.kind=="sell" then p.auction_id=id;self:SalePosted(s,p) end
  if p.umo_restore and self:UmoWindow(s) and self.umoWindows[s.id].token==p.umo_restore then self.umoWindows[s.id]=nil;s.wait_code=nil;s.wait_reason=nil end
  C.db.pending=nil;self.action=nil;self.prices[p.item_id]=nil
  if self:StrategyEnabled(s) and not (s.smart_state and s.smart_state.pause_until and C:Now()<s.smart_state.pause_until) then self.urgentSearch=s.id end
  self:SaleQueueAdvance(s,"posted")
  self:Notice("Выставлено " .. p.quantity .. " шт.")
end
function T:ResumeSearchResult(q)
  if not q.pending_result or q.in_call or q.resume_scheduled then return end
  q.resume_scheduled=true
  -- Read the final cache after the response's entire event batch has run.
  C_Timer.After(0,function()
    q.resume_scheduled=nil
    if T.search~=q or not q.pending_result then return end
    local result=q.pending_result;q.pending_result=nil
    C.AHDiagnostics:Safe("OnEvent",result.event,result.ref)
    T:OnEvent(result.event,result.ref)
  end)
end
function T:OnEvent(event,...)
  if not self.db then return end
  local finishedManual=self:ManualEvent(event,...)
  if self:CrawlerLookupEvent(event,...) then return end
  if event=="PLAYER_MONEY" or event=="BAG_UPDATE_DELAYED" then self:ResourceTick(true);return end
  local ref=...
  local q=self.search
  if q and q.kind=="detail" then
    local ticket=q.in_call and C.Adapter.activeDiagnostic or q.ticket
    local row=ticket and ticket.row
    if event=="AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED" then
      if q.in_call then if row then row.synchronous_wire_notice=true end;return end
      q.wire_response_ms=math.floor((GetTime()-q.started)*1000)
      q.response_at=q.response_at or GetTime()
      if row then row.wire_response_ms=q.wire_response_ms;row.wire_association="active_search" end
      self:ResumeSearchResult(q)
      return
    elseif event=="AUCTION_HOUSE_NEW_RESULTS_RECEIVED" and type(ref)=="table" and C.Adapter:KeyEqual(ref,q.key)
      or event=="COMMODITY_SEARCH_RESULTS_RECEIVED" and q.commodity==true then
      if q.in_call then if row then row.synchronous_server_notice=event end;return end
      q.server_notice=event;q.server_notice_ms=math.floor((GetTime()-q.started)*1000)
      q.response_at=q.response_at or GetTime()
      if row then row.server_notice=event;row.server_notice_ms=q.server_notice_ms;row.server_notice_keyed=ref~=nil end
      self:ResumeSearchResult(q)
      return
    end
  end
  if finishedManual and not self.search and not C.db.pending and not self.manualFinancial and not C.Adapter.fullScan
    and (event=="COMMODITY_SEARCH_RESULTS_UPDATED" or event=="ITEM_SEARCH_RESULTS_UPDATED") then
    local item=finishedManual.item;local commodity=event=="COMMODITY_SEARCH_RESULTS_UPDATED"
    local key=commodity and C_AuctionHouse.MakeItemKey(item) or finishedManual.key
    for _,s in pairs(self.db.strategies) do if s.item_id==item and self:StrategyEnabled(s) then
      self:Observe(item,C.Adapter:Results(item,key,commodity),key,commodity,"manual_completed_search",
        {source="manual_completed_search",result_after_call=true})
      break
    end end
  end
  if event=="AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION" then
    self:SmartSaleNotification(...)
    if Enum.AuctionHouseNotification and ref==Enum.AuctionHouseNotification.AuctionSold then
      for _,s in pairs(self.db.strategies) do if s.kind=="sell" and self:StrategyEnabled(s) then self:InvalidateOwn("sale");break end end
    end
  elseif event=="PLAYER_REGEN_ENABLED" and (not self.db.enabled or not C.Adapter:Open()) then self:ReleaseInput()
  elseif event=="AUCTION_HOUSE_SHOW" then
    C.Adapter:InstallAutoRefreshHooks()
    if not (C.TradingFlow and C.TradingFlow:Running()) then self.workerReady=false end;self.control=nil
    local config=C.Automation and C.Automation.config
    if self.db.enabled and config and config.auto_trade then self:BindInput() end
  elseif event=="AUCTION_HOUSE_CLOSED" then
    self.action=nil;self.search=nil;self.prices={};self.ownReady=false
    if not (C.TradingFlow and C.TradingFlow:Running()) then self.workerReady=false;self:ReleaseInput() end;self.control=nil
    if self.manual and self.manual.kind~="buy" and self.manual.kind~="post" then self.manual=nil end
    if C.db.pending and C.db.pending.trading then self:Unknown("Аукцион закрыт во время выставления") end
  elseif event=="AUCTION_HOUSE_THROTTLED_SYSTEM_READY" then self:Tick(.05)
  elseif event=="OWNED_AUCTIONS_UPDATED" then
    self:OwnChanged();if self.search and self.search.kind=="owned" then self.search=nil end
    if self:Active() and not self.action and not self.search and not C.db.pending and not C.Sniper.current then self:StrategyAction() end
  elseif event=="AUCTION_HOUSE_AUCTION_CREATED" then self:PostCreated(ref)
  elseif event=="AUCTION_CANCELED" or event=="AUCTION_HOUSE_AUCTIONS_EXPIRED" then
    self:AuctionRemoved(event,ref)
  elseif event=="AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED" then
    self:SaleQueueAdvance(self.search and self.search.strategy,"search_dropped");self.search=nil;self.nextSearch=GetTime()+(self.db.sale_queue.running and 0 or 2)
  elseif event=="AUCTION_HOUSE_POST_WARNING" then
    if C.db.pending and C.db.pending.trading and C.db.pending.stage=="posting" then C.db.pending.stage="post_warning" end
  elseif event=="ADDON_ACTION_BLOCKED" or event=="ADDON_ACTION_FORBIDDEN" then
    if ref=="CennikAddon" and C.db.pending and C.db.pending.trading then self:Unknown("Защищённый API заблокировал выставление") end
  elseif self.search and self.search.kind=="detail" then
    local q=self.search;local commodity=event=="COMMODITY_SEARCH_RESULTS_UPDATED"
    if (commodity and ref==q.strategy.item_id) or (event=="ITEM_SEARCH_RESULTS_UPDATED" and C.Adapter:KeyEqual(ref,q.key)) then
      q.commodity=commodity
      if q.in_call then q.cache_events=(q.cache_events or 0)+1;return end
      if C.AHDiagnostics.transportObserved and not q.wire_response_ms and not q.server_notice then
        q.pending_result={event=event,ref=ref};return
      end
      if q.invalidated then
        if q.crawler then self:CrawlerSearchFailed(q,"invalidated_result") end
        if q.ticket then q.ticket.row.discarded=q.invalidated end
        self:SaleQueueAdvance(q.strategy,"invalidated_result")
        self.search=nil;self.nextSearch=GetTime();q.strategy.checked=nil
        if q.priority=="after_purchase" then self.followupSearch=q.strategy.id end
        return
      end
      local full=commodity and C_AuctionHouse.HasFullCommoditySearchResults(ref) or not commodity and C_AuctionHouse.HasFullItemSearchResults(ref)
      if not full then
        if q.pages>=10 then
          if q.crawler then self:CrawlerSearchFailed(q,"incomplete_results") end
          self:SaleQueueAdvance(q.strategy,"incomplete_results");self.search=nil;self:Notice("Неполные результаты стратегии; действие не подготовлено");return
        end
        q.more=commodity and "RequestMoreCommoditySearchResults" or "RequestMoreItemSearchResults";q.ref=ref;return
      end
      local audit={request_id=q.ticket and q.ticket.row.id,api=q.api,source="result_after_call",result_after_call=true,
        synchronous_cache_events=q.cache_events or 0,elapsed_ms=math.floor((GetTime()-q.started)*1000),
        server_notice=q.server_notice,server_notice_ms=q.server_notice_ms,wire_response_ms=q.wire_response_ms,
        wire_association=q.wire_response_ms and "active_search" or nil,
        freshness=q.server_notice and "server_notice" or q.wire_response_ms and "transport_response" or "unverified_async_result"}
      audit.sale_visit=q.sale_visit;audit.umo_token=q.umo_token;audit.flow_token=q.flow_token
      if q.previous_purchase then
        audit.previous_purchase_attempt=q.previous_purchase.attempt_id
        audit.after_purchase_search_ms=q.after_purchase_ms
        audit.after_purchase_result_ms=math.floor((GetTime()-q.previous_purchase.at)*1000)
        if q.ticket then q.ticket.row.after_purchase_result_ms=audit.after_purchase_result_ms end
      end
      if q.ticket then q.ticket.row.result_after_call=true;q.ticket.row.search_elapsed_ms=audit.elapsed_ms end
      self.search=nil
      if q.priority=="after_purchase" then self.followupResult=q.strategy.id end
      if q.crawler then
        audit.search_started=q.started;audit.result_monotonic=GetTime();audit.crawler_visit=q.crawler_visit
        local extractStarted=self:CrawlerProfileMS()
        local rows=C.Adapter:Results(q.strategy.item_id,q.key,commodity)
        audit.extract_ms=math.max(0,self:CrawlerProfileMS()-extractStarted)
        self:CrawlerObserve(q.strategy.item_id,rows,q.key,commodity,audit)
      else self:Observe(q.strategy.item_id,C.Adapter:Results(q.strategy.item_id,q.key,commodity),q.key,commodity,q.api,audit) end
      if commodity then C.Adapter:CompleteAutoRefresh(q.strategy.item_id) end
      C.Sniper.clean=(C.Sniper.clean or 0)+1
      if C.Sniper.clean>=20 then C.Sniper.interval=math.max(C.Sniper.minimumInterval,C.Sniper.interval*.9);C.Sniper.clean=0 end
      if self:Active() and not self.action and not C.db.pending and C.Adapter:Ready("sniper") then self:StrategyAction() end
    end
  end
end
local frame=CreateFrame("Frame")
for _,event in ipairs({"COMMODITY_SEARCH_RESULTS_UPDATED","ITEM_SEARCH_RESULTS_UPDATED","OWNED_AUCTIONS_UPDATED","PLAYER_MONEY","BAG_UPDATE_DELAYED",
  "AUCTION_HOUSE_NEW_RESULTS_RECEIVED","COMMODITY_SEARCH_RESULTS_RECEIVED","AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED",
  "AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION",
  "AUCTION_HOUSE_BROWSE_RESULTS_UPDATED","AUCTION_HOUSE_BROWSE_RESULTS_ADDED","AUCTION_HOUSE_BROWSE_FAILURE",
  "COMMODITY_PRICE_UPDATED","COMMODITY_PRICE_UNAVAILABLE","COMMODITY_PURCHASE_SUCCEEDED","COMMODITY_PURCHASE_FAILED",
  "AUCTION_HOUSE_PURCHASE_COMPLETED","AUCTION_HOUSE_SHOW_ERROR",
  "AUCTION_MULTISELL_UPDATE","AUCTION_MULTISELL_FAILURE",
  "AUCTION_HOUSE_AUCTION_CREATED","AUCTION_CANCELED","AUCTION_HOUSE_AUCTIONS_EXPIRED","AUCTION_HOUSE_CLOSED","AUCTION_HOUSE_SHOW",
  "AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED","AUCTION_HOUSE_THROTTLED_SYSTEM_READY","AUCTION_HOUSE_POST_WARNING","ADDON_ACTION_BLOCKED","ADDON_ACTION_FORBIDDEN","PLAYER_REGEN_ENABLED"}) do pcall(frame.RegisterEvent,frame,event) end
frame:SetScript("OnEvent",function(_,event,...) T:OnEvent(event,...) end)
