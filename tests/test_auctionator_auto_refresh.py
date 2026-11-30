from pathlib import Path

import pytest
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_purchase_followup import buying


def views(exchange):
    lua=buying(exchange)
    source=Path(__file__).resolve().parents[1]/'Auctionator/Source_ModernAH/Tabs/Buying/Commodity/Mixins/Main.lua'
    lua.execute(source.read_text('utf-8'))
    lua.execute('''
      queued={};notifications=0;renders=0
      Auctionator.Buying={Events={RefreshingCommodities='refreshing'}}
      Auctionator.Constants={CommodityResultsSorts={}}
      Auctionator.AH.Events={CommoditySearchResultsReady='commodity-ready'}
      Auctionator.EventBus.RegisterSource=function(self) return self end
      Auctionator.EventBus.UnregisterSource=function(self) return self end
      Auctionator.EventBus.Fire=function(self,source,event,...)
        if event=='commodity-ready' then
          readyNotifications=(readyNotifications or 0)+1
          Cennik.Adapter:ReceiveEvent(event,...)
        else notifications=notifications+1 end
        return self
      end
      Auctionator.AH.Queue={queue=queued}
      Auctionator.AH.SendSearchQueryByItemKey=function(key) queued[#queued+1]=key;return 'queued' end
      local native=C_AuctionHouse.SendSearchQuery
      C_AuctionHouse.SendSearchQuery=function(key,...)
        native(key,...)
        if not Cennik.Adapter.sending then tr:ManualAPI('SendSearchQuery',key) end
      end
      function flush()
        local key=table.remove(queued,1)
        if key then C_AuctionHouse.SendSearchQuery(key,{},false) end
      end
      C_AuctionHouse.GetCommoditySearchResultsQuantity=function(id)
        local n=0;for _,row in ipairs(Game.commodity[id] or {}) do n=n+row.quantity end;return n
      end
      view={itemKey=key,expectedItemID=2589,DataProvider={SetListing=function(_,rows) rendered=rows end},
        ProcessCommodityResults=function(_,id) return Game.commodity[id] end,
        UpdateView=function() renders=renders+1 end,
        Search=AuctionatorBuyCommodityFrameTemplateMixin.Search,
        OnEvent=AuctionatorBuyCommodityFrameTemplateMixin.OnEvent}
      AuctionatorBuyCommodityFrame=view
      provider={expectedItemKey=key,OnEvent=function(self,event)
        if event=='COMMODITY_PURCHASE_SUCCEEDED' then
          providerNotifications=(providerNotifications or 0)+1
          Auctionator.AH.SendSearchQueryByItemKey(self.expectedItemKey,{},true)
        end
      end}
      AuctionatorSellingFrame={CurrentPricesProvider=provider}
      Cennik.Adapter:InstallAutoRefreshHooks()
    ''')
    return lua


@pytest.mark.parametrize('order', ['before', 'after'])
def test_automatic_refresh_is_coalesced_in_either_event_order_and_ui_gets_fresh_results(exchange, order):
    lua=views(exchange)
    if order=='before':
        lua.execute("view:OnEvent('COMMODITY_PURCHASE_SUCCEEDED',2589);provider:OnEvent('COMMODITY_PURCHASE_SUCCEEDED',2589)")
    lua.execute("Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)")
    if order=='after':
        lua.execute("view:OnEvent('COMMODITY_PURCHASE_SUCCEEDED',2589);provider:OnEvent('COMMODITY_PURCHASE_SUCCEEDED',2589)")
    lua.execute('''
      assert(#queued==0 and not tr.manual and tr.manualUntil==0 and Cennik.Adapter.externalUntil==0)
      assert(notifications==1 and providerNotifications==1)
      local events=Cennik.AHDiagnostics.profile.auto_refreshes
      assert(#events==2 and events[1].attempt_id==firstAttempt and events[2].attempt_id==firstAttempt)
      Game.advance(0)
      assert(not Cennik.Adapter.autoPurchaseReceipt and #searches==1 and searches[1]==2589)
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      view:OnEvent('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(rendered[1].quantity==3 and renders==1 and view.maxQuantity==3)
      assert(tr.action and tr.action.strategy_id==strategy.id and tr.action.lot.quantity==2)
      Game.advance(0)
      assert(readyNotifications==1 and not Cennik.Adapter.coalescedViews[2589])
    ''')


def test_direct_user_refresh_still_queues_and_yields_even_in_the_same_batch(exchange):
    lua=views(exchange)
    lua.execute('''
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(Cennik.Adapter.autoPurchaseReceipt)
      assert(view:Search()==nil and #queued==1)
      flush()
      assert(tr.manual and tr.manual.item==2589 and not Cennik.Adapter.autoPurchaseReceipt)
      Game.advance(0)
      assert(#searches==1 and not tr.search and tr:ManualBusy())
    ''')


def test_existing_auctionator_ready_event_is_not_duplicated(exchange):
    lua=views(exchange)
    lua.execute('''
      view:OnEvent('COMMODITY_PURCHASE_SUCCEEDED',2589)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);Game.advance(0)
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=0}}
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      Auctionator.EventBus:Fire(view,'commodity-ready',2589)
      Game.advance(0)
      assert(readyNotifications==1)
    ''')


@pytest.mark.parametrize('case', ['goal_done', 'unknown', 'other_item', 'manual_busy'])
def test_unproven_or_unserviceable_refresh_keeps_original_behavior(exchange, case):
    lua=views(exchange)
    setup={
        'goal_done':'strategy.total=5',
        'unknown':"Cennik.db.pending.stage='unknown'",
        'other_item':'view.itemKey=C_AuctionHouse.MakeItemKey(2592)',
        'manual_busy':"tr.manualFinancial={kind='post'}",
    }[case]
    lua.execute(setup)
    lua.execute("view:OnEvent('COMMODITY_PURCHASE_SUCCEEDED',2589)")
    lua.execute("assert(#queued==1 and not Cennik.AHDiagnostics.profile.auto_refreshes)")


def test_purchase_receipt_expires_and_hooks_are_idempotent_and_restore_context_on_error(exchange):
    lua=views(exchange)
    lua.execute('''
      local handler=view.OnEvent;local wrapper=Auctionator.AH.SendSearchQueryByItemKey
      Cennik.Adapter:InstallAutoRefreshHooks()
      assert(view.OnEvent==handler and Auctionator.AH.SendSearchQueryByItemKey==wrapper)
      Game.event('COMMODITY_PURCHASE_SUCCEEDED',2589);Game.advance(0)
      view:OnEvent('COMMODITY_PURCHASE_SUCCEEDED',2589)
      assert(#queued==1,'a later event without purchase evidence must not be suppressed')
      queued[1]=nil
      Cennik.Adapter.autoPurchaseReceipt={auto_trade=true,commodity=true,stage='buying',item_id=2589,
        trade_strategy_id=strategy.id,attempt_id=firstAttempt}
      view.OnEvent=function() error('fixture handler error') end
      Cennik.Adapter:InstallAutoRefreshHooks()
      assert(not pcall(view.OnEvent,view,'COMMODITY_PURCHASE_SUCCEEDED',2589))
      assert(not Cennik.Adapter.autoRefreshContext)
      Auctionator.AH.SendSearchQueryByItemKey(key)
      assert(#queued==1,'error cleanup cannot change a later manual refresh')
    ''')


@pytest.mark.parametrize('order', ['before', 'after'])
def test_failed_automatic_purchase_refreshes_once_in_either_order_without_reusing_old_book(exchange, order):
    lua = views(exchange)
    lua.execute('''
      strategy.total=5 -- Failed purchase still needs the entire remaining goal.
      repeatConfirms=0
      C_AuctionHouse.ConfirmCommoditiesPurchase=function() repeatConfirms=repeatConfirms+1 end
    ''')
    if order == 'before':
        lua.execute("view:OnEvent('COMMODITY_PURCHASE_FAILED',2589)")
    lua.execute("Game.event('COMMODITY_PURCHASE_FAILED',2589)")
    if order == 'after':
        lua.execute("view:OnEvent('COMMODITY_PURCHASE_FAILED',2589)")
    lua.execute('''
      assert(#queued==0 and not tr.manual and not Cennik.db.pending and strategy.bought==0)
      assert(not tr.action and not tr.prices[2589] and repeatConfirms==0)
      Game.advance(0)
      assert(#searches==1 and searches[1]==2589 and tr.search and not tr.action)
      Game.commodity[2589]={{quantity=3,unitPrice=10,numOwnerItems=0}}
      Game.advance(.2);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      assert(tr.action and tr.action.kind=='buy' and tr.action.lot.quantity==2)
      assert(tr.action.strategy_id==strategy.id and strategy.bought==0 and repeatConfirms==0)
      Game.advance(0);assert(readyNotifications==1)
    ''')
