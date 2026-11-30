
import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


def test_actual_bulk_incident_uses_second_price_and_never_prepares_purchase(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr.db.crawler.limits['2589'].price=1138;tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      Game.commodity[2589]={{quantity=734,unitPrice=898,numOwnerItems=0},{quantity=360,unitPrice=899,numOwnerItems=0},{quantity=11,unitPrice=2074,numOwnerItems=0}}
      for i=1,4 do observe();assert(not tr.action and not Cennik.db.pending and not tr:CrawlerHotWindow()) end
      local row=tr.crawler.diagnostic.last_by_item['2589']
      assert(row.reason=='no_gap' and row.reference==899 and row.ignored_third and row.second_price_quantity==360)
      assert(row.reference_source=='second_price_volume' and row.max_gap<.12)
      assert(tr.db.crawler.bought==0 and tr.db.crawler.spent==0)
    """)


@pytest.mark.parametrize('quantity',[1,49,50])
def test_small_second_volume_keeps_original_three_price_analysis_and_thin_third_is_allowed(exchange,quantity):
    lua=crawler(exchange)
    lua.execute(r"""
      local f,m=tr:CrawlerAssess({{unit_price=80,quantity=3,ownership_known=true,owned=false},
        {unit_price=81,quantity=QUANTITY,ownership_known=true,owned=false},{unit_price=100,quantity=1,ownership_known=true,owned=false}})
      assert(f and f.reference==100 and f.ceiling==82 and m.reference_source=='cheapest_three')
    """.replace('QUANTITY',str(quantity)))


def test_large_second_volume_still_buys_real_gap_and_profit_uses_that_reference(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      Auctionator.Constants={AfterAHCut=.95}
      tr.db.crawler.limits['2589'].price=900;tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      Game.commodity[2589]={{quantity=10,unitPrice=700,numOwnerItems=0},{quantity=51,unitPrice=1000,numOwnerItems=0},{quantity=1,unitPrice=3000,numOwnerItems=0}}
      observe();assert(tr.action.lot.quantity==10 and tr.action.lot.limit==700 and tr.action.lot.resale_reference==1000)
      Game.click(function() assert(tr:Execute()) end);Game.event('COMMODITY_PRICE_UPDATED',700,7000);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      local _,t=tr:MetricsReport('all','crawler')
      assert(t.bought==10 and t.average_sale==1000 and t.entry_profit==2500)
    """)


def test_second_price_counts_foreign_units_not_owned_volume_and_ignores_fourth_offer(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      local rows={{unit_price=80,quantity=1,ownership_known=true,owned=false},
        {unit_price=81,quantity=100,available_quantity=50,owner_quantity=50,ownership_known=true,owned=false},
        {unit_price=100,quantity=1,ownership_known=true,owned=false},{unit_price=10000,quantity=1000,ownership_known=true,owned=false}}
      local f,m=tr:CrawlerAssess(rows);assert(f.reference==100 and m.second_price_quantity==50)
      rows[2].available_quantity=51;f,m=tr:CrawlerAssess(rows)
      assert(not f and m.reference==81 and m.ignored_third)
    """)


def test_above_cap_skips_expensive_analysis_and_hot_watch_then_moves_to_next_item(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('2589;0.0079\n2770;1'));tr:CrawlerSetMonitoring(true)
      tr.CrawlerAssess=function() error('gap analysis must be skipped') end
      tr.CrawlerSalePrice=function() error('market-price analysis must be skipped') end
      tr.CrawlerObserveGap=function() error('hot-window analysis must be skipped') end
      tr:Tick(.05);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      local row=tr.crawler.diagnostic.last_by_item['2589']
      assert(row.reason=='above_max_price' and row.analysis_skipped and row.lowest==80 and row.considered_lots==0)
      assert(not tr:CrawlerHotWindow() and not tr.action and not tr.crawler.results[2589])
      tr:Tick(.05);assert(tr.search.strategy.item_id==2770 and tr.search.crawler_visit=='background')
    """)


def test_price_equal_to_cap_is_analyzed_and_fresh_no_gap_invalidates_unsent_quote(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr.db.crawler.limits['2589'].price=80;tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      observe();assert(tr.action and tr.action.lot.quantity==3)
      local old=tr.action.lot
      Game.click(function() assert(tr:Execute()) end);assert(Cennik.db.pending.stage=='await_quote')
      Game.commodity[2589]={{quantity=1,unitPrice=80,numOwnerItems=0},{quantity=51,unitPrice=81,numOwnerItems=0},{quantity=1,unitPrice=200,numOwnerItems=0}}
      observe();assert(not Cennik.db.pending and not tr.action)
      assert(not tr:CrawlerAuthorize(old,'crawler_2589'))
      Game.event('COMMODITY_PRICE_UPDATED',80,240);assert(tr.db.crawler.bought==0)
    """)


def test_threshold_settings_ui_persistence_and_import_export(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerSecondPriceUnits()==50)
      tr:ShowCrawlerSettings();local p=tr.crawlerSettings
      assert(tonumber(p.secondUnits:GetText())==50 and p:GetHeight()==420)
      p.seconds:SetText('31');p.gap:SetText('19');p.secondUnits:SetText('70')
      for _,b in ipairs(Game.frames) do if b:GetParent()==p and b:GetText()=='Сохранить' then Game.click(function() b.scripts.OnClick() end) end end
      assert(tr:CrawlerSecondPriceUnits()==70 and tr:CrawlerWatchSeconds()==31 and tr:CrawlerGap()==19)
      assert(not tr:CrawlerSaveSettings(31,19,0) and not tr:CrawlerSaveSettings(31,19,2.5))
      tr:Initialize();assert(tr:CrawlerSecondPriceUnits()==70)
      local text=Cennik:SettingsExport();local preview,why=Cennik:SettingsPreview(text);assert(preview,why)
      assert(preview.crawler.second_price_units==70)
      assert(tr:CrawlerSaveSettings(31,19,10))
      local ok,msg=Cennik:SettingsApply(text);assert(ok,msg);assert(tr:CrawlerSecondPriceUnits()==70)
      local legacy,n=text:gsub('s7:crawlert6:','s7:crawlert5:',1);assert(n==1)
      legacy,n=legacy:gsub('s18:second_price_unitsd70:','',1);assert(n==1)
      local old,why=Cennik:SettingsPreview(legacy);assert(old,why);assert(old.crawler.second_price_units==50)
    """)
