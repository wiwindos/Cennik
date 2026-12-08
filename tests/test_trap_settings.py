import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading
from test_trap_umo import umo


def test_fixed_price_series_pause_keeps_buying_and_resumes_one_probe_at_same_price(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.smart=false;def.price=175;def.smart_options={fast_count=2,pause_minutes=1,pause_factor=2,max_pause_minutes=5}
      local ok;ok,s=tr:AddStrategy(def);assert(ok)
      key=C_AuctionHouse.MakeItemKey(2589)
      Enum.AuctionHouseNotification={AuctionSold=5}
      function fresh(p,n)
        tr:Observe(2589,{{item_id=2589,item_key=key,unit_price=p,quantity=n,available_quantity=n,
          search_quantity=n,ownership_known=true,owned=false,owner_quantity=0,commodity=true}},key,true)
      end
      function post(id)
        Cennik.db.pending={trading=true,stage='posting',strategy_id=s.id,item_id=2589,quantity=1,price=175,bait=true}
        tr:PostCreated(id)
      end
      function sell(id)
        post(id);Game.advance(.1);Game.event('AUCTION_HOUSE_SHOW_FORMATTED_NOTIFICATION',5,'item:2589',id)
      end
      fresh(200,20);sell(101);assert(tr:SmartPostingAllowed(s))
      sell(102);assert(not tr:SmartPostingAllowed(s))
      local untilAt=s.smart_state.pause_until;assert(untilAt==Game.now+60)
      tr.urgentSearch=nil;fresh(175,5)
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==4)
      assert(not Game.post,"posting pause must not block buying foreign supply")
      tr.action=nil
      tr:PurchaseFinished({auto_trade=true,trade_strategy_id=s.id,item_id=2589,quantity=4,cost=700},'bought')
      assert(s.smart_state.pause_until==untilAt and s.smart_state.bought_units==0,'productive buy resets guard counters, not the running pause')
      Game.advance(untilAt-Game.now)
      assert(not tr:SmartPostingAllowed(s),'the old book cannot unlock posting')
      fresh(1000,20);assert(s.price==175 and s.smart_state.phase=='probe' and tr:SmartPostingAllowed(s))
      sell(103);assert(s.smart_state.pause_until==Game.now+60,'productive buying reset the backoff')
    """)


def test_fixed_price_unproductive_series_uses_configured_backoff_and_survives_reload(exchange):
    lua = trading(exchange)
    lua.execute("""
      def.smart=false;def.price=175;def.smart_options={fast_count=1,pause_minutes=2,pause_factor=3,max_pause_minutes=5}
      local ok;ok,s=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,{},C_AuctionHouse.MakeItemKey(2589),true)
      assert(tr:StrategyAction() and tr.action.kind=='post')
      Game.click(function() assert(tr:Execute()) end);Game.event('AUCTION_HOUSE_AUCTION_CREATED',101)
      assert(not tr:SmartPostingAllowed(s));local untilAt=s.smart_state.pause_until
      assert(untilAt==Game.now+120)
      tr:Initialize();s=tr.db.strategies[s.id];tr.db.worker_required=false;tr:OwnChanged()
      assert(not s.smart and s.smart_options.fast_count==1 and s.smart_state.pause_until==untilAt)
      Game.advance(untilAt-Game.now);tr:Observe(2589,{},C_AuctionHouse.MakeItemKey(2589),true)
      assert(s.smart_state.phase=='probe' and tr:SmartPostingAllowed(s) and s.price==175)
      tr:SmartPause(s,'fixture');assert(s.smart_state.pause_until==Game.now+300)
    """)


@pytest.mark.parametrize('price',[174,175])
@pytest.mark.parametrize('smart',[False,True])
def test_umo_restoration_buys_surplus_foreign_bait_and_never_posts_above_it(exchange,price,smart):
    lua=umo(exchange)
    lua.globals().target_price=price
    lua.globals().percent_mode=smart
    lua.execute("""
      s.smart=percent_mode;s.smart_ladder=percent_mode
      s.smart_state.base=175;s.smart_state.market_minimum=200
      Game.advance(2);assert(tr:UmoWindow(s).phase=='restore')
      fresh(target_price,6)
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==5)
      assert(not tr.action.lot.umo_token and not tr:UmoWindow(s))
      assert(tr.action.lot.limit==175 and tr.action.lot.cost==target_price*5)
      assert(not Game.post)
    """)


def test_umo_prepared_restore_is_cancelled_if_foreign_bait_arrives_before_worker_input(exchange):
    lua=umo(exchange)
    lua.execute("""
      Game.advance(2);fresh(200,20)
      assert(tr:StrategyAction() and tr.action.kind=='post' and tr.action.umo_restore)
      fresh(174,6)
      Game.click(function() assert(not tr:Execute()) end)
      assert(not Game.post and not Cennik.db.pending)
      assert(tr:StrategyAction() and tr.action.kind=='buy' and tr.action.lot.quantity==5)
    """)


def test_fixed_price_advanced_ui_save_and_export_keep_settings_and_ladder(exchange):
    lua=trading(exchange)
    lua.execute("""
      local ok,id=tr:SaveStrategy(def);assert(ok)
      tr:Show('trap',id);local p=tr.panel
      assert(not p.smart:GetChecked() and p.smartLabel:GetText()=='Цена от рынка, %')
      p.advancedButton.scripts.OnClick();assert(p.detailsOpen and p.groups.trap:IsShown())
      p.smartInputs.fast_count:SetText('7');p.smartInputs.pause_minutes:SetText('4')
      p.smartInputs.pause_factor:SetText('3');p.smartInputs.max_pause_minutes:SetText('12')
      p.ladder:SetChecked(true);p.umo:SetChecked(true)
      tr:CaptureCardDraft();assert(tr:CommitCardDraft(id))
      s=tr.db.strategies[id]
      assert(not s.smart and s.smart_options.fast_count==7 and s.smart_options.pause_minutes==4)
      assert(s.smart_options.pause_factor==3 and s.smart_options.max_pause_minutes==12 and s.smart_ladder and s.umo)
      local text=Cennik:SettingsExport();assert(Cennik:SettingsPreview(text));assert(Cennik:SettingsApply(text))
      s=tr.db.strategies[id];assert(not s.smart and not s.enabled and s.smart_ladder and s.umo)
      assert(s.smart_options.fast_count==7 and s.smart_options.pause_minutes==4)
    """)


def test_fixed_price_ladder_bridges_to_explicit_price_without_repricing(exchange):
    lua=trading(exchange)
    lua.execute("""
      def.price=500;def.smart=false;def.smart_ladder=true;local ok;ok,s=tr:AddStrategy(def);assert(ok)
      tr:Observe(2589,{{item_id=2589,item_key=C_AuctionHouse.MakeItemKey(2589),unit_price=1000,quantity=20,
        available_quantity=20,search_quantity=20,ownership_known=true,owned=false,owner_quantity=0,commodity=true}})
      assert(s.price==500 and s.smart_state.base==500)
      assert(tr:StrategyAction() and tr.action.kind=='post' and tr.action.price==950)
      Game.click(function() assert(tr:Execute()) end);assert(Game.post.price==950)
    """)
