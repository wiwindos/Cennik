
from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_trading_lua import trading


def test_portable_profile_round_trip_between_characters_preserves_limits_and_excludes_runtime(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      def.unlimited=true;assert(tr:SaveStrategy(def));tr.db.strategies.trade_1.bought=17
      tr.db.crawler.gap=19.5;tr.db.crawler.watch_seconds=42;tr.db.crawler.max_units=123
      tr.db.crawler.limits={['2589']={name='Runecloth',price=505,line=1}}
      tr.db.crawler.unresolved={unknown={name='Future item',price=77,line=2}}
      Cennik.db.auto_cycle={token='SECRET-TOKEN'};Cennik.db.device_id='SOURCE-DEVICE'
      tr.db.metrics.secret_test='HISTORY-EXCLUDED'
      local text,reason=Cennik:SettingsExport();assert(text,reason)
      assert(not text:find('SECRET%-TOKEN') and not text:find('SOURCE%-DEVICE') and not text:find('HISTORY%-EXCLUDED'))
      local preview,why=Cennik:SettingsPreview(text);assert(preview,why)
      assert(preview.crawler.gap==19.5 and preview.crawler.watch_seconds==42)
      Cennik.CharacterName=function() return 'OtherCharacter' end
      tr:Initialize();assert(next(tr.db.strategies)==nil)
      Cennik.db.sniper.rules={};Cennik.db.sniper.spent=88;Cennik.db.device_id='DEST-DEVICE'
      tr.db.metrics.secret_test='DEST-HISTORY'
      local ok,msg=Cennik:SettingsApply(text);assert(ok,msg)
      assert(tr.scope==tr:Scope() and not tr.db.enabled and not tr.db.crawler.monitoring and not tr.db.crawler.auto_buy)
      assert(tr.db.crawler.resolve_paused and tr.db.crawler.max_units==123)
      assert(tr.db.crawler.limits['2589'].price==505 and tr.db.crawler.unresolved['future item'].price==77)
      assert(tr.db.strategies.trade_1.unlimited and tr.db.strategies.trade_1.bought==0 and not tr.db.strategies.trade_1.enabled)
      assert(Cennik.db.device_id=='DEST-DEVICE' and Cennik.db.sniper.spent==88 and tr.db.metrics.secret_test=='DEST-HISTORY')
      assert(Cennik.db.settings_backup and Cennik:SettingsPreview(Cennik.db.settings_backup))
      local count=0;for _,r in pairs(Cennik.db.sniper.rules) do count=count+1;assert(not r.enabled and r.definition.market==Cennik.db.current_market) end
      assert(count==1)
      tr.db.strategies.trade_1.bought=9
      assert(Cennik:SettingsApply(text));assert(tr.db.strategies.trade_1.bought==9)
      count=0;for _ in pairs(tr.db.strategies) do count=count+1 end;assert(count==1)
      count=0;for _ in pairs(Cennik.db.sniper.rules) do count=count+1 end;assert(count==1)
    """)


def test_bad_or_busy_import_is_atomic_and_does_not_execute_code(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      assert(tr:SaveStrategy(def));local before=Cennik:SettingsExport()
      tr.db.enabled=true;tr.action={kind='buy',label='prepared'}
      local action=tr.action
      for _,text in ipairs({'return os.execute("bad")','CENNIK-SETTINGS-1:t1:s1:as99:x',before..'garbage',before:sub(1,-8),before:gsub('s3:gapd18:', 's3:gapd0:',1)}) do
        local ok=Cennik:SettingsApply(text);assert(not ok)
        assert(tr.action==action and tr.db.enabled and not Cennik.db.settings_backup)
      end
      Cennik.db.pending={stage='unknown',item_id=2589};local pending=Cennik.db.pending
      assert(not Cennik:SettingsApply(before));assert(Cennik.db.pending==pending and tr.action==action)
      Cennik.db.pending=nil;tr.search={};assert(not Cennik:SettingsApply(before));assert(tr.action==action)
    """)


def test_failed_sniper_validation_preserves_all_trading_settings(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      assert(tr:SaveStrategy(def));tr.db.crawler.gap=25
      local extra=Cennik:Clone(definition);extra.id='bags-other';extra.item_id=2770;extra.use_bags=true
      assert(Cennik.Sniper:Add(extra));local text=Cennik:SettingsExport()
      Cennik.db.sniper.rules['bags-other']=nil;tr.db.crawler.gap=18
      C_Item.GetItemCount=function() return -1 end
      local old=tr.db.strategies;local sniper=Cennik.db.sniper.rules
      local ok,reason=Cennik:SettingsApply(text);assert(not ok,reason)
      assert(tr.db.crawler.gap==18 and tr.db.strategies==old and Cennik.db.sniper.rules==sniper)
      assert(not Cennik.db.settings_backup)
    """)


def test_transfer_ui_buttons_and_invalidated_preview(exchange):
    lua = trading(exchange)
    lua.execute(r"""
      tr:Show('trap');assert(tr.panel.settingsTransfer)
      tr:ShowCrawler();assert(tr.crawlerPanel.settingsTransfer)
      tr:ShowSettingsTransfer();local p=tr.settingsTransfer
      Game.click(function() p.export.scripts.OnClick() end)
      assert(p.text:GetText():find('CENNIK%-SETTINGS%-1:'))
      Game.click(function() p.check.scripts.OnClick() end);assert(p.checked)
      p.text:SetText('bad');p.text.scripts.OnTextChanged();assert(not p.apply:IsEnabled())
      Game.click(function() p.apply.scripts.OnClick() end);assert(not Cennik.db.settings_backup)
      Game.click(function() p.export.scripts.OnClick();p.check.scripts.OnClick();p.apply.scripts.OnClick() end)
      assert(Cennik.db.settings_backup and not tr.db.enabled)
      Game.click(function() p.backup.scripts.OnClick() end)
      assert(Cennik:SettingsPreview(p.text:GetText()))
    """)
