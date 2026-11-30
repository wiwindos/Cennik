import threading
from types import SimpleNamespace

import pytest
from test_auction_cycle import ROUTE, TARGET, Signal, Window

from ahledger.util import atomic_json
from cennik.worker.agent import WorkerAgent


def test_minimized_selected_game_never_retargets_the_remaining_visible_game(tmp_path,monkeypatch):
    agent=WorkerAgent(tmp_path/'worker')
    agent.settings['game_root']='game'
    other={**TARGET,'hwnd':999,'pid':1000}
    checked=[]
    backend=SimpleNamespace(windows=lambda _: [other],
        ready=lambda target: checked.append(target) or False)
    agent.cycle.backend=backend
    agent.cycle.settings.update(enabled=True,any_character=True,target=dict(TARGET),token='123456abcdef')
    observed=[]
    monkeypatch.setattr(agent.cycle,'tick',lambda **kwargs:observed.append(kwargs))
    agent.cycle_tick()
    assert agent.cycle.settings['target']==TARGET
    assert checked==[TARGET]
    assert observed[-1]['observed_signal'] is None
    assert not agent.cycle.path.exists(),'a temporary missing window must not rewrite selection'


def test_hidden_marker_keeps_last_verified_character_upload_priority(tmp_path,monkeypatch):
    agent=WorkerAgent(tmp_path/'worker')
    agent.settings['game_root']='game'
    agent.current_route_id=ROUTE['id']
    agent.cycle.backend=SimpleNamespace(ready=lambda target:True,signal=lambda *args:None)
    agent.cycle.settings.update(enabled=True,any_character=True,target=dict(TARGET),token='123456abcdef')
    observed=[]
    monkeypatch.setattr(agent.cycle,'tick',lambda **kwargs:observed.append(kwargs))
    agent.cycle_tick()
    assert agent.current_route_id==ROUTE['id']
    assert observed[-1]['route'] is None and not observed[-1]['delivered']


def test_restart_reuses_exact_acknowledged_save_without_parsing_it(tmp_path,monkeypatch):
    agent=WorkerAgent(tmp_path/'worker')
    game=tmp_path/'game'
    source=game/'WTF/Account/one/SavedVariables/CennikAddon.lua'
    source.parent.mkdir(parents=True)
    source.write_text('already acknowledged snapshot')
    stamp=(source.stat().st_size,source.stat().st_mtime_ns)
    route={**ROUTE,'account':'one'}
    agent.settings['game_root']=str(game)
    agent.manifest={'clients':[route]}
    atomic_json(agent.root/('state-'+route['id']+'.json'),{'stamp':list(stamp)})
    def unexpected_parse(*args):
        raise AssertionError('unchanged acknowledged save must not be parsed')
    monkeypatch.setattr(agent,'read_snapshot',unexpected_parse)
    assert agent.game_snapshots()=={}
    assert agent.seen[str(source)]==stamp
    assert agent.snapshot_sources[route['id']]==str(source) and str(source) in agent.active_sources


def test_cycle_continues_while_network_worker_is_blocked(tmp_path,monkeypatch):
    agent=WorkerAgent(tmp_path)
    agent.settings['game_root']='fixture'
    network_entered=threading.Event()
    release_network=threading.Event()
    control_after_network=threading.Event()
    window=Window()
    clock=[0]
    agent.cycle.backend=window
    agent.cycle.clock=lambda: clock[0]
    agent.cycle.configure(target=TARGET,route=ROUTE,game_root='fixture',enabled=True,reload_key='F7')
    def blocked_network():
        network_entered.set()
        release_network.wait(10)
    def control():
        if network_entered.is_set():
            clock[0]+=1
            window.value=Signal(3,clock[0]%16,1)
            agent.cycle.tick(paused=False,route=ROUTE,stamp=(1,1),delivered=True)
        if window.sent:
            control_after_network.set()
    monkeypatch.setattr(agent,'tick',blocked_network)
    monkeypatch.setattr(agent,'drive_controls',control)
    try:
        agent.start()
        assert network_entered.wait(2)
        assert control_after_network.wait(3)
        assert window.sent==['F7']
    finally:
        release_network.set()
        agent.close()
    assert not agent.control_thread.is_alive()


def test_empty_poll_does_not_block_delivered_file_but_upload_still_blocks(tmp_path,monkeypatch):
    agent=WorkerAgent(tmp_path/'worker')
    game=tmp_path/'game'
    source=game/'WTF/Account/one/SavedVariables/CennikAddon.lua'
    source.parent.mkdir(parents=True)
    source.write_text('fixture')
    stamp=[source.stat().st_size,source.stat().st_mtime_ns]
    route={**ROUTE,'account':'one','realm':'FixtureRealm','character':'Fixture'}
    agent.settings['game_root']=str(game)
    agent.manifest={'clients':[route]}
    agent.cycle.settings.update(enabled=True,client_id=route['id'])
    received=[]
    monkeypatch.setattr(agent.cycle,'tick',lambda **kwargs:received.append(kwargs))
    atomic_json(agent.root/('state-'+route['id']+'.json'),{'stamp':stamp})
    pending=agent.root/'requests'/(route['id']+'.json')
    atomic_json(pending,{'saved':None})
    agent.cycle_tick()
    assert received[-1]['delivered']
    atomic_json(pending,{'saved':{}})
    agent.cycle_tick()
    assert not received[-1]['delivered']
    source.write_text('new saved fixture')
    agent.next_tick=100000
    agent.wake.clear()
    agent.cycle_tick()
    assert agent.next_tick==0 and agent.client.next_attempt==0 and agent.wake.is_set()


def test_selected_import_is_written_before_file_is_acknowledged(tmp_path,monkeypatch):
    import time
    agent=WorkerAgent(tmp_path/'worker')
    route={**ROUTE,'account':'one','realm':'FixtureRealm','character':'Fixture'}
    agent.settings['game_root']=str(tmp_path/'game')
    agent.manifest={'clients':[route]}
    agent.last_manifest=time.monotonic()
    agent.current_route_id=route['id']
    monkeypatch.setattr(agent,'game_snapshots',lambda:{route['id']:({},(10,20))})
    response={'state':'completed','response':{'sequence':1,'client_id':route['id'],'payload':{'acknowledged_scan_ids':[]}}}
    monkeypatch.setattr(agent,'request',lambda *a,**kw:response)
    observations=[]
    def write():
        assert (agent.root/'imports'/(route['id']+'.json')).exists()
        observations.append(agent.read('state-'+route['id']+'.json',{}).get('stamp'))
    monkeypatch.setattr(agent,'write_import',write)
    agent.tick(force=True)
    assert not agent.worker_error
    assert observations[0] is None and observations[-1]==[10,20]


@pytest.mark.parametrize("role", ["auctioneer", "observer", "crafter"])
def test_registered_live_character_can_connect_and_trade_while_large_save_is_queued(tmp_path, role):
    from cennik.worker.automation import character_key
    agent=WorkerAgent(tmp_path/'worker')
    game=tmp_path/'game'
    source=game/'WTF/Account/one/SavedVariables/CennikAddon.lua'
    source.parent.mkdir(parents=True)
    source.write_text('large snapshot waiting for upload')
    route={**ROUTE,'account':'one','realm':'FixtureRealm','character':'Fixture','role':role}
    agent.settings['game_root']=str(game)
    agent.manifest={'clients':[route]}
    agent.cycle.settings.update(enabled=True,any_character=True,auto_trade=True,target=dict(TARGET),
                                token='123456abcdef',trade_key='F7')
    window=Window()
    agent.cycle.backend=window
    clock=[0.0]
    agent.cycle.clock=lambda:clock[0]
    state_path=agent.root/('state-'+route['id']+'.json')
    atomic_json(state_path,{'stamp':[1,1]})
    pending_path=agent.root/'requests'/(route['id']+'.json')
    atomic_json(pending_path,{'saved':{'financial_journal':'still queued'}})
    character=character_key(route['realm'],route['character'])
    for code,request in [(9,1),(9,1),(8,2),(8,2)]:
        clock[0]+=1
        window.value=Signal(code,int(clock[0])%16,5,character,request)
        agent.cycle_tick()
    assert window.sent==['F7','F7']
    assert agent.read(str(state_path.relative_to(agent.root)),{})['stamp']==[1,1]
    assert agent.read(str(pending_path.relative_to(agent.root)),{})['saved'] is not None
    assert agent.cycle.state['sync_remaining']==0


def test_background_trade_releases_key_after_20ms_without_changing_idle_helper(monkeypatch):
    from cennik.worker.automation import CycleWindows
    from cennik.worker.idle import WindowsGame

    sent=[]
    waits=[]
    window=CycleWindows.__new__(CycleWindows)
    window.input_mode='background'
    window.ready=lambda target: True
    window.user=SimpleNamespace(PostMessageW=lambda *args: sent.append(args) or True)
    monkeypatch.setattr('cennik.worker.idle.time.sleep',waits.append)
    window.press(TARGET,'F1')
    assert waits==[.02] and WindowsGame.key_hold_seconds==.08
    assert [message[1] for message in sent]==[0x100,0x101]
    assert all(message[0]==TARGET['hwnd'] and message[2]==0x70 for message in sent)
