from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_gradual_sale import selling


def economy(exchange):
    lua = selling(exchange)
    lua.execute('''
      Auctionator.Constants={AfterAHCut=1}
      bait={id='bait',kind='trap',item_id=2589}
      function market(price) quote({row(price,1000)}) end
      function baitpost(quantity,price,deposit)
        local listing={original_quantity=quantity,price=price,bait=true}
        tr:MetricsPost(bait,{quantity=quantity,price=price,bait=true,deposit=deposit or 0},listing)
        return listing
      end
      function report() local rows,total=tr:MetricsReport('all','all');return total,rows end
    ''')
    return lua


def test_full_position_forecast_becomes_actual_without_adding_profit_twice(exchange):
    lua = economy(exchange)
    lua.execute('''
      market(100);local listing=baitpost(10,80)
      local t=report();assert(t.forecast==-200 and t.actual==0 and t.bait_loss==200)
      tr:MetricsPurchase({item_id=2589,quantity=100,cost=8000})
      local t,rows=report();assert(t.forecast==1800 and t.actual==0 and #rows==1)
      tr:MetricsSold(bait,listing,10)
      t=report();assert(t.forecast==1800 and t.actual==-200 and t.bait_sold==10)
      local saleListing={original_quantity=100,price=100,bait=false}
      tr:MetricsPost(sale,{quantity=100,price=100,deposit=0},saleListing)
      tr:MetricsSold(sale,saleListing,100);tr:MetricsSold(sale,saleListing,100)
      t=report();assert(t.forecast==1800 and t.actual==1800 and t.bought==100 and t.sold==110)
    ''')


def test_cancel_releases_projected_bait_loss_and_charges_only_lost_deposit(exchange):
    lua = economy(exchange)
    lua.execute('''
      market(100);local listing=baitpost(10,80,5)
      local t=report();assert(t.forecast==-200 and t.actual==0)
      tr:MetricsReturn(bait,listing);tr:MetricsReturn(bait,listing)
      t=report();assert(t.forecast==-5 and t.actual==-5 and t.bait_loss==0 and t.bait_sold==0)
      tr:MetricsSold(bait,listing,10);t=report();assert(t.sold==0)
    ''')


def test_partial_new_bait_sale_and_cancel_restore_remaining_inventory_cost(exchange):
    lua = economy(exchange)
    lua.execute('''
      market(100);tr:MetricsPurchase({item_id=2589,quantity=10,cost=800})
      local listing=baitpost(4,80,4)
      local t=report();assert(t.forecast==120 and t.actual==0 and t.bait_loss==80)
      tr:MetricsSold(bait,listing,2)
      t=report();assert(t.forecast==120 and t.actual==0 and t.bait_sold==2)
      tr:MetricsReturn(bait,listing)
      t=report();assert(t.forecast==158 and t.actual==-2 and t.bait_loss==40)
      local inv=tr.db.metrics.rows['snipe:2589'].all
      assert(inv.inventory==8 and inv.inventory_cost==640)
    ''')


def test_bait_reference_is_fixed_while_unsold_purchases_use_current_market(exchange):
    lua = economy(exchange)
    lua.execute('''
      market(100);local listing=baitpost(1,80)
      market(200)
      local t=report();assert(t.forecast==-20 and t.bait_loss==20)
      tr:MetricsSold(bait,listing,1)
      t=report();assert(t.actual==-20 and t.forecast==-20)
      tr:MetricsPurchase({item_id=2589,quantity=2,cost=160})
      t=report();assert(t.forecast==220 and t.actual==-20)
    ''')


def test_commission_applies_to_market_and_bait_and_refundable_deposit_is_not_a_loss(exchange):
    lua = economy(exchange)
    lua.execute('''
      Auctionator.Constants.AfterAHCut=.95
      market(100);local listing=baitpost(1,80,5)
      local t=report();assert(t.forecast==-19 and t.actual==0 and t.bait_loss==19)
      tr:MetricsSold(bait,listing,1)
      t=report();assert(t.forecast==-19 and t.actual==-19)
    ''')


def test_unconfirmed_disappearance_stays_in_forecast_and_cannot_become_a_fact(exchange):
    lua = economy(exchange)
    lua.execute('''
      market(100);local listing=baitpost(1,80)
      tr:MetricsSold(bait,listing,1,true);tr:MetricsSold(bait,listing,1,true)
      local t=report();assert(t.forecast==-20 and t.actual==0 and t.uncertain==1 and t.sold==0)
      assert(tr.db.metrics.unresolved[listing.metrics_id])
      tr:MetricsSold(bait,listing,1)
      t=report();assert(t.forecast==-20 and t.actual==-20 and t.uncertain==0 and t.sold==1)
      assert(not tr.db.metrics.unresolved[listing.metrics_id])
    ''')


def test_window_clock_counts_both_windows_once_and_ignores_automation_and_auction_state(exchange):
    lua = economy(exchange)
    lua.execute('''
      tr:Show('trap');tr:StopAll()
      Game.advance(10);tr:MetricsClock()
      tr:ShowStats();Game.advance(5);tr:MetricsClock()
      local _,_,seconds=tr:MetricsReport('all','all');assert(seconds==15)
      tr.panel:Hide();Game.advance(4);tr:MetricsClock()
      local _,_,seconds=tr:MetricsReport('all','all');assert(seconds==19)
      tr.statsPanel:Hide();Game.advance(7);tr:MetricsClock()
      local _,_,seconds=tr:MetricsReport('all','all');assert(seconds==19)
      tr:Show('trap');AuctionHouseFrame:Hide();Game.advance(3);tr:MetricsClock()
      local _,_,seconds=tr:MetricsReport('all','all');assert(seconds==22)
    ''')


def test_forecast_and_actual_gph_use_the_same_visible_window_hours(exchange):
    lua = economy(exchange)
    lua.execute('''
      tr:Show('trap');market(100);local listing=baitpost(1,80)
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=800})
      Game.advance(1800);tr:MetricsClock();market(100)
      local t=report();assert(t.forecast==180 and t.actual==0 and t.forecast_gph==360 and t.actual_gph==0)
      tr:MetricsSold(bait,listing,1)
      t=report();assert(t.forecast_gph==360 and t.actual_gph==-40)
      tr:MetricsBegin();local _,_,seconds=tr:MetricsReport('session','all');assert(seconds==0)
      local _,total=tr:MetricsReport('all','all');assert(total.forecast_gph==360)
    ''')


def test_sorting_uses_raw_values_and_keeps_missing_values_last_in_both_directions(exchange):
    lua = economy(exchange)
    lua.execute('''
      Game.localized[1]='Бета';Game.localized[2]='Альфа';Game.localized[3]='Я'
      local rows={{key='1',item_id=1,values={spent=100},forecast=2},
        {key='2',item_id=2,values={spent=20},forecast=10},{key='3',item_id=3,values={},forecast=nil}}
      tr:MetricsSort(rows,'forecast',true);assert(rows[1].item_id==2 and rows[3].item_id==3)
      tr:MetricsSort(rows,'forecast',false);assert(rows[1].item_id==1 and rows[3].item_id==3)
      tr:MetricsSort(rows,'spent',true);assert(rows[1].item_id==1)
      tr:MetricsSort(rows,'name',false);assert(rows[1].item_id==2)
    ''')


def test_header_click_toggles_sort_and_preserves_it_across_filters_periods_and_reload(exchange):
    lua = economy(exchange)
    lua.execute('''
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=1000})
      tr:MetricsPurchase({item_id=2592,quantity=10,cost=500})
      market(200);tr:Observe(2592,{{item_id=2592,quantity=100,unit_price=200,ownership_known=true,owned=false}})
      tr:Show('trap');tr:ShowStats();local p=tr.statsPanel
      tr:MetricsAdd('snipe:2589','entry_profit',200);tr:MetricsAdd('snipe:2592','entry_profit',100)
      Game.click(function() p.headers.entry_profit.scripts.OnClick() end)
      assert(p.rows[1].data.entry_profit==200 and tr.db.metrics.ui.descending)
      Game.click(function() p.headers.entry_profit.scripts.OnClick() end)
      assert(p.rows[1].data.entry_profit==100 and not tr.db.metrics.ui.descending)
      Game.click(function() p.tabs.today.scripts.OnClick() end)
      Game.click(function() p.filters.snipe.scripts.OnClick() end)
      assert(p.rows[1].data.entry_profit==100 and tr.db.metrics.ui.sort=='entry_profit')
      tr:Initialize();assert(tr.db.metrics.ui.sort=='entry_profit' and not tr.db.metrics.ui.descending)
      for _,column in ipairs(p.columns) do
        assert(not column[1]:find('ГПЧ') and column[3]~='spent' and column[3]~='bait_loss')
      end
    ''')


def test_v1_migration_preserves_collected_data_and_does_not_reprice_closed_trades(exchange):
    lua = economy(exchange)
    lua.execute('''
      local m=tr.db.metrics;m.version=1;m.since=123;m.seconds=50
      local key=tr:MetricsKey('trap',2589);m.rows[key].all={bought=5,spent=400,realized=75,fees=5}
      tr:MetricsInit()
      assert(m.version==2 and m.since==123 and m.seconds==50 and m.rows[key].all.realized==75)
      local t=report();assert(t.bought==5 and t.spent==400 and t.actual==70)
    ''')


def test_v1_unconfirmed_estimates_are_preserved_but_cannot_be_claimed_as_actual_profit(exchange):
    lua = economy(exchange)
    lua.execute('''
      local m=tr.db.metrics;m.version=1
      local key=tr:MetricsKey('trap',2589);m.rows[key].all={realized=-100,uncertain=1}
      tr:MetricsInit();local t=report()
      assert(m.rows[key].all.realized==-100 and t.forecast==-100 and t.actual==0 and t.actual_incomplete)
    ''')


def test_late_disappearance_of_v1_listing_also_cannot_create_a_confirmed_loss(exchange):
    lua = economy(exchange)
    lua.execute('''
      local key=tr:MetricsKey('trap',2589)
      local old={metrics_epoch=tr.db.metrics.since,metrics_key=key,original_quantity=1,
        price=80,bait=true,metrics_lots={{quantity=1,cost=100}}}
      tr:MetricsSold(bait,old,1,true)
      local t=report();assert(t.forecast==-100 and t.actual==0 and t.actual_incomplete)
    ''')


def test_cash_is_only_confirmed_receipts_and_first_foreign_price_values_inventory(exchange):
    lua = economy(exchange)
    lua.execute('''
      local own=row(20,10);own.owned=true;own.owner_quantity=10;own.available_quantity=0
      quote({own,row(80,1),row(200,1000)})
      assert(tr:MetricsPrice(2589)==80,'use the first foreign price even across a large gap')
      local listing=baitpost(1,60)
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=600})
      local t=report();assert(t.revenue==0 and t.forecast==180 and t.inventory==10)
      tr:MetricsSold(bait,listing,1)
      t=report();assert(t.revenue==60 and t.actual==-20 and t.forecast==180)
      local saleListing={original_quantity=10,price=80,bait=false}
      tr:MetricsPost(sale,{quantity=10,price=80,deposit=0},saleListing)
      t=report();assert(t.revenue==60 and t.inventory==10)
      tr:MetricsSold(sale,saleListing,4)
      t=report();assert(t.revenue==380 and t.inventory==6 and t.actual==60 and t.forecast==180)
    ''')


def test_old_unpriced_sale_does_not_hide_known_entry_profit_and_ui_shows_basis(exchange):
    lua = economy(exchange)
    lua.execute('''
      market(100)
      local old={original_quantity=5,price=100,bait=false}
      tr:MetricsPost(sale,{quantity=5,price=100,deposit=0},old);tr:MetricsSold(sale,old,5)
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=800,resale_reference=100})
      local t,rows=report();assert(t.revenue==500 and rows[1].forecast==200 and rows[1].actual==0)
      assert(not rows[1].forecast_complete and not rows[1].actual_complete and t.incomplete)
      local listing={original_quantity=2,price=100,bait=false}
      tr:MetricsPost(sale,{quantity=2,price=100,deposit=0},listing);tr:MetricsSold(sale,listing,2)
      tr:ShowStats();local p=tr.statsPanel;local data=p.rows[1].data
      assert(data.forecast==200 and data.actual==40 and data.values.unpriced==5)
      assert(p.rows[1].cells[3]:GetText()=='10 / 8')
      assert(not p.rows[1].cells[6]:GetText():find('*',1,true) and data.entry_profit==200)
      assert(p.summaryCards.profit.title:GetText():find('прибыль',1,true))
      p.selected=data.key;tr:RefreshStats();assert(p.note:GetText():find('оценено 10 из 10',1,true))
    ''')
