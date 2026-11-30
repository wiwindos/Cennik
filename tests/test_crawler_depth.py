import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


def guarded(exchange):
    lua=crawler(exchange)
    lua.execute("""
      tr.db.crawler.gap=16;tr.db.crawler.max_units=1000;tr.db.crawler.limits['2589'].price=10000
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      function market(p1,q1,p2,q2,p3,q3)
        Game.commodity[2589]={{quantity=q1,unitPrice=p1,numOwnerItems=0},{quantity=q2,unitPrice=p2,numOwnerItems=0}}
        if p3 then Game.commodity[2589][3]={quantity=q3,unitPrice=p3,numOwnerItems=0} end
        observe()
      end
    """)
    return lua


@pytest.mark.parametrize('p1,q1,p2,q2,p3,q3',[(399,188,400,34,480,79),(399,88,400,34,480,79),(400,22,480,79,485,456)])
def test_actual_three_salmon_snapshots_are_all_blocked(exchange,p1,q1,p2,q2,p3,q3):
    lua=guarded(exchange)
    lua.execute(f"""
      market({p1},{q1},{p2},{q2},{p3},{q3})
      assert(not tr.action and not Cennik.db.pending and tr.db.crawler.bought==0 and tr.db.crawler.spent==0)
      local d=tr.crawler.diagnostic.last_by_item['2589']
      assert(d.reason=='depth_ratio' and d.q1=={q1} and d.q2=={q2} and not d.depth_allowed)
      assert(tr:CrawlerHotWindow(),'real gap can still be monitored without allowing a buy')
    """)


@pytest.mark.parametrize('q1,q2,allowed',[(10,50,True),(11,50,False),(1,5,True),(1,4,False)])
def test_ratio_boundary_and_only_first_price_is_bought(exchange,q1,q2,allowed):
    lua=guarded(exchange)
    lua.execute(f"""
      market(200,{q1},300,{q2},1000,1000)
      if {str(allowed).lower()} then
        assert(tr.action and tr.action.lot.quantity=={q1} and tr.action.lot.cost=={q1}*200)
        assert(tr.action.lot.limit==200)
        Game.click(function() assert(tr:Execute()) end)
        assert(Cennik.db.pending.quantity=={q1} and Cennik.db.pending.limit==200)
        Game.event('COMMODITY_PRICE_UPDATED',200,{q1}*200)
        assert(Cennik.db.pending.stage=='buying')
        Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
        assert(tr.db.crawler.bought=={q1})
      else assert(not tr.action and not Cennik.db.pending) end
    """)


def test_level_totals_include_all_rows_at_same_price_but_never_far_expensive_support(exchange):
    lua=guarded(exchange)
    lua.execute("""
      Game.commodity[2589]={{quantity=4,unitPrice=200,numOwnerItems=0},{quantity=6,unitPrice=200,numOwnerItems=0},
        {quantity=30,unitPrice=300,numOwnerItems=0},{quantity=20,unitPrice=300,numOwnerItems=0},{quantity=100000,unitPrice=10000,numOwnerItems=0}}
      observe();assert(tr.action and tr.action.lot.quantity==10)
      local d=tr.crawler.diagnostic.last_by_item['2589'];assert(d.q1==10 and d.q2==50)
      tr.action=nil;Game.commodity[2589][4].quantity=19;observe()
      assert(not tr.action and tr.crawler.diagnostic.last_by_item['2589'].reason=='depth_ratio')
    """)


def test_prepared_action_cannot_bypass_ratio_changed_before_keypress(exchange):
    lua=guarded(exchange)
    lua.execute("""
      market(200,10,300,50,1000,1000);assert(tr.action)
      tr.crawler.books[2589].rows[1].quantity=11;tr.crawler.books[2589].rows[1].available_quantity=11
      Game.click(function() assert(not tr:Execute()) end)
      assert(not Cennik.db.pending and tr.db.crawler.bought==0)
    """)


def test_quote_confirmation_rechecks_latest_depth_and_cancels_unsent_purchase(exchange):
    lua=guarded(exchange)
    lua.execute("""
      market(200,10,300,50,1000,1000);Game.click(function() assert(tr:Execute()) end)
      local p=Cennik.db.pending;assert(p.stage=='await_quote')
      tr.crawler.books[2589].rows[2].quantity=49;tr.crawler.books[2589].rows[2].available_quantity=49
      Game.event('COMMODITY_PRICE_UPDATED',200,2000)
      assert(not Cennik.db.pending and tr.db.crawler.bought==0)
      local last=tr.db.history[#tr.db.history];assert(last.reason=='CRAWLER_DEPTH_RATIO')
    """)


def test_quote_cannot_spill_into_supporting_second_price(exchange):
    lua=guarded(exchange)
    lua.execute("""
      market(200,10,300,50,1000,1000);Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',300,2100)
      assert(not Cennik.db.pending and tr.db.crawler.bought==0)
    """)


def test_unknown_or_own_support_cannot_authorize_buy_and_fresh_failure_invalidates_quote(exchange):
    lua=guarded(exchange)
    lua.execute("""
      market(200,10,300,50,1000,1000);Game.click(function() assert(tr:Execute()) end)
      Game.commodity[2589]={{quantity=10,unitPrice=200,numOwnerItems=0},{quantity=50,unitPrice=300,numOwnerItems=49},{quantity=1000,unitPrice=1000,numOwnerItems=0}}
      observe();assert(not Cennik.db.pending and not tr.action)
      local book=tr.crawler.books[2589];book.rows[2].ownership_known=false
      local ok,reason=tr:CrawlerDepth(2589,book);assert(not ok and reason=='depth_unknown')
    """)
