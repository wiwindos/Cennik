from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler
from test_trading_lua import trading


def test_repeated_gap_above_cap_does_not_renew_window(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;tr.db.crawler.limits['2589'].price=79
      observe();assert(not tr:CrawlerHotWindow() and not tr.action)
      Game.advance(8)
      tr:CrawlerObserve(2589,Cennik.Adapter:Results(2589,key,true),key,true,{result_after_call=true,crawler_visit='hot'})
      assert(not tr:CrawlerHotWindow() and not tr.action)
      Game.advance(1);tr:Initialize();assert(not tr:CrawlerHotWindow())
      Game.advance(1.1);observe();assert(not tr:CrawlerHotWindow())
    """)


def test_successful_purchase_does_not_extend_window_past_last_gap(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      Game.advance(.2);Game.click(function() assert(tr:Execute()) end)
      Game.advance(.2);Game.event('COMMODITY_PRICE_UPDATED',81,564)
      Game.advance(.3);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(tr:CrawlerHotWindow().hot_until==10 and tr.db.crawler.bought==7)
    """)


def test_profit_uses_actual_quote_and_normal_price_above_gap_and_stays_fixed(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      Auctionator.Constants={AfterAHCut=.95}
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      assert(tr.action.lot.resale_reference==100)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',82,574);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      local rows,total=tr:MetricsReport('all','crawler')
      assert(total.entry_profit==91 and total.entry_priced_qty==7 and total.entry_complete)
      assert(total.average_purchase==82 and rows[1].average_purchase==82)
      tr.db.metrics.prices['2589']={price=1000000,at=Cennik:Now()}
      rows,total=tr:MetricsReport('all','crawler');assert(total.entry_profit==91,'later inflated market prices must not invent profit')
      tr:Initialize();rows,total=tr:MetricsReport('all','all');assert(total.entry_profit==91)
      tr:ShowStats();local p=tr.statsPanel
      assert(p.headers.entry_profit and p.headers.average_purchase and p.headers.entry_gph)
      assert(not p.headers.revenue and not p.headers.forecast and not p.headers.actual and not p.headers.actual_gph)
      assert(p.summaryCards.profit.title:GetText():find('прибыль',1,true))
    """)


def test_resale_reference_is_lowest_normal_price_not_highest_of_three_or_far_tail(exchange):
    lua=crawler(exchange)
    lua.execute(r"""
      Auctionator.Constants={AfterAHCut=1}
      Game.commodity[2589]={{quantity=1,unitPrice=80,numOwnerItems=0},{quantity=1,unitPrice=90,numOwnerItems=0},
        {quantity=100,unitPrice=100,numOwnerItems=0},{quantity=1,unitPrice=1000000,numOwnerItems=0}}
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;observe()
      assert(tr.action.lot.resale_reference==90)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',80,80);Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      local _,t=tr:MetricsReport('all','crawler');assert(t.entry_profit==10)
      tr:MetricsPurchase({item_id=2589,quantity=1,cost=70,crawler=true})
      local _,t=tr:MetricsReport('all','crawler');assert(t.entry_profit==10 and not t.entry_complete and t.average_purchase==75)
    """)


def test_unlimited_trap_ui_defaults_and_persists_while_finite_mode_keeps_old_goal(exchange):
    lua=trading(exchange)
    lua.execute(r"""
      tr:Show('trap');local p=tr.panel
      assert(p.unlimited:GetChecked() and not p.quantity:IsShown())
      p.item:SetText('2589');p.copper:SetText('10');Game.click(function() tr:Submit(true) end)
      local id=p.goalID;local s=tr.db.strategies[id]
      assert(s.unlimited and tr:RemainingGoal(s)==math.huge)
      p.unlimited:SetChecked(false);Game.click(function() p.unlimited.scripts.OnClick() end)
      assert(p.quantity:IsShown() and not s.unlimited)
      p.quantity:SetText('3');Game.click(function() p.unlimited.scripts.OnClick() end)
      assert(s.total==3 and tr:RemainingGoal(s)==3)
      p.unlimited:SetChecked(true);Game.click(function() p.unlimited.scripts.OnClick() end)
      s.bought=2000000;local rule=tr:PurchaseRule(id)
      assert(tr:RemainingGoal(s)==math.huge and Cennik.Sniper:Remaining(rule)==1000000)
      tr:Initialize();tr:ChooseMode('trap',id)
      assert(tr.db.strategies[id].unlimited and p.unlimited:GetChecked() and not p.quantity:IsShown())
      local finite=Cennik:Clone(def);finite.item_id=2770;finite.total=3
      local ok,other=tr:AddStrategy(finite);assert(ok and not other.unlimited)
      other.bought=3;assert(tr:RemainingGoal(other)==0)
    """)


def test_unlimited_trap_buys_after_original_goal_and_values_above_bait(exchange):
    lua=trading(exchange)
    lua.execute(r"""
      C_AuctionHouse.ConfirmCommoditiesPurchase=function() end
      r.enabled=false;def.total=2;def.unlimited=true
      local ok,s=tr:AddStrategy(def);assert(ok);s.bought=2;tr.db.worker_required=false
      Auctionator.Constants={AfterAHCut=.95}
      Game.commodity[2589]={{quantity=5,unitPrice=10,numOwnerItems=0},{quantity=100,unitPrice=100,numOwnerItems=0}}
      tr:Observe(2589,Cennik.Adapter:Results(2589,C_AuctionHouse.MakeItemKey(2589),true),C_AuctionHouse.MakeItemKey(2589),true)
      assert(tr:StrategyAction() and tr.action.lot.quantity==4 and tr.action.lot.resale_reference==100)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',10,40);assert(Cennik.db.pending.stage=='buying');Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(s.enabled and s.bought==6 and tr:RemainingGoal(s)==math.huge)
      local _,total=tr:MetricsReport('all','trap');assert(total.entry_profit==340 and total.entry_priced_qty==4)
    """)
