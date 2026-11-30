import pytest
from PIL import Image, ImageDraw
from test_auction_cycle import ROUTE, TARGET, Window, cycle

from cennik.worker.automation import (
    END,
    MAGIC,
    TRADING_COLOR,
    AuctionCycle,
    InputNotSentError,
    Signal,
    decode_signal,
)


def trade_tick(helper, window, clock, nonce=1, *, heartbeat=None):
    clock[0] += 1
    window.value = Signal(8, int(clock[0]) % 16 if heartbeat is None else heartbeat, 1, 123, nonce)
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True)


def test_trading_input_is_one_shot_and_survives_worker_restart(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key="F7")
    trade_tick(helper, window, clock)
    trade_tick(helper, window, clock)
    trade_tick(helper, window, clock)
    assert window.sent == ["F7"]
    resumed = AuctionCycle(tmp_path, window, lambda: clock[0])
    resumed.settings.update(auto_trade=True, trade_key="F7")
    trade_tick(resumed, window, clock)
    trade_tick(resumed, window, clock)
    assert window.sent == ["F7"]
    resumed.reset()
    trade_tick(resumed, window, clock, 2)
    trade_tick(resumed, window, clock, 2)
    assert window.sent == ["F7", "F7"]


def test_trade_input_off_stale_and_changed_signal_send_nothing(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    trade_tick(helper, window, clock)
    trade_tick(helper, window, clock)
    assert window.sent == []
    helper.settings.update(auto_trade=True, trade_key="F7")
    clock[0] += 8
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True)
    assert window.sent == []
    original = helper.confirmed_signal
    helper.confirmed_signal = lambda *_: False
    trade_tick(helper, window, clock, 2)
    assert window.sent == []
    helper.confirmed_signal = original
    trade_tick(helper, window, clock, 2)
    assert window.sent == ["F7"]


def test_trading_signal_requires_complete_identity_and_request_checksum():
    token = "123456abcdef"
    def digits(value):
        values = [int(x, 16) for x in f"{value:08x}"]
        values.append(sum(values) % 16)
        return [tuple(16+14*x for x in values[i:i+3]) for i in (0, 3, 6)]
    state = (224, 44, 30)
    colors = [MAGIC, (0x12, 0x34, 0x56), (0xab, 0xcd, 0xef), state,
              tuple(255-v for v in state), END, TRADING_COLOR, *digits(123), *digits(456)]
    image = Image.new("RGB", (320, 90), "black")
    draw = ImageDraw.Draw(image)
    for i, color in enumerate(colors):
        draw.rectangle((12+i*10, 12, 21+i*10, 21), fill=color)
    assert decode_signal(image, token)[0] == Signal(8, 2, 1, 123, 456)
    draw.rectangle((132, 12, 141, 21), fill="black")
    assert decode_signal(image, token) is None


def test_trade_key_cannot_collide_with_reload_or_interaction(tmp_path):
    import pytest
    helper = AuctionCycle(tmp_path, Window())
    with pytest.raises(ValueError, match="третью"):
        helper.configure(target=TARGET, route=ROUTE, game_root="game", enabled=True,
                         auto_trade=True, trade_key="F8")


def test_system_input_uses_correct_windows_input_layout_without_sending_real_keys():
    import ctypes
    from types import SimpleNamespace

    from cennik.worker.automation import CycleWindows

    class Function:
        def __init__(self):
            self.calls = []

        def __call__(self, count, pointer, size):
            self.calls.append((count, pointer._obj.payload.keyboard.flags, size))
            return 1

    class User:
        SendInput = Function()

    backend = object.__new__(CycleWindows)
    win_types = SimpleNamespace(LONG=ctypes.c_int32, DWORD=ctypes.c_uint32,
                                WORD=ctypes.c_uint16, UINT=ctypes.c_uint32)
    backend.c, backend.w, backend.user = ctypes, win_types, User()
    backend.input_mode = "foreground"
    backend.ready = lambda _: True
    backend.press(TARGET, "F7")
    expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert backend.user.SendInput.calls == [(1, 0, expected_size), (1, 2, expected_size)]


def test_addressed_ready_signal_waits_for_delivery_then_connects_without_reload(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True,trade_key='F7',any_character=True)
    route={**ROUTE,'character':'Fixture','realm':'Realm'}
    def tick(boot,nonce,stamp,delivered):
        clock[0]+=1
        window.value=Signal(9,int(clock[0])%16,boot,123,nonce)
        helper.tick(paused=False,route=route,stamp=stamp,delivered=delivered)
    tick(1,1,(10,1),False)
    tick(1,1,(10,1),False)
    assert not window.sent and helper.state['sync_remaining']==2
    tick(1,1,(10,1),True)
    assert window.sent==['F7'] and helper.state['sync_remaining']==0
    assert helper.state['phase']=='watch'
    tick(1,1,(10,1),True)
    assert window.sent==['F7']


def test_worker_keeps_explicit_permission_and_reports_exact_wait_reason(tmp_path):
    helper, window, clock, _=cycle(tmp_path)
    clock[0]=1
    window.value=Signal(9,1,1,123,1)
    helper.tick(paused=False,route=ROUTE,stamp=(1,1),delivered=True)
    clock[0]=2
    window.value=Signal(9,2,1,123,1)
    helper.tick(paused=False,route=ROUTE,stamp=(1,1),delivered=True)
    assert not window.sent and not helper.settings.get('auto_trade')
    window.value=Signal(1,3,1,123,6)
    clock[0]=3
    helper.tick(paused=False,route=ROUTE,stamp=(1,1),delivered=True)
    assert helper.message=='Ждём ответ сервера на полный скан'


def test_auto_input_accepts_foreground_and_background_without_focus_change():
    from cennik.worker.automation import CycleWindows
    class User:
        foreground=TARGET['hwnd']
        def GetForegroundWindow(self): return self.foreground
        def GetAsyncKeyState(self,key): return 0
    backend=object.__new__(CycleWindows)
    backend.user=User()
    backend.input_mode='auto'
    backend.identity=lambda _:TARGET
    assert backend.ready(TARGET)
    backend.user.foreground=999
    assert backend.ready(TARGET)


def test_reconnecting_same_window_keeps_live_trade_and_registration(tmp_path):
    helper,window,clock,_=cycle(tmp_path)
    parameters=dict(target=TARGET,route=ROUTE,game_root='game',enabled=True,auto_trade=True)
    helper.configure(**parameters)
    trade_tick(helper,window,clock)
    trade_tick(helper,window,clock)
    state=dict(helper.state)
    revision=helper.settings['start_revision']
    token=helper.settings['token']
    helper.configure(**parameters)
    assert helper.state==state and helper.settings['start_revision']==revision and helper.settings['token']==token
    trade_tick(helper,window,clock)
    assert window.sent==['F7'],'reconnect must not repeat the last trading input'


def test_changing_trade_key_requires_fresh_addon_marker(tmp_path):
    helper,window,clock,_=cycle(tmp_path)
    parameters=dict(target=TARGET,route=ROUTE,game_root='game',enabled=True,auto_trade=True,any_character=True)
    helper.configure(**parameters)
    old_token=helper.settings['token']
    helper.configure(**parameters,trade_key='F6')
    assert helper.settings['token']!=old_token
    assert helper.settings['trade_key']=='F6'


def test_reopen_failure_recovers_after_restart_without_repeating_trade_ticket(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key='F7')
    ticket = [helper.settings['token'], 123, 34]
    helper.state.update(trade_sent=ticket, trade_sent_at=0)
    helper.block('AUCTION_REOPEN_FAILED', 'NPC did not open')
    resumed = AuctionCycle(tmp_path, window, lambda: clock[0])
    resumed.settings.update(auto_trade=True, trade_key='F7')

    def tick(request, delivered=True):
        clock[0] += 1
        window.value = Signal(9, int(clock[0]) % 16, 3, 123, request)
        resumed.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=delivered)

    tick(42)
    assert resumed.state['phase'] == 'blocked' and not window.sent
    tick(42, delivered=False)
    assert resumed.state['phase'] == 'watch' and not window.sent
    assert resumed.state['trade_sent'] == ticket
    assert not resumed.error_code and 'error_code' not in resumed.state
    tick(42)
    assert window.sent == ['F7']
    tick(42)
    assert window.sent == ['F7']


@pytest.mark.parametrize('code', [0, 1, 4, 5, 6, 7])
def test_reopen_failure_waits_for_proven_open_auction(tmp_path, code):
    helper, window, clock, _ = cycle(tmp_path)
    helper.block('AUCTION_REOPEN_FAILED', 'NPC did not open')
    for heartbeat in (1, 2):
        clock[0] += 1
        window.value = Signal(code, heartbeat, 3, 123, 42)
        helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True)
    assert helper.state['phase'] == 'blocked' and not window.sent


def test_reopen_failure_requires_live_and_reconfirmed_signal(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.block('AUCTION_REOPEN_FAILED', 'NPC did not open')
    window.value = Signal(9, 1, 3, 123, 42)
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True)
    clock[0] += 10
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True)
    assert helper.state['phase'] == 'blocked'
    helper.confirmed_signal = lambda *_: False
    window.value = Signal(9, 2, 3, 123, 42)
    helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True)
    assert helper.state['phase'] == 'blocked' and not window.sent


def test_corrected_target_retries_opening_without_resetting_trade_ticket(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    ticket=['token',123,40]
    helper.state['trade_sent']=ticket
    helper.block('AUCTION_REOPEN_FAILED','NPC did not open')
    def observe(code,reason,seconds=1):
        clock[0]+=seconds
        window.value=Signal(code,int(clock[0])%16,3,123,reason)
        helper.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    observe(5,13)
    observe(5,13)
    assert helper.state['phase']=='blocked' and not window.sent
    observe(4,0)
    assert helper.state['phase']=='reopen' and not helper.error_code and not window.sent
    assert helper.state['trade_sent']==ticket
    observe(4,0,6)
    assert window.sent==['F9'] and helper.state['attempts']==1


@pytest.mark.parametrize('error', ['CYCLE_INPUT_FAILED', 'RELOAD_TIMEOUT'])
def test_open_auction_does_not_clear_other_blocks(tmp_path, error):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key='F7')
    helper.block(error, 'Needs inspection')
    for heartbeat in (1, 2):
        clock[0] += 1
        window.value = Signal(9, heartbeat, 3, 123, 42)
        helper.tick(paused=False, route=ROUTE, stamp=(10, 1), delivered=True)
    assert helper.state['phase'] == 'blocked' and helper.error_code == error
    assert not window.sent


def test_preinput_focus_race_waits_then_retries_without_losing_previous_ticket(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key='F7')
    previous = [helper.settings['token'], 123, 12]
    helper.state.update(trade_sent=previous, trade_sent_at=0)
    original = window.press

    def changed_focus(*_):
        raise InputNotSentError('Focus changed before input')

    window.press = changed_focus
    trade_tick(helper, window, clock, 13)
    trade_tick(helper, window, clock, 13)
    assert helper.state['phase'] == 'watch' and helper.state['trade_sent'] == previous
    assert not window.sent and not helper.error_code
    window.press = original
    trade_tick(helper, window, clock, 13)
    trade_tick(helper, window, clock, 13)
    assert window.sent == ['F7']


def test_legacy_preinput_focus_block_recovers_but_ambiguous_input_does_not(tmp_path):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key='F7')
    helper.block('CYCLE_INPUT_FAILED', 'Автоцикл остановлен: Для системного ввода выбранное окно WoW должно быть активным')
    trade_tick(helper, window, clock, 15)
    trade_tick(helper, window, clock, 15)
    assert helper.state['phase'] == 'watch' and window.sent == ['F7']
    helper.block('CYCLE_INPUT_FAILED', 'Windows rejected a key release: outcome unknown')
    trade_tick(helper, window, clock, 16)
    assert helper.state['phase'] == 'blocked' and window.sent == ['F7']


@pytest.mark.parametrize('mode', ['foreground', 'background'])
def test_focus_race_is_classified_before_any_windows_input(mode):
    from cennik.worker.automation import CycleWindows

    backend = object.__new__(CycleWindows)
    backend.input_mode = mode
    backend.ready = lambda _: False
    with pytest.raises(InputNotSentError):
        backend.press(TARGET, 'F7')


@pytest.mark.parametrize('role', ['auctioneer', 'observer', 'crafter'])
@pytest.mark.parametrize('pending_reason', ['current_save_unacknowledged', 'current_saved_payload_pending'])
def test_live_local_ready_and_trades_do_not_wait_for_background_save_upload(tmp_path, pending_reason, role):
    helper, window, clock, _ = cycle(tmp_path)
    helper.settings.update(auto_trade=True, trade_key='F7', any_character=True)
    registered = {**ROUTE, 'role': role}
    def tick(code, nonce, boot=3, route=registered, reason=pending_reason):
        clock[0]+=1
        window.value=Signal(code,int(clock[0])%16,boot,123,nonce)
        helper.tick(paused=False,route=route,stamp=(10000000,1),delivered=False,delivery_reason=reason)
    tick(8,40)
    tick(8,40)
    assert not window.sent,'a financial action must not establish the local connection'
    tick(9,41)
    assert window.sent==['F7'] and helper.state['sync_remaining']==0
    tick(8,42)
    assert window.sent==['F7','F7']
    tick(8,42)
    assert window.sent==['F7','F7'],'an upload pending must never repeat a financial ticket'
    assert 'sync_pending' in helper.events_path.read_text('utf-8')


@pytest.mark.parametrize('reason', ['worker_rejected','processing_error','pairing_pending','route_not_found','current_save_missing','connection_error'])
def test_local_ready_keeps_hard_errors_and_unknown_registration_blocked(tmp_path, reason):
    helper, window, clock, _=cycle(tmp_path)
    helper.settings.update(auto_trade=True,trade_key='F7',any_character=True)
    for heartbeat in (1,2):
        clock[0]+=1
        window.value=Signal(9,heartbeat,3,123,41)
        helper.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=False,delivery_reason=reason)
    assert not window.sent and helper.state.get('sync_remaining')==2


def test_pending_upload_connection_is_bound_to_route_character_boot_and_live_signal(tmp_path):
    helper, window, clock, _=cycle(tmp_path)
    helper.settings.update(auto_trade=True,trade_key='F7',any_character=True)
    def tick(code,nonce,boot=3,character=123,route=ROUTE):
        clock[0]+=1
        window.value=Signal(code,int(clock[0])%16,boot,character,nonce)
        helper.tick(paused=False,route=route,stamp=(10,1),delivered=False,delivery_reason='current_save_unacknowledged')
    tick(9,1)
    tick(9,1)
    assert window.sent==['F7']
    helper.confirmed_signal=lambda *_:False
    tick(8,2)
    assert window.sent==['F7']
    helper.confirmed_signal=lambda *_:True
    tick(8,2,boot=4)
    assert window.sent==['F7']
    tick(8,2,route={**ROUTE,'id':'b'*32})
    assert window.sent==['F7']
    tick(8,2,character=124)
    assert window.sent==['F7']
    tick(9,3,character=124)
    assert window.sent==['F7','F7']
    tick(8,4,character=124)
    assert window.sent==['F7','F7','F7']


@pytest.mark.parametrize('role', ['observer','crafter'])
def test_classic_selected_auctioneer_mode_never_accepts_another_role(tmp_path, role):
    helper,window,clock,_=cycle(tmp_path)
    helper.settings.update(auto_trade=True,trade_key='F7',any_character=False,client_id=ROUTE['id'])
    for heartbeat in (1,2):
        clock[0]+=1
        window.value=Signal(9,heartbeat,3,123,41)
        helper.tick(paused=False,route={**ROUTE,'role':role},stamp=(10,1),delivered=False,
                    delivery_reason='current_save_unacknowledged')
    assert not window.sent
