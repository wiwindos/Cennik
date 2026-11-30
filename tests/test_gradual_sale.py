from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def selling(exchange, *, seconds=0, portion=20, total=800):
    lua = trading(exchange)
    lua.execute(f"""
      def.kind='sell';def.price=1;def.portion={portion};def.total={total};def.max_active=0
      def.sell_options={{gap_percent=10,analysis_seconds={seconds}}}
      Game.bagQuantity=800
      local ok;ok,sale=tr:AddStrategy(def);assert(ok)
      key=C_AuctionHouse.MakeItemKey(2589)
      function row(price,quantity,id,commodity)
        return {{item_id=2589,item_key=key,quantity=quantity,available_quantity=quantity,unit_price=price,
          commodity=commodity~=false,auction_id=id,ownership_known=true,owned=false,owner_quantity=0,
          search_quantity=quantity}}
      end
      function quote(rows) tr:Observe(2589,rows,key,rows[1] and rows[1].commodity) end
      function posted(id)
        assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
        Game.event('AUCTION_HOUSE_AUCTION_CREATED',id)
      end
      function saleEvent(kind)
        for _,event in ipairs(tr.db.sale_history or {{}}) do if event.kind==kind then return event end end
        error('missing sale event: '..kind)
      end
    """)
    return lua


def test_start_samples_five_seconds_and_waits_for_entire_cheap_cluster(exchange):
    lua = selling(exchange, seconds=5)
    lua.execute("""
      local book={row(15000,10),row(15100,2),row(20000,1000)}
      quote(book);assert(not tr:StrategyAction() and sale.wait_code=='SALE_ANALYSIS')
      Game.advance(4);quote(book);assert(not tr:StrategyAction())
      Game.advance(1);quote(book);assert(not tr:StrategyAction() and sale.sale_state.phase=='bait_wait')
      quote({row(20000,1000)});posted(100)
      assert(Game.post.price==20000 and Game.post.quantity==20)
      assert(saleEvent('sale_market_ready').samples==3 and #saleEvent('sale_market_ready').skipped==2)
    """)


def test_iron_dense_low_market_is_not_discarded_for_expensive_tail(exchange):
    lua = selling(exchange)
    lua.execute("""
      local levels={{306,13},{308,456},{309,220},{310,202},{312,280},{314,127},{315,182},
        {318,400},{319,41},{321,36},{322,58},{324,61},{325,42},{330,54},{335,20},{337,12},
        {342,70},{343,25},{348,69},{350,128},{352,13},{353,86},{354,122},{358,12},{359,60},
        {390,24},{400,72},{50341,100}}
      local book={};for _,entry in ipairs(levels) do book[#book+1]=row(entry[1],entry[2]) end
      quote(book);posted(100)
      assert(Game.post.price==306,'expensive tail is not the working market')
      local ready=saleEvent('sale_market_ready')
      assert(#ready.skipped==0 and #ready.top==3 and ready.top[3].price==309)
    """)


def test_restart_recovers_listing_that_is_already_above_market(exchange):
    lua = selling(exchange)
    lua.execute("""
      sale.posted=20;sale.last_price=50341;sale.sale_state.batch_quantity=0
      tr:ResetSaleObservation(sale)
      quote({row(306,1000),row(308,500),row(309,100),row(50341,100)})
      assert(not tr:StrategyAction());Game.advance(2)
      quote({row(306,1000),row(308,500),row(309,100),row(50341,100)})
      posted(101)
      assert(Game.post.price==306 and sale.posted==40)
      assert(tr.db.sale_history[#tr.db.sale_history].reason=='price_drop')
    """)


def test_one_batch_keeps_price_when_cheap_foreign_supply_disappears(exchange):
    lua = selling(exchange)
    lua.execute("""
      Game.bagQuantity=12
      quote({row(399,60),row(400,20),row(401,3)});posted(100)
      assert(Game.post.quantity==12 and Game.post.price==399)
      Game.bagQuantity=8
      quote({row(1844,20),row(50341,3)});posted(101)
      assert(Game.post.quantity==8 and Game.post.price==399)
      assert(sale.sale_state.batch_quantity==0)
    """)


def test_seen_forever_auction_returning_after_missing_snapshot_does_not_repost(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(700,100,1)});posted(100)
      local own=row(700,0,100);own.owned=true;own.owner_quantity=20
      quote({row(700,100,1),own})
      quote({row(700,100,1),row(700,3,2),own});posted(101)
      quote({row(700,100,1),own});assert(not tr:StrategyAction())
      quote({row(700,100,1),row(700,3,2),own});assert(not tr:StrategyAction())
      local competitors=0
      for _,event in ipairs(tr.db.sale_history) do if event.kind=='sale_competitor' then
        competitors=competitors+1;assert(event.evidence=='new_auction_id' and event.new_auction_ids[1]=='2')
      end end
      assert(competitors==1)
    """)


def test_known_own_auction_id_is_excluded_even_before_owner_flag_catches_up(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(700,100,1)});posted(100)
      quote({row(700,100,1),row(700,20,100)})
      assert(not tr:StrategyAction())
      local _,levels=tr:SaleLevels(tr.prices[2589])
      assert(levels[700].quantity==100 and not levels[700].auction_ids['100'])
    """)


def test_commodity_portion_uses_all_unlocked_stacks_and_game_post_limit(exchange):
    lua = selling(exchange)
    lua.execute("""
      C_Container.GetContainerNumSlots=function(bag) return bag==0 and 2 or 0 end
      C_Container.GetContainerItemInfo=function(bag,slot)
        return {itemID=2589,stackCount=slot==1 and 3 or 17}
      end
      C_AuctionHouse.GetAvailablePostCount=function() return 20 end
      quote({row(700,1000)});posted(100)
      assert(Game.post.quantity==20 and sale.sale_state.batch_quantity==0)
      quote({row(700,1001)})
      C_AuctionHouse.GetAvailablePostCount=function() return 7 end
      posted(101);assert(Game.post.quantity==7 and sale.sale_state.batch_quantity==13)
    """)


def test_partial_sale_waits_and_complete_sale_replenishes_one_portion(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(20000,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=0}}
      tr:OwnChanged();tr:OwnChanged()
      assert(sale.sold==7 and sale.sale_state.refill_quantity==0)
      quote({row(20000,1000)});assert(not tr:StrategyAction())
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=1}};tr:OwnChanged()
      quote({row(20000,1000)});posted(101)
      assert(Game.post.quantity==20 and sale.posted==40 and sale.sale_state.refill_quantity==0)
      quote({row(20000,1000)});assert(not tr:StrategyAction())
    """)


def test_only_new_competitors_add_portions_not_decreases_or_repeated_snapshots(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(20000,1000)});posted(100)
      quote({row(20000,1000)});assert(not tr:StrategyAction())
      quote({row(20000,900)});assert(not tr:StrategyAction())
      quote({row(20000,901)});posted(101)
      assert(Game.post.quantity==20 and sale.posted==40)
      quote({row(20000,901)});assert(not tr:StrategyAction())
      quote({row(19500,5),row(20000,901)});assert(not tr:StrategyAction())
      Game.advance(2);quote({row(19500,5),row(20000,901)});posted(102)
      assert(Game.post.price==19500 and Game.post.quantity==20)
    """)


def test_competitor_and_partial_fill_coalesce_and_all_volume_can_be_posted(exchange):
    lua = selling(exchange, total=47)
    lua.execute("""
      quote({row(20000,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=0}};tr:OwnChanged()
      quote({row(20000,1001)});posted(101)
      assert(Game.post.quantity==20 and sale.sale_state.refill_quantity==0 and sale.posted==40)
      quote({row(20000,1002)});posted(102)
      assert(Game.post.quantity==7 and sale.posted==47)
      quote({row(20000,1003)});assert(not tr:StrategyAction() and sale.wait_code=='SALE_ALL_POSTED')
    """)


def test_individual_bags_same_price_detect_new_id_without_volume_growth(exchange):
    lua = selling(exchange, portion=1, total=5)
    lua.execute("""
      C_AuctionHouse.GetItemCommodityStatus=function() return 2 end
      C_AuctionHouse.CalculateItemDeposit=function() return 1 end
      C_AuctionHouse.PostItem=function(location,duration,quantity,bid,price)
        assert(Game.hardware);Game.post={quantity=quantity,price=price};return false
      end
      quote({row(15000,1,1,false),row(20000,1,2,false),row(20000,1,3,false)})
      assert(not tr:StrategyAction())
      quote({row(20000,1,2,false),row(20000,1,3,false)})
      posted(100);assert(Game.post.price==20000 and Game.post.quantity==1)
      quote({row(20000,1,2,false),row(20000,1,4,false)});posted(101)
      quote({row(20000,1,4,false)});assert(not tr:StrategyAction())
    """)


def test_restart_preserves_refill_debt_but_restarts_analysis_and_no_stock_waits(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(20000,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=20,status=1}};tr:OwnChanged()
      sale.sell_options.analysis_seconds=5
      tr:Initialize();tr:OwnChanged()
      assert(sale.sale_state.refill_quantity==20 and not sale.sale_state.ready and sale.max_active==0)
      quote({row(20000,1000)});assert(not tr:StrategyAction())
      Game.advance(5);quote({row(20000,1000)})
      Game.bagQuantity=0;assert(not tr:StrategyAction() and sale.wait_code=='NO_STOCK')
      Game.bagQuantity=7;posted(101);assert(Game.post.quantity==7)
    """)


def test_floor_deposit_and_unknown_financial_operations_remain_gates(exchange):
    lua = selling(exchange)
    lua.execute("""
      sale.price=21000;quote({row(20000,1000)})
      assert(not tr:StrategyAction() and sale.wait_code=='SALE_BELOW_MINIMUM')
      sale.price=1;C_AuctionHouse.CalculateCommodityDeposit=function() return GetMoney()+1 end
      assert(not tr:StrategyAction() and sale.wait_code=='NOT_ENOUGH_DEPOSIT')
      C_AuctionHouse.CalculateCommodityDeposit=function() return 1 end
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      Game.event('AUCTION_HOUSE_CLOSED');assert(Cennik.db.pending.stage=='unknown')
      tr:Initialize();assert(not tr:Enable(true) and Cennik.db.pending.stage=='unknown')
    """)


def test_cancel_does_not_create_a_refill_or_count_as_a_sale(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(20000,1000)});posted(100)
      Game.owned={{auctionID=100,itemKey=key,quantity=13,status=0}};tr:OwnChanged()
      tr:NoteAuctionCancel(100);Game.event('AUCTION_CANCELED',100);Game.event('AUCTION_CANCELED',100)
      assert(sale.sold==7 and sale.returned_quantity==13 and sale.sale_state.refill_quantity==0)
      assert(tr:Committed(sale)==7)
      quote({row(20000,1000)});assert(not tr:StrategyAction())
    """)


def test_final_sale_completes_card_and_own_supply_does_not_trigger_competitor(exchange):
    lua = selling(exchange, total=20)
    lua.execute("""
      quote({row(20000,1000)});posted(100)
      local own=row(20000,0,100);own.owned=true;own.owner_quantity=20
      quote({row(20000,1000),own});assert(not tr:StrategyAction())
      assert((sale.sale_state.batch_quantity or 0)==0)
      Game.owned={{auctionID=100,itemKey=key,quantity=20,status=1}};tr:OwnChanged()
      assert(sale.sold==20 and not sale.enabled and sale.wait_code=='SALE_COMPLETE')
      assert(saleEvent('sale_complete').sold==20)
    """)


def test_forever_separate_commodity_ids_detect_replacement_but_not_our_new_listing(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(20000,100,1)});posted(100)
      local own=row(20000,0,100);own.owned=true;own.owner_quantity=20
      quote({row(20000,100,1),own})
      assert(tr.saleIndividualCommodityIDs[2589] and not tr:StrategyAction())
      quote({row(20000,100,2),own});posted(101)
      assert(Game.post.quantity==20 and sale.posted==40)
      quote({row(20000,100,2),own});assert(not tr:StrategyAction())
    """)


def test_aggregated_commodity_bucket_id_change_with_decrease_is_not_a_competitor(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(20000,100,1)});posted(100)
      quote({row(20000,90,2)});assert(not tr:StrategyAction())
      assert(not tr.saleIndividualCommodityIDs[2589])
    """)


def test_confirmed_unknown_post_consumes_due_quantity_without_counting_a_sale(exchange):
    lua = selling(exchange)
    lua.execute("""
      quote({row(20000,1000)})
      assert(tr:StrategyAction());Game.click(function() assert(tr:Execute()) end)
      tr:Unknown('fixture');assert(Cennik.db.pending.stage=='unknown')
      assert(tr:Reconcile(true))
      assert(sale.posted==20 and sale.sold==0 and sale.sale_state.batch_quantity==0)
    """)


def test_sale_settings_save_without_start_and_invalid_draft_does_not_get_silently_defaulted(exchange):
    lua = selling(exchange)
    lua.execute("""
      tr:StopAll();tr:Show('sell');tr:ChooseMode('sell',sale.id)
      local p=tr.panel
      local function edit(box,text) box:SetText(text);box:GetScript('OnTextChanged')(box,true) end
      edit(p.saleInputs.gap_percent,'12');edit(p.saleInputs.analysis_seconds,'3')
      edit(p.sale_cooldown,'0');Game.click(function() tr.saleDone.scripts.OnClick() end)
      assert(not sale.enabled and sale.sell_options.gap_percent==12 and sale.sell_options.analysis_seconds==3)
      tr:Initialize();tr:ChooseMode('sell',sale.id)
      assert(tonumber(p.saleInputs.gap_percent:GetText())==12 and tonumber(p.saleInputs.analysis_seconds:GetText())==3)
      edit(p.saleInputs.gap_percent,'abc');Game.click(function() tr.saleDone.scripts.OnClick() end)
      assert(p.formError and sale.sell_options.gap_percent==12)
      assert(tr.saleSettings.cennikKeepOnAuctionTab and p.max_active:GetParent()~=tr.saleSettings)
    """)
