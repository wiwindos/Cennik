local _, C = ...
local A = {externalUntil=0, sending=false}
C.Adapter = A
function A:Open() return AuctionHouseFrame and AuctionHouseFrame:IsShown() end
function A:ReadyContext(owner)
  if C.AuctionContext and not C.AuctionContext:Check(owner=="collector" and "collect" or "buy") then return false end
  return not self.error and self:Open() and not self.shopping and not self.fullScan
    and (owner=="bulk" or not (C.Bulk and C.Bulk.active))
    and (owner=="sniper" or not (C.Sniper and C.Sniper.current))
    and (owner=="trading" or not (C.Trading and C.Trading.search))
    and not (C.MarketCollector and (C.MarketCollector.requested_at or C.MarketCollector.packing))
    and GetTime() >= self.externalUntil
end
function A:Ready(owner)
  return self:ReadyContext(owner) and C_AuctionHouse.IsThrottledMessageSystemReady()
    and (not Auctionator.AH.Queue or not Auctionator.AH.Queue.queue or #Auctionator.AH.Queue.queue==0)
end
function A:QuoteReady(p)
  -- Confirm the existing financial operation; this is not a new search request.
  -- A queued/throttled search must not delay an already priced purchase.
  return p and C.db.pending==p and p.sniper and p.commodity and p.stage=="quoted" and not p.external_conflict
    and not (p.auto_trade and C.Trading and C.Trading:ManualBusy()) and self:ReadyContext("sniper")
end
function A:AutoRefreshPurchase(key,eventRef,event)
  local t=C.Trading
  if not self.commodityReadyEvent or not t or not t.db or not t:Active() or not self:Open() or self.shopping or self.fullScan
    or C.Scanner.active or C.Bulk and C.Bulk.active
    or C.MarketCollector and C.MarketCollector:WantsTurn() then return end
  local p=C.db.pending or self.autoPurchaseReceipt
  if not p or not p.auto_trade or not p.commodity or p.stage~="buying" or p.external_conflict
    or type(p.attempt_id)~="string" then return end
  if p.terminal_event and p.terminal_event~=event then return end
  if type(key)~="table" or key.itemID~=p.item_id
    or type(eventRef)=="number" and eventRef~=0 and eventRef~=p.item_id then return end
  local s=p.trade_strategy_id and t.db.strategies[p.trade_strategy_id]
  if not s or s.kind~="trap" or not t:StrategyEnabled(s) then return end
  local rotation=t.db.rotation
  if rotation and rotation.running and rotation.advance then return end
  local remaining=t:RemainingGoal(s)-(C.db.pending==p and event~="COMMODITY_PURCHASE_FAILED" and p.quantity or 0)
  if remaining<=0 then return end
  return p
end
function A:NoteAutoPurchase(p,state)
  if (state~="bought" and state~="api_error") or not p.auto_trade or not p.commodity or p.stage~="buying" then return end
  local receipt={auto_trade=true,commodity=true,stage="buying",item_id=p.item_id,
    trade_strategy_id=p.trade_strategy_id,attempt_id=p.attempt_id,external_conflict=p.external_conflict,
    terminal_event=state=="bought" and "COMMODITY_PURCHASE_SUCCEEDED" or "COMMODITY_PURCHASE_FAILED"}
  self.autoPurchaseReceipt=receipt
  -- Evidence lasts only for this event batch, never for a later user purchase.
  C_Timer.After(0,function() if A.autoPurchaseReceipt==receipt then A.autoPurchaseReceipt=nil end end)
end
function A:InstallAutoRefreshHooks()
  local ah=Auctionator and Auctionator.AH
  if not ah then return end
  local bus=Auctionator.EventBus
  local ready=ah.Events and ah.Events.CommoditySearchResultsReady
  if ready and bus and bus.Register and bus.RegisterSource and bus.Fire and self.commodityReadyEvent~=ready then
    self.commodityReadyEvent=ready
    bus:Register(self,{ready});bus:RegisterSource(self,"CennikAutoRefresh")
  end
  if not self.autoSearchWrapper and type(ah.SendSearchQueryByItemKey)=="function" then
    local original=ah.SendSearchQueryByItemKey
    self.autoSearchWrapper=function(key,...)
      local context=A.autoRefreshContext
      local purchase=context and A:AutoRefreshPurchase(key,context.eventRef,context.event)
      if purchase and purchase.attempt_id==context.attempt_id then
        A.coalescedViews=A.coalescedViews or {}
        local waiter=A.coalescedViews[purchase.item_id]
        if not waiter or waiter.attempt_id~=purchase.attempt_id then
          A.coalescedViews[purchase.item_id]={attempt_id=purchase.attempt_id,scope=C.Trading.scope}
        end
        C.AHDiagnostics:Safe("AutoRefreshCoalesced",context.origin,purchase)
        return
      end
      return original(key,...)
    end
    ah.SendSearchQueryByItemKey=self.autoSearchWrapper
  end
  self.autoEventWrappers=self.autoEventWrappers or {}
  local function wrap(frame,origin)
    if not frame or type(frame.OnEvent)~="function" or A.autoEventWrappers[frame.OnEvent] then return end
    local original=frame.OnEvent
    frame.OnEvent=function(owner,event,...)
      local ref=...
      local purchase=(event=="COMMODITY_PURCHASE_SUCCEEDED" or event=="COMMODITY_PURCHASE_FAILED")
        and A:AutoRefreshPurchase(owner.itemKey or owner.expectedItemKey,ref,event)
      if not purchase then return original(owner,event,...) end
      local previous=A.autoRefreshContext
      A.autoRefreshContext={origin=origin,eventRef=ref,event=event,attempt_id=purchase.attempt_id}
      local result={pcall(original,owner,event,...)}
      A.autoRefreshContext=previous
      if not result[1] then error(result[2],0) end
      return unpack(result,2)
    end
    A.autoEventWrappers[frame.OnEvent]=true
  end
  -- XML dispatches OnEvent by method. Hook prototypes for future frames and
  -- existing instances; UI notifications and result handlers still run.
  wrap(AuctionatorBuyCommodityFrameTemplateMixin,"commodity_view")
  wrap(AuctionatorSearchDataProviderMixin,"selling_view")
  wrap(AuctionatorBuyCommodityFrame or Auctionator.State and Auctionator.State.BuyCommodityFrameRef,"commodity_view")
  wrap(AuctionatorSellingFrame and AuctionatorSellingFrame.CurrentPricesProvider,"selling_view")
end
function A:CompleteAutoRefresh(item)
  local waiter=self.coalescedViews and self.coalescedViews[item]
  if not waiter or waiter.notifying then return end
  waiter.notifying=true
  -- Existing Auctionator search listeners may issue Ready in this event batch.
  -- Notify its UI only when they did not; never add a second server request.
  C_Timer.After(0,function()
    if not A.coalescedViews or A.coalescedViews[item]~=waiter then return end
    A.coalescedViews[item]=nil
    if not waiter.ready_seen and C.Trading and C.Trading.scope==waiter.scope and A:Open() then
      Auctionator.EventBus:Fire(A,A.commodityReadyEvent,item)
    end
  end)
end
function A:Initialize()
  C.AHDiagnostics:Safe("Initialize")
  local api = C_AuctionHouse
  local required = {"MakeItemKey","SendSearchQuery","GetItemKeyInfo","GetNumCommoditySearchResults",
    "GetCommoditySearchResultInfo","GetNumItemSearchResults","GetItemSearchResultInfo",
    "HasFullCommoditySearchResults","HasFullItemSearchResults","IsThrottledMessageSystemReady",
    "StartCommoditiesPurchase","ConfirmCommoditiesPurchase","CancelCommoditiesPurchase","PlaceBid"}
  for _, name in ipairs(required) do
    if not api or type(api[name]) ~= "function" then self.error = "Не поддерживается игровой API: " .. name; return end
  end
  if not Auctionator or not Auctionator.API or not Auctionator.API.v1 or not Auctionator.API.v1.MultiSearch then
    self.error = "Нужен Auctionator 340 с публичным API v1"; return
  end
  self.apiHooked=self.apiHooked or {}
  for _, name in ipairs({"SendSearchQuery","SendSellSearchQuery","RefreshItemSearchResults","RefreshCommoditySearchResults","SendBrowseQuery","SearchForItemKeys","RequestMoreBrowseResults","RequestMoreItemSearchResults","RequestMoreCommoditySearchResults","QueryOwnedAuctions","ReplicateItems","StartCommoditiesPurchase","ConfirmCommoditiesPurchase","CancelCommoditiesPurchase","PlaceBid","PostItem","PostCommodity","ConfirmPostItem","ConfirmPostCommodity","CancelAuction","CancelSell"}) do
    if api[name] and not self.apiHooked[name] then self.apiHooked[name]=true;hooksecurefunc(api,name,function(...)
      if not A.sending then
        if C.Bulk and C.Bulk.active then C.Bulk:Cancel("Пользователь или другой аддон начал операцию AH") end
        if C.Trading and C.Trading:ManualAPI(name,...) then
          if C.Scanner.active then C.Scanner:Cancel("Пользователь начал операцию AH") end
          return
        end
        A.externalUntil = GetTime() + 3
        if C.db.pending and (C.db.pending.stage == "buying" or C.db.pending.stage == "unknown") then
          C.db.pending.external_conflict = true
          if C.db.pending.sniper then C.Sniper:PurchaseUnknown("Другая операция AH: результат нужно уточнить")
          else C:State(C.db.tasks[C.db.pending.task_id],"requires_manual_check","Другая операция AH: автоматическая привязка результата запрещена") end
        end
        if C.Scanner.active then C.Scanner:Cancel("Пользователь или другой аддон начал операцию AH") end
        if C.db.pending and (C.db.pending.stage == "quoted" or C.db.pending.stage == "await_quote") then C.Execution:Stop() end
      end
    end) end
  end
  -- API v1 cannot expose activity/results: the adapter uses audited 340 events.
  if Auctionator.EventBus then
    local events = Auctionator.Shopping.Tab.Events
    self.startEvent,self.endEvent = events.SearchStart,events.SearchEnd
    local full = Auctionator.FullScan and Auctionator.FullScan.Events
    self.fullStart,self.fullEnd,self.fullFailed = full and full.ScanStart,full and full.ScanComplete,full and full.ScanFailed
    local names = {self.startEvent,self.endEvent}
    if full then table.insert(names,self.fullStart); table.insert(names,self.fullEnd); table.insert(names,self.fullFailed) end
    Auctionator.EventBus:Register(self,names)
  end
  self:InstallAutoRefreshHooks()
end
function A:LotStillAvailable(lot)
  if lot.commodity then return true end
  local live=C_AuctionHouse.GetAuctionInfoByID and C_AuctionHouse.GetAuctionInfoByID(lot.auction_id)
  -- An incomplete ID cache is not proof that a fresh search result disappeared.
  -- Explicit contradictions still block the purchase, including own/account lots.
  if live then
    local reported=live.itemKey and live.itemKey.itemID or live.itemID or live.itemLink and tonumber(live.itemLink:match("item:(%d+)"))
    if reported and reported~=lot.item_id then return false,"ITEM_IDENTITY_CHANGED" end
    if live.buyoutAmount~=nil and live.buyoutAmount~=lot.cost then return false,"ITEM_PRICE_CHANGED" end
    if live.quantity~=nil and self:ItemLotQuantity(live)~=lot.quantity then return false,"ITEM_QUANTITY_CHANGED" end
    if live.containsOwnerItem==true or live.containsAccountItem then return false,"ITEM_OWNED" end
    if live.itemKey and not self:KeyEqual(live.itemKey,lot.key) then return false,"ITEM_KEY_CHANGED" end
    if live.buyoutAmount==lot.cost and self:ItemLotQuantity(live)==lot.quantity and live.containsOwnerItem==false
      and self:KeyEqual(live.itemKey,lot.key) then return true end
  end
  if not lot.key or not lot.at or C:Now()-lot.at>2 or not C_AuctionHouse.HasFullItemSearchResults(lot.key) then
    return false,"ITEM_SEARCH_INCOMPLETE"
  end
  for i=1,C_AuctionHouse.GetNumItemSearchResults(lot.key) do
    local row=C_AuctionHouse.GetItemSearchResultInfo(lot.key,i)
    if row and row.auctionID==lot.auction_id then
      if row.buyoutAmount~=lot.cost then return false,"ITEM_PRICE_CHANGED" end
      if self:ItemLotQuantity(row)~=lot.quantity then return false,"ITEM_QUANTITY_CHANGED" end
      if row.containsOwnerItem~=false or row.containsAccountItem then return false,"ITEM_OWNER_UNCONFIRMED" end
      if not self:KeyEqual(row.itemKey or lot.key,lot.key) then return false,"ITEM_KEY_CHANGED" end
      return true
    end
  end
  return false,"ITEM_NOT_IN_SEARCH"
end
function A:ReceiveEvent(event,...)
  if event==self.commodityReadyEvent then
    local item=...
    local waiter=self.coalescedViews and self.coalescedViews[item]
    if waiter then waiter.ready_seen=true end
  end
  if event == self.startEvent then
    self.shopping = true
    if C.Sniper then C.Sniper:HoldForManualSearch("Поиск Auctionator") end
  elseif event == self.endEvent then self.shopping = false
  elseif event == self.fullStart then self.fullScan = true
  elseif event == self.fullEnd or event == self.fullFailed then self.fullScan = false end
end
function A:Call(name,...)
  if C.Trading and C.Trading.CrawlerProbeActive and C.Trading:CrawlerProbeActive() and name~="SendSearchQuery" then return false,"Тест скорости: разрешён только поиск" end
  if C.collectorOnly and name~="CancelCommoditiesPurchase" then return false end
  if C.AuctionContext and name~="CancelCommoditiesPurchase" and not C.AuctionContext:Check("buy") then return false end
  local diagnostic=C.AHDiagnostics:Safe("Request",name,"cennik",...)
  local previousSending,previousDiagnostic=self.sending,self.activeDiagnostic
  self.sending=true;self.activeDiagnostic=diagnostic
  local ok, result = pcall(C_AuctionHouse[name],...)
  self.sending=previousSending;self.activeDiagnostic=previousDiagnostic
  if not ok and diagnostic then C.AHDiagnostics:Safe("Finish",diagnostic,"api_error") end
  return ok,result,diagnostic
end
function A:Equipment(item)
  local get = C_Item and C_Item.GetItemInfoInstant or GetItemInfoInstant
  if not get then return nil end
  local id, _, _, equip, _, class = get(item)
  if not id then return nil end
  -- Class IDs are stable across client locales. NON_EQUIP is not equipment.
  if type(class)=="number" then return class == 2 or class == 4 end
  return not not (equip and equip ~= "" and equip ~= "INVTYPE_NON_EQUIP" and equip ~= "NON_EQUIP")
end
function A:Shopping(item)
  if not C:Integer(item) then return false,"Неверный ID предмета" end
  if not self:Open() then return false,"Откройте аукцион" end
  self.shoppingToken=(self.shoppingToken or 0)+1
  local token=self.shoppingToken
  local finished,started,message=false,false,"Загрузка предмета #" .. item .. " для поиска…"
  C.UI.notice=message; C:Refresh()
  C.Items:Load(item,function(info,reason)
    if token~=A.shoppingToken then return end
    finished=true
    if not info then message=reason
    elseif not A:Open() then message="Аукцион закрыт; поиск не запущен"
    elseif C.db.pending or A.fullScan or A.shopping then message="AH занят; повторите поиск после завершения текущей операции"
    else
      local ok,err=pcall(Auctionator.API.v1.MultiSearch,"Cennik",{info.name})
      started=ok
      message=ok and ("Поиск: " .. info.name .. " (#" .. item .. ")") or ("Ошибка поиска: " .. tostring(err))
    end
    C.UI.notice=message; C:Refresh()
  end)
  return not finished or started,message
end
function A:OpenOffers(key,unitPrice)
  if not self:Open() then return false,"Откройте аукцион" end
  if C.db.pending or C.Scanner.active or not self:Ready("sniper") then
    return false,"Аукцион занят. Дождитесь завершения операции и повторите переход"
  end
  if not key or not C:Integer(key.itemID) or not C_AuctionHouse.GetItemKeyInfo(key) then
    return false,"Данные варианта ещё не загружены. Повторите проверку предмета"
  end
  if type(AuctionHouseFrame.SelectBrowseResult)~="function" then return false,"Клиент не поддерживает переход к предложениям" end
  -- The same native handoff used by Auctionator's item icon. The buy panel
  -- loads current offers itself; opening it never starts a purchase.
  local ok=pcall(function()
    -- Native item/commodity subpanels do not select the Buy tab themselves
    -- after LibAHTab has deselected it for an addon tab.
    if AuctionHouseFrameDisplayMode and AuctionHouseFrameDisplayMode.Buy then
      AuctionHouseFrame:SetDisplayMode(AuctionHouseFrameDisplayMode.Buy)
    end
    AuctionHouseFrame:SelectBrowseResult({itemKey=C:Clone(key),minPrice=C:Integer(unitPrice) and unitPrice or 0})
  end)
  if not ok then return false,"Не удалось открыть предложения в игре. Повторите переход после проверки предмета" end
  return true
end
function A:KeyEqual(a,b)
  return a and b and a.itemID == b.itemID and (a.itemLevel or 0) == (b.itemLevel or 0)
    and (a.itemSuffix or 0) == (b.itemSuffix or 0) and (a.battlePetSpeciesID or 0) == (b.battlePetSpeciesID or 0)
end
function A:VendorPrice(row)
  local get=C_Item and C_Item.GetItemInfo or GetItemInfo
  if not get then return nil end
  local ref=row.item_link
  if not ref then
    if self:Equipment(row.item_id)~=false then return nil end
    ref=row.item_id
  end
  if type(ref)=="string" and tonumber(ref:match("item:(%d+)"))~=row.item_id then return nil end
  local ok,name,link,quality,level,minLevel,class,subclass,stack,equip,icon,sell=pcall(get,ref)
  if ok and name and C:Integer(sell,true) then return sell end
end
function A:StackLimit(item)
  local get=C_Item and C_Item.GetItemInfo or GetItemInfo
  local stack
  if type(get)=="function" then stack=select(8,get(item)) end
  local instant=C_Item and C_Item.GetItemInfoInstant or GetItemInfoInstant
  if not stack and type(instant)=="function" then
    local _,_,_,_,_,class=instant(item)
    if class==1 then stack=1 end -- bags/containers cannot form a physical stack
  end
  return C:Integer(stack) and stack or nil
end
function A:ItemLotQuantity(info)
  if not info or not C:Integer(info.quantity) then return nil end
  -- Forever's item path buys one represented AuctionID, even without item cache.
  -- quantity in the search row describes available units at that price.
  return 1
end
function A:Results(item,key,commodity)
  local rows = {}
  self.resultDiagnostic={item_id=item,commodity=commodity,at=C:Now(),grouped_single_rows=0,quantity_rejected=0,owned_rows=0,unknown_owner_rows=0}
  local stack=not commodity and self:StackLimit(item) or nil
  local count = commodity and C_AuctionHouse.GetNumCommoditySearchResults(item) or C_AuctionHouse.GetNumItemSearchResults(key)
  self.resultDiagnostic.total_rows=count
  for i=1,count do
    local info = commodity and C_AuctionHouse.GetCommoditySearchResultInfo(item,i) or C_AuctionHouse.GetItemSearchResultInfo(key,i)
    local reported=info and (info.itemKey and info.itemKey.itemID or info.itemID or info.itemLink and tonumber(info.itemLink:match("item:(%d+)")))
    if info and reported and reported~=item then
      self.resultDiagnostic.identity_rejected=(self.resultDiagnostic.identity_rejected or 0)+1
    end
    if info and (not reported or reported==item) then
      local searchQuantity=info.quantity
      local auctionID=info.auctionID
      local live
      if i==1 and not commodity and info.auctionID and C_AuctionHouse.GetAuctionInfoByID then
        live=C_AuctionHouse.GetAuctionInfoByID(info.auctionID)
      end
      -- Prices/depth belong to the completed search, not the separate auction cache.
      -- GetAuctionInfoByID is used to revalidate the chosen action before PlaceBid.
      local quantity
      if commodity then quantity=info.quantity else quantity=self:ItemLotQuantity(info) end
      local groupQuantity=info.quantity
      if not commodity and C:Integer(groupQuantity) and groupQuantity>1 then self.resultDiagnostic.grouped_single_rows=self.resultDiagnostic.grouped_single_rows+1 end
      if i==1 then
        self.resultDiagnostic.search_quantity=searchQuantity; self.resultDiagnostic.lot_quantity=live and live.quantity
        self.resultDiagnostic.auction_id=info.auctionID or auctionID; self.resultDiagnostic.stack_limit=stack
        self.resultDiagnostic.normalized_quantity=quantity
      end
      local invalidQuantity=not commodity and not quantity
      if invalidQuantity then self.resultDiagnostic.quantity_warning="Количество поисковой группы не подтверждает размер конкретного лота"; self.resultDiagnostic.quantity_rejected=self.resultDiagnostic.quantity_rejected+1 end
      local price = commodity and info.unitPrice or info.buyoutAmount
      if C:Integer(price) then self.resultDiagnostic.cheapest_raw_price=math.min(self.resultDiagnostic.cheapest_raw_price or price,price) end
      local owned = commodity and info.numOwnerItems or (info.containsOwnerItem and quantity or 0)
      local known = commodity and type(info.numOwnerItems) == "number" or (not commodity and type(info.containsOwnerItem) == "boolean")
      if not known then self.resultDiagnostic.unknown_owner_rows=self.resultDiagnostic.unknown_owner_rows+1 end
      if (owned or 0)>0 or info.containsAccountItem then self.resultDiagnostic.owned_rows=self.resultDiagnostic.owned_rows+1 end
      if not invalidQuantity and C:Integer(quantity) and C:Integer(price) then
        local available = commodity and math.max(0,quantity-(owned or 0)) or groupQuantity
        local owners={};for _,owner in ipairs(info.owners or {}) do if type(owner)=="string" then owners[#owners+1]=owner end end;table.sort(owners)
        table.insert(rows,{item_id=item, item_key=info.itemKey or key, quantity=commodity and available or 1,
          available_quantity=available,purchase_quantity=not commodity and 1 or nil,
          unit_price=price, total_price=commodity and price*available or price,
          -- Commodity flags describe presence in an aggregated price bucket.
          -- The foreign remainder must survive even when our bait is in it.
          auction_id=info.auctionID or auctionID, commodity=commodity,
          owned=(commodity and available==0) or (not commodity and ((owned or 0)>0 or info.containsAccountItem==true)),
          ownership_known=known, owner_quantity=owned or 0, account_present=info.containsAccountItem==true,
          owners_signature=table.concat(owners,";"), observed_at=C:Now(), item_link=info.itemLink, search_quantity=searchQuantity})
      end
    end
  end
  table.sort(rows,function(a,b) if a.unit_price == b.unit_price then return (a.auction_id or 0)<(b.auction_id or 0) end return a.unit_price<b.unit_price end)
  self.resultDiagnostic.accepted_rows=#rows
  for _,row in ipairs(rows) do if row.ownership_known and not row.owned then self.resultDiagnostic.cheapest_eligible_unit_price=row.unit_price; break end end
  return rows
end

-- Passive AH telemetry lives in an existing module so updates only need /reload.
-- Observed API calls and actual throttle events are deliberately separate counters.
local D={pending={},hooked={}}
C.AHDiagnostics=D
local kinds={SendSearchQuery="search",SendSellSearchQuery="search",RefreshItemSearchResults="search",
  RefreshCommoditySearchResults="search",RequestMoreItemSearchResults="search",RequestMoreCommoditySearchResults="search",
  SendBrowseQuery="browse",SearchForItemKeys="browse",SearchForFavorites="browse",RequestMoreBrowseResults="browse",
  QueryOwnedAuctions="owned",QueryBids="bids",ReplicateItems="replicate",StartCommoditiesPurchase="quote",
  ConfirmCommoditiesPurchase="buy",PlaceBid="bid",PostItem="post",PostCommodity="post",
  ConfirmPostItem="post",ConfirmPostCommodity="post",CancelAuction="cancel",
  CancelCommoditiesPurchase=false,CancelSell=false}
local results={ITEM_SEARCH_RESULTS_UPDATED="search",COMMODITY_SEARCH_RESULTS_UPDATED="search",
  AUCTION_HOUSE_BROWSE_RESULTS_UPDATED="browse",AUCTION_HOUSE_BROWSE_RESULTS_ADDED="browse",
  AUCTION_HOUSE_BROWSE_FAILURE="browse",OWNED_AUCTIONS_UPDATED="owned",BIDS_UPDATED="bids",
  REPLICATE_ITEM_LIST_UPDATE="replicate",COMMODITY_PRICE_UPDATED="quote",COMMODITY_PRICE_UNAVAILABLE="quote",
  COMMODITY_PURCHASE_SUCCEEDED="buy",COMMODITY_PURCHASE_FAILED="buy",AUCTION_HOUSE_PURCHASE_COMPLETED="bid",
  AUCTION_HOUSE_BID_PLACED="bid",AUCTION_HOUSE_AUCTION_CREATED="post",AUCTION_HOUSE_POST_WARNING="post",AUCTION_CANCELED="cancel"}
local transport={AUCTION_HOUSE_THROTTLED_MESSAGE_SENT="sent",AUCTION_HOUSE_THROTTLED_MESSAGE_QUEUED="queued",
  AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED="wire_responses",AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED="dropped",
  AUCTION_HOUSE_THROTTLED_SYSTEM_READY="ready_events"}
local function add(row,key,n) row[key]=(row[key] or 0)+(n or 1) end
local function trim(rows,limit) while #rows>limit do table.remove(rows,1) end end
local function reference(value)
  if type(value)=="table" and value.itemID then
    return tostring(value.itemID)..":"..tostring(value.itemLevel or 0)..":"..tostring(value.itemSuffix or 0)..":"..tostring(value.battlePetSpeciesID or 0)
  elseif type(value)=="number" then return tostring(value) end
end
function D:Safe(method,...)
  local ok,value=pcall(self[method],self,...)
  if ok then return value end
  self.error=tostring(value)
  if C.db and C.db.ah_diagnostics then C.db.ah_diagnostics.error=self.error end
end
function D:Profile()
  if not C.db then return end
  local root=C.db.ah_diagnostics
  if not root then root={format_version=1,profiles={},sessions=0};C.db.ah_diagnostics=root end
  local scope=table.concat({C:RealmName(),C:CharacterName(),C.db.current_market or "unbound"},"|")
  if self.profile and self.scope==scope and self.root==root then return self.profile end
  self:Drain("context_changed")
  self.root=root;root.sessions=(root.sessions or 0)+1
  self.session=tostring(C:Now())..":"..root.sessions
  local p=root.profiles[scope]
  if not p then
    p={realm=C:RealmName(),character=C:CharacterName(),market=C.db.current_market or "unbound",minutes={},requests={},sequence=0}
    root.profiles[scope]=p
  end
  self.profile,self.scope=p,scope;p.session=self.session;p.updated_at=C:Now()
  self.lastAt=nil
  p.addon_version=C.VERSION;p.game_version=GetBuildInfo and GetBuildInfo() or ""
  for _,row in ipairs(p.requests) do if row.outcome=="pending" then row.outcome="interrupted_reload" end end
  local count=0;for _ in pairs(root.profiles) do count=count+1 end
  if count>8 then
    local oldest
    for key,row in pairs(root.profiles) do
      if key~=scope and (not oldest or (row.updated_at or 0)<(root.profiles[oldest].updated_at or 0)) then oldest=key end
    end
    if oldest then root.profiles[oldest]=nil end
  end
  return p
end
function D:Bucket(p,at)
  local minute=math.floor((at or C:Now())/60)*60
  local rows=p.minutes;local row=rows[#rows]
  if not row or row.minute~=minute then
    row=nil
    for i=#rows,1,-1 do if rows[i].minute==minute then row=rows[i];break end end
    if not row then row={minute=minute,by_api={},by_source={},latency_histogram={}};rows[#rows+1]=row;trim(rows,1440) end
  end
  p.updated_at=C:Now()
  return row
end
function D:Source()
  local t=C.Trading;local p=C.db and C.db.pending
  local id=p and (p.trade_strategy_id or p.strategy_id) or t and t.search and t.search.strategy and t.search.strategy.id
  local strategy=t and t.db and t.db.strategies[id or ""]
  if strategy then return strategy.kind end
  if C.Sniper and C.Sniper.current or p and p.sniper then return "sniper" end
  if t and (t.search or p and p.trading) then return "trading" end
  if C.MarketCollector and C.MarketCollector.requested_at then return "collector" end
  return "cennik"
end
function D:OwnershipEvent(event,id,classification,refresh)
  local p=self:Profile();if not p then return end
  local bucket=self:Bucket(p)
  bucket.ownership_events=bucket.ownership_events or {}
  add(bucket.ownership_events,classification)
  p.ownership_events=p.ownership_events or {}
  p.ownership_events[#p.ownership_events+1]={at=C:Now(),session=self.session,event=event,
    auction_id=type(id)=="number" and id or nil,classification=classification,own_refresh=refresh==true}
  trim(p.ownership_events,100)
end
function D:AutoRefreshCoalesced(origin,purchase)
  local p=self:Profile();if not p then return end
  add(self:Bucket(p),"auto_refresh_coalesced")
  p.auto_refreshes=p.auto_refreshes or {}
  p.auto_refreshes[#p.auto_refreshes+1]={at=C:Now(),session=self.session,origin=origin,
    strategy=purchase.trade_strategy_id,item_id=purchase.item_id,attempt_id=purchase.attempt_id,decision="coalesced"}
  trim(p.auto_refreshes,100)
end
function D:Request(name,source,value)
  local p=self:Profile();if not p then return end
  if source=="cennik" then source=self:Source() end
  local b=self:Bucket(p);add(b,"calls");add(b.by_api,name);add(b.by_source,source)
  local kind=kinds[name];p.sequence=p.sequence+1
  local key=(kind=="search" or kind=="cancel" or kind=="bid" or kind=="buy") and reference(value)
  local item=kind=="search" and (type(value)=="table" and value.itemID or value) or (kind=="quote" or kind=="buy") and value or nil
  local row={id=p.sequence,session=self.session,at=C:Now(),api=name,source=source,item_id=item,
    fast=not not (C.Trading and C.Trading.db and C.Trading.db.enabled and C.Trading.db.fast),outcome=kind and "pending" or "observed"}
  p.requests[#p.requests+1]=row;trim(p.requests,1000)
  if kind then
    if #self.pending>=64 then self:Finish(self.pending[1],"tracking_overflow") end
    local ticket={row=row,profile=p,kind=kind,key=key,started=GetTime(),timeout=kind=="replicate" and 600 or 30}
    self.pending[#self.pending+1]=ticket
    return ticket
  end
end
function D:Finish(ticket,outcome,event)
  local index
  for i,p in ipairs(self.pending) do if p==ticket then index=i;break end end
  if not index then return end
  table.remove(self.pending,index)
  local row=ticket.row;row.outcome=outcome;row.event=event
  row.elapsed_ms=math.floor(math.max(0,GetTime()-ticket.started)*1000+.5)
  local b=self:Bucket(ticket.profile)
  if outcome=="response" then
    add(b,"responses");add(b,"latency_count");add(b,"latency_sum_ms",row.elapsed_ms)
    if event and (event:find("FAILED",1,true) or event:find("FAILURE",1,true) or event:find("UNAVAILABLE",1,true)) then add(b,"failed_responses") end
    b.latency_max_ms=math.max(b.latency_max_ms or 0,row.elapsed_ms)
    local bound="over_30000"
    for _,limit in ipairs({50,100,250,500,1000,2000,5000,10000,30000}) do if row.elapsed_ms<=limit then bound=tostring(limit);break end end
    add(b.latency_histogram,bound)
  elseif outcome=="timeout" then add(b,"timeouts")
  elseif outcome=="api_error" then add(b,"api_errors")
  else add(b,"interrupted") end
end
function D:Drain(reason)
  while #self.pending>0 do self:Finish(self.pending[1],reason) end
end
function D:Sample()
  local p=self:Profile();if not p then return end
  local now=GetTime();local wall=C:Now()
  if self.lastAt and self.lastOpen and now>=self.lastAt then
    local elapsed=now-self.lastAt;local left=elapsed
    while left>0 do
      local start=wall-left;local stop=math.min(wall,(math.floor(start/60)+1)*60)
      local seconds=stop-start;if seconds<=0 then break end
      local b=self:Bucket(p,start);add(b,"open_ms",math.floor(seconds*1000+.5))
      if elapsed>5 then add(b,"unobserved_ms",math.floor(seconds*1000+.5))
      elseif not self.lastReady then add(b,"busy_ms",math.floor(seconds*1000+.5)) end
      left=left-seconds
    end
  end
  self.lastAt=now;self.lastOpen=A:Open()
  self.lastReady=not self.lastOpen or not not C_AuctionHouse.IsThrottledMessageSystemReady()
  if self.lastOpen then self:Bucket(p) end
  for i=#self.pending,1,-1 do
    local ticket=self.pending[i]
    if now-ticket.started>ticket.timeout then self:Finish(ticket,"timeout") end
  end
end
function D:OnEvent(event,ref)
  if not C.db then return end
  self:Sample()
  if event=="PLAYER_LOGOUT" then self:Drain("interrupted_logout");return end
  if event=="AUCTION_HOUSE_CLOSED" then self:Drain("auction_closed");return end
  local p=self:Profile();local b=self:Bucket(p)
  if event=="AUCTION_HOUSE_NEW_RESULTS_RECEIVED" or event=="COMMODITY_SEARCH_RESULTS_RECEIVED" then
    p.server_events=p.server_events or {}
    local q=C.Trading and C.Trading.search
    local ticket=A.sending and A.activeDiagnostic or q and q.ticket
    p.server_events[#p.server_events+1]={at=C:Now(),event=event,item_id=type(ref)=="table" and ref.itemID or ref,
      active_request=ticket and ticket.row.id or nil,association=q and "active_search" or "unassigned"}
    trim(p.server_events,200);return
  end
  if transport[event] then self.transportObserved=true;add(b,transport[event]);return end
  if event=="AUCTION_HOUSE_SHOW_ERROR" then add(b,"show_errors");return end
  local kind=results[event];if not kind then return end
  if kind=="search" and A.sending and A.activeDiagnostic and A.activeDiagnostic.kind=="search" then
    local ticket=A.activeDiagnostic
    ticket.row.synchronous_cache_events=(ticket.row.synchronous_cache_events or 0)+1
    ticket.row.cache_event=event
    return -- A same-call cache notification is not an asynchronous server result.
  end
  local q=C.Trading and C.Trading.search
  if kind=="search" and self.transportObserved and q and q.kind=="detail" and q.ticket and not q.wire_response_ms and not q.server_notice then
    local matches=type(ref)=="number" and ref==q.strategy.item_id or type(ref)=="table" and A:KeyEqual(ref,q.key)
    if matches then
      q.ticket.row.pre_wire_results=(q.ticket.row.pre_wire_results or 0)+1
      return
    end
  end
  local match={};local key=(kind=="search" or kind=="cancel" or kind=="bid" or kind=="buy") and reference(ref)
  for _,ticket in ipairs(self.pending) do
    if ticket.kind==kind and (not key or not ticket.key or ticket.key==key
      or kind=="search" and type(ref)=="number" and ticket.row.item_id==ref) then match[#match+1]=ticket end
  end
  if #match==1 then self:Finish(match[1],"response",event)
  elseif #match>1 then
    add(b,"ambiguous_results")
    for _,ticket in ipairs(match) do self:Finish(ticket,"ambiguous",event) end
  else add(b,"unmatched_results") end
end
function D:Initialize()
  self:Profile()
  for name in pairs(kinds) do if C_AuctionHouse[name] and not self.hooked[name] then
    self.hooked[name]=true
    hooksecurefunc(C_AuctionHouse,name,function(...)
      if not A.sending then D:Safe("Request",name,"external",...) end
    end)
  end end
  if self.frame then return end
  local frame=CreateFrame("Frame");self.frame=frame
  for event in pairs(results) do pcall(frame.RegisterEvent,frame,event) end
  for event in pairs(transport) do pcall(frame.RegisterEvent,frame,event) end
  for _,event in ipairs({"AUCTION_HOUSE_SHOW","AUCTION_HOUSE_CLOSED","AUCTION_HOUSE_SHOW_ERROR","PLAYER_LOGOUT",
    "AUCTION_HOUSE_NEW_RESULTS_RECEIVED","COMMODITY_SEARCH_RESULTS_RECEIVED"}) do pcall(frame.RegisterEvent,frame,event) end
  frame:SetScript("OnEvent",function(_,event,...) D:Safe("OnEvent",event,...) end)
  local elapsed=0
  frame:SetScript("OnUpdate",function(_,delta)
    elapsed=elapsed+delta;if elapsed<.25 then return end;elapsed=0
    D:Safe("Sample")
  end)
  self:Sample()
end
