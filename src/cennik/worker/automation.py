"""Opt-in, addressed reload/reopen cycle driven by a live addon signal."""

from __future__ import annotations

import json
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

from ahledger.util import atomic_json

from .idle import WindowsGame, same_window, selected_window

KEYS = tuple(f"F{i}" for i in range(1, 13))
MAGIC = (219, 51, 177)
END = (41, 211, 89)
VERSION_COLOR = (16, 32, 48)
ANY_CHARACTER_COLOR = (16, 32, 80)
TRADING_COLOR = (16, 32, 112)
FLOW_COLOR = (16, 32, 144)
SWITCH_COLOR = (16, 32, 176)
WAIT_REASONS = {
    1: "Ждём завершения торговой операции", 2: "Ожидание: персонаж в бою",
    3: "Ожидание: открыт ввод текста", 4: "Пауза: ручная работа с аукционом",
    5: "Обрабатываем строки полного скана", 6: "Ждём ответ сервера на полный скан",
    7: "Auctionator обрабатывает ответ сервера", 8: "Выполняется полный скан Auctionator",
    9: "Выполняется поиск Auctionator", 10: "Проверяем задание Cennik",
    11: "Выполняется массовая проверка", 12: "Ждём ответ на поиск снайпера",
    13: "Выберите NPC-аукциониста в цель — клавиша взаимодействует с текущей целью",
    14: "В цели другой NPC. Выберите прежнего аукциониста",
    15: "Для клавиши открытия аукциона не назначено взаимодействие",
}


def character_key(realm, character):
    result = 5381
    for byte in (realm+':'+character).encode('utf-8'):
        result = (result*33+byte) % 4294967296
    return result


@dataclass(frozen=True)
class Signal:
    code: int
    heartbeat: int
    boot: int
    character: int | None = None
    request: int | None = None
    input_key: str | None = None
    switch_direction: str | None = None
    switch_target: int | None = None
    switch_delay: int | None = None


def decode_signal(image, token):
    """Read seven cells across client/DPI scales; validate token, framing and inverse."""
    if len(token) != 12:
        return None
    colors = [tuple(bytes.fromhex(token[i : i + 6])) for i in (0, 6)]

    def near(a, b, tolerance=5):
        return all(abs(x - y) <= tolerance for x, y in zip(a[:3], b, strict=True))

    pixels = image.convert("RGB")
    strides = (10, *range(4, 10), *range(11, 25))
    for y in range(0, min(pixels.height, 220), 2):
        for x in range(0, min(pixels.width - 24, 360), 2):
            if not near(pixels.getpixel((x, y)), MAGIC, 12):
                continue
            for stride in strides:
                if x + 6*stride >= pixels.width:
                    continue
                row = [pixels.getpixel((x + i * stride, y)) for i in range(7)]
                if not (
                    near(row[1], colors[0])
                    and near(row[2], colors[1])
                    and near(row[5], END)
                    and any(near(row[6], color) for color in (VERSION_COLOR, ANY_CHARACTER_COLOR, TRADING_COLOR, FLOW_COLOR, SWITCH_COLOR))
                ):
                    continue
                r, g, b = row[3]
                code, heartbeat, boot = round((r - 32) / 24), round((g - 16) / 14), round((b - 16) / 14)
                switching = near(row[6], SWITCH_COLOR)
                flow = near(row[6], FLOW_COLOR) or switching
                trading = near(row[6], TRADING_COLOR) or flow
                if not (0 <= code <= (9 if trading else 7) and 0 <= heartbeat <= 15 and 0 <= boot <= 15):
                    continue
                canonical = (32 + code * 24, 16 + heartbeat * 14, 16 + boot * 14)
                if near(row[3], canonical) and near(row[4], tuple(255 - v for v in canonical)):
                    identity = None
                    if near(row[6], ANY_CHARACTER_COLOR) or trading:
                        if x+9*stride >= pixels.width:
                            continue
                        raw = [v for i in range(7,10) for v in pixels.getpixel((x+i*stride,y))[:3]]
                        digits = [round((v-16)/14) for v in raw]
                        if any(not 0<=v<=15 or abs(raw[i]-(16+14*v))>5 for i,v in enumerate(digits)) or sum(digits[:8])%16!=digits[8]:
                            continue
                        identity = 0
                        for digit in digits[:8]:
                            identity = identity*16+digit
                    request = None
                    if trading:
                        if x+12*stride >= pixels.width:
                            continue
                        raw = [v for i in range(10,13) for v in pixels.getpixel((x+i*stride,y))[:3]]
                        digits = [round((v-16)/14) for v in raw]
                        if any(not 0 <= v <= 15 or abs(raw[i]-(16+14*v)) > 5 for i,v in enumerate(digits)) or sum(digits[:8]) % 16 != digits[8]:
                            continue
                        request = 0
                        for digit in digits[:8]:
                            request = request*16+digit
                    input_key = None
                    switch_direction = switch_target = switch_delay = None
                    if flow:
                        if code != 8 or x+13*stride >= pixels.width:
                            continue
                        key_cell = pixels.getpixel((x+13*stride,y))
                        key_index = round((key_cell[0]-16)/14)
                        if not (key_index in (13,14) if switching else 1 <= key_index <= 12) or not near(key_cell,(16+14*key_index,201,67)):
                            continue
                        if switching:
                            if x+17*stride >= pixels.width:
                                continue
                            raw = [v for i in range(14,17) for v in pixels.getpixel((x+i*stride,y))[:3]]
                            digits = [round((v-16)/14) for v in raw]
                            if any(not 0<=v<=15 or abs(raw[i]-(16+14*v))>5 for i,v in enumerate(digits)) or sum(digits[:8])%16!=digits[8]:
                                continue
                            switch_target = 0
                            for digit in digits[:8]:
                                switch_target = switch_target*16+digit
                            delay_cell = pixels.getpixel((x+17*stride,y))
                            switch_delay = round((delay_cell[0]-16)/14)
                            if not 1<=switch_delay<=10 or not near(delay_cell,(16+14*switch_delay,187,83)) or not switch_target or switch_target==identity:
                                continue
                            switch_direction = 'DOWN' if key_index==13 else 'UP'
                        else:
                            input_key = f"F{key_index}"
                    return Signal(code, heartbeat, boot, identity, request, input_key, switch_direction, switch_target, switch_delay), (x + round(3.5*stride), y)
    return None


class InputNotSentError(ValueError):
    """A transient check failed before any input was submitted."""


class CycleWindows(WindowsGame):
    key_hold_seconds = .02
    input_mode = "background"
    last_problem = ""

    def ready(self, target):
        if not same_window(target, self.identity(target["hwnd"])):
            self.last_problem = "Выбранное окно WoW закрыто или сменилось. Выберите его снова"
            return False
        if any(self.user.GetAsyncKeyState(key) & 0x8000 for key in (0x10, 0x11, 0x12)):
            self.last_problem = "Пауза ввода: отпустите Shift, Ctrl и Alt"
            return False
        active = self.user.GetForegroundWindow() == target["hwnd"]
        if self.input_mode == "background" and active:
            self.last_problem = "Включён ручной фоновый способ. Выберите «Автоматически» или переключитесь из WoW"
            return False
        if self.input_mode == "foreground" and not active:
            self.last_problem = "Включён ручной системный способ. Выберите «Автоматически» или активируйте WoW"
            return False
        self.last_problem = ""
        return True

    def press(self, target, key):
        if self.input_mode == "background" or (self.input_mode == "auto" and self.user.GetForegroundWindow() != target["hwnd"]):
            try:
                return super().press(target, key)
            except ValueError as error:
                if str(error) == "Выбранное окно недоступно или активно":
                    raise InputNotSentError(self.last_problem or str(error)) from error
                raise
        if not self.ready(target):
            raise InputNotSentError(self.last_problem or "Для системного ввода выбранное окно WoW должно быть активным")
        if key not in (*KEYS, 'UP', 'DOWN', 'ENTER'):
            raise ValueError("Системный ввод поддерживает F1–F12")
        if self.input_mode == "auto" and self.user.GetForegroundWindow() != target["hwnd"]:
            raise InputNotSentError("Окно сменилось перед вводом; нажатие не отправлено")
        c, w = self.c, self.w

        class Mouse(c.Structure):
            _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD),
                        ("dwFlags", w.DWORD), ("time", w.DWORD), ("extra", c.c_size_t)]

        class Keyboard(c.Structure):
            _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
                        ("time", w.DWORD), ("extra", c.c_size_t)]

        class Hardware(c.Structure):
            _fields_ = [("message", w.DWORD), ("low", w.WORD), ("high", w.WORD)]

        class Payload(c.Union):
            _fields_ = [("mouse", Mouse), ("keyboard", Keyboard), ("hardware", Hardware)]

        class Input(c.Structure):
            _fields_ = [("type", w.DWORD), ("payload", Payload)]

        self.user.SendInput.argtypes = [w.UINT, c.POINTER(Input), c.c_int]
        self.user.SendInput.restype = w.UINT
        virtual = {'UP':0x26, 'DOWN':0x28, 'ENTER':0x0D}.get(key)
        if virtual is None:
            virtual = 0x6F+int(key[1:])
        extended = 1 if key in {'UP','DOWN'} else 0
        down, up = Input(), Input()
        down.type = up.type = 1
        down.payload.keyboard = Keyboard(virtual, 0, extended, 0, 0)
        up.payload.keyboard = Keyboard(virtual, 0, extended | 2, 0, 0)
        if self.user.SendInput(1, c.byref(down), c.sizeof(Input)) != 1:
            raise OSError("Windows отклонила системное нажатие")
        try:
            time.sleep(.02)
        finally:
            if self.user.SendInput(1, c.byref(up), c.sizeof(Input)) != 1:
                raise OSError("Windows не подтвердила отпускание клавиши; остановите режим")

    def signal(self, target, token):
        """Read a visible, unobscured client region; never activate or unminimize it."""
        started = time.perf_counter()
        user, w, c = self.user, self.w, self.c
        user.IsIconic.argtypes = [w.HWND]
        if user.IsIconic(target["hwnd"]):
            self.last_problem = "WoW свёрнут. Разверните окно — активировать его не обязательно"
            return None
        user.ClientToScreen.argtypes = [w.HWND, c.POINTER(w.POINT)]
        user.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        user.WindowFromPoint.argtypes = [w.POINT]
        user.WindowFromPoint.restype = w.HWND
        user.IsChild.argtypes = [w.HWND, w.HWND]
        user.SetThreadDpiAwarenessContext.argtypes = [c.c_void_p]
        user.SetThreadDpiAwarenessContext.restype = c.c_void_p
        previous = user.SetThreadDpiAwarenessContext(c.c_void_p(-4))
        try:
            origin, rect = w.POINT(), w.RECT()
            if not user.ClientToScreen(target["hwnd"], c.byref(origin)) or not user.GetClientRect(
                target["hwnd"], c.byref(rect)
            ):
                return None
            width, height = min(220, rect.right), min(36, rect.bottom)
            if width < 70 or height < 10:
                return None
            regions = {
                "left": (0, 0, width, height),
                "right": (max(0, rect.right-width), 0, rect.right, height),
                "legacy": (0, 0, min(440, rect.right), min(220, rect.bottom)),
            }
            preferred = getattr(self, "signal_region", "left")
            order = list(dict.fromkeys([preferred, "left", "right", "legacy"]))
            for name in order:
                left, top, right, bottom = regions[name]
                try:
                    captured = self.capture_region((origin.x+left, origin.y+top, origin.x+right, origin.y+bottom))
                except OSError:
                    continue
                result = decode_signal(captured, token)
                if not result:
                    continue
                signal, (x, y) = result
                visible = user.WindowFromPoint(w.POINT(origin.x+left+x, origin.y+top+y))
                if visible != target["hwnd"] and not user.IsChild(target["hwnd"], visible):
                    continue
                self.signal_region = name
                self.last_problem = ""
                return signal
            self.last_problem = "Индикаторы Cennik не видны. Оставьте открытым верхний левый или правый угол WoW — продолжу автоматически"
            return None
        finally:
            self.signal_read_ms = round((time.perf_counter()-started)*1000, 2)
            if previous:
                user.SetThreadDpiAwarenessContext(previous)

    def capture_region(self, bbox):
        from .screen_region import DesktopRegionCapture

        try:
            if not hasattr(self, "region_capture"):
                self.region_capture = DesktopRegionCapture()
            image = self.region_capture.grab(bbox)
            self.capture_method = "desktop_region"
            return image
        except (AttributeError, OSError):
            from PIL import ImageGrab

            self.capture_method = "desktop_fallback"
            return ImageGrab.grab(bbox=bbox, all_screens=True, include_layered_windows=True)



class AuctionCycle:
    def __init__(self, root, backend=None, clock=None):
        self.root = root
        self.path = root / "auction-cycle.json"
        self.settings: dict[str, Any] = (
            json.loads(self.path.read_text("utf-8")) if self.path.exists() else {"enabled": False}
        )
        self.state_path = root / "auction-cycle-state.json"
        self.state: dict[str, Any] = (
            json.loads(self.state_path.read_text("utf-8"))
            if self.state_path.exists()
            else {"phase": "watch"}
        )
        self.backend = backend
        self.clock = clock or time.time
        self.lock = threading.RLock()
        self.pulse = None
        self.changed = 0.0
        self.live = False
        self.message = "Автоцикл выключен"
        self.error_code = ""
        self.allow_idle = False
        self.events_path = root / 'auction-cycle-events.json'
        self.observation = None
        self.last_signal = None
        self.journal_error = ''
        self.reopen_waiting_for_target = None
        self.trade_wait_key = None
        self.verify_failure = None
        from .character_turnover import CharacterTurnover
        self.turnover = CharacterTurnover(self)

    def record(self, event, **details):
        try:
            events = json.loads(self.events_path.read_text('utf-8')) if self.events_path.exists() else []
            events = events if isinstance(events, list) else []
            events.append({'at': self.clock(), 'event': event, **details})
            atomic_json(self.events_path, events[-200:])
            self.journal_error = ''
        except (OSError, ValueError):
            self.journal_error = 'Не удалось записать журнал автоцикла'

    def observe(self, key, **details):
        if key != self.observation:
            self.observation = key
            self.record('observation', state=key, **details)

    def confirmed_signal(self, target, signal):
        started = time.perf_counter()
        current = self.engine().signal(target, self.settings['token'])
        self.verify_ms = round((time.perf_counter()-started)*1000, 2)
        # A fresh heartbeat may tick between captures; only state and boot must match.
        def addressed(s):
            return (s.code,s.boot,s.character,s.request,s.input_key,s.switch_direction,s.switch_target,s.switch_delay)
        expected = addressed(signal)
        actual = None if current is None else addressed(current)
        self.verify_failure = None if actual == expected else 'indicator_missing' if actual is None else 'identity_or_request_changed'
        return actual == expected

    def trade_wait(self, signal, reason, message, **details):
        self.message = message
        if signal is None or signal.code not in {8, 9}:
            return
        key = (signal.boot, signal.character, signal.request, reason, details.get('delivery_reason'))
        if self.last_signal is not None:
            self.last_signal['trade_wait'] = reason
        if key != self.trade_wait_key:
            self.trade_wait_key = key
            self.record('trade_wait', reason=reason, request=signal.request, boot=signal.boot,
                        character=signal.character, code=signal.code, phase=self.state.get('phase'), **details)

    def engine(self):
        if self.backend is None:
            self.backend = CycleWindows()
        if isinstance(self.backend, CycleWindows):
            self.backend.input_mode = self.settings.get("input_mode", "background")
        return self.backend

    def configure(
        self,
        *,
        target,
        route=None,
        game_root,
        enabled,
        reload_key="F8",
        interact_key="F9",
        minutes=15,
        delay=5,
        any_character=False,
        auto_sniper=False,
        auto_trade=False,
        trade_key="F7",
        input_mode="auto",
    ):
        with self.lock:
            if not any_character and (not route or route.get("role") != "auctioneer"):
                raise ValueError("Выберите персонажа с ролью «Аукционер»")
            target = selected_window(target, self.engine().windows(game_root))
            if target is None:
                raise ValueError("Выберите открытое окно WoW из папки игры")
            if reload_key not in KEYS or interact_key not in KEYS or reload_key == interact_key:
                raise ValueError("Выберите две разные клавиши F1–F12")
            if auto_trade and (trade_key not in KEYS or trade_key in {reload_key, interact_key}):
                raise ValueError("Для торговли выберите третью отдельную клавишу F1–F12")
            if input_mode not in {"auto", "background", "foreground"}:
                raise ValueError("Неизвестный режим ввода")
            if not 5 <= minutes <= 120 or not 3 <= delay <= 30:
                raise ValueError("Интервал: 5–120 минут; ожидание взаимодействия: 3–30 секунд")
            settings = {
                "enabled": bool(enabled),
                "target": target,
                "client_id": route['id'] if route else None,
                "any_character": bool(any_character),
                "auto_sniper": bool(auto_sniper),
                "auto_trade": bool(auto_trade),
                "trade_key": trade_key,
                "input_mode": input_mode,
                "start_revision": int(time.time()*1000),
                "game_root": game_root,
                "token": self.settings.get('token') if any_character and self.settings.get('any_character') else secrets.token_hex(6),
                "reload_key": reload_key,
                "interact_key": interact_key,
                "minutes": minutes,
                "delay": delay,
            }
            unchanged = same_window(self.settings.get('target'), target) and all(
                self.settings.get(key) == value for key, value in settings.items()
                if key not in {'target', 'token', 'start_revision'}
            )
            if unchanged:
                self.settings['target'] = target
                atomic_json(self.path, self.settings)
                self.message = 'Это окно уже подключено. Текущая операция и регистрация сохранены'
                return
            if not same_window(self.settings.get('target'),target) or any(
                self.settings.get(key)!=settings[key] for key in ('enabled','game_root','trade_key','reload_key','interact_key','auto_trade')
            ):
                settings['token'] = secrets.token_hex(6)
            self.settings = settings
            atomic_json(self.path, self.settings)
            self.reset()
            self.message = "Сохранено. /reload в окне аукционера загрузит индикатор автоцикла"

    def reset(self):
        with self.lock:
            self.state = {"phase": "watch", "token": self.settings.get("token")}
            self.pulse, self.live = None, False
            self.last_signal = None
            self.observation = None
            self.error_code = ""
            atomic_json(self.state_path, self.state)
            self.record('reset')

    def disable(self):
        with self.lock:
            self.settings["enabled"] = False
            atomic_json(self.path, self.settings)
            self.reset()
            self.message = "Автоцикл выключен; обычный режим доступен. Аддон отпустит паузу в течение 15 секунд"

    def wire(self, route):
        with self.lock:
            if self.settings.get('enabled') and self.settings.get('any_character'):
                return {'enabled':True,'token':self.settings['token'],'client_id':route['id'] if route else None,
                    'any_character':True,'auto_sniper':self.settings.get('auto_sniper',False),
                    'auto_trade':self.settings.get('auto_trade',False),'trade_protocol':2,'trade_key':self.settings.get('trade_key','F7'),
                    'interact_key':self.settings.get('interact_key','F9'),
                    'start_revision':self.settings.get('start_revision',0),
                    'flush_seconds':self.settings['minutes']*60,'auto_scan':True}
            if (
                not self.settings.get("enabled")
                or not route
                or route["id"] != self.settings.get("client_id")
                or route["role"] != "auctioneer"
            ):
                return {"enabled": False}
            return {
                "enabled": True,
                "token": self.settings["token"],
                "client_id": route["id"],
                "flush_seconds": self.settings["minutes"] * 60,
                "auto_scan": True,
                "auto_trade": self.settings.get("auto_trade", False),
                "trade_protocol": 2,
                "trade_key": self.settings.get("trade_key", "F7"),
                "interact_key": self.settings.get("interact_key", "F9"),
            }

    def transition(self, phase, **values):
        self.state.update(phase=phase, **values)
        atomic_json(self.state_path, self.state)
        self.record('transition', phase=phase, **{k: v for k, v in values.items() if k != 'token'})

    def block(self, code, message):
        self.error_code, self.message = code, message
        self.transition("blocked", error_code=code, message=message)

    def tick(self, *, paused, route, stamp, delivered, observed_signal=None, delivery_reason=None):
        with self.lock:
            self.allow_idle = False
            if not self.settings.get("enabled"):
                return
            if paused:
                self.trade_wait(observed_signal, 'worker_paused', "Автоцикл: пауза Worker или нет подтверждённой связи с сервером")
                return
            dynamic = self.settings.get('any_character',False)
            if not dynamic and (
                not route
                or route.get("id") != self.settings.get("client_id")
                or route.get("role") != "auctioneer"
            ):
                self.message = "Автоцикл: выбранный аукционер не найден в подключении"
                return
            recover_trade = (self.settings.get('auto_trade') and self.state.get('phase') == 'blocked'
                             and self.state.get('error_code') in {'ADDON_BLOCKED', 'TRADE_INPUT_UNACKNOWLEDGED'})
            reopen_blocked = self.state.get('phase') == 'blocked' and self.state.get('error_code') == 'AUCTION_REOPEN_FAILED'
            if self.state.get('phase') == 'blocked' and self.state.get('error_code') == 'CYCLE_INPUT_FAILED' and self.state.get('message') in {
                'Автоцикл остановлен: Для системного ввода выбранное окно WoW должно быть активным',
                'Автоцикл остановлен: Окно сменилось перед вводом; нажатие не отправлено',
                'Автоцикл остановлен: Выбранное окно недоступно или активно',
            }:
                # These legacy failures were raised strictly before input. Other
                # input failures and ambiguous financial tickets stay blocked.
                for key in ('error_code', 'message', 'trade_sent', 'trade_sent_at'):
                    self.state.pop(key, None)
                self.error_code = ''
                self.transition('watch')
            if self.state.get("phase") == "blocked" and not reopen_blocked and not recover_trade:
                self.error_code = self.state.get("error_code", "CYCLE_BLOCKED")
                self.message = self.state.get(
                    "message",
                    "Автоцикл остановлен; проверьте состояние и нажмите «Продолжить цикл»",
                )
                self.trade_wait(observed_signal, 'cycle_blocked', self.message, error_code=self.error_code)
                return
            now = self.clock()
            phase = self.state["phase"]
            state_before_input = dict(self.state)
            try:
                target = self.settings["target"]
                if not self.engine().ready(target):
                    self.message = getattr(self.engine(), 'last_problem', '') or "Окно не готово для выбранного режима ввода"
                    self.observe('window_unavailable:'+self.message, message=self.message)
                    self.trade_wait(observed_signal, 'window_unavailable', self.message)
                    return
                signal = observed_signal or self.engine().signal(target, self.settings["token"])
                if self.turnover.tick(signal):
                    return
                if not signal:
                    self.message = getattr(self.engine(), 'last_problem', '') or "Не виден индикатор. Выполните /reload; оставьте окно видимым и не перекрывайте его верхний левый угол"
                    self.observe('indicator_missing:'+self.message, message=self.message)
                    self.pulse, self.live = None, False
                    return
                self.last_signal = {'code': signal.code, 'boot': signal.boot, 'heartbeat': signal.heartbeat, 'at': now,
                    'character': route.get('character') if route else None, 'realm':route.get('realm') if route else None,
                    'read_ms': getattr(self.engine(), 'signal_read_ms', None),
                    'region': getattr(self.engine(), 'signal_region', None),
                    'capture_method': getattr(self.engine(), 'capture_method', None)}
                self.last_signal['request'] = signal.request
                if dynamic:
                    if signal.character is None:
                        self.trade_wait(signal, 'missing_character', 'Обновите аддон и выполните /reload: нужен индикатор персонажа')
                        return
                    previous_character=self.state.get('character')
                    if previous_character!=signal.character:
                        self.transition('watch',character=signal.character,sync_remaining=2)
                        phase='watch'
                        self.pulse,self.live=None,False
                    self.state['character']=signal.character
                wait_reason = WAIT_REASONS.get(signal.request) if signal.code in {1,5} else None
                self.last_signal["reason"] = wait_reason
                self.observe(f'signal:{signal.boot}:{signal.code}:{signal.request if signal.code in {1,8,9} else 0}',
                             code=signal.code, boot=signal.boot, request=signal.request, message=wait_reason)
                if phase == 'reload' and now-self.state['sent_at'] > 120 and (
                    signal.boot == self.state['boot'] or stamp is None or list(stamp) == self.state['stamp']
                ):
                    self.block('RELOAD_TIMEOUT',
                               'Нет подтверждения /reload за 120 секунд. Проверьте назначение клавиши и продолжите цикл вручную')
                    return
                pulse = (signal.boot, signal.heartbeat)
                if pulse != self.pulse:
                    self.live = self.pulse is not None
                    self.pulse, self.changed = pulse, now
                if not self.live or now - self.changed > 5:
                    self.trade_wait(signal, 'heartbeat_not_live', "Автоцикл: ждём обновления живого индикатора")
                    return
                if recover_trade:
                    ticket = [self.settings['token'], signal.character, signal.request]
                    fresh_action = signal.code not in {8, 9} or (signal.request and signal.character is not None and self.state.get('trade_sent') != ticket)
                    if signal.code not in {2, 3, 4, 8, 9} or not fresh_action or not self.confirmed_signal(target, signal):
                        self.error_code = self.state.get('error_code', 'ADDON_BLOCKED')
                        self.message = 'Жду готовности аддона или новой операции; прежняя команда повторно не отправляется'
                        return
                    previous_error = self.state.pop('error_code', None)
                    self.state.pop('message', None)
                    self.error_code = ''
                    # Keep durable financial tickets. Only a new addressed nonce
                    # can request another input after the addon has moved on.
                    self.transition('watch')
                    phase = 'watch'
                    self.record('trade_context_recovered', previous_error=previous_error, boot=signal.boot)
                if reopen_blocked:
                    if signal.code==5 and signal.request in {13,14,15}:
                        self.reopen_waiting_for_target=(signal.boot,signal.character)
                        self.error_code='AUCTION_REOPEN_FAILED'
                        self.message=wait_reason
                        return
                    target_corrected=signal.code==4 and self.reopen_waiting_for_target==(signal.boot,signal.character)
                    if (signal.code not in {2,3,8,9} and not target_corrected) or not self.confirmed_signal(target,signal):
                        self.error_code = 'AUCTION_REOPEN_FAILED'
                        self.message = self.state.get('message','Откройте аукцион вручную для продолжения')
                        return
                    # A proven open auction or corrected interaction target can
                    # reset the bounded NPC retry. Financial tickets stay intact.
                    self.state.pop('error_code',None)
                    self.state.pop('message',None)
                    self.error_code = ''
                    self.reopen_waiting_for_target=None
                    phase='reopen' if target_corrected else 'watch'
                    self.transition(phase,attempts=0,after=now+self.settings['delay'])
                    self.record('reopen_target_corrected' if target_corrected else 'auction_reopened_manually',boot=signal.boot)
                if signal.code == 0:
                    self.message = "Автоцикл остановлен в аддоне. Повторное включение: сохраните настройки Worker и /reload"
                    return
                if signal.code == 6:
                    self.block(
                        "ADDON_BLOCKED",
                        "Аддон заблокировал автоцикл: проверьте цель NPC, рынок, тип аукциона и неизвестную покупку. Подробности — Cennik → Статус",
                    )
                    return
                if signal.code in {8, 9}:
                    if not self.settings.get("auto_trade") or not signal.request or signal.character is None:
                        reason = 'auto_trade_off' if not self.settings.get('auto_trade') else 'missing_request_or_character'
                        self.trade_wait(signal, reason, "Торговый ввод выключен или индикатор не содержит номер операции")
                        return
                    if phase == "reload":
                        if signal.boot == self.state["boot"] or stamp is None or list(stamp) == self.state["stamp"]:
                            self.trade_wait(signal, 'reload_not_acknowledged', "Подключение торговли: ждём перезагрузку и сохранение")
                            return
                        self.transition("reopen", after=now + self.settings["delay"], attempts=0)
                        phase = "reopen"
                    connection = ([self.settings["token"], route["id"], signal.character, signal.boot]
                                  if route else None)
                    connected_offline = (
                        delivery_reason == 'connection_error'
                        and connection is not None
                        and self.state.get('trade_connection') == connection
                        and not self.state.get('sync_remaining', 0)
                    )
                    # An addressed code 9 proves the addon loaded this registered
                    # client's configuration. A large statistics/save upload is
                    # independent of that local handshake and must not starve it.
                    pending_upload = (
                        delivery_reason in {'current_save_unacknowledged', 'current_saved_payload_pending'}
                        and route is not None and (dynamic or route.get('role') == 'auctioneer')
                        and stamp is not None
                    )
                    local_ready = signal.code == 9 and pending_upload
                    connected_pending = (
                        pending_upload and connection is not None
                        and self.state.get('trade_connection') == connection
                        and not self.state.get('sync_remaining', 0)
                    )
                    if not delivered and not connected_offline and not local_ready and not connected_pending:
                        self.trade_wait(signal, 'delivery_pending', "Торговля: ждём подтверждения подключения текущего персонажа",
                                        delivery_reason=delivery_reason or 'not_acknowledged')
                        return
                    if signal.code == 9 and route and self.state.get('sync_remaining', 0):
                        # Code 9 is only emitted after the addon has loaded its
                        # addressed client config. A registered route and that
                        # live identity complete registration without waiting for
                        # background statistics delivery or another reload.
                        self.transition(phase, sync_remaining=0)
                    if dynamic and self.state.get("sync_remaining", 0):
                        if signal.code == 9 and self.confirmed_signal(target, signal):
                            self.transition('reload', sent_at=now, boot=signal.boot,
                                            stamp=list(stamp) if stamp else [],
                                            sync_remaining=max(0, self.state['sync_remaining']-1))
                            self.engine().press(target, self.settings['reload_key'])
                            self.record('key_sent', key=self.settings['reload_key'], purpose='trade_registration')
                        self.trade_wait(signal, 'registration_pending', "Подключаем персонажа для торговли; покупка ещё не запускается")
                        return
                    if phase not in {"watch", "reopen"}:
                        self.trade_wait(signal, 'cycle_phase', "Торговля ожидает завершения перехода автоцикла")
                        return
                    ticket = [self.settings["token"], signal.character, signal.request]
                    if self.state.get("trade_sent") == ticket:
                        # Waiting for the already-sent key is normal. Do not
                        # recheck the retiring signal or write an error per key.
                        self.message = "Клавиша уже отправлена; ждём ответ игры"
                        if self.last_signal is not None:
                            self.last_signal['trade_wait'] = 'awaiting_ack'
                        if now-self.state.get("trade_sent_at", now) > 3 and self.confirmed_signal(target, signal):
                            self.block("TRADE_INPUT_UNACKNOWLEDGED", "Игра не подтвердила торговую клавишу. Повтор не отправлен; проверьте привязку и результат")
                        return
                    if not self.confirmed_signal(target, signal):
                        self.trade_wait(signal, 'signal_recheck_failed', "Индикатор изменился перед вводом; жду актуальное действие",
                                        verification_reason=self.verify_failure or 'signal_mismatch')
                        return
                    input_key = signal.input_key or self.settings.get("trade_key", "F7")
                    if signal.switch_direction:
                        if not dynamic or signal.switch_direction not in {'UP','DOWN'} or not signal.switch_target or signal.switch_target==signal.character or not signal.switch_delay or not 1<=signal.switch_delay<=10:
                            self.trade_wait(signal,'invalid_character_switch','Недопустимая команда смены персонажа')
                            return
                        self.turnover.begin(signal, route)
                    if input_key not in KEYS or signal.input_key and (signal.code != 8 or input_key == self.settings.get("reload_key", "F8")):
                        self.trade_wait(signal, 'invalid_flow_key', "Недопустимая клавиша производственного цикла")
                        return
                    # Persist intent BEFORE input. A crash or lost acknowledgement cannot repeat a purchase.
                    self.state.update(trade_sent=ticket, trade_sent_at=now, trade_connection=connection)
                    started = time.perf_counter()
                    atomic_json(self.state_path, self.state)
                    journal_ms = round((time.perf_counter()-started)*1000, 2)
                    started = time.perf_counter()
                    self.engine().press(target, input_key)
                    press_ms = round((time.perf_counter()-started)*1000, 2)
                    purpose = "trade_ready" if signal.code == 9 else "trade"
                    self.record("key_sent", key=input_key, purpose=purpose, request=signal.request,
                                read_ms=getattr(self.engine(), 'signal_read_ms', None), verify_ms=self.verify_ms,
                                journal_ms=journal_ms, press_ms=press_ms, region=getattr(self.engine(), 'signal_region', None),
                                sync_offline=connected_offline, sync_pending=local_ready or connected_pending,
                                delivery_reason=delivery_reason)
                    self.trade_wait_key = None
                    self.message = "Подключение торговли подтверждено" if signal.code == 9 else "Торговая клавиша отправлена; ждём ответа игры"
                    return
                if phase == "reload":
                    if (
                        signal.boot == self.state["boot"]
                        or stamp is None
                        or list(stamp) == self.state["stamp"]
                    ):
                        self.message = "Автоцикл: ожидаем загрузку аддона и новое сохранение игры"
                        return
                    self.transition("reopen", after=now + self.settings["delay"], attempts=0)
                    phase = "reopen"
                if dynamic and (signal.code == 7 or (self.state.get('sync_remaining',0)>0 and signal.code in {3,4})):
                    if not self.confirmed_signal(target, signal):
                        return
                    if phase != 'reload':
                        if route and not delivered:
                            self.message='Регистрация персонажа: ждём передачи сохранения и правил с сервера'
                            return
                        self.transition('reload',sent_at=now,boot=signal.boot,stamp=list(stamp) if stamp else [],
                            sync_remaining=max(0,self.state.get('sync_remaining',0)-1))
                        self.engine().press(target,self.settings['reload_key'])
                        self.record('key_sent',key=self.settings['reload_key'],purpose='character_registration')
                        self.message='Регистрируем текущего персонажа: отправлена клавиша /reload'
                    return
                if signal.code == 4:
                    if phase == "watch":
                        self.transition("reopen", after=now + self.settings["delay"], attempts=0)
                    if not delivered:
                        self.message = "Автоцикл: ждём подтверждения отправки сохранения на сервер"
                        return
                    if now < self.state["after"]:
                        self.message = "Автоцикл: ждём готовности NPC перед взаимодействием"
                        return
                    if self.state["attempts"] >= 3:
                        self.block(
                            "AUCTION_REOPEN_FAILED",
                            "Аукцион не открылся после трёх попыток. Проверьте цель, дистанцию и диалог NPC; затем продолжите цикл",
                        )
                        return
                    # Re-read the signal immediately before injecting input.
                    if not self.confirmed_signal(target, signal):
                        return
                    self.transition("reopen", attempts=self.state["attempts"] + 1, after=now + 12)
                    self.engine().press(target, self.settings["interact_key"])
                    self.record('key_sent', key=self.settings['interact_key'], purpose='interact')
                    self.message = "Автоцикл: взаимодействие отправлено; ждём открытия аукциона"
                    return
                if phase == "reopen" and signal.code in {2, 3}:
                    self.transition("watch")
                    phase = "watch"
                    self.message = "Автоцикл: аукцион открыт; аддон восстанавливает сбор и снайпер"
                if phase == "watch" and signal.code == 3:
                    if not delivered:
                        self.message = (
                            "Автоцикл: сначала дождёмся подтверждения предыдущего сохранения"
                        )
                        return
                    if not self.confirmed_signal(target, signal):
                        return
                    # Persist before posting, so a Worker restart never repeats an uncertain key.
                    self.transition(
                        "reload", sent_at=now, boot=signal.boot, stamp=list(stamp) if stamp else []
                    )
                    self.engine().press(target, self.settings["reload_key"])
                    self.record('key_sent', key=self.settings['reload_key'], purpose='reload')
                    self.message = "Автоцикл: клавиша /reload отправлена; ждём сохранения"
                elif signal.code in {1, 2}:
                    self.allow_idle = phase == "watch" and signal.code == 2
                    self.message = (
                        wait_reason or "Автоцикл: работа продолжается; ждём безопасного момента сохранения"
                    )
                elif signal.code == 5:
                    self.message = wait_reason or (
                        "Автоцикл: сначала вручную откройте подтверждённого NPC-аукциониста"
                    )
            except InputNotSentError as error:
                self.state = state_before_input
                atomic_json(self.state_path, self.state)
                self.message = "Ожидание ввода: " + str(error) + ". Продолжу автоматически"
                self.observe('input_not_sent', message=self.message)
            except (OSError, ValueError, KeyError) as error:
                self.block("CYCLE_INPUT_FAILED", "Автоцикл остановлен: " + str(error))

    def report(self):
        return {
            "enabled": self.settings.get("enabled", False),
            "client_id": self.settings.get("client_id"),
            "phase": self.state.get("phase"),
            "error_code": self.error_code,
            "message": self.message,
            "last_signal": self.last_signal,
            "journal_error": self.journal_error,
        }
