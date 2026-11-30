import csv
import io
import json
import time
from pathlib import Path

import pytest
from lupa.lua51 import LuaRuntime

from cennik.addon.lua_data import lua_literal
from cennik.worker.agent import WorkerAgent, scoped_saved
from cennik.worker.ah_diagnostics import AuctionDiagnostics, minute_csv

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def lua():
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute((ROOT / 'tests/lua/wow_mock.lua').read_text('utf-8'))
    lua.execute('''ns={db={current_market='forever.pvp.alliance.eu'},VERSION='test'}
      function ns:Now() return math.floor(Game.now) end
      function ns:RealmName() return 'FixtureRealm' end
      function ns:CharacterName() return 'FixturePlayer' end
      function module(source) assert(loadstring(source))('CennikAddon',ns) end''')
    lua.globals().module((ROOT / 'CennikAddon/Compatibility/Auctionator.lua').read_text('utf-8'))
    lua.execute('d=ns.AHDiagnostics;d:Initialize();p=d.profile')
    return lua


def test_passive_capture_measures_matched_response_and_separates_sources(lua):
    lua.execute('''ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(2589),{},true)
      Game.advance(.35);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      C_AuctionHouse.SendSearchQuery(C_AuctionHouse.MakeItemKey(123),{},true)
      Game.advance(.1);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',123)
      b=p.minutes[#p.minutes]''')
    assert lua.eval('#Game.calls') == 2
    assert lua.eval('b.calls') == 2
    assert lua.eval('b.by_source.cennik') == 1
    assert lua.eval('b.by_source.external') == 1
    assert lua.eval('b.responses') == 2
    assert lua.eval('b.latency_sum_ms') == 450
    assert lua.eval('p.requests[1].elapsed_ms') == 350
    assert lua.eval('p.requests[2].outcome') == 'response'
    assert lua.eval('d.error') is None


def test_wrong_item_and_overlapping_queries_do_not_fabricate_latency(lua):
    lua.execute('''for i=1,2 do ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(2589),{},true) end
      Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',123)
      assert(#d.pending==2)
      Game.advance(.1);Game.event('COMMODITY_SEARCH_RESULTS_UPDATED',2589)
      b=p.minutes[#p.minutes]''')
    assert lua.eval('b.unmatched_results') == 1
    assert lua.eval('b.ambiguous_results') == 1
    assert lua.eval('b.latency_count') is None
    assert lua.eval('p.requests[1].outcome') == 'ambiguous'
    assert lua.eval('#d.pending') == 0


def test_readiness_wait_and_transport_events_are_independent_of_call_counts(lua):
    lua.execute('''Game.throttled=true;Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_SENT')
      Game.advance(2);Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_QUEUED')
      Game.event('AUCTION_HOUSE_THROTTLED_MESSAGE_DROPPED')
      Game.throttled=false;Game.event('AUCTION_HOUSE_THROTTLED_SYSTEM_READY')
      b=p.minutes[#p.minutes]''')
    assert lua.eval('b.busy_ms') == 2000
    assert lua.eval('b.open_ms') == 2000
    assert lua.eval('b.sent') == lua.eval('b.queued') == lua.eval('b.dropped') == 1
    assert lua.eval('b.calls') is None
    assert lua.eval('#Game.calls') == 0


def test_failure_response_and_quote_are_correlated_without_extra_calls(lua):
    lua.execute('''Game.click(function() ns.Adapter:Call('StartCommoditiesPurchase',2589,10) end)
      Game.advance(.2);Game.event('COMMODITY_PRICE_UNAVAILABLE')
      b=p.minutes[#p.minutes]''')
    assert lua.eval('b.failed_responses') == 1
    assert lua.eval('b.responses') == 1
    assert lua.eval('p.requests[1].elapsed_ms') == 200
    assert lua.eval('#Game.calls') == 1


def test_timeout_api_failure_and_logout_leave_diagnostics_without_retries(lua):
    lua.execute('''ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(2589),{},true)
      Game.advance(31);d:Sample()
      assert(p.requests[1].outcome=='timeout')
      ns.Adapter:Call('PlaceBid',123,10)
      assert(p.requests[2].outcome=='api_error')
      ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(123),{},true)
      Game.event('PLAYER_LOGOUT')''')
    assert lua.eval('#Game.calls') == 2  # Protected bid failed; no telemetry retry.
    assert lua.eval('p.requests[3].outcome') == 'interrupted_logout'
    assert lua.eval('#d.pending') == 0


def test_reinitialization_is_idempotent_and_new_session_preserves_history(lua):
    lua.execute('''d:Initialize();d:Initialize()
      ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(2589),{},true)
      assert(#p.requests==1)
      local saved=ns.db.ah_diagnostics
      saved.profiles[d.scope].requests[1].outcome='pending'
      d.profile=nil;d.root=nil;d.pending={};d:Initialize()''')
    assert lua.eval('#p.requests') == 1
    assert lua.eval('p.requests[1].outcome') == 'interrupted_reload'
    assert lua.eval('p.minutes[1].calls') == 1


def test_minute_boundary_retention_and_tracking_overflow_are_bounded(lua):
    lua.execute('''Game.now=math.floor(Game.now/60)*60+59;d.lastAt=nil;d:Sample()
      Game.advance(2);d:Sample()
      assert(#p.minutes>=2)
      for i=1,1010 do ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(i),{},true) end
      assert(#p.requests==1000 and #d.pending==64)
      for i=1,1450 do d:Bucket(p,Game.now+i*60) end''')
    assert lua.eval('#p.minutes') == 1440
    assert lua.eval('#Game.calls') == 1010


def test_diagnostic_failure_does_not_block_an_auction_call(lua):
    lua.execute('''d.Request=function() error('diagnostic fixture error') end
      assert(ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(2589),{},true))''')
    assert lua.eval('#Game.calls') == 1
    assert 'diagnostic fixture error' in lua.eval('ns.db.ah_diagnostics.error')


def test_source_detection_failure_cannot_block_trading(lua):
    lua.execute('''d.Source=function() error('source fixture error') end
      assert(ns.Adapter:Call('SendSearchQuery',C_AuctionHouse.MakeItemKey(2589),{},true))''')
    assert lua.eval('#Game.calls') == 1
    assert 'source fixture error' in lua.eval('ns.db.ah_diagnostics.error')


def payload(minute, calls=2, outcome='pending'):
    return {'format_version': 1, 'profiles': {'fixture': {
        'realm': 'Realm', 'character': 'Player', 'market': 'forever.pvp.alliance.eu',
        'minutes': [{'minute': minute, 'calls': calls, 'latency_count': 2, 'latency_sum_ms': 600,
                     'latency_max_ms': 400, 'latency_histogram': {'250': 1, '500': 1}, 'by_api': {'SendSearchQuery': calls}}],
        'requests': [{'id': 1, 'session': 'session-1', 'at': minute, 'api': 'SendSearchQuery',
                      'source': 'trap', 'outcome': outcome, 'secret': 'must not be exported'}],
        'secret': 'must not be exported'}}}


def test_archive_upserts_cumulative_minutes_and_response_updates_across_restart(tmp_path):
    minute = int(time.time()) // 60 * 60
    archive = AuctionDiagnostics(tmp_path)
    archive.capture('../unsafe/account', payload(minute), (10, 1))
    archive = AuctionDiagnostics(tmp_path)
    archive.capture('../unsafe/account', payload(minute, 5, 'response'), (20, 2))
    path, = (tmp_path / 'auction-requests').glob('*.json')
    data = json.loads(path.read_text('utf-8'))
    assert len(data['minutes']) == len(data['requests']) == 1
    assert data['minutes'][0]['calls'] == 5 and data['requests'][0]['outcome'] == 'response'
    assert 'must not be exported' not in path.read_text('utf-8')
    assert len(path.stem) == 24 and path.parent == tmp_path / 'auction-requests'
    csv_rows = list(csv.DictReader(io.StringIO(path.with_suffix('.csv').read_text('utf-8-sig'))))
    assert csv_rows[0]['mean_response_ms'] == '300.0'
    assert csv_rows[0]['p95_response_ms_upper_bound'] == '500'
    assert not archive.error


def test_archive_retains_older_minutes_and_ignores_stale_saves(tmp_path):
    minute = int(time.time()) // 60 * 60
    archive = AuctionDiagnostics(tmp_path)
    archive.capture('account', payload(minute-60), (10, 2))
    archive.capture('account', payload(minute, 3), (11, 3))
    archive.capture('account', payload(minute, 99), (10, 1))
    path, = archive.root.glob('*.json')
    minutes = json.loads(path.read_text('utf-8'))['minutes']
    assert [row['calls'] for row in minutes] == [2, 3]
    assert len(json.loads(path.read_text('utf-8'))['requests']) == 1


def test_archive_trims_expired_records_and_tolerates_empty_lua_tables(tmp_path):
    minute = int(time.time()) // 60 * 60
    archive = AuctionDiagnostics(tmp_path)
    archive.capture('account', payload(minute-15*86400), (10, 1))
    path, = archive.root.glob('*.json')
    assert json.loads(path.read_text('utf-8'))['minutes'] == []
    archive.capture('account', {'format_version': 1, 'profiles': {'empty': {'minutes': {}, 'requests': {}}}}, (12, 2))
    assert not archive.error
    assert list(csv.reader(io.StringIO(minute_csv([]).decode('utf-8-sig'))))


def test_worker_extracts_locally_and_never_uploads_diagnostics(tmp_path):
    agent = WorkerAgent(tmp_path / 'worker')
    source = tmp_path / 'game/WTF/Account/one/SavedVariables/CennikAddon.lua'
    source.parent.mkdir(parents=True)
    source.write_text('CennikAddonDB=' + lua_literal({'ah_diagnostics': payload(int(time.time())//60*60)}), 'utf-8')
    stat = source.stat()
    data = agent.read_snapshot(source, (stat.st_size, stat.st_mtime_ns))
    assert agent.ah_diagnostics.report()['profiles'] == 1
    cleaned, _ = scoped_saved(data, 'forever.pvp.alliance.eu', 'Realm', 'alliance')
    assert 'ah_diagnostics' not in cleaned


@pytest.mark.parametrize('error', [OSError, RuntimeError])
def test_archive_write_failure_is_reported_without_stopping_worker(tmp_path, monkeypatch, error):
    archive = AuctionDiagnostics(tmp_path)
    def fail(*args):
        raise error('diagnostic fixture')
    monkeypatch.setattr('cennik.worker.ah_diagnostics.atomic_json', fail)
    archive.capture('account', payload(int(time.time())//60*60), (10, 1))
    assert archive.error
