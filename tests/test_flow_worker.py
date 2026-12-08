from PIL import Image,ImageDraw
import pytest
from test_auction_cycle import cycle,ROUTE
from cennik.worker.automation import Signal,decode_signal,FLOW_COLOR,MAGIC,END,AuctionCycle


def packet(key=1,nonce=456):
    def digits(n):
        values=[int(v,16) for v in f'{n:08x}'];values.append(sum(values)%16)
        return [tuple(16+14*v for v in values[i:i+3]) for i in (0,3,6)]
    state=(224,44,30)
    colors=[MAGIC,(0x12,0x34,0x56),(0xab,0xcd,0xef),state,tuple(255-v for v in state),END,FLOW_COLOR,
            *digits(123),*digits(nonce),(16+14*key,201,67)]
    image=Image.new('RGB',(320,90),'black');d=ImageDraw.Draw(image)
    for i,c in enumerate(colors):d.rectangle((12+i*10,12,21+i*10,21),fill=c)
    return image


@pytest.mark.parametrize('key',[1,2,7,9,12])
def test_flow_packet_checks_explicit_key_identity_and_nonce(key):
    assert decode_signal(packet(key),'123456abcdef')[0]==Signal(8,2,1,123,456,f'F{key}')


def test_missing_or_corrupt_flow_key_never_falls_back_to_trade_key():
    im=packet();ImageDraw.Draw(im).rectangle((142,12,151,21),fill='black')
    assert decode_signal(im,'123456abcdef') is None
    assert decode_signal(packet(),'000000000000') is None


def test_craft_key_is_one_shot_durable_and_key_change_during_verification_blocks(tmp_path):
    helper,window,clock,_=cycle(tmp_path);helper.settings.update(auto_trade=True,trade_key='F7')
    for pulse in [1,2]:
        clock[0]+=1;window.value=Signal(8,pulse,1,123,456,'F1')
        helper.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert window.sent==['F1']
    resumed=AuctionCycle(tmp_path,window,lambda:clock[0]);resumed.settings.update(auto_trade=True,trade_key='F7')
    clock[0]+=1;window.value=Signal(8,3,1,123,456,'F1')
    resumed.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True);assert window.sent==['F1']
    clock[0]+=1;window.value=Signal(8,4,1,123,457,'F1')
    reads=[window.value,Signal(8,4,1,123,457,'F2')]
    window.signal=lambda *_:reads.pop(0) if reads else Signal(8,4,1,123,457,'F2')
    resumed.tick(paused=False,route=ROUTE,stamp=(10,1),delivered=True)
    assert window.sent==['F1']
