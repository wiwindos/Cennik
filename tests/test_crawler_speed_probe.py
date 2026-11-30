from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


def test_probe_blocks_finance_and_bypasses_readiness_only_in_early_phase(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;1\n2770;1'));tr:CrawlerSetMonitoring(true)
      Game.throttled=true
      assert(tr:CrawlerProbeStart('test'))
      local p=tr.crawler.probe
      assert(not tr.db.crawler.auto_buy and not tr:Request())
      assert(not Cennik.Adapter:Call('StartCommoditiesPurchase',2589,1))
      assert(not Game.click(function() return Cennik.Sniper:Buy(r.definition.id) end))
      assert(not Cennik.Automation:SaveDue() and not Cennik.Automation:ScanDue())
      tr:CrawlerProbeTick();assert(not p.search and p.report.phases[1].requests==0)
      p.phase=2;tr:CrawlerProbeTick()
      assert(p.search and p.report.phases[2].early==1)
      local sent=p.report.phases[2].requests
      tr:CrawlerProbeTick();assert(p.report.phases[2].requests==sent,'one outstanding query only')
      Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED')
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',p.search.item_id)
      assert(not p.search and p.report.phases[2].responses==1)
      Game.throttled=false;tr:CrawlerProbeFinish('test_completed',true)
      assert(not tr:CrawlerProbeActive() and not tr.db.crawler.auto_buy)
    """)


def test_probe_aborts_early_on_dropped_search_and_restores_previous_buy_mode(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;1\n2770;1'));tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      assert(tr:CrawlerProbeStart('drop'))
      local p=tr.crawler.probe;p.phase=2
      tr:CrawlerProbeTick();assert(p.search)
      Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED')
      assert(p.stop_reason=='message_dropped' and p.report.phases[2].dropped==1)
      tr:CrawlerProbeTick()
      assert(not tr:CrawlerProbeActive() and tr.db.crawler.auto_buy and tr.db.crawler.speed_probe.restored)
      assert(tr.db.crawler.speed_probe.state=='message_dropped' and not Cennik.db.pending)
    """)


def test_probe_runs_three_bounded_phases_and_does_not_overlap_searches(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;1\n2770;1'));tr:CrawlerSetMonitoring(true);assert(tr:CrawlerProbeStart('three'))
      local p=tr.crawler.probe
      for _,row in ipairs(p.report.phases) do row.duration=.2 end
      local waiting=false
      C_AuctionHouse.SendSearchQuery=function(key)
        assert(not waiting and not Cennik.db.pending);waiting=true
        C_Timer.After(.02,function() waiting=false;Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_RESPONSE_RECEIVED');Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',key.itemID) end)
      end
      for i=1,80 do tr:Tick(.05);Game.advance(.05);if not tr:CrawlerProbeActive() then break end end
      local report=tr.db.crawler.speed_probe
      assert(report.state=='completed' and report.restored and not tr.db.crawler.auto_buy)
      for _,row in ipairs(report.phases) do assert(row.requests>0 and row.responses==row.requests and row.rate>0) end
      assert(not Cennik.db.pending)
    """)


def test_authorized_pending_probe_blocks_finance_before_it_starts(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      CennikCrawlerProbeRequest={id='pending',character=Cennik:CharacterName(),realm=Cennik:RealmName(),market=Cennik.db.current_market}
      assert(tr:CrawlerProbeActive() and not tr.crawler.probe)
      assert(not tr:Request() and not Cennik.Adapter:Call('StartCommoditiesPurchase',2589,1))
      CennikCrawlerProbeRequest.character='different character'
      assert(not tr:CrawlerProbeActive())
    """)
