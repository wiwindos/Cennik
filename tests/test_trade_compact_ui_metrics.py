from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling
from test_trap_rotation import rotation


def test_sale_recovers_from_floor_without_restart_or_repeating_portions(exchange):
    lua = selling(exchange)
    lua.execute('''
      sale.price=900
      quote({row(1000,1000)});posted(100)
      quote({row(800,20),row(1000,1000)})
      Game.advance(2);quote({row(800,20),row(1000,1000)})
      assert(not tr:StrategyAction() and sale.sale_state.floor_blocked and sale.wait_code=='SALE_BELOW_MINIMUM')
      quote({row(950,1000)});posted(101)
      assert(Game.post.price==950 and Game.post.quantity==20 and not sale.sale_state.floor_blocked)
      assert(saleEvent('sale_floor_recovered').price==950)
      quote({row(950,1000)});assert(not tr:StrategyAction())
    ''')


def test_disappearing_cheap_quote_during_delay_cannot_leave_stale_sell_price(exchange):
    lua = selling(exchange)
    lua.execute('''
      quote({row(2300,1000)});posted(100)
      quote({row(1000,1),row(2300,1000)})
      Game.advance(2);quote({row(2300,1000)})
      assert(sale.sale_state.selected_price==2300)
      posted(101);assert(Game.post.price==2300)
    ''')


def test_circle_marks_each_visit_pending_and_recalculates_even_on_return(exchange):
    lua = rotation(exchange)
    lua.execute('''
      startcircle();local first=goals[1]
      for i,goal in ipairs(goals) do
        assert(goal.price_pending and not goal.smart_state and not tr.prices[goal.item_id])
        fresh(goal,1000*i)
        assert(not goal.price_pending and goal.price==900*i)
        tr:SmartPause(goal,'fixture');tr:RotationTick()
      end
      assert(tr.db.rotation.current==first.id and first.price_pending and not first.smart_state)
      tr:Show('trap');tr:ChooseMode('trap',first.id)
      assert(tr.panel.smartPrice:GetText():find('свежую'))
      fresh(first,2000);tr:RefreshPanel()
      assert(first.price==1800 and not first.price_pending)
      assert(tr.panel.smartPrice:GetText():find('ловушка'))
    ''')


def test_compact_ui_filters_goals_and_keeps_settings_inside_main_window(exchange):
    lua = selling(exchange)
    lua.execute('''
      local v=Cennik:Clone(def);v.kind='trap';v.item_id=2592;v.price=10;v.keep=1;v.total=100;v.max_active=20
      local ok,trap=tr:AddStrategy(v);assert(ok)
      tr:Show('trap');local p=tr.panel
      assert(p:GetWidth()==740 and p:GetHeight()==500)
      assert(p.rows[1].id==trap.id and p.rows[1].select:GetHeight()==37)
      assert(not p.rows[2] or not p.rows[2].select:IsShown())
      tr:ChooseMode('trap',trap.id);tr:OpenDetails()
      assert(not p.editor:IsShown() and p.details:IsShown() and p.groups.trap:IsShown())
      assert(tr.speedPanel==p.groups.trap and tr.speedPanel:GetParent()==p.details)
      tr:ChooseMode('sell',sale.id)
      assert(p.rows[1].id==sale.id and p.editor:IsShown() and not p.details:IsShown())
      p.saleInputs.gap_percent:SetText('12');p.saleInputs.gap_percent.scripts.OnTextChanged(p.saleInputs.gap_percent,true)
      Game.advance(.4);assert(sale.sell_options.gap_percent==12)
      tr:ChooseMode('trap');assert(p.form_fast and p.form_confirm)
    ''')


def test_typing_names_has_no_suggestion_buttons_or_search_until_enter(exchange):
    lua = selling(exchange)
    lua.execute(''' 
      Cennik.Sniper.Catalog=function() return {items={{item_id=3858,name='Митриловая руда'},
        {item_id=3860,name='Митриловый слиток'}},recipes={}} end
      tr:Show('trap');local p=tr.panel
      local lookup=Cennik.Sniper.Lookup;local calls=0
      Cennik.Sniper.Lookup=function(self,...) calls=calls+1;return lookup(self,...) end
      p.item:SetText('МИТРИЛОВАЯ РУДА');p.item.scripts.OnTextChanged(p.item,true);Game.advance(.5)
      assert(not rawget(p,'suggest') and calls==0 and #Game.calls==0)
      p.item.scripts.OnEnterPressed(p.item)
      assert(calls==1 and p.itemID==3858)
    ''')


def test_new_metrics_exclude_legacy_transactions_and_start_with_all_goals_visible(exchange):
    lua = selling(exchange)
    lua.execute('''
      tr.db.statistics.goals[sale.id]={item_id=sale.item_id,totals={bought_qty=999,bought_cost=999999},days={},session={}}
      local old={remaining=20,original_quantity=20,price=500,stats_sold=0}
      tr:StatsSale(sale,old,20)
      local rows,total=tr:MetricsReport('all','all')
      assert(#rows>=1 and total.spent==0 and total.bought==0 and total.sold==0 and total.profit==0)
      tr:Show('sell');tr:ShowStats()
      assert(tr.statsPanel.filter=='all' and tr.statsPanel.rows[1]:IsShown())
      assert(tr.db.statistics.goals[sale.id].totals.bought_qty==999)
      local epoch=tr.db.metrics.since;tr:Initialize();assert(tr.db.metrics.since==epoch)
    ''')


def test_new_purchase_and_resale_profit_are_counted_once_across_modes(exchange):
    lua = selling(exchange, portion=10)
    lua.execute('''
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=1000})
      quote({row(200,1000)})
      local _,before=tr:MetricsReport('all','all');assert(before.profit==900)
      posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=10,status=1}};tr:OwnChanged();tr:OwnChanged()
      local _,after=tr:MetricsReport('all','all')
      assert(after.bought==10 and after.sold==10 and after.revenue==1900 and after.spent==1000)
      assert(after.profit==900)
      local _,sell=tr:MetricsReport('all','sell');assert(sell.profit==900 and sell.revenue==1900)
    ''')


def test_partial_sale_keeps_remaining_cost_and_cancel_returns_inventory_without_fake_profit(exchange):
    lua = selling(exchange, portion=10)
    lua.execute('''
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=1000})
      quote({row(200,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=6,status=0}};tr:OwnChanged()
      local inv=tr.db.metrics.rows['snipe:2589'].all
      assert(inv.inventory==6 and inv.inventory_cost==600 and not inv.realized)
      assert(tr.db.metrics.rows['sell:2589'].all.realized==360)
      tr:NoteAuctionCancel(100);Game.event('AUCTION_CANCELED',100)
      assert(tr.db.metrics.pool['2589'][1].quantity==6 and inv.inventory==6)
      local _,total=tr:MetricsReport('all','all');assert(total.sold==4 and math.abs(total.profit-899.4)<.001)
    ''')


def test_gph_uses_visible_window_time_even_when_automation_is_stopped(exchange):
    lua = selling(exchange)
    lua.execute('''
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=1000});quote({row(200,1000)})
      tr:Show('sell')
      for i=1,10 do Game.advance(1);tr:MetricsClock() end
      local _,total,seconds=tr:MetricsReport('session','all')
      assert(seconds==10 and total.gph==324000)
      tr:StopAll();for i=1,5 do Game.advance(1);tr:MetricsClock() end
      local _,_,stopped=tr:MetricsReport('all','all');assert(stopped==15)
      tr.panel:Hide();Game.advance(5);tr:MetricsClock();local _,_,hidden=tr:MetricsReport('all','all');assert(hidden==15)
      tr:MetricsBegin();local _,nextSession,nextSeconds=tr:MetricsReport('session','all')
      assert(nextSeconds==0 and nextSession.bought==0)
    ''')


def test_future_sale_of_untracked_stock_has_revenue_but_no_invented_profit(exchange):
    lua = selling(exchange, portion=10)
    lua.execute('''
      quote({row(200,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=10,status=1}};tr:OwnChanged()
      local rows,total=tr:MetricsReport('all','all')
      assert(total.revenue==1900 and total.spent==0 and total.unpriced==10 and total.incomplete)
      assert(rows[1].profit==0 and not rows[1].forecast_complete and not rows[1].actual_complete and total.profit==0)
    ''')


def test_consumed_new_bait_releases_its_cost_without_subtracting_it_twice(exchange):
    lua = selling(exchange)
    lua.execute('''
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=1000})
      quote({row(200,1000)})
      local bait={id='fixture',kind='trap',item_id=2589}
      local listing={original_quantity=1,price=100,bait=true}
      tr:MetricsPost(bait,{quantity=1,price=100,bait=true,deposit=1},listing)
      tr:MetricsSold(bait,listing,1);tr:MetricsSold(bait,listing,1)
      local _,total=tr:MetricsReport('all','all')
      assert(total.bait_posted==1 and total.bait_sold==1 and total.profit==805)
      assert(tr.db.metrics.rows['snipe:2589'].all.inventory==9)
    ''')
