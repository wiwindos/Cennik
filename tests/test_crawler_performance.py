from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


def test_large_catalog_is_indexed_in_bounded_slices_and_unknowns_do_not_rescan(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local s=Cennik.Sniper;local original=s.NameSortKey;local folds=0
      s.NameSortKey=function(self,value) folds=folds+1;return original(self,value) end
      CennikImport.sniper_catalog={workspace_id=Cennik.db.workspace_id,items={}}
      for i=1,10000 do CennikImport.sniper_catalog.items[i]={item_id=100000+i,name='Future '..i} end
      local lines={};for i=9951,10000 do lines[#lines+1]='Future '..i..';1' end
      assert(tr:CrawlerImport(table.concat(lines,'\n')))
      assert(folds<500 and tr.crawler.name_cursor==80 and not tr.crawler.name_ready)
      while not tr.crawler.name_ready do
        local before=folds;tr:Tick(.1)
        assert(folds-before<500,'one frame must not walk the complete catalog')
      end
      tr:CrawlerResolveTick()
      assert(#tr:CrawlerTargets()==50)
      folds=0
      for i=1,100 do tr:CrawlerResolve('Future 9999') end
      assert(folds<=100,'cached name lookup must be constant-time')
    """)


def test_ui_only_creates_visible_rows_for_large_import(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local lines={};for i=1,5000 do lines[#lines+1]=(100000+i)..';1' end
      assert(tr:CrawlerImport(table.concat(lines,'\n')))
      local count=#Game.frames;tr:Show('crawler')
      local p=tr.crawlerPanel
      assert(#p.rows==7 and #Game.frames-count<130)
      p.scroll:SetVerticalScroll(1000);tr:RefreshCrawler()
      assert(#p.rows==7 and #tr:CrawlerTargets()==5000)
    """)


def test_throttled_auction_never_advances_scan_cursor(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);Game.throttled=true
      for i=1,10 do tr:Tick(.1) end
      assert(tr.crawler.cursor==0 and not tr.search)
      Game.throttled=false;tr:Tick(.1)
      assert(tr.search.strategy.item_id==2589 and tr.crawler.cursor==1)
    """)



def test_scroll_event_does_not_change_scroll_again_or_create_recursive_updates(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:Show('crawler');local p=tr.crawlerPanel;local changed=0
      p.scroll.SetVerticalScroll=function() changed=changed+1 end
      p.scroll.scripts.OnVerticalScroll(p.scroll,100)
      assert(changed==0,'rendering must not re-trigger the scroll event')
    """)



def test_reimport_known_targets_does_not_need_full_catalog_or_open_auction(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local catalog=tr.crawler.name_catalog
      CennikImport.sniper_catalog=nil
      assert(tr:CrawlerImport('Linen Cloth;0.0082'))
      assert(#tr:CrawlerTargets()==1 and not next(tr.db.crawler.unresolved))
      assert(tr.crawler.name_catalog==catalog,'existing target names must not rebuild the catalog')
    """)


def test_cold_item_keys_are_loaded_before_search_without_blocking_ready_targets(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;1\n2770;1'))
      local ready={[2770]=true};local requested={};local sent={}
      C_AuctionHouse.GetItemKeyInfo=function(key)
        requested[key.itemID]=true
        if ready[key.itemID] then return {isCommodity=true} end
      end
      C_AuctionHouse.SendSearchQuery=function(key)
        assert(ready[key.itemID],'client silently ignores a cold item key')
        sent[#sent+1]=key.itemID
      end
      tr:CrawlerSetMonitoring(true);tr:Tick(.05)
      assert(tr.search and tr.search.strategy.item_id==2770,'cold first item must not stall a ready item')
      assert(requested[2589] and requested[2770])
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2770)
      ready[2589]=true;Game.advance(1);tr:Tick(.05)
      assert(tr.search and tr.search.strategy.item_id==2589)
      assert(#sent==2 and tr.crawler.scanned==1 and GetTime()<2)
    """)


def test_all_cold_keys_never_start_search_timeouts_and_warmup_is_bounded(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local lines={};for i=1,50 do lines[#lines+1]=(1000+i)..';1' end
      assert(tr:CrawlerImport(table.concat(lines,'\n')))
      local ready=false;local calls=0;local requested={}
      C_AuctionHouse.GetItemKeyInfo=function(key)
        calls=calls+1;requested[key.itemID]=true
        if ready then return {isCommodity=true} end
      end
      tr:CrawlerSetMonitoring(true)
      for i=1,4 do
        local before=calls;tr:Tick(.05)
        assert(calls-before<=16,'key loading must stay bounded per frame')
        assert(not tr.search and #Game.calls==0 and tr.crawler.cursor==0)
        Game.advance(.05)
      end
      local n=0;for _ in pairs(requested) do n=n+1 end;assert(n==50)
      ready=true;Game.advance(1);tr:Tick(.05)
      assert(tr.search and tr.search.crawler and GetTime()<2)
    """)


def test_evicted_item_info_is_rechecked_before_sending_search(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true)
      tr:CrawlerWarmKeys()
      C_AuctionHouse.GetItemKeyInfo=function() return nil end
      tr:Tick(.05)
      assert(not tr.search and #Game.calls==0 and tr.crawler.cursor==0)
      C_AuctionHouse.GetItemKeyInfo=function() return {isCommodity=true} end
      Game.advance(1);tr:Tick(.05)
      assert(tr.search and tr.search.strategy.item_id==2589)
    """)


def test_fifty_cold_items_complete_a_round_at_response_speed(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local lines={};for i=1,50 do lines[#lines+1]=(1000+i)..';1' end
      assert(tr:CrawlerImport(table.concat(lines,'\n')))
      local ready,loading={},{};local sent=0
      C_AuctionHouse.GetItemKeyInfo=function(key)
        local item=key.itemID
        if ready[item] then return {isCommodity=true} end
        if not loading[item] then
          loading[item]=true;C_Timer.After(.1,function() ready[item]=true end)
        end
      end
      C_AuctionHouse.SendSearchQuery=function(key)
        assert(ready[key.itemID],'never send silently ignored cold searches')
        sent=sent+1;local item=key.itemID
        C_Timer.After(.2,function() Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',item) end)
      end
      tr:CrawlerSetMonitoring(true)
      for i=1,280 do
        tr:Tick(.05);Game.advance(.05)
        if tr.crawler.scanned>=50 then break end
      end
      assert(tr.crawler.scanned==50 and sent==50 and GetTime()<14,
        '50 items must follow response speed, not fifty ten-second timeouts')
      for _,row in ipairs(tr.db.history) do assert(row.kind~='search_retry') end
    """)
