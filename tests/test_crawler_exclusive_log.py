from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


def test_crawler_stops_all_other_strategies_and_blocks_their_relaunch(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr.db.strategies.other={id='trade_999',kind='trap',item_id=2770,enabled=true}
      tr.db.rotation={running=true,current='trade_999'}
      r.enabled=true;tr.db.auto_rules[r.definition.id]=true
      tr.followupSearch='trade_999';tr.search={strategy=tr.db.strategies.other,kind='detail'}
      assert(tr:CrawlerSetAutoBuy(true));tr.db.worker_required=false
      assert(not tr.db.strategies.other.enabled and not r.enabled and not next(tr.db.auto_rules))
      assert(not tr.db.rotation.running and not tr.followupSearch and not tr.search)
      assert(not tr:StartAllTraps() and not tr:StartGoal('sell',{}))
      assert(not tr:SetAutoRule(r.definition.id,true))
      -- Direct event paths and regular sniper ticks must also respect exclusivity.
      tr.db.strategies.other.enabled=true;r.enabled=true
      assert(not tr:StrategyEnabled(tr.db.strategies.other))
      assert(not Cennik.Sniper:CanSend(true,tr.db.strategies.other))
      assert(not Cennik.Sniper:CanSend())
      Cennik.Sniper:Tick(.1);assert(not Cennik.Sniper.current)
      tr:Tick(.1);assert(tr.search and tr.search.crawler)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action and tr.action.crawler)
      tr:CrawlerStop();assert(not tr.db.rotation.running,'stopping does not restart old strategies')
    """)


def test_finding_is_not_published_before_api_ready_and_keeps_original_deadline(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      Game.throttled=true;observe()
      local a=tr.action;assert(a and not tr:Request() and not a.published_at)
      Game.advance(.6);assert(not tr:Request() and tr.action==a and not Cennik.db.pending)
      Game.throttled=false;assert(tr:Request()==a and a.ready_ms==600)
      Game.advance(.1);Game.click(function() assert(tr:Execute()) end)
      assert(tr.crawler.diagnostic.timings.worker_ms.last==100)
      assert(tr.crawler.diagnostic.timings.ready_ms.last==600)
      Game.event('COMMODITY_PRICE_UPDATED',80,240);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      Game.throttled=true;observe();local created=tr.action.created
      Game.advance(3.1);assert(not tr:Request() and not tr.action)
      assert(created==.7 and tr.crawler.diagnostic.reasons.action_expired==1)
    """)


def test_purchase_row_is_replaced_by_the_next_market_result_after_hot_window(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',80,240);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      tr:Show('crawler');local p=tr.crawlerPanel
      assert(p.cells[1][3]:GetText():find('Частый поиск',1,true))
      Game.advance(10.1);tr.db.crawler.limits['2589'].price=100
      Game.commodity[2589]={{quantity=10,unitPrice=99,numOwnerItems=0},{quantity=10,unitPrice=100,numOwnerItems=0}}
      observe();tr:RefreshCrawler()
      assert(p.cells[1][3]:GetText():find('Нет гэпа 18%',1,true))
      assert(not p.cells[1][3]:GetText():find('Куплено',1,true))
      assert(tr.db.crawler.bought==3 and tr.db.crawler.log.entries[#tr.db.crawler.log.entries].kind=='bought')
    """)


def test_user_log_preserves_actual_bulk_price_and_deduplicates_critical_messages(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',80,240);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      local log=tr.db.crawler.log;local n=#log.entries
      local last=log.entries[n]
      assert(last.kind=='bought' and last.quantity==3 and last.cost==240)
      tr:CrawlerLog('bought',last);assert(#log.entries==n,'duplicate success must not duplicate money')
      local text=tr:CrawlerLogText()
      assert(text:find('80 м.',1,true) and text:find('всего 2 с. 40 м.',1,true))
      for i=1,100 do tr:CrawlerLog('input_error',{reason='operation_busy',item_id=2589}) end
      assert(#log.entries==n+1 and log.entries[#log.entries].repeats==100)
      for i=1,250 do tr:CrawlerLog('bought',{item_id=2589,quantity=1,cost=80,attempt_id='test:'..i}) end
      assert(#log.entries==200)
      tr:ShowCrawlerLog();assert(not tr.crawlerLogPanel.text:HasFocus(),'opening the log must not pause trading')
      assert(not tr:CrawlerResaleEnabled())
    """)


def test_migrated_purchase_log_does_not_depend_on_short_diagnostic_ring(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr.db.crawler.log=nil
      Cennik.db.sniper.history={
        {kind='purchase',state='bought',rule_id='crawler_2589',item_id=2589,quantity=12,cost_copper=1200,at=Game.now,attempt_id='old'},
        {kind='purchase',state='bought',rule_id='other',item_id=25,quantity=1,cost_copper=5000,at=Game.now},
        {kind='purchase',state='api_error',rule_id='crawler_2589',item_id=2589,quantity=12,cost_copper=1200,at=Game.now}}
      tr:CrawlerLogInit();tr:CrawlerLogInit()
      assert(#tr.db.crawler.log.entries==1 and tr.db.crawler.log.entries[1].cost==1200)
      tr:Initialize();assert(#tr.db.crawler.log.entries==1)
    """)


def test_readiness_closing_after_publication_retires_only_unexecuted_ticket(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      local a=tr:Request();local nonce=a.nonce;local created=a.created
      Game.throttled=true
      Game.click(function() assert(not tr:Execute()) end)
      assert(tr.action==a and a.needs_nonce and not Cennik.db.pending)
      Game.advance(.2);Game.throttled=false
      assert(tr:Request()==a and a.nonce~=nonce and a.created==created)
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='await_quote')
      Game.event('COMMODITY_PRICE_UPDATED',80,240);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr.db.crawler.bought==3)
    """)
