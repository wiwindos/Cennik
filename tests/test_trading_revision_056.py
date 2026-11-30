
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trade_economics import economy
from test_trading_lua import trading


def test_confirmed_bait_fills_accumulate_negative_profit_and_gph_without_purchases(exchange):
    lua=economy(exchange)
    lua.execute(r"""
      tr:Show('trap');market(100);local listing=baitpost(10,80)
      Game.advance(1800);tr:MetricsClock()
      local rows,t=tr:MetricsReport('all','trap');assert(t.entry_profit==0 and t.entry_bait_loss==0)
      tr:MetricsSold(bait,listing,2)
      rows,t=tr:MetricsReport('all','trap');assert(t.bought==0 and t.entry_profit==-40 and t.entry_gph==-80 and t.entry_complete)
      tr:MetricsSold(bait,listing,2);market(999999)
      rows,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-40 and t.entry_bait_loss==40)
      tr:MetricsReturn(bait,listing);tr:MetricsSold(bait,listing,10)
      rows,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-40 and t.bait_sold==2)
      local second=baitpost(1,999979);tr:MetricsSold(bait,second,1)
      rows,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-60 and t.entry_gph==-120)
      tr:ShowStats();local p=tr.statsPanel;p.filter='trap';tr:RefreshStats()
      assert(p.summaryCards.profit.value:GetText()=='−60м')
      assert(p.summaryCards.gph.value:GetText()=='−1с 20м')
      assert(p.summaryCards.bought.value:GetText()=='0' and p.summaryCards.bait.value:GetText()=='60м')
      assert(p.summaryCards.profit.value.font[2]>=20 and p.summaryCards.bought.value.font[2]>=24)
      local f=p.summaryCards.profit.value;f.SetTextColor=function(self,...) self.testColor={...} end;tr:RefreshStats();assert(f.testColor[1]>f.testColor[2])
      assert(p.headers.bought:GetText():find('в учёте',1,true))
      assert(p.summaryCards.bait.points[1][2]+p.summaryCards.bait:GetWidth()<=p:GetWidth()-18)
    """)


def test_trap_purchase_profit_deducts_bait_loss_and_crawler_stays_separate(exchange):
    lua=economy(exchange)
    lua.execute(r"""
      bait.price=80;bait.total=100;bait.portion=1;bait.keep=1;bait.max_active=20;bait.cooldown=0
      bait.bought=0;bait.posted=0;bait.sold=0;bait.listings={};tr.db.strategies[bait.id]=bait
      market(100);local listing=baitpost(5,80)
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=800,resale_reference=100,trade_strategy_id=bait.id})
      tr:MetricsPurchase({item_id=2589,quantity=10,cost=800,resale_reference=100,crawler=true})
      tr:MetricsSold(bait,listing,5)
      for _,period in ipairs({'all','session','today','week'}) do
        local _,trap=tr:MetricsReport(period,'trap');local _,crawler=tr:MetricsReport(period,'crawler')
        local rows,total=tr:MetricsReport(period,'all')
        assert(trap.entry_profit==100 and trap.entry_bait_loss==100)
        assert(crawler.entry_profit==200 and crawler.entry_bait_loss==0 and crawler.entry_complete)
        assert(total.entry_profit==300 and rows[1].entry_profit==300 and total.entry_bait_loss==100)
      end
      tr:Initialize();local _,trap=tr:MetricsReport('all','trap');assert(trap.entry_profit==100)
    """)


def test_bait_loss_is_gross_difference_with_old_active_snapshot_recovered_exactly(exchange):
    lua=economy(exchange)
    lua.execute(r"""
      Auctionator.Constants.AfterAHCut=.95;market(100)
      local listing=baitpost(1,80);listing.metrics_bait_reference=nil
      market(1000000);Auctionator.Constants.AfterAHCut=.1
      tr:MetricsSold(bait,listing,1)
      local _,t=tr:MetricsReport('all','trap')
      assert(t.entry_bait_loss==20 and t.entry_profit==-20 and t.entry_complete)
      assert(math.abs(tr.db.metrics.rows['trap:2589'].all.bait_loss-19)<.00001)
      tr:MetricsSold(bait,listing,1);local _,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-20)
    """)


def test_unconfirmed_and_unknown_price_sales_are_marked_without_inventing_loss(exchange):
    lua=economy(exchange)
    lua.execute(r"""
      market(100);local listing=baitpost(1,80)
      tr:MetricsSold(bait,listing,1,true)
      local _,t=tr:MetricsReport('all','trap');assert(t.entry_profit==0 and not t.entry_complete)
      tr:MetricsSold(bait,listing,1)
      local _,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-20 and t.entry_complete)
      local unknown={original_quantity=1,price=80,bait=true}
      tr:MetricsPost(bait,{quantity=1,price=80,bait=true,bait_reference_checked=true},unknown)
      tr:MetricsSold(bait,unknown,1)
      local _,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-20 and not t.entry_complete)
    """)


def test_historical_confirmed_losses_remain_deductible_without_double_counting_new_sales(exchange):
    lua=economy(exchange)
    lua.execute(r"""
      local k=tr:MetricsKey('trap',2589);tr:MetricsAdd(k,'bait_sold',3);tr:MetricsAdd(k,'bait_loss',57)
      local _,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-57 and not t.entry_complete)
      tr:MetricsBegin();Auctionator.Constants.AfterAHCut=.95;market(100)
      local listing=baitpost(1,80);tr:MetricsSold(bait,listing,1)
      local _,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-77 and not t.entry_complete)
      local _,t=tr:MetricsReport('session','trap');assert(t.entry_profit==-20 and t.entry_complete)
    """)


def test_real_post_keeps_non_bait_reference_until_auction_created(exchange):
    lua=trading(exchange)
    lua.execute(r"""
      def.price=80;local ok,s=tr:AddStrategy(def);assert(ok);tr.db.worker_required=false
      tr:Observe(2589,{{item_id=2589,item_key=C_AuctionHouse.MakeItemKey(2589),quantity=100,available_quantity=100,unit_price=100,ownership_known=true,owned=false,commodity=true}})
      assert(tr:PostPlan(s,1,80,true));Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.bait_reference==100)
      tr.db.metrics.prices['2589']={price=80,at=Cennik:Now()}
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',777)
      local listing=s.listings['777'];assert(listing.metrics_bait_reference==100)
      tr:MetricsSold(s,listing,1);local _,t=tr:MetricsReport('all','trap');assert(t.entry_profit==-20)
    """)
