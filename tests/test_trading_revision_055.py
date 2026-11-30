
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def test_average_prices_use_purchase_snapshots_weighted_units_and_coin_format(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      Auctionator.Constants={AfterAHCut=.95}
      tr:MetricsPurchase({item_id=2589,quantity=2,cost=20414,resale_reference=15020,crawler=true})
      Auctionator.Constants.AfterAHCut=.9
      tr:MetricsPurchase({item_id=2589,quantity=1,cost=10310,resale_reference=18050,crawler=true})
      tr.db.metrics.prices={['2589']={price=99999999,at=Cennik:Now()}}
      for _,period in ipairs({'all','session','today','week'}) do
        local rows,total=tr:MetricsReport(period,'crawler')
        assert(rows[1].average_sale==16030 and total.average_sale==16030 and total.average_sale_complete)
        assert(math.abs(total.average_purchase-30724/3)<.00001)
      end
      tr:ShowStats();local p=tr.statsPanel;p.filter='crawler';tr:RefreshStats()
      assert(p.headers.average_sale and #p.columns==7)
      assert(p.rows[1].cells[4]:GetText()=='1з 2с 41м')
      assert(p.rows[1].cells[5]:GetText()=='1з 60с 30м')
      assert(p.total:GetText():find('покупка 1з 2с 41м',1,true))
      assert(p.total:GetText():find('продажа 1з 60с 30м',1,true))
      local sum=0;for _,col in ipairs(p.columns) do sum=sum+col[2] end
      assert(sum<=p.scroll:GetWidth() and p.scroll:GetWidth()<p:GetWidth())
      tr:MetricsPurchase({item_id=2589,quantity=5,cost=100,crawler=true})
      local rows,total=tr:MetricsReport('all','crawler')
      assert(total.average_sale==16030 and not total.average_sale_complete and total.entry_reference_qty==3 and total.bought==8)
      tr:RefreshStats();assert(p.rows[1].cells[5]:GetText()=='1з 60с 30м*')
      tr:MetricsPurchase({item_id=2592,quantity=1,cost=100,resale_reference=20000,crawler=true})
      Game.click(function() p.headers.average_sale.scripts.OnClick() end)
      assert(p.rows[1].data.item_id==2592 and tr.db.metrics.ui.sort=='average_sale')
      Game.click(function() p.headers.average_sale.scripts.OnClick() end);assert(p.rows[1].data.item_id==2589)
      tr:Initialize();assert(tr:MetricsReport('all','crawler')[1].average_sale==16030)
    """)


def test_legacy_sale_snapshots_recover_only_with_complete_original_evidence(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      tr:MetricsPurchase({item_id=2589,quantity=3,cost=240,resale_reference=100,crawler=true})
      tr:MetricsPurchase({item_id=2592,quantity=3,cost=240,resale_reference=120,crawler=true})
      local m=tr.db.metrics;m.entry_reference_schema=nil
      for _,row in pairs(m.rows) do
        local buckets={row.all};for _,b in pairs(row.days) do buckets[#buckets+1]=b end;for _,b in pairs(row.sessions) do buckets[#buckets+1]=b end
        for _,b in ipairs(buckets) do b.entry_reference_qty=nil;b.entry_reference_value=nil end
      end
      m.pool['2592'][1].quantity=1
      Auctionator.Constants={AfterAHCut=.123};tr:Initialize()
      for _,period in ipairs({'all','session','today','week'}) do
        local rows,total=tr:MetricsReport(period,'crawler')
        for _,r in ipairs(rows) do
          if r.item_id==2589 then assert(r.average_sale==100 and r.average_sale_complete)
          else assert(r.average_sale==nil and not r.average_sale_complete) end
        end
      end
      tr:Initialize();assert(m.rows['crawler:2589'].all.entry_reference_qty==3)
      tr:MetricsPurchase({item_id=2592,quantity=2,cost=100,resale_reference=200,crawler=true})
      local rows,total=tr:MetricsReport('all','crawler')
      for _,r in ipairs(rows) do if r.item_id==2592 then assert(r.average_sale==200 and not r.average_sale_complete) end end
    """)


def test_master_checkbox_selects_entire_trap_list_without_starting_or_touching_other_modes(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      local ids={}
      for i=1,15 do local d=Cennik:Clone(def);d.item_id=3000+i;local ok,id=tr:SaveStrategy(d);assert(ok);ids[i]=id end
      local d=Cennik:Clone(def);d.kind='sell';d.item_id=4000;local ok,sale=tr:SaveStrategy(d);assert(ok)
      tr.db.enabled=false;tr:SetBatchSelected(ids[2],false)
      tr:Show('trap');local p=tr.panel;assert(p.allTraps:IsShown() and not p.allTraps:GetChecked())
      p.allTraps:SetChecked(true);Game.click(function() p.allTraps.scripts.OnClick() end)
      for _,id in ipairs(ids) do assert(tr.db.strategies[id].batch_selected and not tr.db.strategies[id].enabled) end
      assert(p.allTraps:GetChecked() and not tr.db.enabled and not tr.db.strategies[sale].batch_selected and r.enabled)
      assert(p.allTraps.points[1][2]==p.scroll.points[1][2]+p.rows[1].check.points[1][2])
      p.rows[2].check:SetChecked(false);Game.click(function() p.rows[2].check.scripts.OnClick() end)
      assert(not p.allTraps:GetChecked())
      p.allTraps:SetChecked(true);Game.click(function() p.allTraps.scripts.OnClick() end)
      p.allTraps:SetChecked(false);Game.click(function() p.allTraps.scripts.OnClick() end)
      for _,id in ipairs(ids) do assert(not tr.db.strategies[id].batch_selected) end
      tr:Initialize();for _,id in ipairs(ids) do assert(not tr.db.strategies[id].batch_selected) end
      tr:ChooseMode('sell',sale);assert(not p.allTraps:IsShown())
    """)


def test_master_checkbox_updates_running_circle_and_checks_resources_once(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      local ids={}
      for i=1,3 do local d=Cennik:Clone(def);d.item_id=3000+i;local ok,id=tr:SaveStrategy(d);assert(ok);ids[i]=id end
      tr.db.rotation={running=true,current=ids[1]};tr.action={kind='buy',strategy_id=ids[1]}
      tr:SetAllBatchSelected(false)
      assert(not tr.action and tr.db.rotation.advance=='UNCHECKED')
      for _,id in ipairs(ids) do assert(not tr.db.strategies[id].enabled and not tr.db.strategies[id].batch_selected) end
      local calls=0;tr.ResourceTick=function() calls=calls+1 end
      tr:SetAllBatchSelected(true);assert(calls==1)
      for _,id in ipairs(ids) do assert(tr.db.strategies[id].enabled and tr.db.strategies[id].batch_selected) end
    """)
