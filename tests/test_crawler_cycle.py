from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_crawler import crawler


def cycle(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      -- Exercise the dormant resale engine independently of its disabled UI gate.
      tr.testResaleGate=tr.CrawlerResaleEnabled
      tr.CrawlerResaleEnabled=function() return true end
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false
      function buySeven(price)
        Game.commodity[2589]={{quantity=3,unitPrice=price or 80,numOwnerItems=0},
          {quantity=4,unitPrice=81,numOwnerItems=0},{quantity=100,unitPrice=100,numOwnerItems=0}}
        observe();assert(tr.action and tr.action.kind=='buy')
        Game.click(function() assert(tr:Execute()) end)
        Game.event('COMMODITY_PRICE_UPDATED',81,564)
        assert(Cennik.db.pending.stage=='buying')
        Game.bagQuantity=Game.bagQuantity+7
        Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      end
      function stable(price)
        price=price or 100
        Game.commodity[2589]={{quantity=100,unitPrice=price,numOwnerItems=0},
          {quantity=100,unitPrice=price+1,numOwnerItems=0}}
        observe()
      end
      function clock(seconds) Game.clock=Game.clock+seconds;Game.now=Game.now+seconds end
      buySeven()
    """)
    return lua


def test_ten_second_window_then_sale_uses_book_not_purchase_price(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      local pos=tr.db.crawler.positions['2589']
      assert(pos.remaining==7 and pos.hot_until==GetTime()+10 and pos.inventory_base==10)
      clock(9);stable(55);assert(not tr.action)
      clock(1);stable(55)
      assert(tr.action.kind=='crawler_post' and tr.action.price==55 and tr.action.quantity==7)
      Game.click(function() assert(tr:Execute()) end)
      assert(Game.post.price==55 and Game.post.quantity==7 and Cennik.db.pending.crawler_sale)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',777)
      assert(not Cennik.db.pending and pos.remaining==0 and tr.db.crawler.posted==7)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',777)
      assert(tr.db.crawler.posted==7)
    """)


def test_new_cheap_offer_before_purchase_extends_the_window(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(8);buySeven(79)
      local pos=tr.db.crawler.positions['2589']
      assert(pos.remaining==14 and pos.hot_until==18)
      clock(2);stable();assert(not tr.action)
      clock(8);stable()
      assert(tr.action.kind=='crawler_post' and tr.action.quantity==14 and tr.action.price==100)
    """)


def test_hot_scans_keep_the_same_item_without_background_or_fixed_delay(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      tr.db.crawler.limits['2770']={name='Copper Ore',price=100}
      tr.db.crawler.structure_revision=tr.db.crawler.structure_revision+1
      stable();tr.db.crawler.auto_buy=false
      local order={}
      for i=1,4 do
        assert(tr:CrawlerTick());local q=tr.search;assert(q and q.crawler)
        order[i]=q.strategy.item_id
        Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',q.strategy.item_id)
      end
      assert(order[1]==2589 and order[2]==2589 and order[3]==2589 and order[4]==2589)
      assert(GetTime()==0,'auction readiness must not acquire an artificial .65 second sleep')
      assert(not tr.action and not Cennik.db.pending)
    """)


def test_missing_purchased_stock_does_not_sell_preexisting_bags_or_block_other_items(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      Game.bagQuantity=10;clock(10);stable()
      local pos=tr.db.crawler.positions['2589']
      assert(not tr.action and pos.phase=='wait_stock' and pos.remaining==7)
      tr.db.crawler.limits['2770']={name='Copper Ore',price=100}
      tr.db.crawler.structure_revision=tr.db.crawler.structure_revision+1;tr.crawler.followup=nil
      assert(tr:CrawlerTick() and tr.search.strategy.item_id==2770)
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2770)
      clock(1);Game.bagQuantity=17;stable()
      assert(tr.action.kind=='crawler_post' and tr.action.quantity==7)
    """)


def test_sale_skips_bait_and_does_not_use_far_expensive_tail(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(10);tr.db.crawler.limits['2589'].price=79
      Game.commodity[2589]={{quantity=1,unitPrice=80,numOwnerItems=0},
        {quantity=1,unitPrice=81,numOwnerItems=0},{quantity=100,unitPrice=100,numOwnerItems=0}}
      observe();assert(tr.action.kind=='crawler_post' and tr.action.price==100)
      tr.action=nil
      Game.commodity[2589]={{quantity=100,unitPrice=100,numOwnerItems=0},
        {quantity=100,unitPrice=101,numOwnerItems=0},{quantity=100,unitPrice=102,numOwnerItems=0},
        {quantity=1,unitPrice=50000,numOwnerItems=0}}
      observe();assert(tr.action.kind=='crawler_post' and tr.action.price==100)
    """)


def test_sale_requires_fresh_price_and_stops_when_api_is_throttled(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(10);stable();assert(tr.action)
      Game.throttled=true
      assert(not Game.click(function() return tr:Execute() end))
      assert(not Cennik.db.pending and not Game.post)
      Game.throttled=false;stable();clock(3)
      assert(not Game.click(function() return tr:Execute() end))
      assert(not Cennik.db.pending and not Game.post)
    """)


def test_unknown_post_is_not_repeated_and_can_be_reconciled(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(10);stable();Game.click(function() assert(tr:Execute()) end)
      clock(16);tr:Tick(.1)
      assert(Cennik.db.pending.stage=='unknown')
      local count=#Game.calls;tr:Tick(.1);assert(#Game.calls==count)
      assert(tr:Reconcile(false) and not Cennik.db.pending)
      assert(tr.db.crawler.positions['2589'].remaining==7 and tr.db.crawler.posted==0)
    """)


def test_post_and_confirmed_sale_transfer_cost_and_count_once(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(10);stable();Game.click(function() assert(tr:Execute()) end)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',777)
      Game.owned={{auctionID=777,itemKey=key,quantity=7,status=Enum.AuctionStatus.Sold}}
      Game.event('OWNED_AUCTIONS_UPDATED')
      assert(tr.db.crawler.sold==7)
      Game.event('OWNED_AUCTIONS_UPDATED');assert(tr.db.crawler.sold==7)
      local rows,total=tr:MetricsReport('all','crawler')
      assert(total.revenue==665 and total.actual==101 and total.inventory==0)
    """)



def test_purchase_without_a_gap_does_not_move_focus_or_queue_buys(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(3)
      tr:CrawlerPurchaseFinished({item_id=2770,quantity=2,cost=20,crawler_bag_before=0,
        key=C_AuctionHouse.MakeItemKey(2770),commodity=true,rule_id='crawler_2770'},'bought')
      assert(tr.db.crawler.positions['2589'].hot_until==10)
      assert(tr.db.crawler.positions['2770'].hot_until==3)
      clock(2);buySeven()
      assert(tr.db.crawler.positions['2589'].hot_until==10 and tr.db.crawler.positions['2770'].hot_until==3)
      assert(not tr.action and not Cennik.db.pending)
    """)


def test_stopping_trade_retains_inventory_and_blocks_auto_sale(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      tr:CrawlerSetAutoBuy(false);clock(10);stable()
      assert(not tr.action and tr.db.crawler.positions['2589'].remaining==7)
      tr:CrawlerSetAutoBuy(true);tr.db.worker_required=false;stable()
      assert(tr.action and tr.action.kind=='crawler_post')
      tr:StopAll();assert(not tr.action and not Cennik.db.pending)
      assert(tr.db.crawler.positions['2589'].remaining==7)
    """)


def test_post_warning_never_confirms_an_expired_market_price(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      C_AuctionHouse.PostCommodity=function() return true end
      C_AuctionHouse.CancelSell=function() Game.cancelledSell=true end
      C_AuctionHouse.ConfirmPostCommodity=function() Game.confirmedPost=true end
      clock(10);stable();Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='post_warning')
      clock(3);Game.click(function() assert(not tr:ConfirmPost()) end)
      assert(Game.cancelledSell and not Game.confirmedPost and not Cennik.db.pending)
      assert(tr.db.crawler.positions['2589'].remaining==7 and tr.db.crawler.posted==0)
    """)


def test_reload_restores_inventory_and_remaining_quiet_window(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(8);tr:Initialize()
      local position=tr.db.crawler.positions['2589']
      assert(position.remaining==7 and position.hot_until==10)
      stable();assert(not tr.action)
      clock(2);stable()
      assert(tr.action.kind=='crawler_post' and tr.action.quantity==7)
    """)



def test_sale_skips_an_entire_thin_bait_cluster_not_just_first_three_prices(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(10);tr.db.crawler.limits['2589'].price=70
      Game.commodity[2589]={}
      for _,price in ipairs({75,76,77,78,79,80,81,82}) do
        table.insert(Game.commodity[2589],{quantity=1,unitPrice=price,numOwnerItems=0})
      end
      table.insert(Game.commodity[2589],{quantity=100,unitPrice=100,numOwnerItems=0})
      observe();assert(tr.action.kind=='crawler_post' and tr.action.price==100)
    """)



def test_stop_cancels_unsent_post_warning_without_repeated_confirm_tickets(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      C_AuctionHouse.PostCommodity=function() return true end
      C_AuctionHouse.CancelSell=function() Game.cancelledSell=true end
      clock(10);stable();Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='post_warning')
      tr:CrawlerSetAutoBuy(false)
      assert(Game.cancelledSell and not Cennik.db.pending and not tr.action)
      tr:Tick(.1);assert(not tr.action and tr.db.crawler.positions['2589'].remaining==7)
    """)


def test_fresh_post_warning_uses_worker_confirmation_then_records_once(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      C_AuctionHouse.PostCommodity=function() return true end
      C_AuctionHouse.ConfirmPostCommodity=function(location,duration,quantity,price)
        assert(Game.hardware);Game.confirmedPost={quantity=quantity,price=price}
      end
      clock(10);stable();Game.click(function() assert(tr:Execute()) end)
      tr:Tick(.1);assert(tr.action.kind=='post_confirm')
      Game.click(function() assert(tr:Execute()) end)
      assert(Game.confirmedPost.price==100 and Game.confirmedPost.quantity==7)
      Game.event('AUCTION_HOUSE_AUCTION_CREATED',777)
      assert(tr.db.crawler.posted==7 and not Cennik.db.pending)
    """)


def test_default_crawler_never_posts_and_returns_to_list_after_hot_window(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      tr.CrawlerResaleEnabled=tr.testResaleGate
      assert(not tr:CrawlerResaleEnabled())
      tr.db.crawler.limits['2770']={name='Copper Ore',price=100}
      tr.db.crawler.structure_revision=tr.db.crawler.structure_revision+1
      tr.crawler.followup=nil;Game.bagQuantity=10
      clock(10);stable()
      local pos=tr.db.crawler.positions['2589']
      assert(not tr.action and pos.phase~='wait_stock')
      assert(not tr:CrawlerPrepareSale(pos,tr.crawler.books[2589]))
      assert(not tr:CrawlerPost({item_id=2589,position=pos}))
      local order={}
      for i=1,2 do
        assert(tr:CrawlerTick());order[i]=tr.search.strategy.item_id
        assert(tr.search.crawler_visit=='background')
        Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',order[i])
      end
      assert(order[1]~=order[2] and GetTime()==10,'mail must never consume a sale polling slot')
      assert(not Cennik.db.pending and not Game.post)
    """)


def test_crawler_mode_buttons_are_explicit_and_stop_only_the_crawler(exchange):
    lua = crawler(exchange)
    lua.execute(r"""
      tr:Show('crawler');local p=tr.crawlerPanel
      assert(p.monitor:GetText()=='Только поиск' and p.buy:GetText()=='Поиск + выкуп' and p.stop:GetText()=='Стоп')
      p.monitor.scripts.OnClick(p.monitor)
      assert(tr:CrawlerRunning() and not tr.db.crawler.auto_buy)
      p.buy.scripts.OnClick(p.buy)
      assert(tr:CrawlerRunning() and tr.db.crawler.auto_buy)
      p.monitor.scripts.OnClick(p.monitor)
      assert(tr:CrawlerRunning() and not tr.db.crawler.auto_buy)
      tr:Enable(true);local enabled=tr.db.enabled
      p.stop.scripts.OnClick(p.stop)
      assert(not tr:CrawlerRunning() and not tr.db.crawler.auto_buy and tr.db.enabled==enabled)
      assert(p.mail:GetText():find('Автопродажа отключена',1,true))
      assert(not p.yes:IsShown() and not p.no:IsShown())
    """)


def test_disabled_crawler_resale_cancels_an_old_unconfirmed_post(exchange):
    lua = cycle(exchange)
    lua.execute(r"""
      clock(10);stable()
      C_AuctionHouse.PostCommodity=function() return true end
      C_AuctionHouse.CancelSell=function() Game.cancelledSell=true end
      Game.click(function() assert(tr:Execute()) end)
      assert(Cennik.db.pending.stage=='post_warning')
      tr.CrawlerResaleEnabled=tr.testResaleGate
      local confirms=0
      C_AuctionHouse.ConfirmPostCommodity=function() confirms=confirms+1 end
      Game.click(function() assert(not tr:CrawlerConfirmPost()) end)
      assert(confirms==0 and not Cennik.db.pending)
    """)
