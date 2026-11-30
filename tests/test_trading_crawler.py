from pathlib import Path

import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading

from cennik.addon.catalog_names import with_item_names
from cennik.addon.lua_data import lua_literal


def crawler(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      r.enabled=false;tr.db.enabled=false
      CennikImport.sniper_catalog={workspace_id=Cennik.db.workspace_id,items={
        {item_id=2589,name='Linen Cloth'},{item_id=2770,name='Copper Ore'}},crawler_items={
        {item_id=2589,name='Linen Cloth',sales_per_day=1000,sales_at=Cennik:Now()},
        {item_id=2770,name='Copper Ore',sales_per_day=99,sales_at=Cennik:Now()}}}
      C_AuctionHouse.ConfirmCommoditiesPurchase=function(id,qty) table.insert(Game.calls,{kind="confirm",id=id,quantity=qty}) end
      key=C_AuctionHouse.MakeItemKey(2589)
      Game.commodity[2589]={{quantity=3,unitPrice=80,numOwnerItems=0},
        {quantity=20,unitPrice=100,numOwnerItems=0},{quantity=100,unitPrice=100,numOwnerItems=0}}
      function observe()
        tr:CrawlerObserve(2589,Cennik.Adapter:Results(2589,key,true),key,true,{result_after_call=true})
      end
      assert(tr:CrawlerImport('Linen Cloth;0.0082'))
      tr.db.crawler.watch_seconds=10 -- Existing cycle scenarios explicitly exercise a ten-second setting.
    """)
    return lua


def test_defaults_and_monitor_find_without_worker_or_purchases(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(not tr:CrawlerRunning() and not tr.db.crawler.auto_buy)
      assert(tr:CrawlerSetMonitoring(true))
      tr:Tick(.1)
      assert(tr.search and tr.search.crawler and not tr.db.enabled)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.crawler.scanned==1 and not tr.search and not tr.action and not Cennik.db.pending)
      assert(tr.crawler.results[2589].quantity==3 and tr.crawler.results[2589].reference==100)
      assert(#Game.calls==1 and Game.calls[1].kind=='search')
    """)


@pytest.mark.parametrize('prices, reference', [
    ('80,81,100',100), ('80,100,101',101), ('82,100',100),
    ('83,100',None), ('90,91,92,200',None), ('50,60,100',100),
    ('80,90,100',100), ('80,80,81,100',None), ('80,80,100',100),
    ('10000,100,81,80',100), ('426,483,498,801,9600',None), ('80',None),
])
def test_gap_only_between_the_three_cheapest_actual_offers(exchange, prices, reference):
    lua = crawler(exchange)
    lua.execute(r"""
      rows={};for p in string.gmatch("PRICES", '[0-9]+') do
        rows[#rows+1]={unit_price=tonumber(p),quantity=1,ownership_known=true,owned=false}
      end
      assessment=tr:CrawlerAssess(rows)
    """.replace("PRICES", prices))
    assert lua.eval('assessment and assessment.reference') == reference


def test_user_list_only_no_liquidity_or_catalog_required_and_round_robin(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      CennikImport.sniper_catalog=nil
      assert(tr:CrawlerImport('2589;1\n2770;2'))
      assert(#tr:CrawlerTargets()==2)
      tr:CrawlerSetMonitoring(true);tr:Tick(.1)
      assert(tr.search.strategy.item_id==2589)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      Game.clock=Game.clock+10.1;tr:Tick(.1)
      assert(tr.search.strategy.item_id==2770 and tr.crawler.cursor==2)
      tr.search=nil;tr:CrawlerStop();tr.db.crawler.limits={}
      tr:CrawlerSetMonitoring(true);tr:Tick(.1)
      assert(not tr.search,'empty user list must never scan catalog items')
    """)


def test_buy_first_level_only_and_confirm_accounting_once(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('Linen Cloth;0.0082'))
      assert(tr:CrawlerSetAutoBuy(true));tr.db.worker_required=false
      observe();assert(tr.action.crawler and tr.action.lot.quantity==3 and tr.action.lot.cost==240)
      assert(not Cennik.db.pending,'finding must not send a financial API')
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.crawler and Cennik.db.pending.stage=='await_quote')
      Game.event('COMMODITY_PRICE_UPDATED',80,240)
      assert(Cennik.db.pending and Cennik.db.pending.stage=='buying',tostring(Cennik.db.pending and Cennik.db.pending.stage)..' '..tostring(Cennik.Sniper.message)..' '..tostring(tr:Status()))
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(not Cennik.db.pending and tr.db.crawler.bought==3 and tr.db.crawler.spent==240)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr.db.crawler.bought==3)
    """)


def test_monitor_switch_cancels_prepared_and_quoted_buy(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;0.0082');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      observe();assert(tr.action)
      tr:CrawlerSetAutoBuy(false);assert(not tr.action and tr:CrawlerRunning())
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='await_quote')
      tr:CrawlerSetAutoBuy(false);assert(not Cennik.db.pending)
      Game.event('COMMODITY_PRICE_UPDATED',80,560)
      assert(not Cennik.db.pending and not tr.action)
    """)


def test_no_limit_no_buy_and_changed_limit_checked_at_execution(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr.db.crawler.limits={}
      assert(not tr:CrawlerSetAutoBuy(true))
      tr:CrawlerImport('2770;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      observe();assert(not tr.action)
      tr:CrawlerImport('2589;0.0080');observe()
      assert(tr.action.lot.quantity==3 and tr.action.lot.unit_price==80)
      tr.db.crawler.limits['2589'].price=79
      assert(not Game.click(function() return tr:Execute() end) and not Cennik.db.pending)
    """)


def test_import_is_atomic_names_decimal_comma_duplicates_and_export(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      assert(tr:CrawlerImport('Linen Cloth;1,25\nCopper Ore;2.50'))
      local saved=tr.db.crawler.limits;assert(saved['2589'].price==12500)
      assert(not tr:CrawlerImport('Linen Cloth;1\nnot an item;bad price'))
      assert(tr.db.crawler.limits==saved)
      assert(not tr:CrawlerImport('Linen Cloth;1\n2589;2'))
      assert(not tr:CrawlerImport('Linen Cloth;0'))
      assert(tr:CrawlerImport(tr:CrawlerExport()))
      assert(tr.db.crawler.limits['2770'].price==25000)
    """)


@pytest.mark.parametrize('ownership', ['numOwnerItems=nil','numOwnerItems=1'])
def test_uncertain_or_own_cheapest_commodity_never_bought(exchange, ownership):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      table.insert(Game.commodity[2589],1,{quantity=1,unitPrice=70,OWNERSHIP})
      observe();assert(not tr.action)
    """.replace("OWNERSHIP", ownership))


def test_stale_and_synchronous_cache_cannot_buy(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      C_AuctionHouse.SendSearchQuery=function()
        Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      end
      tr:Tick(.1);assert(tr.search and tr.search.crawler and not tr.action)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589);assert(tr.action)
      Game.now=Game.now+3
      assert(not Game.click(function() return tr:Execute() end) and not Cennik.db.pending)
    """)


def test_crawler_ui_is_separate_defaults_off_and_examples_only_on_open(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr.db.crawler.limits={}
      tr:Show('trap');local tradePanel=tr.panel
      Game.click(function() tradePanel.crawler.scripts.OnClick() end)
      local p=tr.crawlerPanel
      assert(p:IsShown() and not tradePanel:IsShown())
      assert(p.monitor:GetText()=='Только поиск' and p.buy:GetText()=='Поиск + выкуп')
      assert(not next(tr.db.crawler.limits))
      Game.click(function() p.transfer.scripts.OnClick() end)
      local transfer=tr.crawlerTransfer
      assert(transfer.text:GetText():find('# Runecloth;0.0505',1,true), transfer.text:GetText())
      assert(transfer.text:GetText():find('# Mageweave Cloth;0.0485',1,true))
      assert(not next(tr.db.crawler.limits))
      transfer.text:SetText('draft');tr:ShowCrawlerTransfer()
      assert(transfer.text:GetText()=='draft')
      tr:StopAll();assert(not tr:CrawlerRunning() and not tr.db.crawler.auto_buy)
    """)



def test_monitor_button_always_starts_monitor_only_even_after_auto_buy(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      observe();assert(tr.action)
      tr:CrawlerSetMonitoring(false)
      assert(not tr:CrawlerRunning() and not tr.db.crawler.auto_buy and not tr.action)
      tr:CrawlerSetMonitoring(true);observe()
      assert(tr:CrawlerRunning() and not tr.db.crawler.auto_buy and not tr.action)
    """)


def test_reload_unknown_purchase_can_be_reconciled_without_repeat(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      observe();Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',80,240)
      assert(Cennik.db.pending.stage=='buying')
      local calls=#Game.calls
      tr:Initialize();assert(Cennik.db.pending.stage=='unknown')
      tr:Tick(.1);assert(#Game.calls==calls)
      assert(Cennik.Sniper:Reconcile(true,3,240))
      assert(not Cennik.db.pending and tr.db.crawler.bought==3 and tr.db.crawler.spent==240)
    """)


def test_quote_price_jump_above_gap_ceiling_never_confirmed(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      observe();Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',83,581)
      assert(not Cennik.db.pending and tr.db.crawler.bought==0)
      for _,call in ipairs(Game.calls) do assert(call.kind~='confirm') end
    """)


def test_noncommodity_uses_auction_id_and_exact_item_key(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      Game.gear[2589]=true
      Game.items[2589]={}
      for i,price in ipairs({80,100,100,100,100,100}) do Game.items[2589][i]={quantity=5,buyoutAmount=price,
        auctionID=100+i,itemKey=key,containsOwnerItem=false,containsAccountItem=false} end
      tr:CrawlerObserve(2589,Cennik.Adapter:Results(2589,key,false),key,false,{result_after_call=true})
      assert(tr.action and tr.action.lot.auction_id==101 and tr.action.lot.quantity==1)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('AUCTION_HOUSE_PURCHASE_COMPLETED',101)
      assert(not Cennik.db.pending and tr.db.crawler.bought==1 and tr.db.crawler.spent==80)
    """)


def test_crawler_excludes_regular_strategy_and_manual_takes_priority(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      def.item_id=2770;assert(tr:AddStrategy(def));tr.db.enabled=true;tr.db.worker_required=false
      tr:CrawlerSetMonitoring(true);tr:Tick(.1)
      assert(tr.search.crawler)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      tr.ownedAsked=GetTime();tr:Tick(.1)
      assert(tr.search and tr.search.crawler and tr.search.strategy.item_id==2589)
      tr:Yield('manual search',true);assert(not tr.search)
      local calls=#Game.calls;tr:Tick(.1);assert(#Game.calls==calls)
    """)



def test_purchase_respects_quantity_cap_and_available_gold(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerImport('2589;1');tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      tr.db.crawler.max_units=2;observe()
      assert(tr.action.lot.quantity==2 and tr.action.lot.cost==160)
      tr.action=nil;Game.money=80;observe()
      assert(tr.action.lot.quantity==1 and tr.action.lot.cost==80)
    """)



def test_deep_price_jump_never_creates_a_purchase(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      Game.commodity[2589]={}
      for _,price in ipairs({75,76,77,78,79,80,81,82,100}) do
        table.insert(Game.commodity[2589],{quantity=1,unitPrice=price,numOwnerItems=0})
      end
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      observe();assert(not tr.action and not tr.crawler.results[2589])
      local row=tr.crawler.diagnostic.last_by_item['2589']
      assert(row.reason=='no_gap' and row.scope=='cheapest_three_lots' and row.considered_lots==3)
      assert(row.raw_top[1].price==75 and row.raw_top[3].price==77)
      assert(not Cennik.db.pending and tr.db.crawler.bought==0)
    """)


def test_direct_crawler_command_and_minimap_menu_entry(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      SlashCmdList.CENNIK('crawler');assert(tr.crawlerPanel:IsShown())
      tr.crawlerPanel:Hide();Cennik.CollectorUI:ToggleMenu()
      local button
      for _,b in ipairs(Cennik.CollectorUI.menuButtons) do
        if b:GetText():find('Краулер',1,true) then button=b end
      end
      assert(button and button:IsShown())
      Game.click(function() button.scripts.OnClick() end)
      assert(tr.crawlerPanel:IsShown())
    """)



def test_full_user_list_imports_with_existing_catalog_and_no_client_cache(exchange):
    lua = crawler(exchange)
    lua.globals().userList = (Path(__file__).parent / "fixtures/crawler_user_list.txt").read_text(encoding="utf-8")
    # Mirror the existing market catalog: IDs are present but many names are empty.
    ids = [14047, 4338, 4234, 4304, 2838, 8170, 3858, 3860, 10620, 13463,
           13465, 3820, 2447, 2452, 4305, 2842, 11137, 3357, 12359, 3818,
           11370, 3369, 3358, 12184, 11176, 12202, 3859, 11083, 3821, 13466,
           13889, 4339, 8839, 8167, 12037, 8846, 5634, 8831, 13888, 14048,
           13760, 4625, 13464, 3577, 8838, 7911, 12404, 2776, 2775, 4233]
    catalog = with_item_names({"workspace_id": lua.eval("Cennik.db.workspace_id"),
                               "items": [{"item_id": item, "name": ""} for item in ids]})
    lua.execute("CennikImport.sniper_catalog=" + lua_literal(catalog))
    lua.execute(r"""
      tr.db.crawler.limits={};C_Item.GetItemInfo=function() return nil end
      ok,reason=tr:CrawlerImport(userList)
    """)
    assert lua.eval("ok"), lua.eval("reason")
    assert lua.eval("#tr:CrawlerTargets()") == 50
    assert lua.eval("tr.db.crawler.limits['14047'].price") == 505
    assert lua.eval("tr.db.crawler.limits['4233'].price") == 875
    assert lua.eval("tr.db.crawler.limits['3358'].price") == 678
    lua.execute("assert(tr:CrawlerImport(tr:CrawlerExport()))")
    assert lua.eval("#tr:CrawlerTargets()") == 50



def test_localized_catalog_aliases_resolve_english_and_russian_names(exchange):
    lua = crawler(exchange)
    catalog = with_item_names({"workspace_id": lua.eval("Cennik.db.workspace_id"),
                              "items": [{"item_id": 14047, "name": "Руническая ткань"}]})
    lua.execute("CennikImport.sniper_catalog=" + lua_literal(catalog))
    lua.execute(r"""
      C_Item.GetItemInfo=function() return nil end
      assert(tr:CrawlerResolve('Runecloth')==14047)
      assert(tr:CrawlerResolve('Руническая ткань')==14047)
      assert(tr:CrawlerImport('Runecloth;0,0505'))
    """)


def test_import_failure_visible_on_main_screen_and_line_numbered(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:Show('crawler');tr:ShowCrawlerTransfer()
      local p=tr.crawlerTransfer;local saved=tr.db.crawler.limits
      p.text:SetText('Linen Cloth;1\nnot an item;0')
      Game.click(function() p.apply.scripts.OnClick() end)
      assert(tr.db.crawler.limits==saved)
      assert(p.message:GetText():find('Строка 2',1,true))
      assert(tr.crawlerPanel.status:GetText()==p.message:GetText())
      p.text:SetText('Linen Cloth;1')
      Game.click(function() p.apply.scripts.OnClick() end)
      assert(not tr.crawlerPanel.error and #tr:CrawlerTargets()==1)
    """)


def test_import_accepts_bom_and_windows_or_mac_line_endings(exchange):
    lua = crawler(exchange)
    lua.globals().pasted = "\ufeffLinen Cloth;0,0505\r\nCopper Ore;0.1000\r"
    lua.execute("assert(tr:CrawlerImport(pasted))")
    assert lua.eval("#tr:CrawlerTargets()") == 2
    assert lua.eval("tr.db.crawler.limits['2589'].price") == 505



def setup_name_search(lua):
    lua.execute(r"""
      Game.browse={};Game.browseFull=true
      C_AuctionHouse.SendBrowseQuery=function(query)
        Game.browseQuery=query;table.insert(Game.calls,{kind='browse'})
      end
      C_AuctionHouse.GetBrowseResults=function() return Game.browse end
      C_AuctionHouse.HasFullBrowseResults=function() return Game.browseFull end
      C_AuctionHouse.GetItemKeyInfo=function(key) return {itemName=Game.localized[key.itemID]} end
      C_AuctionHouse.RequestMoreBrowseResults=function() Game.moreBrowse=true end
    """)


def test_any_new_name_saved_and_resolved_without_catalog_or_manual_ids(exchange):
    lua = crawler(exchange)
    setup_name_search(lua)
    lua.execute(r"""
      CennikImport.sniper_catalog=nil
      assert(tr:CrawlerImport('Future Material;0.1234'))
      assert(next(tr.db.crawler.unresolved) and not next(tr.db.crawler.limits))
      tr:Show('crawler')
      assert(tr.crawlerPanel.summary:GetText():find('1',1,true))
      tr:Tick(.1);assert(Game.browseQuery.searchString=='Future Material')
      Game.localized[900001]='Future Material';Game.localized[900002]='Greater Future Material'
      Game.browse={{itemKey=C_AuctionHouse.MakeItemKey(900002)},{itemKey=C_AuctionHouse.MakeItemKey(900001)}}
      Game.event('AUCTION_HOUSE_BROWSE_RESULTS_UPDATED')
      assert(not next(tr.db.crawler.unresolved) and tr.db.crawler.limits['900001'].price==1234)
      assert(not tr.db.crawler.limits['900002'] and not tr.action and not Cennik.db.pending)
    """)


def test_temporarily_absent_item_kept_retried_and_resolved_without_reimport(exchange):
    lua = crawler(exchange)
    setup_name_search(lua)
    lua.execute(r"""
      assert(tr:CrawlerImport('Future Material;1'))
      tr:Tick(.1);Game.event('AUCTION_HOUSE_BROWSE_RESULTS_UPDATED')
      local row=tr.db.crawler.unresolved['future material']
      assert(row and row.status and row.retry_at>GetTime())
      assert(tr:CrawlerExport():find('Future Material;1.0000',1,true))
      Game.clock=Game.clock+61;tr:Tick(.1)
      assert(tr.search and tr.search.crawler_lookup)
      Game.localized[900001]='Future Material'
      Game.browse={{itemKey=C_AuctionHouse.MakeItemKey(900001)}}
      Game.event('AUCTION_HOUSE_BROWSE_RESULTS_UPDATED')
      assert(tr.db.crawler.limits['900001'] and not next(tr.db.crawler.unresolved))
    """)


def test_new_name_requires_complete_results_and_never_selects_ambiguous_item(exchange):
    lua = crawler(exchange)
    setup_name_search(lua)
    lua.execute(r"""
      assert(tr:CrawlerImport('Future Material;1'));tr:Tick(.1)
      Game.localized[900001]='Future Material';Game.localized[900002]='Future Material'
      Game.browse={{itemKey=C_AuctionHouse.MakeItemKey(900001)},{itemKey=C_AuctionHouse.MakeItemKey(900002)}}
      Game.browseFull=false;Game.event('AUCTION_HOUSE_BROWSE_RESULTS_UPDATED')
      assert(tr.search.more and not next(tr.db.crawler.limits))
      Game.clock=Game.clock+2;tr:Tick(.1);assert(Game.moreBrowse)
      Game.browseFull=true;Game.event('AUCTION_HOUSE_BROWSE_RESULTS_UPDATED')
      local row=tr.db.crawler.unresolved['future material']
      assert(row and row.status:find('несколько',1,true))
      assert(not next(tr.db.crawler.limits) and not tr.action and not Cennik.db.pending)
    """)


def test_pending_name_import_survives_reload_and_stop_all_pauses_lookup(exchange):
    lua = crawler(exchange)
    setup_name_search(lua)
    lua.execute(r"""
      assert(tr:CrawlerImport('Future Material;1'))
      tr:Initialize();assert(tr.db.crawler.unresolved['future material'].price==10000)
      tr:StopAll();local calls=#Game.calls;tr:Tick(.1)
      assert(#Game.calls==calls and not tr.search)
      tr:CrawlerSetMonitoring(true);tr:Tick(.1)
      assert(tr.search and tr.search.crawler_lookup)
      tr:StopAll();assert(not tr.search)
    """)



def test_ambiguous_name_can_be_selected_by_click_without_entering_ids(exchange):
    lua = crawler(exchange)
    setup_name_search(lua)
    lua.execute(r"""
      assert(tr:CrawlerImport('Future Material;0.1234'));tr:Tick(.1)
      Game.localized[900001]='Future Material';Game.localized[900002]='Future Material'
      Game.browse={{itemKey=C_AuctionHouse.MakeItemKey(900001)},{itemKey=C_AuctionHouse.MakeItemKey(900002)}}
      Game.event('AUCTION_HOUSE_BROWSE_RESULTS_UPDATED')
      tr:Show('crawler');local p=tr.crawlerPanel
      assert(p.choose[1]:IsShown())
      Game.click(function() p.choose[1].scripts.OnClick() end)
      local choices=tr.crawlerChoices
      assert(choices:IsShown() and choices.rows[2].itemID==900002)
      Game.click(function() choices.rows[2].scripts.OnClick() end)
      assert(not choices:IsShown() and not next(tr.db.crawler.unresolved))
      assert(tr.db.crawler.limits['900002'].price==1234 and not tr.db.crawler.limits['900001'])
      assert(not tr.action and not Cennik.db.pending)
    """)



def test_displayed_samples_are_comments_and_cannot_become_purchase_targets(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr.db.crawler.limits={};tr:Show('crawler');tr:ShowCrawlerTransfer()
      local p=tr.crawlerTransfer
      Game.click(function() p.apply.scripts.OnClick() end)
      assert(not next(tr.db.crawler.limits) and not tr:CrawlerSetAutoBuy(true))
      p.text:SetText(p.text:GetText()..'\nLinen Cloth;0.0082')
      Game.click(function() p.apply.scripts.OnClick() end)
      assert(#tr:CrawlerTargets()==1 and tr.db.crawler.limits['2589'])
      assert(not tr.db.crawler.limits['25'] and not tr.db.crawler.limits['35'])
    """)


def test_incident_legacy_sword_and_staff_example_is_paused_on_upgrade(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr.db.crawler={monitoring=true,auto_buy=true,max_units=1,limits={
        ['25']={name='Worn Shortsword',price=12500,line=2},
        ['35']={name='Bent Staff',price=25000,line=3}}}
      tr:Initialize()
      assert(tr.db.crawler.review_required and not tr.db.crawler.auto_buy and not tr:CrawlerRunning())
      assert(not tr:CrawlerSetAutoBuy(true))
      assert(not tr:CrawlerImport(tr:CrawlerExport()))
      tr:Show('crawler')
      assert(tr.crawlerPanel.rows[1]:GetText():find('Worn Shortsword',1,true))
      assert(tr.crawlerPanel.status:GetText():find('заблокированы',1,true))
      assert(tr:CrawlerImport('Linen Cloth;0.0082'))
      assert(not tr.db.crawler.review_required and not tr.db.crawler.limits['25'])
      assert(tr:CrawlerSetAutoBuy(true))
    """)


@pytest.mark.parametrize('change', ["tr.action.lot.item_id=25", "tr.action.lot.key.itemID=25", "tr.action.rule_id='crawler_25'"])
def test_crawler_buy_rechecks_allowlist_and_all_item_identities(exchange, change):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe();assert(tr.action)
    """)
    lua.execute(change)
    lua.execute("assert(not Game.click(function() return tr:Execute() end));assert(not Cennik.db.pending)")


def test_imported_list_revision_checked_again_before_quote_confirmation(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      Game.click(function() assert(tr:Execute()) end)
      tr.db.crawler.list_revision=tr.db.crawler.list_revision+1
      Game.event('COMMODITY_PRICE_UPDATED',80,240)
      assert(not Cennik.db.pending)
      for _,call in ipairs(Game.calls) do assert(call.kind~='confirm') end
    """)


def test_foreign_item_search_result_never_relabels_sword_as_material(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      Game.items[2589]={{quantity=1,buyoutAmount=80,auctionID=101,
        itemKey=C_AuctionHouse.MakeItemKey(25),containsOwnerItem=false,containsAccountItem=false}}
      local rows=Cennik.Adapter:Results(2589,key,false)
      assert(#rows==0 and Cennik.Adapter.resultDiagnostic.identity_rejected==1)
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      tr:CrawlerObserve(2589,{
        {item_id=25,item_key=C_AuctionHouse.MakeItemKey(25),quantity=1,available_quantity=1,unit_price=80,auction_id=101,ownership_known=true,owned=false},
        {item_id=2589,item_key=key,quantity=1,available_quantity=1,unit_price=100,auction_id=102,ownership_known=true,owned=false}
      },key,false,{result_after_call=true})
      assert(not tr.action and not Cennik.db.pending)
    """)



def test_explicit_fuzzy_selection_displays_actual_item_name_not_search_text(exchange):
    lua = crawler(exchange)
    setup_name_search(lua)
    lua.execute(r"""
      assert(tr:CrawlerImport('Future Material;1'));tr:Tick(.1)
      Game.localized[900001]='Greater Future Material'
      Game.browse={{itemKey=C_AuctionHouse.MakeItemKey(900001)}}
      Game.event('AUCTION_HOUSE_BROWSE_RESULTS_UPDATED')
      local entry=tr.db.crawler.unresolved['future material'];assert(entry.choices)
      assert(tr:CrawlerChooseItem(entry,900001))
      assert(tr.db.crawler.limits['900001'].name=='Greater Future Material')
      assert(tr.db.crawler.limits['900001'].imported_name=='Future Material')
      assert(tr:CrawlerImport('Future Material;1'))
      assert(tr.db.crawler.unresolved['future material'] and not tr.db.crawler.limits['900001'])
    """)


def test_owned_or_unknown_offers_do_not_pull_a_fourth_reference_into_the_window(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      local r={
        {unit_price=80,quantity=1,ownership_known=true,owned=false},
        {unit_price=81,quantity=1,ownership_known=true,owned=true},
        {unit_price=82,quantity=1,ownership_known=false,owned=false},
        {unit_price=10000,quantity=1,ownership_known=true,owned=false}}
      local finding,meta=tr:CrawlerAssess(r)
      assert(not finding and meta.considered_lots==3 and meta.owned_rows==1 and meta.unknown_owner_rows==1)
      assert(meta.raw_top[3].price==82 and meta.level_count==1)
    """)
