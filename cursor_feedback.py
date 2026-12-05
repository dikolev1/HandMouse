"""Experimental cursor appearance and gesture hold feedback on Windows."""
import ctypes as c
from ctypes import wintypes as w
import logging
import math
import sys
import threading
import time

log = logging.getLogger("hand_mouse")


FEEDBACK_OPTIONS = {
    "inertia": "Tilt the arrow slightly as the pointer moves",
    "mirror": "Mirror the Windows arrow for the left main hand",
    "close_ring": "Close window countdown ring",
    "close_shake": "Shake the pointer during Close window",
    "camera_ring": "Camera & log countdown ring",
    "enable_ring": "Turn gestures on countdown and result",
    "disable_ring": "Turn gestures off countdown and result",
    "squeeze": "Squeeze animation when a gesture activates",
    "volume_meter": "Show a volume gauge to the left of the pointer",
}

COLORS = {
    "red": ("#ff4646", "#812d36"),
    "blue": ("#459eff", "#25446b"),
    "yellow": ("#ffd447", "#77632c"),
    "green": ("#44e688", "#276643"),
}


def draw_volume_meter(draw, center, level):
    """Fill the left semicircle from bottom to top as volume increases."""
    radius = 32
    bounds = (center - radius, center - radius, center + radius, center + radius)
    draw.arc(bounds, 90, 270, fill="#172331", width=7)
    end = 90 + 180 * level
    red, amber, green = (255, 70, 70), (255, 210, 66), (68, 230, 136)
    for start in range(90, 270, 3):
        progress = (start - 90) / 177
        first, second = (red, amber) if progress < 0.5 else (amber, green)
        weight = 2 * progress if progress < 0.5 else 2 * progress - 1
        color = tuple(round(a + (b - a) * weight) for a, b in zip(first, second))
        dark = tuple(round(channel * 0.36) for channel in color)
        draw.arc(bounds, start, start + 3, fill=dark, width=4)
        if start < end:
            draw.arc(bounds, start, min(start + 3, end), fill=color, width=4)

    for percent in range(0, 101, 10):
        angle = math.radians(90 + 180 * percent / 100)
        dx, dy = math.cos(angle), math.sin(angle)
        major = percent in (0, 50, 100)
        inner = radius - (10 if major else 5)
        outer = radius + 5 if major else radius - 1
        draw.line((round(center + inner * dx), round(center + inner * dy),
                   round(center + outer * dx), round(center + outer * dy)),
                  fill="#000000", width=1)


class GestureSwitchFeedback:
    """Read the existing on/off timers without changing recognition."""
    def __init__(self):
        self.wake_armed = False
        self.result = None

    def update(self, engine, now, visible_pair, prefs, stop_hold):
        wake = engine.wake
        armed = engine.gestures_off and (
            (wake.phase == "hold" and wake.ready) or wake.phase in ("opening", "release"))
        changed = engine.gestures_changed
        source = getattr(engine, "gestures_change_source", None)
        result = None
        if changed == "on" and source == "fists 1-3 s / open palms 1 s":
            result = ("enable_ring", "green")
        elif changed == "off" and source == "two fists":
            result = ("disable_ring", "red")
        elif engine.gestures_off and (wake.feedback == "overheld" or (self.wake_armed and not armed)):
            result = ("enable_ring", "red")
        self.wake_armed = armed
        if result:
            self.result = (*result, now + 0.2)
        if self.result:
            option, color, deadline = self.result
            if now < deadline and prefs[option]:
                return color, 1.0
            if now >= deadline:
                self.result = None
        if armed and prefs["enable_ring"]:
            if wake.phase == "hold":
                fraction = (now - wake.since - 1) / 2
            elif wake.phase == "opening":
                fraction = 1 - (wake.deadline - now) / 0.7
            else:
                fraction = 0 if wake.since is None else now - wake.since
            return "yellow", max(0.0, min(1.0, fraction))
        if visible_pair and engine.both_fists_since is not None and prefs["disable_ring"]:
            return "yellow", min(1.0, (now - engine.both_fists_since) / stop_hold)
        return None


def api(dll, name, result, *args):
    function = getattr(dll, name)
    function.argtypes, function.restype = args, result
    return function


class IconInfo(c.Structure):
    _fields_ = [("icon", w.BOOL), ("x", w.DWORD), ("y", w.DWORD),
                ("mask", w.HANDLE), ("color", w.HANDLE)]


class Bitmap(c.Structure):
    _fields_ = [("kind", w.LONG), ("width", w.LONG), ("height", w.LONG),
                ("stride", w.LONG), ("planes", w.WORD), ("bits", w.WORD),
                ("data", c.c_void_p)]


def mirror_rows(data, width, height, stride, depth):
    output = bytearray(data)
    for y in range(height):
        start = y * stride
        row = data[start:start + stride]
        if depth == 1:
            for x in range(width):
                source = width - 1 - x
                bit = (row[source // 8] >> (7 - source % 8)) & 1
                index, flag = start + x // 8, 128 >> (x % 8)
                output[index] = (output[index] & ~flag) | (flag if bit else 0)
        elif depth in (8, 16, 24, 32):
            size = depth // 8
            output[start:start + width * size] = b"".join(
                row[x:x + size] for x in range((width - 1) * size, -1, -size))
        else:
            raise ValueError(f"Unsupported cursor bitmap depth {depth}")
    return bytes(output)


def rotate_rows(data, width, height, stride, depth, angle, hotspot, padding, monochrome=False):
    from PIL import Image

    mode = {1: "1", 24: "RGB", 32: "RGBA"}[depth]
    sampling = Image.Resampling.BICUBIC if depth == 32 else Image.Resampling.NEAREST
    center = tuple(value + padding + 0.5 for value in hotspot)
    source = Image.frombytes(mode, (width, height), data, "raw", mode, stride)

    def rotate_layer(layer, fill):
        padded = Image.new(mode, (layer.width + 2 * padding, layer.height + 2 * padding), fill)
        padded.paste(layer, (padding, padding))
        return padded.rotate(-angle, sampling, center=center, fillcolor=fill)

    if monochrome:
        # A classic cursor has stacked AND and XOR masks. Pad each around its own hotspot.
        split = height // 2
        upper = rotate_layer(source.crop((0, 0, width, split)), 1)
        lower = rotate_layer(source.crop((0, split, width, height)), 0)
        image = Image.new(mode, (upper.width, upper.height + lower.height))
        image.paste(upper, (0, 0))
        image.paste(lower, (0, upper.height))
    else:
        fill = 1 if depth == 1 else (0,) * len(mode)
        image = rotate_layer(source, fill)
    packed = image.tobytes()
    row_size = (image.width * depth + 7) // 8
    stride = (row_size + 1) & ~1  # CreateBitmap expects word-aligned rows.
    data = b"".join(packed[i:i + row_size].ljust(stride, b"\0")
                    for i in range(0, len(packed), row_size))
    return data, image.width, image.height


class PointerTilt:
    """Visual lean derived from delivered pointer positions, not hand coordinates."""
    def __init__(self):
        self.position = None
        self.last = None
        self.angle = 0.0

    def update(self, position, now, left, enabled):
        previous, last = self.position, self.last
        self.position, self.last = position, now
        if not enabled:
            self.angle = 0.0
            return 0
        dt = 0.03 if last is None else min(0.12, max(0.001, now - last))
        target = 0.0
        if previous is not None and position is not None:
            dx, dy = position[0] - previous[0], position[1] - previous[1]
            speed = math.hypot(dx, dy) / dt
            if speed > 90:
                direction = math.degrees(math.atan2(dy, dx))
                neutral = -60 if left else -120
                difference = (direction - neutral + 180) % 360 - 180
                strength = min(1.0, (speed - 90) / 1700)
                target = max(-16.0, min(16.0, difference * 0.35)) * strength
        response = 0.09 if target == 0.0 else 0.065
        self.angle += (target - self.angle) * (1 - math.exp(-dt / response))
        return round(self.angle / 2) * 2


class WindowsPointer:
    NORMAL = 32512

    def __init__(self):
        self.user = c.WinDLL("user32", use_last_error=True)
        self.gdi = c.WinDLL("gdi32", use_last_error=True)
        u, g = self.user, self.gdi
        self.load = api(u, "LoadCursorW", w.HANDLE, w.HINSTANCE, c.c_void_p)
        self.copy = api(u, "CopyIcon", w.HANDLE, w.HANDLE)
        self.destroy = api(u, "DestroyCursor", w.BOOL, w.HANDLE)
        self.replace = api(u, "SetSystemCursor", w.BOOL, w.HANDLE, w.DWORD)
        self.info = api(u, "GetIconInfo", w.BOOL, w.HANDLE, c.POINTER(IconInfo))
        self.create = api(u, "CreateIconIndirect", w.HANDLE, c.POINTER(IconInfo))
        self.describe = api(g, "GetObjectW", c.c_int, w.HANDLE, c.c_int, c.c_void_p)
        self.read = api(g, "GetBitmapBits", w.LONG, w.HANDLE, w.LONG, c.c_void_p)
        self.write = api(g, "SetBitmapBits", w.LONG, w.HANDLE, w.DWORD, c.c_void_p)
        self.delete = api(g, "DeleteObject", w.BOOL, w.HANDLE)
        self.new_bitmap = api(g, "CreateBitmap", w.HANDLE, c.c_int, c.c_int,
                              w.UINT, w.UINT, c.c_void_p)
        self.original = None
        self.appearance = (False, 0)

    def transform(self, cursor, left, angle):
        info = IconInfo()
        if not self.info(cursor, c.byref(info)):
            raise c.WinError(c.get_last_error())
        bitmaps = [info.mask, info.color]
        monochrome = not info.color
        padding = 0
        try:
            width = 0
            for plane in ("mask", "color"):
                handle = getattr(info, plane)
                if not handle:
                    continue
                bitmap = Bitmap()
                if not self.describe(handle, c.sizeof(bitmap), c.byref(bitmap)):
                    raise c.WinError(c.get_last_error())
                width = bitmap.width
                length = bitmap.stride * bitmap.height
                buffer = c.create_string_buffer(length)
                if self.read(handle, length, buffer) != length:
                    raise OSError("Could not read cursor bitmap")
                data = buffer.raw
                hotspot = (width - 1 - info.x if left else info.x, info.y)
                if left:
                    data = mirror_rows(data, width, bitmap.height, bitmap.stride, bitmap.bits)
                if angle:
                    plane_height = bitmap.height // 2 if monochrome else bitmap.height
                    padding = math.ceil(max(width, plane_height) * math.sin(math.radians(abs(angle)))) + 2
                    data, expanded_width, expanded_height = rotate_rows(
                        data, width, bitmap.height, bitmap.stride, bitmap.bits, angle,
                        hotspot, padding, monochrome)
                    expanded = self.new_bitmap(expanded_width, expanded_height, bitmap.planes,
                                               bitmap.bits, c.create_string_buffer(data))
                    if not expanded:
                        raise OSError("Could not allocate padded cursor bitmap")
                    bitmaps.append(expanded)
                    setattr(info, plane, expanded)
                elif self.write(handle, length, c.create_string_buffer(data)) != length:
                    raise OSError("Could not write cursor bitmap")
            info.x = (width - 1 - info.x if left else info.x) + padding
            info.y += padding
            info.icon = False
            return self.create(c.byref(info))
        finally:
            for handle in bitmaps:
                if handle:
                    self.delete(handle)

    def restore(self):
        if self.original is not None:
            saved, self.original = self.original, None
            if not self.replace(saved, self.NORMAL):
                self.user.SystemParametersInfoW(0x0057, 0, None, 0)
        self.appearance = (False, 0)

    def update(self, left, angle=0):
        appearance = (left, angle)
        if appearance == self.appearance:
            return
        if left or angle:
            if self.original is None:
                source = self.load(None, self.NORMAL)
                self.original = self.copy(source)
                if not self.original:
                    raise c.WinError(c.get_last_error())
            changed = self.transform(self.original, left, angle)
            if not changed or not self.replace(changed, self.NORMAL):
                raise c.WinError(c.get_last_error())
        else:
            self.restore()
        self.appearance = appearance


class CursorFeedback:
    def __init__(self):
        self.state = (None, 0.0, 0.0, False, False)
        self.volume = (None, 0.0)
        self.pulse_at = -math.inf
        self.squeeze_enabled = True
        self.stop = threading.Event()
        self.thread = None
        self.pointer = None
        self.tilt = PointerTilt()
        self.pointer_failed = False

    def follow_pointer(self, side, position, enabled, now):
        if sys.platform != "win32" or self.pointer_failed:
            return
        left = side == "left"
        angle = self.tilt.update(position, now, left, enabled)
        if self.pointer is None and not (left or angle):
            return
        try:
            if self.pointer is None:
                self.pointer = WindowsPointer()
            self.pointer.update(left, angle)
        except Exception:
            log.exception("Could not update cursor appearance")
            self.pointer_failed = True
            if self.pointer is not None:
                self.pointer.restore()

    def show(self, color=None, fraction=0.0, shake=False, latch=False):
        self.state = (color, fraction, time.monotonic(), shake, latch)
        if color or shake:
            self._start()

    def show_volume(self, level):
        fraction = None if level is None else round(max(0.0, min(1.0, level)), 2)
        self.volume = fraction, time.monotonic()
        if fraction is not None:
            self._start()

    def squeeze(self):
        if self.squeeze_enabled:
            self.pulse_at = time.monotonic()
            self._start()

    def _start(self):
        if self.thread is None and sys.platform == "win32":
            self.thread = threading.Thread(target=self._run, daemon=True, name="cursor-feedback")
            self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=1.0)
        if self.pointer is not None:
            self.pointer.restore()

    def _run(self):
        try:
            self._overlay()
        except Exception:
            log.exception("Cursor feedback overlay failed")

    def _overlay(self):
        import struct
        from PIL import Image, ImageDraw

        u, g = c.WinDLL("user32"), c.WinDLL("gdi32")
        api(u, "SetThreadDpiAwarenessContext", c.c_void_p, c.c_void_p)(-4)
        get_pos = api(u, "GetCursorPos", w.BOOL, c.POINTER(w.POINT))
        set_pos = api(u, "SetCursorPos", w.BOOL, c.c_int, c.c_int)
        create = api(u, "CreateWindowExW", w.HANDLE, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                     c.c_int, c.c_int, c.c_int, c.c_int, w.HANDLE, w.HANDLE, w.HANDLE, c.c_void_p)
        show = api(u, "ShowWindow", w.BOOL, w.HANDLE, c.c_int)
        destroy = api(u, "DestroyWindow", w.BOOL, w.HANDLE)
        update = api(u, "UpdateLayeredWindow", w.BOOL, w.HANDLE, w.HDC, c.POINTER(w.POINT),
                     c.POINTER(w.SIZE), w.HDC, c.POINTER(w.POINT), w.DWORD, c.c_void_p, w.DWORD)
        new_dc = api(g, "CreateCompatibleDC", w.HDC, w.HDC)
        new_bitmap = api(g, "CreateDIBSection", w.HANDLE, w.HDC, c.c_void_p, w.UINT,
                         c.POINTER(c.c_void_p), w.HANDLE, w.DWORD)
        select = api(g, "SelectObject", w.HANDLE, w.HDC, w.HANDLE)
        delete_bitmap = api(g, "DeleteObject", w.BOOL, w.HANDLE)
        delete_dc = api(g, "DeleteDC", w.BOOL, w.HDC)
        peek = api(u, "PeekMessageW", w.BOOL, c.POINTER(w.MSG), w.HANDLE, w.UINT, w.UINT, w.UINT)
        dispatch = api(u, "DispatchMessageW", c.c_ssize_t, c.POINTER(w.MSG))

        edge = 80
        center = edge // 2
        # Layered, click-through, topmost, tool window, and no activation.
        hwnd = create(0x080800A8, "Static", "Hand Mouse gesture feedback", 0x80000000,
                      0, 0, edge, edge, None, None, None, None)
        if not hwnd:
            raise OSError("Could not create cursor feedback window")
        dc = new_dc(None)
        bitmap = old_bitmap = None
        visible = False
        shifted = base = None
        completion_until = 0.0
        completion_stamp = completion_color = None
        try:
            header = c.create_string_buffer(struct.pack(
                "<IiiHHIIiiII", 40, edge, -edge, 1, 32, 0, 0, 0, 0, 0, 0))
            pixels = c.c_void_p()
            bitmap = new_bitmap(dc, header, 0, c.byref(pixels), None, 0)
            if not bitmap:
                raise OSError("Could not allocate cursor feedback bitmap")
            old_bitmap = select(dc, bitmap)
            blend = c.create_string_buffer(bytes((0, 0, 255, 1)))
            size, origin, point, message = w.SIZE(edge, edge), w.POINT(), w.POINT(), w.MSG()
            rendered = None

            while not self.stop.is_set():
                while peek(c.byref(message), None, 0, 0, 1):
                    dispatch(c.byref(message))
                get_pos(c.byref(point))
                current = (point.x, point.y)
                color, fraction, stamp, shake, latch = self.state
                now = time.monotonic()
                if color and latch and fraction == 1 and stamp != completion_stamp:
                    completion_stamp, completion_color = stamp, color
                    completion_until = now + 0.12
                if now - stamp > 0.35:
                    color, shake = None, False
                elif not color and now < completion_until:
                    color, fraction = completion_color, 1.0
                if shifted is not None and current == shifted:
                    current = base
                elif shifted is not None:
                    shifted = base = None
                volume, volume_stamp = self.volume
                if now - volume_stamp > 0.35:
                    volume = None
                pulse_age = now - self.pulse_at
                pulse = self.squeeze_enabled and 0 <= pulse_age < 0.16
                inset = round(5 * math.sin(math.pi * pulse_age / 0.16)) if pulse else 0
                if color or shake or pulse or volume is not None:
                    x, y = current
                    offset = round(2 * math.sin(now * 44)) if shake and fraction < 1 else 0
                    if offset or shifted is not None:
                        target = (x + offset, y)
                        if target != (point.x, point.y):
                            set_pos(*target)
                        base, shifted = (current, target) if offset else (None, None)
                    drawing = (color, fraction, inset, pulse, volume)
                    if rendered != drawing:
                        picture = Image.new("RGBA", (edge, edge))
                        draw = ImageDraw.Draw(picture)
                        if volume is not None:
                            draw_volume_meter(draw, center, volume)
                        inner_radius = 20 - inset
                        bounds = (center - inner_radius, center - inner_radius,
                                  center + inner_radius, center + inner_radius)
                        if color:
                            accent, track = COLORS[color]
                            draw.ellipse(bounds, outline=track, width=3)
                            if fraction >= 1:
                                draw.ellipse(bounds, outline=accent, width=4)
                            elif fraction > 0:
                                draw.arc(bounds, -90, -90 + 360 * fraction, fill=accent, width=4)
                        elif pulse:
                            draw.ellipse(bounds, outline="#233449", width=3)
                            draw.ellipse(bounds, outline="#e8f3ff", width=1)
                        c.memmove(pixels, picture.tobytes("raw", "BGRA"), edge * edge * 4)
                        rendered = drawing
                    position = w.POINT(x - edge // 2, y - edge // 2)
                    update(hwnd, None, c.byref(position), c.byref(size), dc, c.byref(origin), 0, blend, 2)
                    if not visible:
                        show(hwnd, 4)  # SW_SHOWNOACTIVATE
                        visible = True
                else:
                    if shifted is not None:
                        set_pos(*base)
                        shifted = base = None
                    if visible:
                        show(hwnd, 0)
                        visible = False
                self.stop.wait(0.016 if visible else 0.05)
        finally:
            if shifted is not None and get_pos(c.byref(point)) and (point.x, point.y) == shifted:
                set_pos(*base)
            if old_bitmap:
                select(dc, old_bitmap)
            if bitmap:
                delete_bitmap(bitmap)
            if dc:
                delete_dc(dc)
            destroy(hwnd)
