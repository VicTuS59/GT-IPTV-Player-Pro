# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later

from collections import OrderedDict
import os
import re
import threading
import time
import weakref

from .artwork_cache import ArtworkCacheBusy, PICON_CACHE
from .alpha_artwork import prepare_alpha, prepared_destination, source_identity
from .source_loader import NATIVE_TIMER_ERRORS, SourceLoader, connect_timer, start_timer, stop_timer
from .artwork_file import decode_identity
from .graphics_policy import cache_budget, wallpaper_size, wallpaper_path, window_path

try:
    from Tools.LoadPixmap import LoadPixmap
except ImportError:
    LoadPixmap = None

try:
    from Components.Pixmap import Pixmap
except ImportError:  # Source-side skin tests run without Enigma2 components.
    Pixmap = None

try:
    from enigma import ePicLoad
except ImportError:  # ePicLoad is absent on a few minimal Enigma2 images.
    ePicLoad = None

try:
    from enigma import eTimer
except ImportError:
    eTimer = None


_BACKGROUND_CACHE = OrderedDict()
_DECODE_INFLIGHT = {}
_DECODE_RETIRED = []
_DECODE_RETIRE_RESERVE = [None, None, None, None]
_DECODE_RETIRE_TIMER = None
_DECODE_RETIRE_CONNECTION = None
_BACKGROUND_CACHE_LIMIT = 64
_BACKGROUND_CACHE_DEFAULT_BYTES = 32 * 1024 * 1024
_BACKGROUND_CACHE_MAX_BYTES = 96 * 1024 * 1024
_BACKGROUND_CACHE_MAX_PIXELS = _BACKGROUND_CACHE_MAX_BYTES // 4
_BACKGROUND_CACHE_UHD_PIXELS = 3840 * 2160
_BACKGROUND_CACHE_BUDGET_BYTES = [_BACKGROUND_CACHE_DEFAULT_BYTES]
_BACKGROUND_CACHE_UHD_CONFIGURED = [False]
_BACKGROUND_CACHE_RECHECK_AT = [0.0]
_BACKGROUND_CACHE_BYTES = [0]
_BACKGROUND_CACHE_PIXELS = [0]
_BACKGROUND_MEMORY = [None, None]
_BACKGROUND_DESKTOP_PIXELS = [1920 * 1080]
_BACKGROUND_READY_TIMEOUT_MS = 750
_COVER_MAX_PIXELS = 24 * 1024 * 1024
_BACKGROUND_MEMORY_RESERVE_BYTES = 64 * 1024 * 1024
_CACHE_MAINTENANCE_TIMER = None
_CACHE_MAINTENANCE_CONNECTION = None
_CACHE_MAINTENANCE_TOKEN = None
_ALPHA_PREPARER = None
_ALPHA_PENDING_LIMIT = 64


def cover_decode_size(width, height, ratio):
    """Smallest integer surface covering the widget, independent of source GCD."""
    width, height = max(1, int(width)), max(1, int(height))
    rw, rh = [int(value) for value in ratio]
    if not 0 < rw <= 65536 or not 0 < rh <= 65536:
        raise ValueError("invalid cover ratio")
    if width * rh >= height * rw:
        result = (width, (width * rh + rw - 1) // rw)
    else:
        result = ((height * rw + rh - 1) // rh, height)
    if result[0] * result[1] > _COVER_MAX_PIXELS:
        raise ValueError("cover surface exceeds pixel budget")
    return result


def _release_native_decoders(*args):
    _DECODE_RETIRED.clear()
    _DECODE_RETIRE_RESERVE[1] = _DECODE_RETIRE_RESERVE[3] = None
    _DECODE_RETIRE_RESERVE[0] = _DECODE_RETIRE_RESERVE[2] = None


def _remember_weak_member(members, owner):
    """Return the prehashed reference that cleanup can discard directly."""
    members_ref = weakref.ref(members)

    def remove(reference):
        group = members_ref()
        if group is not None:
            group.discard(reference)

    reference = weakref.ref(owner, remove)
    try:
        members.add(reference)
    except MemoryError:
        members.discard(reference)
        raise
    return reference


def _retire_native_decoder(picload, connection):
    """Release the signal emitter after its native callback has returned."""
    global _DECODE_RETIRE_TIMER, _DECODE_RETIRE_CONNECTION
    try:
        _DECODE_RETIRED.append((picload, connection))
    except MemoryError:
        # Keep the emitter and signal connection alive in preallocated slots.
        _DECODE_RETIRE_RESERVE[3] = _DECODE_RETIRE_RESERVE[1]
        _DECODE_RETIRE_RESERVE[2] = _DECODE_RETIRE_RESERVE[0]
        _DECODE_RETIRE_RESERVE[0] = picload
        _DECODE_RETIRE_RESERVE[1] = connection
    try:
        if _DECODE_RETIRE_TIMER is None and eTimer is not None:
            _DECODE_RETIRE_TIMER = eTimer()
            _DECODE_RETIRE_CONNECTION = connect_timer(_DECODE_RETIRE_TIMER, _release_native_decoders)
        if start_timer(_DECODE_RETIRE_TIMER, 0):
            return
    except NATIVE_TIMER_ERRORS:
        pass
    stop_timer(_DECODE_RETIRE_TIMER)
    _DECODE_RETIRE_TIMER = _DECODE_RETIRE_CONNECTION = None
    # Keep the most recent emitters alive even without a working GUI timer.
    try:
        del _DECODE_RETIRED[:-2]
    except MemoryError:
        pass

_SCREEN_ART_FAMILIES = {
    "global-neon-v0912.png": "screen-global-r89",
    "accounts-neon-v0912.png": "screen-accounts-r89",
    "dashboard-neon-r96.png": "screen-dashboard-r89",
    "live-category-background-r84.png": "screen-live-category-r89",
    "live-guide-background-r83.png": "screen-live-guide-r89",
    "screen-cinematic-glass-r90.png": "screen-cinematic-glass-r90",
    "screen-settings-glass-r90.png": "screen-settings-glass-r90",
    "screen-source-glass-r90.png": "screen-source-glass-r90",
    "screen-continue-glass-r91.png": "screen-continue-glass-r91",
    "screen-favorites-glass-r91.png": "screen-favorites-glass-r91",
}


def _screen_wallpaper_for_desktop(path, width, height):
    """Resolve native SD/HD/FHD/UHD art, including optimized opaque JPEGs."""
    return wallpaper_path(path, width, height)


def _cache_get(key):
    try:
        _cache_prepare_uhd(0)
        cached = _BACKGROUND_CACHE.get(key)
        if cached is not None:
            _BACKGROUND_CACHE.move_to_end(key)
            return cached[0]
    except MemoryError:
        clear_memory_cache()
    return None


def _cache_drop(key):
    cached = _BACKGROUND_CACHE.pop(key, None)
    if cached is not None:
        _BACKGROUND_CACHE_BYTES[0] -= cached[1]
        _BACKGROUND_CACHE_PIXELS[0] -= cached[2]
    if not _BACKGROUND_CACHE:
        _stop_cache_maintenance()


def _stop_cache_maintenance():
    global _CACHE_MAINTENANCE_TIMER, _CACHE_MAINTENANCE_CONNECTION, _CACHE_MAINTENANCE_TOKEN
    # A native stop can fail or leave a timeout already queued for delivery.
    timer, _CACHE_MAINTENANCE_TIMER = _CACHE_MAINTENANCE_TIMER, None
    _CACHE_MAINTENANCE_TOKEN = None
    stop_timer(timer)
    _CACHE_MAINTENANCE_CONNECTION = None


def clear_memory_cache():
    """Release shared decoded artwork when the plugin's root screen closes.

    Page widgets and in-flight decoders retain their own lifecycle. This only
    drops reusable cache references, and never deletes downloaded artwork.
    """
    _BACKGROUND_CACHE.clear()
    _BACKGROUND_CACHE_BYTES[0] = 0
    _BACKGROUND_CACHE_PIXELS[0] = 0
    _BACKGROUND_CACHE_RECHECK_AT[0] = 0.0
    _stop_cache_maintenance()


def _cache_prepare_uhd(pixels):
    """Recheck pressure for all images, including after leaving a UHD page."""
    now = time.monotonic()
    newly_uhd = pixels >= _BACKGROUND_CACHE_UHD_PIXELS and not _BACKGROUND_CACHE_UHD_CONFIGURED[0]
    if not newly_uhd and now < _BACKGROUND_CACHE_RECHECK_AT[0]:
        return
    if pixels >= _BACKGROUND_CACHE_UHD_PIXELS:
        _BACKGROUND_CACHE_UHD_CONFIGURED[0] = True
    _BACKGROUND_CACHE_RECHECK_AT[0] = now + 5.0
    try:
        with open("/proc/meminfo", "r") as handle:
            lines = handle.read(65536).splitlines()
        memory = {}
        for line in lines:
            fields = line.split()
            if (
                len(fields) == 3
                and fields[0] in ("MemTotal:", "MemAvailable:")
                and fields[2] == "kB"
            ):
                memory[fields[0]] = int(fields[1]) * 1024
        total = memory["MemTotal:"]
        available = memory["MemAvailable:"]
        if total <= 0 or not 0 <= available <= total:
            return
    except (IOError, OSError, KeyError, TypeError, ValueError, OverflowError):
        _BACKGROUND_MEMORY[:] = [None, None]
        _BACKGROUND_CACHE_BUDGET_BYTES[0] = min(
            _BACKGROUND_CACHE_BUDGET_BYTES[0], cache_budget(_BACKGROUND_DESKTOP_PIXELS[0]))
        _cache_trim()
        return
    _BACKGROUND_MEMORY[:] = [total, available]
    # SD/HD/FHD use 8/16/32 MiB. UHD uses at most 32/64/96 MiB by total
    # RAM, and all profiles shrink with MemAvailable while keeping a 64 MiB
    # reserve. Existing cached bytes are credited once to avoid oscillation.
    _BACKGROUND_CACHE_BUDGET_BYTES[0] = cache_budget(
        _BACKGROUND_DESKTOP_PIXELS[0], total, available, _BACKGROUND_CACHE_BYTES[0])
    _cache_trim()


def _cache_maintenance(token):
    if token is not _CACHE_MAINTENANCE_TOKEN:
        return
    timer = _CACHE_MAINTENANCE_TIMER
    if _BACKGROUND_CACHE:
        try:
            _cache_prepare_uhd(0)
        except MemoryError:
            pass  # Access to cached artwork still checks memory pressure.
        else:
            if _BACKGROUND_CACHE and start_timer(timer, 5000):
                return
    connection = _CACHE_MAINTENANCE_CONNECTION
    _stop_cache_maintenance()
    _retire_native_decoder(timer, connection)


def _arm_cache_maintenance():
    global _CACHE_MAINTENANCE_TIMER, _CACHE_MAINTENANCE_CONNECTION, _CACHE_MAINTENANCE_TOKEN
    if eTimer is None or not _BACKGROUND_CACHE:
        return
    if _CACHE_MAINTENANCE_TIMER is None:
        timer = None
        try:
            token = object()
            timer = eTimer()
            connection = connect_timer(timer, lambda: _cache_maintenance(token))
        except NATIVE_TIMER_ERRORS:
            stop_timer(timer)
            return
        _CACHE_MAINTENANCE_TIMER = timer
        _CACHE_MAINTENANCE_CONNECTION = connection
        _CACHE_MAINTENANCE_TOKEN = token
    else:
        try:
            if _CACHE_MAINTENANCE_TIMER.isActive():
                return
        except NATIVE_TIMER_ERRORS:
            pass
    if not start_timer(_CACHE_MAINTENANCE_TIMER, 5000):
        _stop_cache_maintenance()


def _cache_trim():
    budget = _BACKGROUND_CACHE_BUDGET_BYTES[0]
    while (
        len(_BACKGROUND_CACHE) > _BACKGROUND_CACHE_LIMIT
        or _BACKGROUND_CACHE_BYTES[0] > budget
        or _BACKGROUND_CACHE_PIXELS[0] > budget // 4
    ):
        # Large page surfaces may borrow unused space, but cannot pin the
        # entire pool once poster cards arrive. Keep at least a quarter for
        # small artwork (two visible 14-card pages at FHD).
        large = lambda key: key[1] >= 1280 and key[2] >= 720
        large_bytes = sum(value[1] for key, value in _BACKGROUND_CACHE.items() if large(key))
        large_limit = budget * 3 // 4
        victim = next((key for key in _BACKGROUND_CACHE
                       if large(key) and large_bytes > large_limit), None)
        if victim is None:
            victim = next(iter(_BACKGROUND_CACHE))
        removed = _BACKGROUND_CACHE.pop(victim)
        _BACKGROUND_CACHE_BYTES[0] -= removed[1]
        _BACKGROUND_CACHE_PIXELS[0] -= removed[2]


def _cache_put(key, pixmap, width, height):
    try:
        pixels = max(1, int(width)) * max(1, int(height))
        cost = pixels * 4
    except (TypeError, ValueError, OverflowError, MemoryError):
        return
    if (
        cost > _BACKGROUND_CACHE_MAX_BYTES
        or pixels > _BACKGROUND_CACHE_MAX_PIXELS
    ):
        return
    try:
        _cache_prepare_uhd(pixels)
        if cost > _BACKGROUND_CACHE_BUDGET_BYTES[0]:
            return
        previous = _BACKGROUND_CACHE.pop(key, None)
        if previous is not None:
            _BACKGROUND_CACHE_BYTES[0] -= previous[1]
            _BACKGROUND_CACHE_PIXELS[0] -= previous[2]
        _BACKGROUND_CACHE[key] = (pixmap, cost, pixels)
        _BACKGROUND_CACHE_BYTES[0] += cost
        _BACKGROUND_CACHE_PIXELS[0] += pixels
        _cache_trim()
        _arm_cache_maintenance()
    except MemoryError:
        # Release reusable references and reset accounting after a partial write.
        # The caller can still show the decoded pixmap it owns.
        clear_memory_cache()


class AsyncBackgroundLoader(object):
    """Decode a PNG/JPEG away from Enigma2's GUI render path."""

    def __init__(
        self,
        screen,
        widget_name,
        path,
        on_loaded=None,
        cover_ratio=None,
        cover_alignment="center",
        stretch_to_widget=False,
        window_size=None,
        decode_size=None,
        show_on_load=True,
    ):
        self.screen = screen
        self.widget_name = widget_name
        self.path = path
        self._source_path = path
        self._wallpaper_key = None
        self.on_loaded = on_loaded
        self.cover_ratio = cover_ratio
        self.cover_alignment = str(cover_alignment or "center").lower()
        self.stretch_to_widget = bool(stretch_to_widget)
        self.window_size = window_size
        self.decode_size = tuple(decode_size) if decode_size else None
        self.show_on_load = bool(show_on_load)
        self.picload = None
        self.connection = None
        self.closed = False
        self._decode_entry = None
        self._decode_listener_ref = None
        self._cache_release = None
        self._loaded = False
        self._reuse_signature = None

    def _notify(self, loaded):
        self._loaded = bool(loaded) and not self.closed
        release, self._cache_release = self._cache_release, None
        if release is not None:
            release()
        callback = self.on_loaded
        self.on_loaded = None
        if callback is not None:
            try:
                callback(bool(loaded))
            except Exception:
                pass

    def _request_signature(self, path, cover_ratio, cover_alignment):
        """Identify verified artwork without opening/statting it on the GUI."""
        identity = decode_identity(path)
        if identity is None:
            return None
        try:
            instance = self.screen[self.widget_name].instance
            size = instance.size()
            return (str(path), identity, int(size.width()), int(size.height()),
                    id(instance), tuple(cover_ratio) if cover_ratio else None,
                    str(cover_alignment or "center").lower(), self.decode_size)
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError):
            return None

    def can_reuse(self, path, cover_ratio=None, cover_alignment="center", decode_size=None):
        return bool(not self.closed and self._loaded and self._reuse_signature is not None
                    and self.decode_size == (tuple(decode_size) if decode_size else None)
                    and self._reuse_signature == self._request_signature(
                        path, cover_ratio, cover_alignment))

    @staticmethod
    def _cover_scale_flags(alignment):
        """Map a readable anchor to Enigma2 gPainter blit flags.

        Horizontal centre/right are 16/32 and vertical centre/bottom are
        64/128.  Top and left are represented by the absence of their axis
        flag.  Keeping both axes independent avoids the former `top` path
        accidentally enabling two horizontal flags at once.
        """
        parts = set(
            str(alignment or "center")
            .lower()
            .replace("-", "_")
            .split("_")
        )
        horizontal = 16
        vertical = 64
        if "left" in parts:
            horizontal = 0
        elif "right" in parts:
            horizontal = 32
        if "top" in parts:
            vertical = 0
        elif "bottom" in parts:
            vertical = 128
        return horizontal | vertical

    def start(self):
        if self.closed:
            return
        self._loaded = False
        widget = self.screen[self.widget_name]
        instance = getattr(widget, "instance", None)
        if instance is None:
            return
        try:
            size = instance.size()
            width = int(size.width())
            height = int(size.height())
        except Exception:
            try:
                desktop = self.screen.instance.size()
                width = int(desktop.width())
                height = int(desktop.height())
            except Exception:
                width, height = 1280, 720
        wallpaper = self.stretch_to_widget or self.window_size is not None
        # Restyled pages retain compatibility widgets parked at 1x1. Decoding
        # a full wallpaper for that invisible target also blocked first show.
        if wallpaper and width == 1 and height == 1:
            self._detach_decode()
            self._notify(False)
            return
        self._reuse_signature = self._request_signature(
            self.path, self.cover_ratio, self.cover_alignment)
        if self.decode_size is not None and not wallpaper:
            width,height = [max(1,int(value)) for value in self.decode_size]
            if width*height > 1920*1080:
                self._notify(False)
                return
            reset_scale = getattr(instance, 'setPixmapScale', None)
            if callable(reset_scale):
                reset_scale(0)
            instance.setScale(1)
        if wallpaper:
            desktop = tuple(max(1, int(v)) for v in (self.window_size or (width, height)))
            pixels = desktop[0] * desktop[1]
            if pixels != _BACKGROUND_DESKTOP_PIXELS[0]:
                _BACKGROUND_DESKTOP_PIXELS[0] = pixels
                _BACKGROUND_CACHE_RECHECK_AT[0] = 0.0
            _cache_prepare_uhd(pixels)
            target = wallpaper_size(*desktop, *_BACKGROUND_MEMORY, _BACKGROUND_CACHE_BYTES[0])
            self.path = self._source_path
            prepared = (window_path(self.path, desktop, (width, height), target)
                        if self.window_size is not None else None)
            if prepared is not None:
                # The bundled crop is the same right/top source region. Scale
                # only its background texture; text/widgets stay native size.
                self.path, width, height = prepared
                reset_scale = getattr(instance, "setPixmapScale", None)
                if callable(reset_scale):
                    reset_scale(0)
                instance.setScale(1)
            elif self.window_size is not None:
                # Unknown desktop/window geometry keeps the exact previous
                # native clipping behavior instead of distorting the crop.
                width, height = desktop
                self.path = _screen_wallpaper_for_desktop(self.path, width, height)
                instance.setPixmapScale(self._cover_scale_flags("right_top"))
            else:
                width, height = target
                self.path = _screen_wallpaper_for_desktop(self.path, width, height)
        if self._cache_release is not None:
            self._cache_release()
        try:
            self._cache_release = PICON_CACHE.pin(self.path)
        except ArtworkCacheBusy:
            # A worker already claimed this file. Let the normal artwork
            # failure/retry callback revalidate it instead of racing unlink.
            self._notify(False)
            return
        # Decode at the exact covering size, then let ePixmap clip the excess.
        # R112 rounded the scale up to a whole-number source multiple (for
        # example 1280x720 -> 2560x1440), which over-zoomed cinematic heroes.
        # The usual background/poster path retains its existing fit behavior.
        cover = self.cover_ratio and ePicLoad is not None
        if cover:
            try:
                decode_width, decode_height = cover_decode_size(width, height, self.cover_ratio)
                instance.setPixmapScale(
                    self._cover_scale_flags(self.cover_alignment)
                )
                width, height = decode_width, decode_height
            except ValueError:
                # A pathological source ratio must not allocate a giant native
                # surface or silently stretch the approved artwork layout.
                self._notify(False)
                return
            except (AttributeError, TypeError, ZeroDivisionError):
                cover = False
        # Minimal images without the native clipping API still fill the card.
        # A distinct key keeps stretched fallback data out of the normal cache.
        stretch = (self.stretch_to_widget or bool(self.cover_ratio and not cover)
                   or self.window_size is not None)
        if self.stretch_to_widget:
            # ePixmap fills the skin widget even when the PNG differs by a
            # fraction of a pixel from the receiver desktop aspect ratio.
            instance.setScale(1)
        identity = decode_identity(self.path)
        if identity is None:
            try:
                info = os.stat(self.path)
                identity = (info.st_size, info.st_mtime_ns)
            except OSError:
                identity = None
        key = (self.path, width, height, identity)
        if stretch:
            key += ("window" if self.window_size is not None else "fill",)
        if wallpaper:
            if self._wallpaper_key is not None and self._wallpaper_key != key:
                _cache_drop(self._wallpaper_key)
            self._wallpaper_key = key
        _cache_prepare_uhd(width * height)
        cached = _cache_get(key)
        if cached is not None:
            instance.setPixmap(cached)
            if self.show_on_load:
                widget.show()
            self._notify(True)
            return
        if ePicLoad is None:
            self._fallback(instance)
            return
        # Parameter identity matters: a clipped window uses a different
        # aspect policy from a full desktop wallpaper, even at equal sizes.
        # The fixed 16:9 source must also fill SD/anamorphic OSD rectangles.
        # Dynamic photos retain their separate cover/aspect policy.
        aspect = 0 if stretch else 1
        self._start_decode(key, aspect, instance)

    def _start_decode(self, key, aspect, instance=None):
        width, height = key[1:3]
        decode_key = key + (aspect,)
        self._detach_decode()
        try:
            entry = _DECODE_INFLIGHT.get(decode_key)
            if entry is not None:
                self._decode_listener_ref = _remember_weak_member(entry["listeners"], self)
                self._decode_entry = entry
                self.picload = entry["picload"]
                return
            entry = {"key": decode_key, "cache_key": key, "listeners": set(),
                     "picload": None, "connection": None}
            self._decode_listener_ref = _remember_weak_member(entry["listeners"], self)
            self._decode_entry = entry
            _DECODE_INFLIGHT[decode_key] = entry
            self.picload = entry["picload"] = ePicLoad()
            signal = self.picload.PictureData
            callback = lambda *args: AsyncBackgroundLoader._finish_decode(entry)
            connect = getattr(signal, "connect", None)
            if connect is not None:
                self.connection = entry["connection"] = connect(callback)
            else:
                signal.get().append(callback)
            self.picload.setPara([width, height, aspect, 1, False, 1, "#00000000"])
            result = self.picload.startDecode(self.path)
            if result not in (None, 0):
                raise RuntimeError("image decode failed")
        except Exception:
            self._detach_decode()
            if instance is not None:
                self._fallback(instance)
            else:
                self._notify(False)

    def start_page(self):
        transition = getattr(self, "_page_transition", None)
        if transition is None:
            self.start()
        else:
            transition.prepare(self)

    def _detach_decode(self):
        entry = self._decode_entry
        reference = self._decode_listener_ref
        self._decode_entry = self._decode_listener_ref = None
        if entry is not None:
            entry["listeners"].discard(reference)
            if not entry["listeners"] and _DECODE_INFLIGHT.get(entry["key"]) is entry:
                _DECODE_INFLIGHT.pop(entry["key"], None)
                entry["connection"] = entry["picload"] = None
        self.connection = self.picload = None

    @staticmethod
    def _finish_decode(entry):
        if _DECODE_INFLIGHT.get(entry["key"]) is not entry:
            return
        _DECODE_INFLIGHT.pop(entry["key"], None)
        _retire_native_decoder(entry["picload"], entry["connection"])
        try:
            pixmap = entry["picload"].getData()
        except Exception:
            pixmap = None
        key = entry["cache_key"]
        if pixmap is not None:
            _cache_put(key, pixmap, key[1], key[2])
        listeners = entry["listeners"]
        while listeners:
            try:
                listener = listeners.pop()()
            except KeyError:
                break
            if listener is None or listener.closed or listener._decode_entry is not entry:
                continue
            listener._decode_entry = listener._decode_listener_ref = None
            listener.picload = listener.connection = None
            success = False
            try:
                if pixmap is not None:
                    success = listener._accept_pixmap(pixmap)
            except Exception:
                pass
            listener._notify(success)
        entry["connection"] = entry["picload"] = None

    def _accept_pixmap(self, pixmap):
        self.screen[self.widget_name].instance.setPixmap(pixmap)
        if self.show_on_load:
            self.screen[self.widget_name].show()
        return True

    def _decoded(self, key, *args):
        if self._decode_entry is not None:
            self._finish_decode(self._decode_entry)

    def _fallback(self, instance):
        try:
            if self.cover_ratio or self.stretch_to_widget:
                instance.setScale(1)
            if self.path.lower().endswith((".jpg", ".jpeg", ".png")):
                if LoadPixmap is not None:
                    pixmap = LoadPixmap(self.path, cached=False)
                elif self.path.lower().endswith('.png'):
                    from enigma import loadPNG
                    pixmap = loadPNG(self.path)
                else:
                    from enigma import loadJPG
                    pixmap = loadJPG(self.path)
                if pixmap is None:
                    raise RuntimeError("Image decode failed")
                instance.setPixmap(pixmap)
                if self._wallpaper_key is not None:
                    size = pixmap.size()
                    _cache_put(self._wallpaper_key, pixmap, size.width(), size.height())
            else:
                instance.setPixmapFromFile(self.path)
            if self.show_on_load:
                self.screen[self.widget_name].show()
            self._notify(True)
        except Exception:
            self._notify(False)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            _forget_dynamic_pixmap(self)
            self._detach_decode()
            if self._wallpaper_key is not None:
                # The shared bitmap remains subject to the cache budget.
                self.screen[self.widget_name].instance.setPixmap(None)
        except KeyError:
            pass
        except NATIVE_TIMER_ERRORS:
            pass
        finally:
            self._notify(False)


def prepared_pixmap_key(path, size, cover_ratio=None):
    """Use exactly the normal foreground decoder's dimensions and file key."""
    width, height = [max(1, int(value)) for value in size]
    if cover_ratio:
        if ePicLoad is None:
            return None
        width, height = cover_decode_size(width, height, cover_ratio)
    identity = decode_identity(path)
    if identity is None:
        try:
            details = os.stat(path)
            identity = (details.st_size, details.st_mtime_ns)
        except OSError:
            return None
    return (path, width, height, identity)


def pixmap_prepared(path, size, cover_ratio=None):
    key = prepared_pixmap_key(path, size, cover_ratio)
    return key is not None and _cache_get(key) is not None


class PreparedPixmapLoader(AsyncBackgroundLoader):
    """GUI-scheduled native decode into the existing bounded cache, no widget."""
    def __init__(self, path, size, cover_ratio=None, on_loaded=None):
        super(PreparedPixmapLoader, self).__init__(None, None, path,
            cover_ratio=cover_ratio, on_loaded=on_loaded)
        self.size = size

    def start(self):
        if self.closed:
            return
        try:
            key = prepared_pixmap_key(self.path, self.size, self.cover_ratio)
            if key is None or ePicLoad is None:
                self._notify(False)
                return
            self._cache_release = PICON_CACHE.pin(self.path)
            if _cache_get(key) is not None:
                self._notify(True)
                return
            self._start_decode(key, 1)
        except (OSError, ValueError, TypeError, RuntimeError):
            self._notify(False)

    def _accept_pixmap(self, pixmap):
        return True


class _AlphaPreparationQueue(object):
    """One cancellable worker; native pixmaps are published on the GUI loop."""

    def __init__(self):
        self.jobs = OrderedDict()
        self.active = None
        self.reader = SourceLoader(eTimer(), connect_timer, self._loaded)

    def request(self, owner):
        key = owner._cache_key
        entry = self.jobs.get(key)
        new_job = entry is None
        if new_job:
            self._discard_empty()
            if len(self.jobs) >= _ALPHA_PENDING_LIMIT:
                owner._notify(False)
                return
            entry = dict(key=key, path=owner.path, size=owner._requested_size,
                         identity=owner._identity, destination=owner._destination,
                         cancel=threading.Event(), owners=set())
        members = entry['owners']
        reference = owner._alpha_owner_ref
        if reference is None or reference not in members:
            owner._alpha_owner_ref = _remember_weak_member(members, owner)
        if new_job:
            self.jobs[key] = entry
        self._start_next()

    def _discard_empty(self):
        # Restart the scan after each removal so EXIT need not copy the queue.
        while True:
            for entry in self.jobs.values():
                if entry['owners']:
                    continue
                self._cancel_job(entry)
                break
            else:
                return

    def _cancel_job(self, entry):
        entry['cancel'].set()
        self.jobs.pop(entry['key'], None)
        if entry is self.active:
            self.active = None
            self.reader.cancel()

    def _start_next(self):
        self._discard_empty()
        if self.active is not None or not self.jobs:
            return
        entry = self.active = next(iter(self.jobs.values()))
        try:
            self.reader.request(lambda: prepare_alpha(entry['path'], entry['size'],
                entry['identity'], entry['destination'], entry['cancel']))
        except NATIVE_TIMER_ERRORS:
            self.active = None
            pending, self.jobs = self.jobs, OrderedDict()
            for job in pending.values():
                job['cancel'].set()
                self._deliver(job, None)

    def _loaded(self, value, error):
        entry, self.active = self.active, None
        if entry is None:
            return
        self.jobs.pop(entry['key'], None)
        self._deliver(entry, value if error is None else None)
        self._start_next()

    @staticmethod
    def _deliver(entry, value):
        shared = None
        owners = entry['owners']
        while owners:
            try:
                reference = owners.pop()
            except KeyError:
                break
            owner = reference()
            if owner is None or owner._alpha_owner_ref is not reference:
                continue
            owner._alpha_owner_ref = None
            if owner.closed or owner._cache_key != entry['key']:
                continue
            try:
                if value is not None:
                    shared = owner._prepared_result(value, shared)
                else:
                    owner._notify(False)
            except Exception:
                owner._notify(False)

    def cancel(self, owner, *, start_next=True):
        reference = owner._alpha_owner_ref
        owner._alpha_owner_ref = None
        entry = self.jobs.get(owner._cache_key)
        if entry is not None:
            entry['owners'].discard(reference)
            if not entry['owners']:
                self._cancel_job(entry)
        if start_next:
            self._start_next()


class NativeAlphaPixmapLoader(object):
    """Prepare alpha-preserving target pixels and share the bounded cache."""

    def __init__(self, screen, widget_name, path, on_loaded=None, show_on_load=True):
        self.screen = screen
        self.widget_name = widget_name
        self.path = path
        self.on_loaded = on_loaded
        self.closed = False
        self._cache_release = None
        self._prepared_release = None
        self._cache_key = None
        self._source_cache_key = None
        self._alpha_owner_ref = None
        self._requested_size = None
        self._identity = None
        self._destination = None
        self.show_on_load = bool(show_on_load)

    def _notify(self, loaded):
        release, self._cache_release = self._cache_release, None
        if release is not None:
            release()
        release, self._prepared_release = self._prepared_release, None
        if release is not None:
            release()
        callback = self.on_loaded
        self.on_loaded = None
        if callback is not None:
            try:
                callback(bool(loaded))
            except Exception:
                pass

    def start(self):
        global _ALPHA_PREPARER
        if self.closed:
            return
        try:
            widget = self.screen[self.widget_name]
            instance = getattr(widget, "instance", None)
            if instance is None:
                return
            size = instance.size()
            if int(size.width()) == 1 and int(size.height()) == 1:
                if _ALPHA_PREPARER is not None and self._cache_key is not None:
                    _ALPHA_PREPARER.cancel(self)
                self._notify(False)
                return
            if _ALPHA_PREPARER is not None and self._cache_key is not None:
                _ALPHA_PREPARER.cancel(self)
            for release in (self._cache_release, self._prepared_release):
                if release is not None:
                    release()
            self._cache_release = self._prepared_release = None
            self._identity = getattr(self.path, "file_identity", None)
            if self._identity is None:
                self._identity = source_identity(self.path)
            size = instance.size()
            self._requested_size = (int(size.width()), int(size.height()))
            width, height = self._requested_size
            self._cache_key = (os.path.abspath(self.path), width, height, self._identity, 'alpha-target-r61')
            self._source_cache_key = self._cache_key[:-1] + ('alpha-source-r61',)
            cached = _cache_get(self._cache_key)
            if cached is not None:
                self._publish(cached, True)
                self._notify(True)
                return
            cached = _cache_get(self._source_cache_key)
            if cached is not None:
                self._publish(cached, False)
                self._notify(True)
                return
            self._cache_release = PICON_CACHE.pin(self.path)
            self._destination = prepared_destination(self.path, self._requested_size, self._identity)
            # Pin the deterministic future destination before its worker can
            # publish it. A concurrent cache eviction cannot win that gap.
            self._prepared_release = PICON_CACHE.pin(self._destination)
            if eTimer is None:
                self._prepared_result((self.path, 0, 0, False))
            else:
                if _ALPHA_PREPARER is None:
                    _ALPHA_PREPARER = _AlphaPreparationQueue()
                _ALPHA_PREPARER.request(self)
        except Exception:
            self._notify(False)

    def _publish(self, pixmap, prescaled):
        if self.closed:
            return
        widget = self.screen[self.widget_name]
        instance = widget.instance
        size = instance.size()
        if (int(size.width()), int(size.height())) != self._requested_size:
            raise RuntimeError('Alpha target changed size')
        instance.setScale(0 if prescaled else 1)
        instance.setPixmap(pixmap)
        if self.show_on_load:
            widget.show()

    def _prepared_result(self, value, shared=None):
        if self.closed:
            return shared
        path, width, height, prescaled = value
        key = self._cache_key if prescaled else self._source_cache_key
        pixmap = shared if shared is not None else _cache_get(key)
        if pixmap is None:
            if LoadPixmap is not None:
                # Disable Enigma2's separate filename cache: these pixels are
                # accounted only in our existing, pressure-aware shared pool.
                try:
                    pixmap = LoadPixmap(path, cached=False)
                except Exception:
                    # Older image helpers omit GIF/WebP; retain the native
                    # compatibility decoder for those original file formats.
                    if prescaled:
                        raise
                    self._publish_file(path, prescaled)
                    self._notify(True)
                    return None
            else:
                self._publish_file(path, prescaled)
                self._notify(True)
                return None
            if pixmap is None:
                raise RuntimeError('Native alpha decode failed')
            try:
                size = pixmap.size()
                width, height = int(size.width()), int(size.height())
            except (AttributeError, TypeError, ValueError):
                pass
            if width > 0 and height > 0:
                _cache_put(key, pixmap, width, height)
        self._publish(pixmap, prescaled)
        self._notify(True)
        return pixmap

    def _publish_file(self, path, prescaled):
        if self.closed:
            return
        widget = self.screen[self.widget_name]
        size = widget.instance.size()
        if (int(size.width()), int(size.height())) != self._requested_size:
            raise RuntimeError('Alpha target changed size')
        widget.instance.setScale(0 if prescaled else 1)
        widget.instance.setPixmapFromFile(path)
        if self.show_on_load:
            widget.show()

    def close(self, *, start_next=True):
        if self.closed:
            return
        self.closed = True
        try:
            _forget_dynamic_pixmap(self)
            if _ALPHA_PREPARER is not None and self._cache_key is not None:
                _ALPHA_PREPARER.cancel(self, start_next=start_next)
        finally:
            self._notify(False)


def _opaque_page_base(screen):
    """Only expose a loading page when its existing native base is opaque."""
    try:
        from .remote_footer import skin_metadata
        color = skin_metadata(screen.skin).background.strip()
        return bool(re.fullmatch(r'#[0-9a-fA-F]{6}', color)
                    or re.fullmatch(r'#00[0-9a-fA-F]{6}', color))
    except (AttributeError, TypeError, ValueError, SyntaxError):
        return False


class _PageBackgroundTransition(object):
    """Keep the previous native window until this page's local art is ready.

    The session still owns execution, actions, summaries and the dialog stack.
    Only this screen's first show is deferred.  Showing the previous *native*
    window does not execute its screen hooks or restart its player/workers.
    """

    def __init__(self, screen):
        self.screen = screen
        self.original_show = screen.show
        self.original_hide = screen.hide
        self.pending = set()
        self.show_requested = False
        self.presented = bool(getattr(screen, "already_shown", False)
                              or getattr(screen, "alreadyShown", False))
        self.closed = False
        self.expired = False
        self.timer_running = False
        self.handoff_timer = None
        self.handoff_connection = None
        self.handoff_pending = False
        self.previous = None
        self.held_parent = None
        self._held_parent_member = None
        session = screen.session
        previous = getattr(session, "current_dialog", None)
        stack = getattr(session, "dialog_stack", ()) or ()
        # pushCurrent remembers visibility before hiding the previous page.
        # An intentionally hidden infobar must stay hidden during entry.
        if previous is not None and previous is not screen:
            was_shown = bool(getattr(previous, "shown", False))
            if stack and stack[-1][0] is previous:
                was_shown = bool(stack[-1][1])
            if was_shown:
                self.previous = weakref.ref(previous)
        self.timer = eTimer()
        try:
            self.connection = connect_timer(self.timer, self._timeout)
        except NATIVE_TIMER_ERRORS:
            stop_timer(self.timer)
            raise
        screen.show = self.show
        screen.hide = self.hide
        # This must precede loader.close(): cancellation notifies its listener.
        screen.onClose.append(self.close)

    def add(self, loader):
        if self.presented or self.closed:
            return
        self.pending.add(loader)
        loader.on_loaded = lambda loaded: self._loaded(loader, loaded)

    def prepare(self, loader):
        loader.start()
        if self.pending and not self.presented and not self.closed:
            self._hold_previous()

    def _hold_previous(self):
        if self.held_parent is not None or self.previous is None:
            return
        parent = self.previous()
        visited = set()
        while parent is not None and id(parent) not in visited:
            visited.add(id(parent))
            transition = getattr(parent, "_gt_background_transition", None)
            if transition is None or transition.presented:
                break
            parent = transition.previous() if transition.previous is not None else None
        if parent is None or getattr(parent, "shown", True):
            return
        instance = getattr(parent, "instance", None)
        if instance is None:
            return
        try:
            holders = getattr(parent, "_gt_background_holders", None)
            if holders is None:
                holders = parent._gt_background_holders = set()
            first = not holders
            reference = weakref.ref(parent)
            self._held_parent_member = _remember_weak_member(holders, self)
            self.held_parent = reference
            if first:
                instance.show()
        except NATIVE_TIMER_ERRORS:
            self._release_previous()

    def _release_previous(self):
        reference = self.held_parent
        member = self._held_parent_member
        self.held_parent = self._held_parent_member = None
        parent = reference() if reference is not None else None
        if parent is None:
            return
        holders = getattr(parent, "_gt_background_holders", None)
        if holders is None:
            return
        holders.discard(member)
        if holders:
            return
        del parent._gt_background_holders
        transition = getattr(parent, "_gt_background_transition", None)
        if transition is not None and transition.handoff_pending:
            transition._finish_handoff()
            return
        # The session may already have restored this page after EXIT.
        if not getattr(parent, "shown", True):
            instance = getattr(parent, "instance", None)
            if instance is not None:
                try:
                    instance.hide()
                except NATIVE_TIMER_ERRORS:
                    pass

    def _defer_window_hide(self):
        # Session.pushCurrent hides a page *before* constructing its child.
        # Cover that synchronous construction too, including warm-cache opens.
        if self.closed or self.screen.instance is None:
            return
        try:
            if self.handoff_timer is None:
                timer = eTimer()
                self.handoff_connection = connect_timer(timer, self._finish_handoff)
                self.handoff_timer = timer
            self.screen.instance.show()
            self.handoff_pending = True
            if not start_timer(self.handoff_timer, 0):
                self._finish_handoff()
        except NATIVE_TIMER_ERRORS:
            self._finish_handoff()

    def _finish_handoff(self):
        if not self.handoff_pending:
            return
        self.handoff_pending = False
        stop_timer(self.handoff_timer)
        screen = self.screen
        if (screen is None or getattr(screen, "shown", True)
                or getattr(screen, "_gt_background_holders", None)):
            return
        instance = getattr(screen, "instance", None)
        if instance is not None:
            try:
                instance.hide()
            except NATIVE_TIMER_ERRORS:
                pass

    def _stop_timer(self):
        self.timer_running = False
        stop_timer(self.timer)

    def _foreground(self):
        screen = self.screen
        session = getattr(screen, "session", None)
        return (session is not None
                and getattr(session, "current_dialog", None) is screen
                and getattr(session, "in_exec", True)
                and getattr(screen, "execing", True))

    def _loaded(self, loader, loaded):
        self.pending.discard(loader)
        if self.closed or self.pending:
            return
        self._stop_timer()
        if self.presented:
            return
        if self.show_requested and self._foreground():
            self.show()

    def _timeout(self):
        # Broken/missing artwork must never trap the user on a hidden page.
        self.timer_running = False
        if self.closed:
            return
        self.expired = True
        if self.show_requested and self._foreground():
            self.show()

    def show(self):
        if self.closed:
            return
        if getattr(self.screen, "instance", None) is None:
            return self.original_show()
        self.show_requested = True
        if (self.pending and not self.presented and not self.expired
                and not _opaque_page_base(self.screen)
                and self._foreground()):
            self._hold_previous()
            if not self.timer_running:
                self.timer_running = start_timer(self.timer, _BACKGROUND_READY_TIMEOUT_MS)
            if self.timer_running:
                return
            self.expired = True
        self._stop_timer()
        self._finish_handoff()
        self.presented = True
        try:
            return self.original_show()
        finally:
            # Paint the prepared page before uncovering the old window.
            self._release_previous()

    def hide(self):
        if self.closed:
            return
        self.show_requested = False
        self._stop_timer()
        session = getattr(self.screen, "session", None)
        stack = getattr(session, "dialog_stack", ()) or ()
        opening_child = (getattr(self.screen, "shown", False)
                         and stack and stack[-1][0] is self.screen
                         and getattr(session, "current_dialog", None) is self.screen)
        previous = self.held_parent() if self.held_parent is not None else None
        # A system popup/standby can suspend this page while it is loading.
        # Do not leave a native window visible outside the session's control.
        self._release_previous()
        result = self.original_hide()
        if opening_child:
            if self.presented:
                self._defer_window_hide()
            elif previous is not None:
                transition = getattr(previous, "_gt_background_transition", None)
                if transition is not None:
                    transition._defer_window_hide()
        return result

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.show_requested = False
        self._stop_timer()
        self._finish_handoff()
        self._release_previous()
        screen, self.screen = self.screen, None
        screen.show = self.original_show
        screen.hide = self.original_hide
        self.original_show = self.original_hide = None
        self.pending.clear()
        self.previous = None
        # close() may be reached by a screen hook inside our timeout signal.
        _retire_native_decoder(self.timer, self.connection)
        if self.handoff_timer is not None:
            stop_timer(self.handoff_timer)
            _retire_native_decoder(self.handoff_timer, self.handoff_connection)
        self.handoff_timer = self.handoff_connection = None
        self.connection = self.timer = None


def _prepare_page_background(screen, loader):
    transition = getattr(screen, "_gt_background_transition", None)
    session = getattr(screen, "session", None)
    if (transition is None and eTimer is not None
            and session is not None and hasattr(session, "current_dialog")
            and callable(getattr(screen, "show", None))
            and callable(getattr(screen, "hide", None))
            and hasattr(screen, "onClose")):
        try:
            transition = screen._gt_background_transition = _PageBackgroundTransition(screen)
        except NATIVE_TIMER_ERRORS:
            pass
    if transition is not None:
        transition.add(loader)
        # OpenPLi executes plain layout functions as skin code: keep a bound
        # method here, like the original loader.start callback.
        loader._page_transition = transition
    return loader


def attach_background(screen, widget_name, path, stretch_to_widget=True):
    """Fill the full skin widget with its wallpaper after layout.

    Every caller uses this helper for a screen-wide surface.  A receiver's
    desktop can differ slightly from the wallpaper aspect ratio, so the
    historical fit mode left narrow live-video strips along its sides.
    Poster and picon artwork use attach_pixmap and keep their fit behavior.
    """
    if Pixmap is None:
        raise RuntimeError("Enigma2 pixmap widgets are unavailable")
    screen[widget_name] = Pixmap()
    loader = _prepare_page_background(screen, AsyncBackgroundLoader(
        screen, widget_name, path, stretch_to_widget=stretch_to_widget
    ))
    screen._gt_background_loader = loader
    if hasattr(screen, "onLayoutFinish"):
        screen.onLayoutFinish.append(loader.start_page)
    if hasattr(screen, "onClose"):
        screen.onClose.append(loader.close)
    return loader


def attach_background_window(screen, widget_name, path, desktop_size):
    """Use a clean wallpaper only inside a right-hand native UI viewport."""
    screen[widget_name] = Pixmap()
    loader = _prepare_page_background(screen, AsyncBackgroundLoader(
        screen, widget_name, path, window_size=desktop_size))
    screen._gt_window_background_loader = loader
    screen.onLayoutFinish.append(loader.start_page)
    screen.onClose.append(loader.close)
    return loader


def _dynamic_pixmap_loaders(screen):
    loaders = getattr(screen, "_gt_pixmap_loaders", None)
    if loaders is not None:
        if getattr(screen, "_gt_pixmap_pending", None) is not None:
            return loaders
        return None
    try:
        loaders = {}
        pending = set()
        on_close = getattr(screen, "onClose", None)
        if on_close is not None:
            on_close.append(lambda: _close_dynamic_pixmaps(screen))
        screen._gt_pixmap_pending = pending
        screen._gt_pixmap_loaders = loaders
    except MemoryError:
        return None
    return loaders


def _track_dynamic_pixmap(loader, loaders, key):
    pending = getattr(loader.screen, "_gt_pixmap_pending", None)
    if pending is None:
        return False
    try:
        pending.add(loader)
        loaders[key] = loader
    except MemoryError:
        loader.close()
        return False
    return True


def _forget_dynamic_pixmap(loader):
    pending = getattr(loader.screen, "_gt_pixmap_pending", None)
    if pending is not None:
        pending.discard(loader)


def _close_dynamic_pixmaps(screen):
    pending = getattr(screen, "_gt_pixmap_pending", None)
    if pending is None:
        return
    screen._gt_pixmap_pending = None
    loaders = getattr(screen, "_gt_pixmap_loaders", None)
    if loaders is not None:
        try:
            loaders.clear()
        except MemoryError:
            pass
    # Loaders were registered before starting. Closing needs no registry walk.
    while pending:
        loader = pending.pop()
        try:
            if isinstance(loader, NativeAlphaPixmapLoader):
                loader.close(start_next=False)
            else:
                loader.close()
        except MemoryError:
            pass
    if _ALPHA_PREPARER is not None:
        try:
            _ALPHA_PREPARER._start_next()
        except MemoryError:
            pass


def attach_pixmap(
    screen,
    widget_name,
    path,
    key=None,
    on_loaded=None,
    cover_ratio=None,
    cover_alignment="center",
    decode_size=None,
    show_on_load=True,
):
    """Decode a dynamic PNG/JPEG and keep ePicLoad alive until completion."""
    if Pixmap is None:
        raise RuntimeError("Enigma2 pixmap widgets are unavailable")
    loaders = _dynamic_pixmap_loaders(screen)
    if loaders is None:
        return
    # Bundled themes also cover clipped panels, such as the dashboard menu.
    # Resolve renamed sources before native decoding and loader/cache lookup.
    path = wallpaper_path(path, 1920, 1080)
    loader_key = key if key is not None else widget_name
    previous = loaders.get(loader_key)
    if (isinstance(previous, AsyncBackgroundLoader) and previous.widget_name == widget_name
            and previous.can_reuse(path, cover_ratio, cover_alignment, decode_size)):
        widget = screen[widget_name]
        if show_on_load and not getattr(widget, "visible", False):
            widget.show()
        if on_loaded is not None:
            try:
                on_loaded(True)
            except Exception:
                pass
        return previous
    previous = loaders.pop(loader_key, None)
    if previous is not None:
        previous.close()
    loader = AsyncBackgroundLoader(
        screen,
        widget_name,
        path,
        on_loaded=on_loaded,
        cover_ratio=cover_ratio,
        cover_alignment=cover_alignment,
        decode_size=decode_size,
        show_on_load=show_on_load,
    )
    if not _track_dynamic_pixmap(loader, loaders, loader_key):
        return
    widget = screen[widget_name]
    if (
        getattr(widget, "instance", None) is None
        and hasattr(screen, "onLayoutFinish")
    ):
        screen.onLayoutFinish.append(loader.start)
    else:
        loader.start()
    return loader


def attach_native_alpha_pixmap(
    screen,
    widget_name,
    path,
    key=None,
    on_loaded=None,
    show_on_load=True,
):
    """Load small transparent artwork through Enigma2's native alpha path."""
    if Pixmap is None:
        raise RuntimeError("Enigma2 pixmap widgets are unavailable")
    loaders = _dynamic_pixmap_loaders(screen)
    if loaders is None:
        return
    loader_key = key if key is not None else widget_name
    previous = loaders.pop(loader_key, None)
    if previous is not None:
        previous.close()
    loader = NativeAlphaPixmapLoader(
        screen,
        widget_name,
        path,
        on_loaded=on_loaded,
        show_on_load=show_on_load,
    )
    if not _track_dynamic_pixmap(loader, loaders, loader_key):
        return
    widget = screen[widget_name]
    if (
        getattr(widget, "instance", None) is None
        and hasattr(screen, "onLayoutFinish")
    ):
        screen.onLayoutFinish.append(loader.start)
    else:
        loader.start()
    return loader
