import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


@pytest.mark.parametrize("setup,reason", [
    ("Game.commodity[2589]={}", "empty_book"),
    ("Game.commodity[2589]={{quantity=10,unitPrice=80,numOwnerItems=0}}", "insufficient_levels"),
    ("Game.commodity[2589]={{quantity=10,unitPrice=90,numOwnerItems=0},{quantity=10,unitPrice=100,numOwnerItems=0}}", "no_gap"),
    ("tr.db.crawler.limits['2589'].price=79", "above_max_price"),
    ("Game.money=50", "not_enough_gold"),
    ("Game.commodity[2589][1].numOwnerItems=1", "own_lot_in_prefix"),
    ("for _,row in ipairs(Game.commodity[2589]) do row.numOwnerItems=nil end", "ownership_unknown"),
    ("tr.db.crawler.auto_buy=false", "monitor_only"),
    ("tr.db.worker_required=true;tr.workerReady=false", "worker_not_ready"),
])
def test_persisted_decisions_explain_each_skip(exchange, setup, reason):
    lua = crawler(exchange)
    lua.execute("tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false")
    if reason == "no_gap":
        lua.execute("tr.db.crawler.limits['2589'].price=100")
    lua.execute(setup)
    lua.execute("observe()")
    assert lua.eval("tr.crawler.diagnostic.last_by_item['2589'].reason") == reason
    lua.execute(r"""
      local d=tr.crawler.diagnostic;local row=d.last_by_item['2589']
      assert(d.checks==1 and d.reasons[row.reason]==1 and not tr.action)
      assert(row.configured_max==tr.db.crawler.limits['2589'].price and row.rows>=0)
      assert(#row.top<=3 and #row.raw_top<=3 and not row.book and not row.audit and not row.owners)
      assert(tr.db.crawler.diagnostics.sessions[1]==d,'evidence must be in SavedVariables')
    """)


def test_decision_keeps_gap_prices_limits_and_measured_cpu_cost(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local profile=0
      debugprofilestop=function() profile=profile+.25;return profile end
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      tr:CrawlerObserve(2589,Cennik.Adapter:Results(2589,key,true),key,true,
        {result_after_call=true,request_id=123,elapsed_ms=140,wire_response_ms=120,extract_ms=.1})
      local d=tr.crawler.diagnostic;local row=d.last_by_item['2589']
      assert(row.reason=='queued' and row.reference==100 and row.ceiling==82 and row.gap_lower==80)
      assert(row.lowest==80 and row.candidate_quantity==3 and row.request_id==123)
      assert(row.top[1].price==80 and row.top[1].quantity==3 and row.top[2].price==100)
      assert(row.analysis_ms>=.35 and row.search_ms==140 and d.gaps==1 and d.queued==1)
      assert(tr.action.lot.crawler_trace.decision_id==row.id)
    """)


def test_full_round_requires_successful_coverage_of_every_item(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;1\n2770;1'));tr:CrawlerSetMonitoring(true);tr:CrawlerTargets()
      tr.crawler.coverage_started=GetTime()
      observe();Game.advance(.1);observe()
      assert(tr.crawler.diagnostic.rounds==0 and tr.crawler.diagnostic.covered==1)
      Game.advance(.3)
      tr:CrawlerObserve(2770,{},C_AuctionHouse.MakeItemKey(2770),true,{result_after_call=true,elapsed_ms=150})
      local d=tr.crawler.diagnostic
      assert(d.rounds==1 and d.covered==0 and d.round_history[1].duration_ms==400)
      tr:CrawlerObserve(2770,{},C_AuctionHouse.MakeItemKey(2770),true,{result_after_call=true})
      assert(d.rounds==1 and d.covered==1)
      tr:CrawlerImport('2589;1\n2770;1\n2771;1')
      tr:CrawlerTargets();observe();assert(d.rounds==1 and d.covered==1,'list edits reset partial coverage')
    """)


def test_timeout_has_no_successful_coverage_and_has_elapsed_time(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);tr:Tick(.05)
      local q=tr.search;assert(q and q.crawler)
      Game.advance(10.1);tr:Tick(.05)
      local d=tr.crawler.diagnostic
      assert(d.failed_searches==1 and d.checks==0 and d.rounds==0)
      local row=d.recent[d.sequence]
      assert(row.kind=='search_failed' and row.reason=='search_timeout' and row.search_ms>=10000)
      tr:CrawlerSearchFailed(q,'search_timeout');assert(d.failed_searches==1)
    """)


def test_buy_trace_measures_worker_quote_submit_and_result_separately(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      local row=tr.crawler.diagnostic.last_by_item['2589']
      assert(tr:Request()) -- Signal published to the worker at this moment.
      Game.advance(.12);Game.click(function() assert(tr:Execute()) end)
      Game.advance(.2);Game.event('COMMODITY_PRICE_UPDATED',80,240)
      assert(Cennik.db.pending.stage=='buying')
      Game.advance(.3);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      local d=tr.crawler.diagnostic
      assert(d.attempts==1 and d.bought==3)
      assert(d.timings.worker_ms.last==120 and d.timings.quote_ms.last==200)
      assert(d.timings.result_to_submit_ms.last==320 and d.timings.purchase_response_ms.last==300)
      assert(d.timings.result_to_finish_ms.last==620 and d.timings.buy_total_ms.last==500)
      local seen={}
      for _,r in pairs(d.recent) do
        if r.decision_id==row.id then seen[r.kind]=true end
      end
      assert(seen.buy_input and seen.quote_received and seen.buy_confirmed and seen.bought)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);assert(d.bought==3)
    """)


def test_expired_worker_input_is_explained_without_purchasing(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      Game.advance(3.1);assert(not tr:Request())
      local d=tr.crawler.diagnostic;assert(d.reasons.action_expired==1)
      assert(d.attempts==0 and not Cennik.db.pending)
    """)


def test_diagnostics_are_bounded_and_do_not_serialize_full_books(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true)
      for i=1,1000 do observe() end
      local d=tr.crawler.diagnostic;assert(d.checks==1000 and #d.recent==400 and #d.round_history<=20)
      assert(#d.last_by_item['2589'].top==2)
      local old=d.id
      for i=1,4 do tr:Initialize() end
      assert(#tr.db.crawler.diagnostics.sessions==3 and tr.crawler.diagnostic.id~=old)
    """)


def test_timing_ui_and_log_show_reasons_without_enabling_resale(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);tr.db.crawler.limits['2589'].price=100
      Game.commodity[2589]={{quantity=10,unitPrice=90,numOwnerItems=0},{quantity=10,unitPrice=100,numOwnerItems=0}}
      observe();tr:Show('crawler')
      local p=tr.crawlerPanel
      assert(p.timings:GetText():find('Полных кругов',1,true) and p.timings:GetText():find('Worker',1,true))
      assert(p.verdict:GetText():find('нет гэпа 1',1,true))
      assert(p.cells[1][3]:GetText():find('Нет гэпа 18%',1,true))
      Game.click(function() p.log.scripts.OnClick() end)
      assert(tr.crawlerLogPanel:IsShown())
      assert(not tr.crawlerLogPanel.text:GetText():find('no_gap',1,true))
      assert(not tr:CrawlerResaleEnabled() and not tr.db.crawler.auto_buy)
      Game.commodity[2589]={{quantity=1,unitPrice=80,numOwnerItems=0},{quantity=10,unitPrice=100,numOwnerItems=0}}
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;tr.db.crawler.limits['2589'].price=79
      observe();tr:RefreshCrawler()
      assert(p.cells[1][3]:GetText():find('Выше вашего лимита',1,true),'a fresh gap must not hide its rejection reason')
    """)


def test_failed_purchase_api_is_an_attempt_with_unknown_result_not_a_missing_gap(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      C_AuctionHouse.StartCommoditiesPurchase=function() error('transport failure') end
      Game.click(function() assert(not tr:Execute()) end)
      local d=tr.crawler.diagnostic
      assert(d.attempts==1 and d.bought==0 and not Cennik.db.pending and #Cennik.db.sniper.unconfirmed_purchases==1)
      local found=false;for _,row in pairs(d.recent) do if row.kind=='unknown' then found=true end end
      assert(found and d.gaps==1 and d.queued==1)
    """)


def test_item_evidence_is_bounded_even_for_large_lists(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local lines={};for i=1,1200 do lines[#lines+1]=(100000+i)..';1' end
      assert(tr:CrawlerImport(table.concat(lines,'\n')));tr:CrawlerSetMonitoring(true)
      for i=1,1200 do
        tr:CrawlerObserve(100000+i,{},C_AuctionHouse.MakeItemKey(100000+i),true,{result_after_call=true})
      end
      local d=tr.crawler.diagnostic;local count=0;for _ in pairs(d.last_by_item) do count=count+1 end
      assert(count==1024 and #d.recent==400 and d.checks==1200 and d.rounds==1)
      assert(not d.last_by_item['100001'] and d.last_by_item['101200'])
    """)
