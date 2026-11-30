"""Capture only a desktop rectangle, including windows drawn over it."""

from __future__ import annotations


class DesktopRegionCapture:
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w

        self.c, self.w = c, w
        self.user = c.WinDLL("user32", use_last_error=True)
        self.gdi = c.WinDLL("gdi32", use_last_error=True)

        class BitmapInfoHeader(c.Structure):
            _fields_ = [("size", w.DWORD), ("width", w.LONG), ("height", w.LONG),
                        ("planes", w.WORD), ("bits", w.WORD), ("compression", w.DWORD),
                        ("image_size", w.DWORD), ("x_ppm", w.LONG), ("y_ppm", w.LONG),
                        ("colors_used", w.DWORD), ("colors_important", w.DWORD)]

        class BitmapInfo(c.Structure):
            _fields_ = [("header", BitmapInfoHeader), ("colors", w.DWORD * 1)]

        self.bitmap_info = BitmapInfo
        self.user.GetDC.argtypes = [w.HWND]
        self.user.GetDC.restype = w.HDC
        self.user.ReleaseDC.argtypes = [w.HWND, w.HDC]
        self.gdi.CreateCompatibleDC.argtypes = [w.HDC]
        self.gdi.CreateCompatibleDC.restype = w.HDC
        self.gdi.CreateDIBSection.argtypes = [w.HDC, c.POINTER(BitmapInfo), w.UINT,
                                            c.POINTER(c.c_void_p), w.HANDLE, w.DWORD]
        self.gdi.CreateDIBSection.restype = w.HBITMAP
        self.gdi.SelectObject.argtypes = [w.HDC, w.HANDLE]
        self.gdi.SelectObject.restype = w.HANDLE
        self.gdi.BitBlt.argtypes = [w.HDC, c.c_int, c.c_int, c.c_int, c.c_int,
                                   w.HDC, c.c_int, c.c_int, w.DWORD]
        self.gdi.BitBlt.restype = w.BOOL
        self.gdi.DeleteObject.argtypes = [w.HANDLE]
        self.gdi.DeleteDC.argtypes = [w.HDC]
        self.gdi.GdiFlush.argtypes = []
        self.gdi.GdiFlush.restype = w.BOOL

    def grab(self, bbox):
        from PIL import Image

        left, top, right, bottom = bbox
        width, height = right-left, bottom-top
        if width <= 0 or height <= 0:
            raise ValueError("Empty capture rectangle")
        c, user, gdi = self.c, self.user, self.gdi
        desktop = user.GetDC(None)
        memory = bitmap = previous = None
        try:
            if not desktop:
                raise OSError("Cannot read desktop")
            memory = gdi.CreateCompatibleDC(desktop)
            if not memory:
                raise OSError("Cannot create capture context")
            info = self.bitmap_info()
            info.header.size = c.sizeof(info.header)
            info.header.width, info.header.height = width, -height
            info.header.planes, info.header.bits = 1, 32
            bits = c.c_void_p()
            bitmap = gdi.CreateDIBSection(desktop, c.byref(info), 0, c.byref(bits), None, 0)
            if not bitmap or not bits.value:
                raise OSError("Cannot create capture bitmap")
            previous = gdi.SelectObject(memory, bitmap)
            if not previous or previous == c.c_void_p(-1).value:
                previous = None
                raise OSError("Cannot select capture bitmap")
            # CAPTUREBLT includes covering windows: this must never read through
            # an occluder. Flush GDI before accessing the DIB memory.
            # https://learn.microsoft.com/windows/win32/api/wingdi/nf-wingdi-createdibsection
            if not gdi.BitBlt(memory, 0, 0, width, height, desktop, left, top, 0x40CC0020):
                raise OSError("Cannot capture desktop rectangle")
            if not gdi.GdiFlush():
                raise OSError("Cannot finish desktop capture")
            return Image.frombytes("RGB", (width, height), c.string_at(bits, width*height*4), "raw", "BGRX")
        finally:
            if previous:
                gdi.SelectObject(memory, previous)
            if bitmap:
                gdi.DeleteObject(bitmap)
            if memory:
                gdi.DeleteDC(memory)
            if desktop:
                user.ReleaseDC(None, desktop)
