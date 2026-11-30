import ctypes
from ctypes import wintypes
from types import SimpleNamespace

from PIL import Image, ImageDraw

from cennik.worker.automation import END, MAGIC, TRADING_COLOR, CycleWindows, Signal


TOKEN = "123456abcdef"
TARGET = {"hwnd": 42}


def marker(size, *, nonce=456, stride=10):
    def digits(value):
        values = [int(x, 16) for x in f"{value:08x}"]
        values.append(sum(values) % 16)
        return [tuple(16+14*x for x in values[i:i+3]) for i in (0, 3, 6)]

    state = (224, 44, 30)
    colors = [MAGIC, (0x12, 0x34, 0x56), (0xab, 0xcd, 0xef), state,
              tuple(255-v for v in state), END, TRADING_COLOR, *digits(123), *digits(nonce)]
    image = Image.new("RGB", size, "black")
    draw = ImageDraw.Draw(image)
    for i, color in enumerate(colors):
        draw.rectangle((12+i*stride, 12, 11+(i+1)*stride, 11+stride), fill=color)
    return image


def reader():
    backend = object.__new__(CycleWindows)
    backend.c, backend.w = ctypes, wintypes
    def origin(_, ptr):
        ptr._obj.x, ptr._obj.y = 100, 50
        return 1
    def rectangle(_, ptr):
        ptr._obj.right, ptr._obj.bottom = 1000, 600
        return 1
    backend.user = SimpleNamespace(IsIconic=lambda _: False, ClientToScreen=origin,
        GetClientRect=rectangle, WindowFromPoint=lambda _: 42, IsChild=lambda *_: False,
        SetThreadDpiAwarenessContext=lambda _: None)
    return backend


def test_obscured_left_uses_fresh_right_marker_and_prefers_it_next_time():
    backend = reader()
    seen = []
    nonce = [456]
    def capture(box):
        seen.append(box)
        size = (box[2]-box[0], box[3]-box[1])
        return marker(size, nonce=nonce[0]) if box[0] == 940 else Image.new("RGB", size)
    backend.capture_region = capture
    assert backend.signal(TARGET, TOKEN) == Signal(8, 2, 1, 123, 456)
    assert backend.signal_region == "right"
    nonce[0] = 457
    seen.clear()
    assert backend.signal(TARGET, TOKEN) == Signal(8, 2, 1, 123, 457)
    assert seen == [(940, 50, 1100, 86)]


def test_covered_marker_is_rejected_and_last_good_signal_is_never_reused():
    backend = reader()
    backend.capture_region = lambda box: marker((box[2]-box[0], box[3]-box[1]))
    assert backend.signal(TARGET, TOKEN) is not None
    backend.user.WindowFromPoint = lambda _: 99
    assert backend.signal(TARGET, TOKEN) is None
    backend.user.WindowFromPoint = lambda _: 42
    backend.capture_region = lambda box: Image.new("RGB", (box[2]-box[0], box[3]-box[1]))
    assert backend.signal(TARGET, TOKEN) is None
    assert "продолжу автоматически" in backend.last_problem


def test_scaled_old_marker_uses_legacy_search_without_accepting_partial_identity():
    backend = reader()
    backend.capture_region = lambda box: marker((box[2]-box[0], box[3]-box[1]), stride=24)
    assert backend.signal(TARGET, TOKEN) == Signal(8, 2, 1, 123, 456)
    assert backend.signal_region == "legacy"


def test_redundant_marker_cannot_bypass_token_or_checksum():
    backend = reader()
    def capture(box):
        image = marker((box[2]-box[0], box[3]-box[1]))
        ImageDraw.Draw(image).rectangle((132, 12, 141, 21), fill="black")
        return image
    backend.capture_region = capture
    assert backend.signal(TARGET, TOKEN) is None
    backend.capture_region = lambda box: marker((box[2]-box[0], box[3]-box[1]))
    assert backend.signal(TARGET, "000000000000") is None
