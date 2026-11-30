import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_crawler_depth import guarded


@pytest.mark.parametrize("q1,expected", [(1,0),(2,1),(10,9)])
def test_reserve_one_unit_on_first_price(exchange,q1,expected):
    lua=guarded(exchange)
    lua.execute(f"""
      assert(not tr:CrawlerJorka())
      assert(tr:CrawlerSaveSettings(30,16,50,true))
      market(200,{q1},300,100,1000,1000)
      assert(tr:CrawlerHotWindow().hot_until==30)
      assert(tr.crawler.results[2589].quantity=={expected})
      if {expected}==0 then
        assert(not tr.action and not Cennik.db.pending)
        assert(tr.crawler.diagnostic.last_by_item['2589'].reason=='jorka_reserve')
      else
        assert(tr.action.lot.quantity=={expected} and tr.action.lot.cost=={expected}*200)
        Game.click(function() assert(tr:Execute()) end)
        Game.event('COMMODITY_PRICE_UPDATED',200,{expected}*200)
        assert(Cennik.db.pending.stage=='buying')
        Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
        assert(tr.db.crawler.bought=={expected} and tr.db.crawler.spent=={expected}*200)
      end
      for _,call in ipairs(Game.calls) do assert(call.kind~='post') end
    """)


def test_reserve_is_aggregated_and_does_not_relax_depth_filter(exchange):
    lua=guarded(exchange)
    lua.execute("""
      assert(tr:CrawlerSaveSettings(30,16,50,true))
      Game.commodity[2589]={{quantity=4,unitPrice=200,numOwnerItems=0},{quantity=6,unitPrice=200,numOwnerItems=0},
        {quantity=50,unitPrice=300,numOwnerItems=0},{quantity=1000,unitPrice=1000,numOwnerItems=0}}
      observe();assert(tr.action.lot.quantity==9)
      tr:CrawlerDropAction('test');tr.db.crawler.max_units=3;observe();assert(tr.action.lot.quantity==3)
      tr:CrawlerDropAction('test');market(200,11,300,50,1000,1000)
      assert(not tr.action and tr.crawler.diagnostic.last_by_item['2589'].reason=='depth_ratio')
    """)


@pytest.mark.parametrize('stage', ['input','confirmation'])
def test_last_unit_protected_when_book_changes_after_prepare(exchange,stage):
    lua=guarded(exchange)
    lua.execute("""
      assert(tr:CrawlerSaveSettings(30,16,50,true));market(200,2,300,100,1000,1000)
      assert(tr.action.lot.quantity==1)
    """)
    if stage=='confirmation':
        lua.execute("Game.click(function() assert(tr:Execute()) end);assert(Cennik.db.pending.stage=='await_quote')")
    lua.execute("""
      tr.crawler.books[2589].rows[1].quantity=1;tr.crawler.books[2589].rows[1].available_quantity=1
    """)
    if stage=='input':
        lua.execute("Game.click(function() assert(not tr:Execute()) end)")
    else:
        lua.execute("Game.event('COMMODITY_PRICE_UPDATED',200,200)")
    lua.execute("""
      assert(not Cennik.db.pending and tr.db.crawler.bought==0)
      for _,call in ipairs(Game.calls) do assert(call.kind~='confirm') end
    """)


def test_settings_toggle_drops_prepared_action_and_cannot_change_pending_purchase(exchange):
    lua=guarded(exchange)
    lua.execute("""
      market(200,2,300,100,1000,1000);local old=tr.action.lot
      local untilAt=tr:CrawlerHotWindow().hot_until
      assert(tr:CrawlerSaveSettings(10,16,50,true));assert(not tr.action)
      assert(tr:CrawlerHotWindow().hot_until==untilAt)
      assert(not tr:CrawlerAuthorize(old,'crawler_2589'))
      observe();assert(tr.action.lot.quantity==1)
      Game.click(function() assert(tr:Execute()) end)
      assert(not tr:CrawlerSaveSettings(60,20,80,false))
      assert(tr:CrawlerJorka() and tr:CrawlerWatchSeconds()==10)
      Game.event('COMMODITY_PRICE_UPDATED',200,200);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr:CrawlerSaveSettings(10,16,50,false));observe();assert(tr.action.lot.quantity==2)
    """)


def test_ui_persistence_and_portable_profile_legacy_defaults(exchange):
    lua=guarded(exchange)
    lua.execute("""
      tr:CrawlerStop();tr:ShowCrawlerSettings();local p=tr.crawlerSettings
      assert(not p.jorka:GetChecked());p.jorka:SetChecked(true)
      p.seconds:SetText('10');p.gap:SetText('16');p.secondUnits:SetText('50')
      for _,b in ipairs(Game.frames) do if b:GetParent()==p and b:GetText()=='Сохранить' then Game.click(function() b.scripts.OnClick() end) end end
      assert(tr:CrawlerJorka() and not tr:CrawlerRunning() and not tr.db.crawler.auto_buy)
      tr:Initialize();assert(tr:CrawlerJorka())
      local text=Cennik:SettingsExport();local preview,why=Cennik:SettingsPreview(text);assert(preview,why)
      assert(preview.crawler.jorka)
      tr.db.crawler.jorka=false;assert(Cennik:SettingsApply(text));assert(tr:CrawlerJorka())
      local legacy,n=text:gsub('s7:crawlert6:','s7:crawlert5:',1);assert(n==1)
      legacy,n=legacy:gsub('s5:jorkab1','',1);assert(n==1)
      assert(Cennik:SettingsApply(legacy));assert(not tr:CrawlerJorka())
      local invalid,n=text:gsub('s5:jorkab1','s5:jorkad1:',1);assert(n==1)
      assert(not Cennik:SettingsPreview(invalid))
    """)


def test_unchanged_remaining_bait_does_not_extend_existing_timer(exchange):
    lua=guarded(exchange)
    lua.execute("""
      assert(tr:CrawlerSaveSettings(30,16,50,true));market(200,1,300,100,1000,1000)
      assert(tr:CrawlerHotWindow().hot_until==30)
      Game.advance(5);observe();assert(tr:CrawlerHotWindow().hot_until==30 and not tr.action)
      market(200,2,300,100,1000,1000);assert(tr:CrawlerHotWindow().hot_until==35 and tr.action.lot.quantity==1)
    """)


def test_individual_auctions_leave_last_auction_at_first_price(exchange):
    lua=guarded(exchange)
    lua.execute("""
      assert(tr:CrawlerSaveSettings(30,16,50,true));Game.gear[2589]=true
      Game.items[2589]={}
      for i,price in ipairs({80,80,100,100,100,100,100,100,100,100,100,100}) do
        Game.items[2589][i]={quantity=1,buyoutAmount=price,auctionID=100+i,itemKey=key,containsOwnerItem=false,containsAccountItem=false}
      end
      function observeItems() tr:CrawlerObserve(2589,Cennik.Adapter:Results(2589,key,false),key,false,{result_after_call=true}) end
      observeItems();assert(tr.action and tr.action.lot.quantity==1 and tr.action.lot.auction_id==101)
      Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_PURCHASE_COMPLETED',101)
      table.remove(Game.items[2589],1);observeItems()
      assert(not tr.action and tr.crawler.diagnostic.last_by_item['2589'].reason=='jorka_reserve')
    """)
