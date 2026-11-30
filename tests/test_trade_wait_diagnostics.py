import json

from ahledger.util import atomic_json
from cennik.worker.agent import WorkerAgent
from cennik.worker.automation import Signal, character_key
from test_auction_cycle import ROUTE, TARGET, Window, cycle


def events(helper, reason):
    return [row for row in json.loads(helper.events_path.read_text('utf-8'))
            if row.get('event') == 'trade_wait' and row.get('reason') == reason]


def test_changed_foreign_character_save_does_not_block_acknowledged_live_route(tmp_path, monkeypatch):
    agent = WorkerAgent(tmp_path/'worker')
    source = tmp_path/'game/WTF/Account/one/SavedVariables/CennikAddon.lua'
    source.parent.mkdir(parents=True)
    source.write_text('current acknowledged save')
    other = tmp_path/'game/WTF/Account/two/SavedVariables/CennikAddon.lua'
    other.parent.mkdir(parents=True)
    other.write_text('changed foreign save')
    route = {**ROUTE, 'account': 'one', 'realm': 'FixtureRealm', 'character': 'Fixture'}
    agent.settings['game_root'] = str(tmp_path/'game')
    agent.manifest = {'clients': [route]}
    backend = Window()
    backend.value = Signal(8, 2, 1, character_key(route['realm'], route['character']), 5130)
    agent.cycle.backend = backend
    agent.cycle.settings.update(enabled=True, any_character=True, target=dict(TARGET), token='123456abcdef')
    stamp = [source.stat().st_size, source.stat().st_mtime_ns]
    atomic_json(agent.root/('state-'+route['id']+'.json'), {'stamp': stamp})
    pending = agent.root/'requests'/(route['id']+'.json')
    atomic_json(pending, {'saved': None})
    agent.active_sources = {str(source), str(other)}
    agent.seen[str(source)] = tuple(stamp)
    agent.seen[str(other)] = (1, 1)
    received = []
    monkeypatch.setattr(agent.cycle, 'tick', lambda **kwargs: received.append(kwargs))
    agent.cycle_tick()
    assert received[-1]['delivered'] and received[-1]['delivery_reason'] is None
    atomic_json(pending, {'saved': {}})
    agent.cycle_tick()
    assert not received[-1]['delivered']
    assert received[-1]['delivery_reason'] == 'current_saved_payload_pending'
    atomic_json(pending, {'saved': None})
    source.write_text('new current save awaiting acknowledgement')
    agent.cycle_tick()
    assert not received[-1]['delivered']
    assert received[-1]['delivery_reason'] == 'current_save_unacknowledged'
    agent.worker_error = 'connection unavailable'
    agent.worker_error_code = 'SERVER_UNREACHABLE'
    agent.cycle_tick()
    assert not received[-1]['delivered'] and received[-1]['delivery_reason'] == 'connection_error'


def test_delivery_gate_records_request_and_reason_once_then_sends_once_when_ready(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings['auto_trade'] = True

    def tick(pulse, delivered=False):
        clock[0] += .1
        window.value = Signal(8, pulse, 7, 123, 5130)
        helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=delivered,
                    delivery_reason=None if delivered else 'current_saved_payload_pending')

    tick(1)
    tick(2)
    tick(3)
    assert not window.sent
    waiting = events(helper, 'delivery_pending')
    assert len(waiting) == 1 and waiting[0]['request'] == 5130
    assert waiting[0]['delivery_reason'] == 'current_saved_payload_pending'
    tick(4, True)
    tick(5, True)
    assert window.sent == ['F7']
    assert helper.state['trade_sent'][-1] == 5130


def test_second_capture_mismatch_is_logged_and_never_creates_input_ticket(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings['auto_trade'] = True
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True,
                observed_signal=Signal(8, 1, 7, 123, 5130))
    clock[0] += 1
    window.value = Signal(8, 2, 7, 123, 5131)
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True,
                observed_signal=Signal(8, 2, 7, 123, 5130))
    assert not window.sent and 'trade_sent' not in helper.state
    waiting = events(helper, 'signal_recheck_failed')
    assert waiting[-1]['request'] == 5130
    assert waiting[-1]['verification_reason'] == 'identity_or_request_changed'


def test_unavailable_window_is_logged_for_observed_trade_without_input(tmp_path):
    helper, window, _, _ = cycle(tmp_path)
    helper.settings['auto_trade'] = True
    window.background = False
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True,
                observed_signal=Signal(8, 2, 7, 123, 5130))
    assert not window.sent and events(helper, 'window_unavailable')[-1]['request'] == 5130
