"""Native logout acknowledgement and delayed, one-shot character selection."""
from __future__ import annotations

from pathlib import Path

from ahledger.util import atomic_json


class CharacterTurnover:
    def __init__(self, cycle):
        self.cycle = cycle
        self.next_read = 0
        self.save_stamp = None

    def begin(self, signal, route):
        c = self.cycle
        account = route.get('account') if route else None
        if not isinstance(account,str) or not account or account in {'.','..'} or any(ch in account for ch in '/\\:'):
            raise ValueError('Нет адресного сохранения аккаунта для смены персонажа')
        c.state['character_switch'] = {
            'token': c.settings['token'], 'window': dict(c.settings['target']),
            'source': signal.character, 'target': signal.switch_target,
            'nonce': signal.request, 'direction': signal.switch_direction,
            'save': str(Path(c.settings['game_root']) / 'WTF' / 'Account' / account / 'SavedVariables' / 'CennikAddon.lua'),
            'delay': signal.switch_delay, 'stage': 'logout', 'at': c.clock(),
            'after': c.clock()+max(2, signal.switch_delay),
        }
        self.next_read = 0;self.save_stamp = None

    def logout_confirmed(self, s):
        # PLAYER_LOGOUT writes an addressed receipt into account SavedVariables.
        # Hidden/occluded markers or a loading screen alone never authorize keys.
        if self.cycle.clock()<self.next_read:
            return False
        self.next_read=self.cycle.clock()+1
        try:
            path=Path(s['save']);info=path.stat();stamp=(info.st_size,info.st_mtime_ns)
            if stamp==self.save_stamp:
                return False
            self.save_stamp=stamp
            from cennik.addon.lua_data import read_saved_variables
            from cennik.addon.limits import MAX_SAVED_BYTES,MAX_SAVED_TOKENS
            if info.st_size>MAX_SAVED_BYTES:
                return False
            data=read_saved_variables(path.read_text('utf-8-sig'),max_bytes=MAX_SAVED_BYTES,max_tokens=MAX_SAVED_TOKENS)
            receipt=data.get('flow_turnover',{})
            return (receipt.get('departed_nonce')==s['nonce'] and receipt.get('departed_character')==s['source']
                    and receipt.get('token')==s['token'] and receipt.get('active') is True)
        except (OSError,ValueError,TypeError):
            return False

    def tick(self, signal):
        c = self.cycle;s = c.state.get('character_switch')
        if not s:
            return False
        now = c.clock()
        if s['token'] != c.settings['token'] or s['window'] != c.settings['target']:
            c.block('CHARACTER_SWITCH_CONTEXT', 'Изменилось подключение или окно во время смены персонажей')
            return True
        if signal and signal.character == s['target']:
            if s['stage'] != 'login':
                c.block('CHARACTER_SWITCH_UNEXPECTED', 'Персонаж сменился до завершения автоматического входа')
                return True
            c.state.pop('character_switch', None)
            c.transition('watch')
            c.record('character_switch_complete', character=signal.character)
            return False
        if signal and signal.character not in {None, s['source']}:
            c.block('CHARACTER_SWITCH_WRONG', 'Загружен другой персонаж. Проверьте порядок: твинк сразу под основным')
            return True
        if signal and signal.code == 0:
            c.state.pop('character_switch', None);c.transition('watch')
            c.message = 'Оборот остановлен в игре'
            return True
        if now-s['at'] > (180 if s['stage']=='login' else 150):
            c.block('CHARACTER_SWITCH_TIMEOUT', 'Смена персонажа не подтверждена. Проверьте экран игры и порядок персонажей')
            return True
        c.message = {'logout':'Оборот: жду завершение выхода и паузу перед выбором', 'selected':'Оборот: персонаж выбран; пауза перед входом', 'login':'Оборот: жду загрузку нужного персонажа'}[s['stage']]
        if signal or now < s['after'] or s['stage']=='login':
            return True
        if s['stage']=='logout':
            if not s.get('exit_confirmed_at'):
                if self.logout_confirmed(s):
                    s['exit_confirmed_at']=now
                    s['after']=now+max(3,s['delay'])
                    atomic_json(c.state_path,c.state)
                return True
            if now<s['after']:
                return True
        key = s['direction'] if s['stage']=='logout' else 'ENTER'
        # Persist one-shot intent before input, including selection arrows.
        s['stage'] = 'selected' if key!='ENTER' else 'login'
        s['after'] = now+s['delay'];s['at'] = now
        atomic_json(c.state_path, c.state)
        c.engine().press(c.settings['target'], key)
        c.record('key_sent', key=key, purpose='character_selection')
        return True
