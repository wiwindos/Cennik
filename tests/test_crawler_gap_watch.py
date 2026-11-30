import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


@pytest.mark.parametrize('buying', [False, True])
def test_above_cap_moves_on_without_monitoring(exchange, buying):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;0.0079\n2770;1'))
      tr:CrawlerSetMonitoring(true)
    """)
    if buying:
        lua.execute('tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false')
    lua.execute(r"""
      tr:Tick(.05);assert(tr.search.strategy.item_id==2589)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr:CrawlerHotWindow() and not tr.action and not Cennik.db.pending)
      assert(tr.crawler.diagnostic.last_by_item['2589'].analysis_skipped)
      tr:Tick(.05);assert(tr.search.strategy.item_id==2770 and tr.search.crawler_visit=='background')
    """)


def test_unchanged_hot_gap_cannot_rearm_expired_window(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;1\n2770;1'));tr:CrawlerSetMonitoring(true)
      tr:Tick(.05);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      Game.advance(9.9);tr:Tick(.05)
      assert(tr.search.crawler_visit=='hot')
      Game.advance(.1);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr:CrawlerHotWindow())
      Game.advance(.1);tr:Tick(.05)
      assert(tr.search and tr.search.strategy.item_id==2770 and tr.search.crawler_visit=='background')
    """)


def test_disappearing_gap_does_not_end_window_early(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;1\n2770;1'));tr:CrawlerSetMonitoring(true)
      tr:Tick(.05);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      Game.commodity[2589]={{quantity=10,unitPrice=99,numOwnerItems=0},{quantity=10,unitPrice=100,numOwnerItems=0}}
      Game.advance(5);tr:Tick(.05);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(not tr.crawler.results[2589] and tr:CrawlerHotWindow().hot_until==10)
      tr:Show('crawler');assert(tr.crawlerPanel.cells[1][3]:GetText():find('Нет гэпа 18%',1,true))
      tr:Tick(.05);assert(tr.search.strategy.item_id==2589)
    """)


def test_gap_renews_before_purchase_and_failures_do_not_cancel_that_extension(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe()
      assert(tr:CrawlerHotWindow().hot_until==10 and not tr.action)
      Game.advance(8);tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;Game.commodity[2589][1].unitPrice=79;observe()
      Game.click(function() assert(tr:Execute()) end)
      Game.advance(.2);Game.event('COMMODITY_PRICE_UPDATED',79,237)
      assert(tr:CrawlerHotWindow().hot_until==18,'gap already extended the window')
      Game.advance(.3);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr:CrawlerHotWindow().hot_until==18)
      Game.advance(8);observe();Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',79,237);Game.event('COMMODITY_PURCHASE_FAILED',2589)
      assert(tr:CrawlerHotWindow().hot_until==18,'failed purchase does not extend an unchanged gap')
      Game.advance(.5);Game.commodity[2589][1].unitPrice=78;observe();Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',78,234);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr:CrawlerHotWindow().hot_until==27 and tr.db.crawler.bought==6)
    """)


def test_reload_restores_only_remaining_time_and_list_change_or_stop_ends_focus(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe();Game.advance(4);tr:Initialize()
      assert(tr:CrawlerHotWindow().hot_until==10,'reload must not restart the ten seconds')
      tr:CrawlerImport('2770;1');assert(not tr:CrawlerHotWindow())
      tr:CrawlerImport('2589;1');observe();assert(tr:CrawlerHotWindow())
      tr:CrawlerStop();assert(not tr:CrawlerHotWindow() and not tr.db.crawler.watch)
    """)


def test_no_name_lookup_or_background_query_uses_a_hot_window_turn(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetMonitoring(true);observe()
      tr.db.crawler.unresolved['new material']={name='New Material',price=100,line=2}
      assert(not tr:CrawlerResolveTick())
      tr:CrawlerWarmKeys();Game.throttled=true
      local n=#Game.calls;tr:Tick(.05);assert(#Game.calls==n and not tr.search)
      Game.throttled=false;tr:Tick(.05)
      assert(tr.search.crawler and tr.search.strategy.item_id==2589)
    """)


@pytest.mark.parametrize('jorka',[False,True])
def test_tiger_meat_rejected_depth_cannot_renew_window_and_next_item_is_scanned(exchange,jorka):
    lua=crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;0.0867\n2770;1'))
      assert(tr:CrawlerSaveSettings(30,16,50,JORKA))
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      function meat(q)
        Game.commodity[2589]={{quantity=q,unitPrice=519,numOwnerItems=0},
          {quantity=2,unitPrice=671,numOwnerItems=0},{quantity=11,unitPrice=687,numOwnerItems=0}}
      end
      meat(13);tr:Tick(.05);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr:CrawlerHotWindow().hot_until==30 and tr.crawler.cursor==1)
      local deadline=tr.db.crawler.watch.reset_at
      for _,q in ipairs({1,7,1,5,17}) do
        Game.advance(5);meat(q);observe()
        assert(tr:CrawlerHotWindow().hot_until==30 and tr.db.crawler.watch.reset_at==deadline)
        assert(tr.crawler.diagnostic.last_by_item['2589'].reason=='depth_ratio')
      end
      Game.advance(5);meat(13);observe()
      assert(not tr:CrawlerHotWindow() and not tr.action and not Cennik.db.pending)
      assert(tr.db.crawler.bought==0 and tr.db.crawler.spent==0)
      tr:Tick(.05)
      assert(tr.search.strategy.item_id==2770 and tr.search.crawler_visit=='background')
      assert(not tr.db.crawler.watch)
    """.replace('JORKA',str(jorka).lower()))


def test_only_buyable_first_level_growth_renews_not_second_level_inside_gap(exchange):
    lua=crawler(exchange)
    lua.execute("""
      tr:CrawlerSetMonitoring(true)
      Game.commodity[2589]={{quantity=3,unitPrice=80,numOwnerItems=0},
        {quantity=20,unitPrice=81,numOwnerItems=0},{quantity=100,unitPrice=100,numOwnerItems=0}}
      observe();assert(tr:CrawlerHotWindow().hot_until==10)
      Game.advance(5);Game.commodity[2589][2].quantity=21;observe()
      assert(tr.crawler.diagnostic.last_by_item['2589'].depth_allowed)
      assert(tr:CrawlerHotWindow().hot_until==10,'second price is not buyable even below gap ceiling')
      Game.advance(1);Game.commodity[2589][1].quantity=4;observe()
      assert(tr:CrawlerHotWindow().hot_until==16,'valid first-price supply still extends before a purchase')
      assert(not tr.action and not Cennik.db.pending,'monitor-only must remain monitor-only')
    """)


def test_jorka_single_new_unit_does_not_renew_but_buyable_pair_does(exchange):
    lua=crawler(exchange)
    lua.execute("""
      assert(tr:CrawlerSaveSettings(10,18,50,true));tr:CrawlerSetMonitoring(true)
      Game.commodity[2589]={{quantity=1,unitPrice=80,numOwnerItems=0},{quantity=10,unitPrice=100,numOwnerItems=0}}
      observe();assert(tr:CrawlerHotWindow().hot_until==10)
      Game.advance(5);Game.commodity[2589][1].unitPrice=79;observe()
      assert(tr:CrawlerHotWindow().hot_until==10 and tr.crawler.diagnostic.last_by_item['2589'].reason=='jorka_reserve')
      Game.advance(1);Game.commodity[2589][1].quantity=2;observe()
      assert(tr:CrawlerHotWindow().hot_until==16)
    """)


def test_new_individual_auction_ids_cannot_bypass_depth_filter_for_renewal(exchange):
    lua=crawler(exchange)
    lua.execute("""
      tr:CrawlerSetMonitoring(true);Game.gear[2589]=true;Game.items[2589]={}
      for i,p in ipairs({80,80,100,100,100,100,100}) do
        Game.items[2589][i]={quantity=1,buyoutAmount=p,auctionID=100+i,itemKey=key,containsOwnerItem=false,containsAccountItem=false}
      end
      function items() tr:CrawlerObserve(2589,Cennik.Adapter:Results(2589,key,false),key,false,{result_after_call=true}) end
      items();assert(tr:CrawlerHotWindow().hot_until==10)
      Game.advance(5);Game.items[2589][1].auctionID=500;items()
      assert(tr.crawler.diagnostic.last_by_item['2589'].reason=='depth_ratio' and tr:CrawlerHotWindow().hot_until==10)
      Game.advance(5);Game.items[2589][1].auctionID=501;items()
      assert(not tr:CrawlerHotWindow(),'rejected new IDs must not rearm an expired window')
      Game.advance(1);table.remove(Game.items[2589],2);Game.items[2589][1].auctionID=502;items()
      assert(tr:CrawlerHotWindow().hot_until==21,'a new individual auction with valid depth can start a new window')
    """)
