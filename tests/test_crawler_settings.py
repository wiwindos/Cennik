from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


def test_default_thirty_seconds_custom_gap_and_persistence(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr.db.crawler.watch_seconds=nil;tr:Initialize()
      assert(tr:CrawlerWatchSeconds()==30 and tr:CrawlerGap()==18)
      tr:CrawlerSetMonitoring(true);observe();assert(tr:CrawlerHotWindow().hot_until==30)
      Game.advance(5);assert(tr:CrawlerSaveSettings(45,25))
      assert(tr:CrawlerHotWindow().hot_until==45 and tr:CrawlerGap()==25)
      local f=tr:CrawlerAssess({{unit_price=80,quantity=1,ownership_known=true},{unit_price=100,quantity=1,ownership_known=true}})
      assert(not f,'20 percent gap is below configured 25 percent')
      assert(tr:CrawlerSaveSettings(45,20));f=tr:CrawlerAssess({{unit_price=80,quantity=1,ownership_known=true},{unit_price=100,quantity=1,ownership_known=true}})
      assert(f and f.ceiling==80)
      tr:Initialize();assert(tr:CrawlerWatchSeconds()==45 and tr:CrawlerGap()==20)
      assert(not tr:CrawlerSaveSettings(0,20) and not tr:CrawlerSaveSettings(30,100))
      assert(tr:CrawlerWatchSeconds()==45 and tr:CrawlerGap()==20)
    """)


def test_settings_button_saves_decimal_gap_without_enabling_purchase(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:Show('crawler');Game.click(function() tr.crawlerPanel.settings.scripts.OnClick() end)
      local p=tr.crawlerSettings;assert(p:IsShown())
      p.seconds:SetText('30');p.gap:SetText('18,5')
      for _,frame in ipairs(Game.frames) do
        if frame:GetParent()==p and frame:GetText()=='Сохранить' then Game.click(function() frame.scripts.OnClick() end) end
      end
      assert(not p:IsShown() and tr:CrawlerWatchSeconds()==30 and tr:CrawlerGap()==18.5)
      assert(not tr.db.crawler.auto_buy and tr.crawlerPanel.flow:GetText():find('18.5',1,true))
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',80,240);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr:CrawlerHotWindow().hot_until==GetTime()+30)
    """)
