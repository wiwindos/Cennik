from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading
from test_trap_rotation import rotation


def test_mixed_commodity_bucket_buys_foreign_remainder_and_preserves_own_bait(exchange):
    lua = trading(exchange)
    lua.execute('''
      def.price=908;local _,s=tr:AddStrategy(def);s.confirm_immediate=false
      local key=C_AuctionHouse.MakeItemKey(2589)
      Game.commodity[2589]={{quantity=5,unitPrice=908,numOwnerItems=1,containsOwnerItem=true,containsAccountItem=true}}
      tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      assert(s.last_market.own==1 and s.last_market.foreign==4)
      assert(not tr.prices[2589].rows[1].owned)
      assert(tr:StrategyAction() and tr.action.lot.quantity==4 and tr.action.lot.cost==3632)
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PRICE_UPDATED',908,3632)
      assert(Cennik.db.pending.stage=='quoted','this card uses its own Worker confirmation setting')
      tr:Tick(.1);assert(tr.action and tr.action.kind=='confirm')
      Game.click(function() assert(tr:Execute()) end)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(s.bought==4 and not Cennik.db.pending)
      Game.commodity[2589][1].quantity=1
      tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      assert(tr.prices[2589].rows[1].owned and not tr:StrategyAction(),'our one bait cannot be purchased')
      Game.commodity[2589][1].quantity=5;Game.commodity[2589][1].numOwnerItems=nil
      tr:Observe(2589,Cennik.Adapter:Results(2589,key,true),key,true)
      assert(not tr:StrategyAction(),'unknown ownership remains blocked')
    ''')


def test_speed_buttons_are_addressed_persisted_and_do_not_change_another_card(exchange):
    lua = trading(exchange)
    lua.execute('''
      local _,a=tr:AddStrategy(def)
      local v=Cennik:Clone(def);v.item_id=2592;local _,b=tr:AddStrategy(v)
      tr:Show('trap');tr:ChooseMode('trap',a.id)
      local p=tr.panel;local globalFast,globalConfirm=tr.db.fast,tr.db.auto_confirm
      Game.click(function() p.rows[2].select.scripts.OnClick() end)
      Game.click(function() p.advancedButton.scripts.OnClick() end)
      assert(p.goalID==b.id and p.details:IsShown())
      Game.click(function() tr.speedPanel.fast.scripts.OnClick() end)
      Game.click(function() tr.speedPanel.confirm.scripts.OnClick() end)
      assert(a.fast and not b.fast and not tr:AutoConfirm(b))
      assert(tr.db.card_drafts[b.id].fast==false and tr.db.card_drafts[b.id].confirm_immediate==false)
      Game.click(function() tr.speedPanel.fast.scripts.OnClick() end)
      assert(b.fast,'false must toggle back to true even while another card is selected')
      assert(tr.db.fast==globalFast and tr.db.auto_confirm==globalConfirm)
      tr.db.card_drafts[b.id]=nil
      tr:Initialize();a=tr.db.strategies[a.id];b=tr.db.strategies[b.id]
      assert(a.fast and b.fast and b.confirm_immediate==false)
      tr:ChooseMode('trap');p.item:SetText('2593');p.copper:SetText('10')
      tr:ShowGoalSpeed(false)
      Game.click(function() tr.speedPanel.fast.scripts.OnClick() end)
      Game.click(function() tr.speedPanel.confirm.scripts.OnClick() end)
      Game.click(function() p.save.scripts.OnClick() end)
      local c=tr.db.strategies[p.goalID]
      assert(c and c.fast==false and c.confirm_immediate==false,'new-card false values must survive save')
    ''')


def test_each_trap_search_paces_itself_while_server_backoff_remains_shared(exchange):
    lua = trading(exchange)
    lua.execute('''
      local _,a=tr:AddStrategy(def)
      local v=Cennik:Clone(def);v.item_id=2592;local _,b=tr:AddStrategy(v)
      a.fast=true;b.fast=false
      local sniper=Cennik.Sniper;sniper.minimumInterval=.65;sniper.interval=.65
      a.last_search_at=GetTime();b.last_search_at=GetTime();sniper.lastSend=GetTime()
      assert(sniper:CanSend(true,a) and not sniper:CanSend(true,b))
      Game.advance(1.26);a.last_search_at=GetTime();sniper.lastSend=GetTime()
      assert(sniper:CanSend(true,b),'the fast card must not starve the normal card')
      Game.throttled=true;assert(not sniper:CanSend(true,a) and not sniper:CanSend(true,b))
      Game.throttled=false;sniper.interval=1.3
      assert(not sniper:CanSend(true,a) and not sniper:CanSend(true,b),'server backoff applies to both')
      Game.advance(1.31);assert(sniper:CanSend(true,a) and sniper:CanSend(true,b))
    ''')


def test_no_bait_pauses_entire_card_without_blocking_the_next_or_losing_selection(exchange):
    lua = rotation(exchange)
    lua.execute('''
      startcircle();local a,b=goals[1],goals[2]
      Game.emptyItem=a.item_id;fresh(a,1000)
      assert(a.resource_pause=='NO_BAIT' and not tr:StrategyEnabled(a))
      tr:RotationTick();assert(tr.db.rotation.current==b.id and tr:StrategyEnabled(b))
      assert(a.enabled and a.batch_selected,'resource pause must preserve the user selection')
      Game.bagQuantity=0
      for _,goal in ipairs(goals) do fresh(goal,1000) end
      tr:ResourceTick(true);tr:RotationTick()
      assert(tr.db.rotation.running and not tr.db.rotation.current)
      local n=#tr.db.history;tr:ResourceTick(true);tr:ResourceTick(true)
      assert(#tr.db.history==n,'resource shortage must not flood the journal')
      Game.emptyItem=nil;Game.bagQuantity=10;Game.event('BAG_UPDATE_DELAYED');tr:RotationTick()
      assert(tr.db.rotation.current and not a.resource_pause and a.enabled)
    ''')


def test_gold_shortage_pauses_then_resumes_and_partial_funds_buy_cheaper_supply(exchange):
    lua = trading(exchange)
    lua.execute('''
      def.price=100;local _,s=tr:AddStrategy(def);Game.money=25
      local key=C_AuctionHouse.MakeItemKey(2589)
      local row={item_id=2589,item_key=key,quantity=20,available_quantity=20,unit_price=10,
        commodity=true,ownership_known=true,owned=false,owner_quantity=0}
      tr:Observe(2589,{row},key,true)
      assert(not s.resource_pause and tr:StrategyAction() and tr.action.lot.quantity==2)
      Game.money=5;Game.event('PLAYER_MONEY')
      assert(s.resource_pause=='NO_GOLD' and not tr.action and not tr:StrategyEnabled(s))
      assert(s.enabled and not Cennik.db.pending)
      Game.money=25;Game.event('PLAYER_MONEY')
      assert(not s.resource_pause and tr:StrategyEnabled(s) and not tr.prices[2589])
      tr:Observe(2589,{row},key,true);assert(tr:StrategyAction())
      Game.click(function() assert(tr:Execute()) end)
      local pending=Cennik.db.pending
      Game.bagQuantity=0;Game.event('BAG_UPDATE_DELAYED')
      assert(Cennik.db.pending==pending and not s.resource_pause,'resource checks must wait for a sent operation')
    ''')
