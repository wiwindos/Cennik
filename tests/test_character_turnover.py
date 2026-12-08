import pytest
from PIL import ImageDraw

from test_auction_cycle import cycle, ROUTE
from test_flow_worker import packet
from cennik.worker.automation import Signal, SWITCH_COLOR, decode_signal, AuctionCycle


def switch_packet(direction=13, target=987, delay=2):
    im = packet(key=1)
    d = ImageDraw.Draw(im)
    def cell(index, color):
        d.rectangle((12+index*10,12,21+index*10,21),fill=color)
    cell(6,SWITCH_COLOR);cell(13,(16+14*direction,201,67))
    digits=[int(v,16) for v in f'{target:08x}'];digits.append(sum(digits)%16)
    for i in range(3): cell(14+i,tuple(16+14*v for v in digits[i*3:i*3+3]))
    cell(17,(16+14*delay,187,83))
    return im


@pytest.mark.parametrize('direction,key',[(13,'DOWN'),(14,'UP')])
def test_switch_packet_validates_target_direction_and_delay(direction,key):
    assert decode_signal(switch_packet(direction),'123456abcdef')[0] == Signal(8,2,1,123,456,None,key,987,2)
    assert decode_signal(switch_packet(target=123),'123456abcdef') is None
    assert decode_signal(switch_packet(delay=0),'123456abcdef') is None
    im=switch_packet();ImageDraw.Draw(im).rectangle((152,12,161,21),fill='black')
    assert decode_signal(im,'123456abcdef') is None


def setup_switch(tmp_path):
    h,w,clock,_=cycle(tmp_path);h.settings.update(auto_trade=True,any_character=True,trade_key='F7',game_root=str(tmp_path/'game'))
    h.state.update(sync_remaining=0,character=123)
    ready=[False]
    save=tmp_path/'game/WTF/Account/fixture/SavedVariables/CennikAddon.lua'
    route={**ROUTE,'account':'fixture'}
    def tick(signal=None,seconds=2,paused=False):
        clock[0]+=seconds;w.value=signal
        if ready[0] and not save.exists():
            save.parent.mkdir(parents=True,exist_ok=True)
            save.write_text('CennikAddonDB={flow_turnover={active=true,token="'+h.settings['token']+'",departed_nonce=456,departed_character=123}}','utf-8')
        h.tick(paused=paused,route=route,stamp=(10,1),delivered=True)
    for pulse in (1,2): tick(Signal(8,pulse,1,123,456,None,'DOWN',987,2))
    return h,w,clock,tick,ready


def test_round_switch_waits_screen_delays_and_expected_character(tmp_path):
    h,w,clock,tick,ready=setup_switch(tmp_path)
    assert w.sent==['F7'] and h.state['character_switch']['stage']=='logout'
    for _ in range(3): tick()
    assert w.sent==['F7']
    ready[0]=True;tick();tick(seconds=2)
    assert w.sent==['F7']
    tick();assert w.sent==['F7','DOWN']
    tick(seconds=.5);assert w.sent==['F7','DOWN']
    tick();assert w.sent==['F7','DOWN','ENTER']
    tick(Signal(2,3,2,987,0));assert 'character_switch' not in h.state
    assert h.error_code==''


def test_restart_does_not_repeat_arrow_and_pause_or_hidden_window_never_inputs(tmp_path):
    h,w,clock,tick,ready=setup_switch(tmp_path);ready[0]=True;tick();tick();tick()
    assert w.sent==['F7','DOWN']
    h2=AuctionCycle(tmp_path,w,lambda:clock[0]);h2.settings.update(h.settings)
    def go(paused=False):
        clock[0]+=3;h2.tick(paused=paused,route=ROUTE,stamp=(10,1),delivered=True)
    go(True);w.background=False;go();assert w.sent==['F7','DOWN']
    w.background=True;go();go();assert w.sent==['F7','DOWN','ENTER']
    go();assert w.sent==['F7','DOWN','ENTER']


def test_wrong_loaded_character_blocks_without_further_input(tmp_path):
    h,w,clock,tick,ready=setup_switch(tmp_path)
    tick(Signal(2,3,2,666,0))
    assert h.error_code=='CHARACTER_SWITCH_WRONG' and w.sent==['F7']


def test_occluded_indicator_without_native_logout_receipt_never_sends_arrows(tmp_path):
    h,w,clock,tick,ready=setup_switch(tmp_path)
    for _ in range(12):tick()
    assert w.sent==['F7']
    path=tmp_path/'game/WTF/Account/fixture/SavedVariables/CennikAddon.lua'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('CennikAddonDB={flow_turnover={active=true,token="wrong",departed_nonce=456,departed_character=123}}','utf-8')
    for _ in range(4):tick()
    assert w.sent==['F7']


@pytest.mark.parametrize('key,extended',[('UP',1),('DOWN',1),('ENTER',0)])
def test_selection_foreground_keys_have_correct_flags_without_real_input(key,extended):
    import ctypes
    from types import SimpleNamespace
    from cennik.worker.automation import CycleWindows
    calls=[]
    class Send:
        def __call__(self,count,pointer,size):
            k=pointer._obj.payload.keyboard;calls.append((k.vk,k.flags));return 1
    backend=object.__new__(CycleWindows)
    backend.c=ctypes;backend.w=SimpleNamespace(LONG=ctypes.c_int32,DWORD=ctypes.c_uint32,WORD=ctypes.c_uint16,UINT=ctypes.c_uint32)
    backend.user=SimpleNamespace(SendInput=Send());backend.input_mode='foreground';backend.ready=lambda _:True
    backend.press({},key)
    virtual={'UP':0x26,'DOWN':0x28,'ENTER':0x0D}[key]
    assert calls==[(virtual,extended),(virtual,extended|2)]
