from test_market_collector import collector, exchange, analytics_root


def modern_scanner(lua):
    lua.execute('''
      scanner=Auctionator.State.FullScanFrameRef
      scanner.state={TimeOfLastReplicateScan=Game.now-10}
      scanner.IsAutoscanReady=function() return false end
      scanner.CanInitiate=function(self)
        return (self.state.TimeOfLastReplicateScan~=nil and
          Game.now-self.state.TimeOfLastReplicateScan>900 and not self.inProgress)
          or self.state.TimeOfLastReplicateScan==nil
      end
      scanner.InitiateScan=function(self)
        if self:CanInitiate() then
          self.state.TimeOfLastReplicateScan=Game.now
          self.inProgress=true
          C_AuctionHouse.ReplicateItems()
        end
      end
    ''')


def test_manual_scan_ignores_local_schedule_and_coalesces_repeated_clicks(exchange):
    lua=collector(exchange)
    lua.execute('''
      Cennik.db.collector.next_at=Game.now+700
      Cennik.MarketCollector:Tick(1)
      assert(Game.replicates==0)
      assert(Cennik.MarketCollector:StartManual())
      assert(Game.replicates==1)
      assert(Cennik.db.collector.next_at==Game.now+900)
      assert(Cennik.MarketCollector:StartManual())
      assert(Game.replicates==1)
      Game.event('REPLICATE_ITEM_LIST_UPDATE')
      assert(#Cennik.db.market_scans==1 and Cennik.db.market_scans[1].full)
      Cennik.MarketCollector:Tick(1);assert(Game.replicates==1)
      Game.advance(901)
      assert(Cennik.MarketCollector:StartManual())
      assert(Game.replicates==2)
    ''')


def test_manual_scan_preserves_auctionator_pipeline_and_updates_real_request_time(exchange):
    lua=collector(exchange);modern_scanner(lua)
    lua.execute('''
      previous=scanner.state.TimeOfLastReplicateScan
      Cennik.db.collector.next_at=Game.now+700
      assert(not Cennik.MarketCollector:Available(true))
      assert(scanner.state.TimeOfLastReplicateScan==previous)
      Cennik.MarketCollector:Tick(1);assert(Game.replicates==0)
      Game.advance(901)
      assert(Cennik.MarketCollector:Available(true))
      assert(Cennik.MarketCollector:StartManual())
      assert(Game.replicates==1 and scanner.inProgress)
      assert(scanner.state.TimeOfLastReplicateScan==Game.now)
      assert(Cennik.MarketCollector:StartManual())
      Game.event('REPLICATE_ITEM_LIST_UPDATE')
      assert(Cennik.db.market_scans[1].full)
    ''')


def test_server_throttle_and_legacy_permission_are_never_bypassed(exchange):
    lua=collector(exchange);modern_scanner(lua)
    lua.execute('''
      previous=scanner.state.TimeOfLastReplicateScan
      C_AuctionHouse.IsThrottledMessageSystemReady=function() return false end
      assert(not Cennik.MarketCollector:StartManual())
      assert(Game.replicates==0 and scanner.state.TimeOfLastReplicateScan==previous)
      assert(Cennik.CollectorStatus.db.current.code=='SCAN_QUEUED' and Cennik.MarketCollector.manualRequested)
      C_AuctionHouse.IsThrottledMessageSystemReady=function() return true end
      scanner.IsAutoscanReady=nil
      scanner.CanInitiate=function() return false end
      assert(not Cennik.MarketCollector:StartManual())
      assert(Game.replicates==0 and scanner.state.TimeOfLastReplicateScan==previous)
      assert(Cennik.CollectorStatus.db.current.code=='SCAN_QUEUED')
      scanner.CanInitiate=function() return true end
      Cennik.MarketCollector:Tick(1)
      assert(Game.replicates==1 and not Cennik.MarketCollector.manualRequested)
    ''')


def test_full_queue_rotates_only_when_a_new_complete_snapshot_is_ready(exchange):
    lua=collector(exchange)
    lua.execute('''
      Cennik.db.market_scans={{scan_id='a'},{scan_id='b'},{scan_id='c'}}
      assert(Cennik.MarketCollector:StartManual())
      assert(Game.replicates==1 and #Cennik.db.market_scans==3)
      assert(Cennik.db.market_scans[1].scan_id=='a')
      Game.event('REPLICATE_ITEM_LIST_UPDATE')
      assert(#Cennik.db.market_scans==3 and Cennik.db.market_scans[1].scan_id=='b')
      assert(Cennik.db.market_scans[3].full and Cennik.db.collector.rotated==1)
    ''')


def test_manual_scan_restore_timestamp_and_schedule_when_auctionator_does_not_send(exchange):
    lua=collector(exchange);modern_scanner(lua)
    lua.execute('''
      scanner.state.TimeOfLastReplicateScan=Game.now-901
      previous=scanner.state.TimeOfLastReplicateScan
      Cennik.db.collector.next_at=Game.now-1
      scanner.InitiateScan=function() end
      assert(not Cennik.MarketCollector:StartManual())
      assert(Game.replicates==0 and not Cennik.MarketCollector.requested_at)
      assert(scanner.state.TimeOfLastReplicateScan==previous)
      assert(Cennik.db.collector.next_at==Game.now-1)
      assert(Cennik.CollectorStatus.db.current.code=='SCAN_QUEUED')
      scanner.InitiateScan=function() error('fixture failure') end
      assert(not Cennik.MarketCollector:StartManual())
      assert(scanner.state.TimeOfLastReplicateScan==previous)
      assert(Cennik.db.collector.next_at==Game.now-1)
      assert(not Cennik.Adapter.sending and not Cennik.MarketCollector.ownRequest)
      assert(Cennik.CollectorStatus.db.current.code=='SCAN_FAILED')
    ''')


def test_manual_scan_rejection_after_send_has_clear_status_without_retry_loop(exchange):
    lua=collector(exchange)
    lua.execute('''
      assert(Cennik.MarketCollector:StartManual())
      Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED')
      assert(not Cennik.MarketCollector.requested_at)
      assert(Cennik.CollectorStatus.db.current.code=='SCAN_REJECTED')
      Cennik.MarketCollector:Tick(1)
      assert(Game.replicates==1 and #Cennik.db.market_scans==0)
      assert(Cennik.MarketCollector.manualRequested)
      Game.advance(901);Cennik.MarketCollector:Tick(1)
      assert(Game.replicates==2,'retry a rejected manual scan after the permitted interval')
    ''')


def test_manual_scan_respects_other_operations_and_auctionator_in_progress(exchange):
    lua=collector(exchange);modern_scanner(lua)
    lua.execute('''
      scanner.inProgress=true
      assert(not Cennik.MarketCollector:StartManual());assert(Game.replicates==0)
      scanner.inProgress=false;Cennik.Adapter.shopping=true
      assert(not Cennik.MarketCollector:StartManual());assert(Game.replicates==0)
      Cennik.Adapter.shopping=false;AuctionHouseFrame:Hide()
      assert(not Cennik.MarketCollector:StartManual());assert(Game.replicates==0)
    ''')


def test_market_button_uses_manual_scan_even_with_autoscan_disabled(exchange):
    lua=collector(exchange);modern_scanner(lua)
    lua.execute('''
      Cennik.db.collector.next_at=Game.now+700
      Cennik.db.collector.enabled=false
      Cennik.UI:Attach();Cennik.UI:SelectSection('Market')
      local clicked=false;local callback
      for _,frame in ipairs(Game.frames) do
        if rawget(frame,'text')=='Сканировать сейчас' then
          local click=frame:GetScript('OnClick')
          if click then callback=click;click(frame);clicked=true;break end
        end
      end
      assert(clicked and Game.replicates==0)
      assert(Cennik.CollectorStatus.db.current.code=='SCAN_QUEUED')
      Game.advance(901);Cennik.MarketCollector:Tick(1)
      assert(Game.replicates==1)
      Game.event('REPLICATE_ITEM_LIST_UPDATE')
      assert(#Cennik.db.market_scans==1 and Cennik.db.market_scans[1].full)
      assert(not Cennik.db.collector.enabled)
    ''')


def test_manual_scan_reclaims_snapshot_bytes_without_a_reload(exchange):
    lua=collector(exchange)
    lua.execute('''
      Cennik.db.market_scans={{scan_id='keep',packed_bytes=100000000}}
      assert(Cennik.MarketCollector:StartManual())
      assert(Game.replicates==1 and #Cennik.db.market_scans==1)
      assert(Cennik.db.market_scans[1].scan_id=='keep')
      Cennik.db.market_scans[1].packed_bytes=128000000
      Game.event('REPLICATE_ITEM_LIST_UPDATE')
      assert(#Cennik.db.market_scans==1 and Cennik.db.market_scans[1].full)
    ''')


def test_enabled_autoscan_ignores_legacy_pause_worker_and_tab_switches(exchange):
    lua=collector(exchange)
    lua.execute('''
      Cennik.Trading.db.enabled=true
      Cennik.Automation.config={enabled=true,any_character=true}
      Cennik.CollectorStatus.db.paused=true
      Cennik.Sniper.manualHold='old tab';Cennik.Sniper.foreignTab=true
      Cennik.db.market_scans={{scan_id='a'},{scan_id='b'},{scan_id='c'}}
      Cennik.MarketCollector:Tick(1)
      assert(Game.replicates==1 and Cennik.MarketCollector.requested_at)
      Game.event('REPLICATE_ITEM_LIST_UPDATE')
      assert(Cennik.db.market_scans[3].full and Cennik.db.collector.rotated==1)
      assert(Cennik.Trading.db.enabled and not Cennik.MarketCollector.manualRequested)
    ''')


def test_manual_scan_waits_for_sent_purchase_then_resumes_trap_without_toggles(exchange):
    from test_trading_lua import trading

    lua=trading(exchange)
    lua.execute('''
      Game.replicates=0
      C_AuctionHouse.ReplicateItems=function() Game.replicates=Game.replicates+1 end
      C_AuctionHouse.GetNumReplicateItems=function() return 1 end
      C_AuctionHouse.GetReplicateItemInfo=function()
        return 'Fixture',nil,4,nil,nil,nil,nil,nil,nil,40,0,nil,nil,nil,nil,nil,2589,true
      end
      C_AuctionHouse.GetReplicateItemLink=function() return 'item:2589:0:0:0' end
      C_AuctionHouse.GetReplicateItemTimeLeft=function() return 4 end
      C_AuctionHouse.GetItemKeyInfo=function() return {isCommodity=true} end
      Auctionator.State={FullScanFrameRef={CanInitiate=function() return true end,
        InitiateScan=function() C_AuctionHouse.ReplicateItems() end}}
      Cennik.MarketCollector:Initialize();Cennik.db.collector.enabled=false
      local ok,s=tr:AddStrategy(def);assert(ok)
      tr.db.auto_confirm=false
      local key=C_AuctionHouse.MakeItemKey(2589)
      tr:Observe(2589,{{item_id=2589,item_key=key,quantity=3,available_quantity=3,
        unit_price=10,commodity=true,ownership_known=true,owned=false,owner_quantity=0}})
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      local pending=Cennik.db.pending;assert(pending.stage=='await_quote')
      assert(not Cennik.MarketCollector:StartManual())
      assert(Cennik.MarketCollector.manualRequested and Cennik.db.pending==pending and Game.replicates==0)
      Game.event('COMMODITY_PRICE_UPDATED',10,20)
      tr:Tick(.1);assert(tr.action.kind=='confirm')
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='buying')
      Cennik.MarketCollector:Tick(1);assert(Game.replicates==0)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      Cennik.MarketCollector:Tick(1)
      assert(Game.replicates==1 and not Cennik.db.pending and s.bought==2)
      tr:Tick(.1);assert(not tr.search and not tr.action,'no trading requests during full scan')
      Game.event('REPLICATE_ITEM_LIST_UPDATE')
      assert(not Cennik.MarketCollector.requested_at and Cennik.db.market_scans[1].full)
      Game.advance(1);tr:Tick(.1);tr:Tick(.1)
      assert(tr.db.enabled and s.enabled and tr.search,'resume without another button')
    ''')

# EOF
