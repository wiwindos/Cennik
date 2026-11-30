from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_sale_queue import queued
from test_gradual_sale import selling


def test_black_pearl_saved_as_one_is_not_completed_by_old_sixteen_sales(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=1;sale.sold=16;sale.posted=17;sale.enabled=false;sale.wait_code='SALE_COMPLETE'
      sale.sale_cycle={id=1,total=17,posted=17,sold=16,returned=0,active_quantity=0,missing_quantity=1}
      sale.listings={['100']={remaining=1,price=1000,sale_cycle_id=1}}
      tr.db.sale_queue={running=true,current=sale.id,visit=800}
      tr:Initialize();tr.db.worker_required=false;tr:OwnChanged()
      assert(sale.sale_cycle.id==2 and sale.sale_cycle.total==1 and sale.sale_cycle.sold==0)
      assert(sale.enabled and sale.sold==16 and sale.posted==17 and sale.listings['100'].sale_cycle_id==1)
      fresh(sale);assert(tr:StrategyAction() and tr.action.quantity==1)
      Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',101)
      assert(sale.sale_cycle.posted==1 and sale.posted==18)
    """)


def test_iridescent_pearl_edit_eight_excludes_old_party_of_ten_and_late_receipts(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=10;sale.sale_cycle.total=10;sale.sale_cycle.posted=10;sale.sale_cycle.sold=2
      sale.sold=2;sale.posted=10;sale.listings={['100']={remaining=8,original_quantity=10,price=2543,sale_cycle_id=1,stats_sold=2}}
      local v=Cennik:Clone(def);v.total=8
      assert(tr:SaveStrategy(v,sale.id))
      assert(sale.sale_cycle.id==2 and tr:Committed(sale)==0 and sale.total==8 and sale.sold==2)
      Game.owned={{auctionID=100,itemKey=key,quantity=8,status=1}};tr:OwnChanged()
      assert(tr:SaleCycleSold(sale)==0 and sale.sold==10)
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false);startqueue()
      fresh(sale);assert(tr:StrategyAction() and tr.action.quantity==8)
    """)


def test_explicit_start_retries_three_pearl_units_in_bags_after_fresh_owned_absence(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=4;sale.portion=1;sale.sale_cycle.total=4;sale.sale_cycle.posted=4;sale.sale_cycle.sold=1
      sale.posted=4;sale.sold=1;sale.listings={['100']={remaining=3,price=12889,sale_cycle_id=1}}
      sale.sale_cycle.active_quantity=0;sale.sale_cycle.missing_quantity=3
      Game.stock=3;tr.ownReady=false
      tr:SetBatchSelected(goals[2].id,false);tr:SetBatchSelected(goals[3].id,false);startqueue()
      assert(sale.sale_cycle.id==1 and sale.sale_restart_requested==3)
      Game.owned={};tr:OwnChanged()
      assert(sale.sale_cycle.id==2 and sale.total==3 and sale.sold==1 and sale.posted==4)
      assert(sale.listings['100'].sale_cycle_id==1 and sale.listings['100'].remaining==3)
      for i=1,3 do
        tr:Observe(sale.item_id,{row(12700,100+i)},key,true,'SendSearchQuery',
          {result_after_call=true,sale_visit=tr.db.sale_queue.visit})
        assert(tr:StrategyAction() and tr.action.quantity==1 and tr.action.price==12700)
        Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',100+i);tr:SaleQueueTick()
      end
      fresh(sale,12700);assert(not tr:StrategyAction() and sale.wait_code=='SALE_ALL_POSTED')
    """)


def test_missing_lots_without_explicit_start_or_still_active_lots_do_not_reopen_quota(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=4;sale.sale_cycle.total=4;sale.sale_cycle.posted=4;sale.sale_cycle.sold=1
      sale.listings={['100']={remaining=3,price=1000,sale_cycle_id=1}}
      Game.stock=3;Game.owned={};tr:OwnChanged()
      assert(sale.sale_cycle.id==1 and tr:Committed(sale)==4)
      tr.ownReady=false;startqueue()
      Game.owned={{auctionID=100,itemKey=key,quantity=3,status=0}};tr:OwnChanged()
      assert(sale.sale_cycle.id==1 and tr:Committed(sale)==4 and not sale.sale_restart_requested)
      fresh(sale);assert(not tr:StrategyAction() and sale.wait_code=='SALE_ALL_POSTED')
    """)


def test_zero_bags_mode_stays_zero_in_form_and_does_not_recount_on_each_edit(exchange):
    lua=selling(exchange,portion=50,total=782)
    lua.execute("""
      tr:StopAll();tr:Show('sell');tr:ChooseMode('sell',sale.id);local p=tr.panel
      Game.stock=782;p.total:SetText('0');tr:CaptureCardDraft();assert(tr:CommitCardDraft(sale.id))
      assert(sale.sell_from_bags and sale.total==782)
      local cycle=sale.sale_cycle.id;Game.stock=732;p.silver:SetText('9')
      tr:CaptureCardDraft();assert(tr:CommitCardDraft(sale.id))
      assert(sale.total==782 and sale.sale_cycle.id==cycle)
      tr:ChooseMode('sell',sale.id);assert(tonumber(p.total:GetText())==0)
      local text=Cennik:SettingsExport();local profile=Cennik:SettingsPreview(text)
      assert(profile.trading.strategies[1].sell_from_bags)
    """)


def test_explicit_bags_restart_uses_new_physical_stock_without_faking_old_sale(exchange):
    lua=selling(exchange,total=10)
    lua.execute("""
      sale.sell_from_bags=true;sale.sale_cycle.posted=10;sale.sale_cycle.sold=2;sale.posted=10;sale.sold=2
      sale.listings={['100']={remaining=8,price=2543,sale_cycle_id=1}}
      Game.stock=8;tr:SalePrepareStart(sale)
      assert(sale.total==8 and sale.sale_cycle.id==2 and sale.sale_cycle.sold==0 and sale.sold==2)
      assert(sale.listings['100'].remaining==8 and sale.listings['100'].sale_cycle_id==1)
    """)


def test_fish_real_quantities_follow_competitor_events_in_order_and_unchanged_rounds_never_post(exchange):
    lua=queued(exchange)
    lua.execute("""
      sale.total=782;sale.portion=50;sale.sale_cycle.total=782
      local fish=goals[2];fish.total=253;fish.portion=20;fish.sale_cycle.total=253
      tr:SetBatchSelected(goals[3].id,false);startqueue()
      local posts={0,0};local prices={1306,1800};local portions={50,20};local targets={782,253}
      for visit=1,32 do
        local index=visit%2==1 and 1 or 2;local s=goals[index]
        assert(tr.db.sale_queue.current==s.id)
        local k=C_AuctionHouse.MakeItemKey(s.item_id)
        local rows={{item_id=s.item_id,item_key=k,quantity=100+visit,available_quantity=100+visit,unit_price=prices[index],
          commodity=true,owned=false,ownership_known=true,owner_quantity=0}}
        tr:Observe(s.item_id,rows,k,true,'SendSearchQuery',{result_after_call=true,sale_visit=tr.db.sale_queue.visit})
        local before=tr:Committed(s)
        if before<targets[index] then
          assert(tr:StrategyAction() and tr.action.strategy_id==s.id)
          assert(tr.action.price==prices[index] and tr.action.quantity==math.min(portions[index],targets[index]-before))
          Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',100+visit)
          posts[index]=posts[index]+1
        else assert(not tr:StrategyAction() and s.wait_code=='SALE_ALL_POSTED') end
        tr:SaleQueueTick()
        if visit==2 then
          for j=1,2 do
            local target=goals[j];local kk=C_AuctionHouse.MakeItemKey(target.item_id)
            local qty=100+j
            tr:Observe(target.item_id,{{item_id=target.item_id,item_key=kk,quantity=qty,available_quantity=qty,unit_price=prices[j],
              commodity=true,owned=false,ownership_known=true,owner_quantity=0}},kk,true,'SendSearchQuery',
              {result_after_call=true,sale_visit=tr.db.sale_queue.visit})
            assert(not tr:StrategyAction() and target.wait_code=='SALE_WAITING_COMPETITOR')
            tr:SaleQueueTick()
          end
        end
      end
      assert(posts[1]==16 and posts[2]==13 and tr:Committed(sale)==782 and tr:Committed(fish)==253)
      assert(sale.sold==0 and fish.sold==0)
    """)


def test_rebased_legacy_cycle_ids_are_never_reused(exchange):
    lua=selling(exchange,total=1)
    lua.execute("""
      sale.sale_cycle.id=17;sale.sale_cycle.total=10;sale.sale_cycle_sequence=nil
      sale.listings={['100']={remaining=1,sale_cycle_id=1},['101']={remaining=1,sale_cycle_id=17}}
      assert(tr:SaleRebaseTarget(sale) and sale.sale_cycle.id==18)
      assert(sale.listings['100'].sale_cycle_id==1 and sale.listings['101'].sale_cycle_id==17)
    """)
