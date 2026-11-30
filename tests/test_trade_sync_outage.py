import pytest

from ahledger.util import atomic_json
from cennik.worker.agent import WorkerAgent
from cennik.worker.automation import AuctionCycle, Signal
from test_auction_cycle import ROUTE, TARGET, Window, cycle
from test_trading_worker import trade_tick


def outage_tick(helper, window, clock, nonce, *, route=ROUTE, boot=1, character=123,
                reason='connection_error', paused=False):
    clock[0] += 1
    window.value = Signal(8, int(clock[0]) % 16, boot, character, nonce)
    helper.tick(paused=paused, route=route, stamp=(20, 2), delivered=False,
                delivery_reason=reason)


def connected(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key='F7')
    trade_tick(helper, window, clock)
    trade_tick(helper, window, clock)
    assert window.sent == ['F7']
    return helper, window, clock


def test_connected_trade_continues_during_outage_with_new_save_without_repeating_input(tmp_path):
    helper, window, clock = connected(tmp_path)
    outage_tick(helper, window, clock, 2)
    outage_tick(helper, window, clock, 2)
    outage_tick(helper, window, clock, 3)
    assert window.sent == ['F7', 'F7', 'F7']
    assert helper.state['trade_sent'][-1] == 3


def test_outage_does_not_establish_a_new_connection(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key='F7', any_character=True)
    for nonce in (1, 1, 2):
        outage_tick(helper, window, clock, nonce)
    assert not window.sent and helper.state['sync_remaining'] == 2
    assert not helper.state.get('trade_connection')
    assert 'delivery_pending' in helper.trade_wait_key


@pytest.mark.parametrize('change', ['token', 'character', 'boot', 'route', 'missing_route'])
def test_outage_permission_is_bound_to_the_established_identity(tmp_path, change):
    helper, window, clock = connected(tmp_path)
    kwargs = {}
    if change == 'token':
        helper.settings['token'] = 'new-token'
    elif change == 'character':
        kwargs['character'] = 456
    elif change == 'boot':
        kwargs['boot'] = 2
    elif change == 'route':
        kwargs['route'] = {**ROUTE, 'id': 'b' * 32}
    else:
        kwargs['route'] = None
    outage_tick(helper, window, clock, 2, **kwargs)
    assert window.sent == ['F7']


@pytest.mark.parametrize('reason', ['processing_error', 'pairing_pending',
                                    'current_save_unacknowledged', 'current_saved_payload_pending'])
def test_other_delivery_failures_still_block_input(tmp_path, reason):
    helper, window, clock = connected(tmp_path)
    outage_tick(helper, window, clock, 2, reason=reason)
    assert window.sent == ['F7']


def test_restart_preserves_connection_and_one_shot_ticket_during_outage(tmp_path):
    helper, window, clock = connected(tmp_path)
    # Persist the same settings a real configured Worker will reload.
    atomic_json(helper.path, helper.settings)
    resumed = AuctionCycle(tmp_path, window, lambda: clock[0])
    outage_tick(resumed, window, clock, 1)
    outage_tick(resumed, window, clock, 1)
    assert window.sent == ['F7']
    outage_tick(resumed, window, clock, 2)
    assert window.sent == ['F7', 'F7']


def test_outage_does_not_skip_live_signal_recheck_or_explicit_pause(tmp_path):
    helper, window, clock = connected(tmp_path)
    outage_tick(helper, window, clock, 2, paused=True)
    helper.confirmed_signal = lambda *_: False
    outage_tick(helper, window, clock, 2)
    assert window.sent == ['F7']


@pytest.mark.parametrize('error_code,status', [('SERVER_UNREACHABLE', None), ('PRIVATE_HTTP_ERROR', 503)])
def test_agent_keeps_acknowledged_connection_trading_while_new_snapshot_queues(tmp_path, error_code, status):
    agent = WorkerAgent(tmp_path / 'worker')
    source = tmp_path / 'game/WTF/Account/one/SavedVariables/CennikAddon.lua'
    source.parent.mkdir(parents=True)
    source.write_text('acknowledged save')
    stamp = [source.stat().st_size, source.stat().st_mtime_ns]
    route = {**ROUTE, 'account': 'one', 'realm': 'Realm', 'character': 'Fixture'}
    agent.settings.update(game_root=str(tmp_path / 'game'), paused=False)
    agent.manifest = {'clients': [route]}
    window, clock = Window(), [0]
    agent.cycle.backend = window
    agent.cycle.clock = lambda: clock[0]
    agent.cycle.configure(target=TARGET, route=route, game_root='game', enabled=True, auto_trade=True)
    atomic_json(agent.root / ('state-' + route['id'] + '.json'), {'stamp': stamp})
    agent.worker_error = 'Connection temporarily unavailable'
    agent.worker_error_code = error_code
    agent.error_details = {'http_status': status}

    def tick(nonce):
        clock[0] += 1
        window.value = Signal(8, int(clock[0]) % 16, 1, 123, nonce)
        agent.cycle_tick()

    tick(1); tick(1)
    assert window.sent == ['F7']
    source.write_text('new save waiting for synchronization')
    request = agent.root / 'requests' / (route['id'] + '.json')
    payload = {'saved': {'events': [{'kind': 'fixture'}]}}
    atomic_json(request, payload)
    tick(2)
    assert window.sent == ['F7', 'F7']
    import json
    assert json.loads(request.read_text('utf-8')) == payload
    agent.errors = {'another': 'Parsing failed'}
    tick(3)
    assert window.sent == ['F7', 'F7']


@pytest.mark.parametrize('code,status', [('WORKER_KEY_REJECTED', 401), ('PRIVATE_DATA_INVALID', None),
                                       ('CHARACTER_DISCOVERY_INVALID', 422), ('PRIVATE_HTTP_ERROR', 400)])
def test_agent_does_not_treat_rejected_or_invalid_data_as_a_network_outage(tmp_path, monkeypatch, code, status):
    agent = WorkerAgent(tmp_path / 'worker')
    source = tmp_path / 'game/WTF/Account/one/SavedVariables/CennikAddon.lua'
    source.parent.mkdir(parents=True)
    source.write_text('acknowledged save')
    route = {**ROUTE, 'account': 'one'}
    agent.settings['game_root'] = str(tmp_path / 'game')
    agent.manifest = {'clients': [route]}
    agent.cycle.settings.update(client_id=route['id'])
    stamp = [source.stat().st_size, source.stat().st_mtime_ns]
    atomic_json(agent.root / ('state-' + route['id'] + '.json'), {'stamp': stamp})
    agent.worker_error, agent.worker_error_code = 'Rejected', code
    agent.error_details = {'http_status': status}
    received = []
    monkeypatch.setattr(agent.cycle, 'tick', lambda **kwargs: received.append(kwargs))
    agent.cycle_tick()
    assert not received[-1]['delivered'] and received[-1]['delivery_reason'] == 'worker_rejected'
