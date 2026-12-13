# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later
"""Confirm media for a single tune and cancel its image-owned delayed retry."""

import time

from .diagnostics import log_event
from .live_recovery import (
    _normalise_pts, _read_displayed_frames, _read_dvb_video_pts, _read_proc_pts, media_snapshot,
    reference_identity,
)
from .source_loader import connect_timer, start_timer, stop_timer
from .stream_resolution import read_resolution

try:
    from enigma import eTimer
except ImportError:
    eTimer = None

try:
    from enigma import iPlayableService
except ImportError:
    iPlayableService = None


LIVE_STARTUP_POLL_MS = 150
LIVE_STARTUP_TIMEOUT = 5.0
LIVE_SERVICE_INFO_GRACE = 5.0
LIVE_VIDEO_UNVERIFIED = object()
LIVE_DECODER_RUNNING = object()
_PREVIEW_POSITION_DELAY = 0.6
_FRAME_COUNTER_GRACE = 0.6
_VIDEO_CLOCK_GAP = 0.9
_POSITION_CLOCK_GAP = 2.5
_DECODER_SAMPLE_INTERVAL = 0.3
_PREVIOUS_CLOCK_TOLERANCE = 45000
_LIVE_RESTORE_TIMEOUT = 15.0
_LIVE_RESTORE_WATCHES = {}
_PTS_MASK = (1 << 33) - 1
_NATIVE_ERRORS = (AttributeError, OSError, RuntimeError, SystemError, TypeError, ValueError, OverflowError, MemoryError)
_REFERENCE_GETTERS = ('getCurrentlyPlayingServiceReference', 'getCurrentlyPlayingServiceOrGroup',
                      'getCurrentServiceReferenceOriginal')
_DEFERRED_PLAY = (('_playRestArgs', '_playRestTimer', '_playServiceRestDeferred'),
                  ('_pendingPlay', '_pendingPlayTimer', '_executePendingPlay'))
_NAVIGATION_REFERENCES = ('currentlyPlayingServiceReference', 'currentlyPlayingServiceOrGroup',
                          'originalPlayingServiceReference')


def _call(obj, name, *args):
    try:
        return getattr(obj, name)(*args)
    except _NATIVE_ERRORS:
        return None


def _same_reference(left, right):
    if left is None or right is None:
        return False
    if left is right:
        return True
    identity = reference_identity(left)
    return bool(identity and identity == reference_identity(right))


def navigation_matches(navigation, reference, *, include_original=True):
    """Return None when this image cannot report a reference."""
    known = False
    getters = _REFERENCE_GETTERS if include_original else _REFERENCE_GETTERS[:-1]
    for name in getters:
        try:
            active = getattr(navigation, name)()
        except _NATIVE_ERRORS:
            continue
        known = True
        if _same_reference(active, reference):
            return True
    return False if known else None


def navigation_reference(navigation, *, include_original=True):
    getters = _REFERENCE_GETTERS if include_original else _REFERENCE_GETTERS[:-1]
    for name in getters:
        reference = _call(navigation, name)
        if reference is not None and _call(reference, 'valid') not in (False, 0):
            return reference
    return None


def navigation_is_playing(navigation, reference, *, include_original=True):
    """An old service reference is not evidence that its decoder is running."""
    return (navigation_reference(navigation, include_original=False) is not None
            and navigation_matches(navigation, reference, include_original=include_original) is True
            and bool(_call(navigation, 'getCurrentService')))


def _timer_callbacks(timer):
    try:
        callbacks = getattr(timer, 'callback', None)
        if callbacks is None:
            callbacks = _call(getattr(timer, 'timeout', None), 'get')
    except _NATIVE_ERRORS:
        return None
    return callbacks if isinstance(callbacks, list) else None


def _deferred_reference(payload):
    if isinstance(payload, dict):
        return payload.get('ref')
    if isinstance(payload, tuple) and payload:
        return payload[0]
    return None


def _retry_callback_reference(navigation, callback):
    if isinstance(callback, _GuardedRetry):
        if callback.owner is None or not callback.owner.requested:
            return None
        callback = callback.callback
    action = getattr(callback, 'fnc', None) or getattr(callback, 'func', None)
    args = getattr(callback, 'args', ())
    if action == getattr(navigation, 'playService', None) and args:
        return args[0]
    return None


def navigation_pending_reference(navigation):
    """Read the requested reference without treating it as the playing service."""
    for attribute, _, _ in _DEFERRED_PLAY:
        reference = _deferred_reference(getattr(navigation, attribute, None))
        if reference is not None:
            return reference
    timer = getattr(navigation, 'retryServicePlayTimer', None)
    if not _call(timer, 'isActive'):
        return None
    callbacks = _timer_callbacks(timer)
    try:
        for index in range(len(callbacks) if callbacks is not None else 0):
            reference = _retry_callback_reference(navigation, callbacks[index])
            if reference is not None:
                return reference
    except _NATIVE_ERRORS:
        pass
    return None


def navigation_taken_over(navigation, *owned, include_original=True):
    pending = navigation_pending_reference(navigation)
    if pending is not None:
        return not any(_same_reference(pending, reference) for reference in owned)
    return (navigation_reference(navigation, include_original=False) is not None
            and all(navigation_matches(navigation, reference, include_original=include_original) is False
                    for reference in owned if reference is not None))


class _GuardedRetry:
    def __init__(self, owner, callback):
        self.owner = owner
        self.callback = callback

    def __call__(self, *args, **kwargs):
        owner = self.owner
        if owner is None or not owner.requested:
            return
        callback = self.callback
        if owner._handed_off:
            # The image's retry is a one-shot. An already delivered callback
            # must neither keep the owner alive nor submit the tune again.
            self.owner = self.callback = None
        return owner._run_deferred(callback, *args, **kwargs)


class _DeferredPlay:
    """Track a native request without removing the image's permanent dispatcher."""

    def __init__(self, owner, attribute, payload, timer, dispatcher):
        self.owner = owner
        self.attribute = attribute
        self.payload = payload
        self.timer = timer
        self.dispatcher = dispatcher
        self.wrapped = False

    def guard(self):
        callbacks = _timer_callbacks(self.timer)
        try:
            for index in range(len(callbacks) if callbacks is not None else 0):
                callback = callbacks[index]
                actual = callback.dispatcher if isinstance(callback, _DeferredPlay) else callback
                if actual == self.dispatcher:
                    callbacks[index] = self
                    self.wrapped = True
                    break
        except _NATIVE_ERRORS:
            # Keep ownership of the payload even if the dispatcher cannot be wrapped.
            pass

    def active(self):
        return getattr(self.owner.navigation, self.attribute, None) is self.payload

    def detach(self):
        self.wrapped = False
        callbacks = _timer_callbacks(self.timer)
        try:
            for index in range(len(callbacks) if callbacks is not None else 0):
                if callbacks[index] is self:
                    callbacks[index] = self.dispatcher
                    break
        except _NATIVE_ERRORS:
            pass

    def cancel(self):
        try:
            if self.active():
                stop_timer(self.timer)
                if self.attribute == '_playRestArgs':
                    self.owner.navigation._playRestArgs = None
                else:
                    del self.owner.navigation._pendingPlay
        except _NATIVE_ERRORS:
            pass
        self.detach()

    def __call__(self, *args, **kwargs):
        self.detach()
        if not self.owner.requested:
            return None
        if not self.active():
            return self.dispatcher(*args, **kwargs)
        return self.owner._run_deferred(self.dispatcher, *args, **kwargs)


class NativeTuneRetry:
    """Own retries scheduled by a particular playService request."""

    def __init__(self, navigation, reference):
        self.navigation = navigation
        self.reference = reference
        self._timers = {}
        self._deferred = {}
        self._waiting_reference = None
        self._original_service = None
        self._original_references = ()
        self._handed_off = False
        self._on_restore_complete = None
        self._restore_timer = self._restore_connection = None
        self._restore_deadline = 0.0
        self.requested = False

    def _timer(self):
        return getattr(self.navigation, 'retryServicePlayTimer', None)

    def play(self, operation):
        self.requested = True
        self._waiting_reference = navigation_reference(self.navigation, include_original=False)
        if callable(getattr(self.navigation, '_executePendingPlay', None)):
            self._original_service = _call(self.navigation, 'getCurrentService')
            state = getattr(self.navigation, '__dict__', {})
            self._original_references = tuple((key, state[key]) for key in _NAVIGATION_REFERENCES if key in state)
        return self._run_native(operation, self.navigation, self.reference)

    def _run_native(self, operation, *args, **kwargs):
        before = tuple(getattr(self.navigation, phase[0], None) for phase in _DEFERRED_PLAY)
        timer_before = self._timer()
        callbacks = _timer_callbacks(timer_before)
        try:
            callbacks_before = tuple(callbacks or ()) if callbacks is not None else None
        except _NATIVE_ERRORS:
            callbacks_before = None
        recover_reused = (callbacks_before is None and timer_before is not None
                          and (id(timer_before) in self._timers
                               or _call(timer_before, 'isActive') in (False, 0)
                               or self._callbacks_for_other_references(callbacks)))
        try:
            result = operation(*args, **kwargs)
        finally:
            if self.requested:
                try:
                    self._track_deferred(before)
                finally:
                    self._guard_timer(timer_before, callbacks_before, recover_reused=recover_reused)
        if self.requested:
            self.superseded()
        return result

    def _run_deferred(self, operation, *args, **kwargs):
        try:
            if self.superseded():
                if self._handed_off:
                    self.cancel()
                return None
            result = self._run_native(operation, *args, **kwargs)
            if not self._handed_off or self._can_wait_for_restore():
                return result
        except Exception as error:
            log_event('playback', 'The deferred service tune failed', error)
            result = None
        self._finish_handoff()
        return result

    def _track_deferred(self, before):
        for (attribute, timer, dispatcher), previous in zip(_DEFERRED_PLAY, before):
            payload = getattr(self.navigation, attribute, None)
            if payload is None or payload is previous:
                continue
            if not _same_reference(_deferred_reference(payload), self.reference):
                continue
            prior = self._deferred.get(attribute)
            if prior is not None:
                prior.detach()
            pending = _DeferredPlay(
                self, attribute, payload, getattr(self.navigation, timer, None),
                getattr(self.navigation, dispatcher, None))
            self._deferred[attribute] = pending
            pending.guard()

    @property
    def deferred_play(self):
        return any(pending.active() for pending in self._deferred.values())

    def _has_pending(self, *, wrapped_only=False):
        if any(pending.active() and pending.timer is not None
               and (not wrapped_only or pending.wrapped)
               and _call(pending.timer, 'isActive') not in (False, 0)
               for pending in self._deferred.values()):
            return True
        for timer, opaque in self._timers.values():
            if _call(timer, 'isActive') in (False, 0):
                continue
            if opaque and not wrapped_only:
                return True
            callbacks = _timer_callbacks(timer)
            if callbacks is None:
                if not wrapped_only:
                    return True
                continue
            try:
                for index in range(len(callbacks)):
                    callback = callbacks[index]
                    if isinstance(callback, _GuardedRetry) and callback.owner is self:
                        return True
            except _NATIVE_ERRORS:
                if not wrapped_only:
                    return True
        return False

    def _start_restore_watch(self):
        if self._restore_timer is not None:
            return True
        if eTimer is None:
            return False
        try:
            self._restore_timer = eTimer()
            self._restore_connection = connect_timer(self._restore_timer, self._check_restore)
            self._restore_deadline = time.monotonic() + _LIVE_RESTORE_TIMEOUT
            # Retain the timer after the closing screen has been destroyed.
            _LIVE_RESTORE_WATCHES[id(self.navigation)] = self
            if start_timer(self._restore_timer, LIVE_STARTUP_POLL_MS):
                return True
        except _NATIVE_ERRORS as error:
            log_event('playback', 'Could not watch the deferred service restore', error)
        self._stop_restore_watch()
        return False

    def _stop_restore_watch(self):
        timer, self._restore_timer = self._restore_timer, None
        if timer is None:
            return
        slot = id(self.navigation)
        if _LIVE_RESTORE_WATCHES.get(slot) is self:
            _LIVE_RESTORE_WATCHES.pop(slot, None)
        stop_timer(timer)
        _call(self._restore_connection, 'disconnect')
        self._restore_connection = None
        _call(_timer_callbacks(timer), 'clear')

    def _check_restore(self):
        if self._restore_timer is None:
            return
        try:
            if self.superseded():
                self.cancel()
                return
            # An opaque native callback may rearm Navigation's timer itself.
            if (time.monotonic() < self._restore_deadline
                    and (self._has_pending() or navigation_pending_reference(self.navigation) is not None
                         or _call(self._timer(), 'isActive'))
                    and start_timer(self._restore_timer, LIVE_STARTUP_POLL_MS)):
                return
        except _NATIVE_ERRORS as error:
            log_event('playback', 'Could not verify the deferred service restore', error)
        self._finish_handoff()

    def _can_wait_for_restore(self):
        return self._has_pending() and (self._on_restore_complete is None
                                       or self._has_pending(wrapped_only=True)
                                       or self._start_restore_watch())

    def _finish_handoff(self):
        on_complete = self._on_restore_complete
        self.cancel()
        if on_complete is not None:
            try:
                on_complete()
            except _NATIVE_ERRORS as error:
                log_event('playback', 'Could not finish the deferred service restore', error)

    def handoff(self, on_complete=None):
        """Leave a queued restore with Navigation and keep its ownership guard."""
        if self.requested and not self.superseded():
            self._on_restore_complete = on_complete
            if self._can_wait_for_restore():
                self._handed_off = True
                return True
        self.cancel()
        return False

    def superseded(self):
        if not self.requested:
            return False
        pending = navigation_pending_reference(self.navigation)
        if pending is not None and not _same_reference(pending, self.reference):
            return True
        active = navigation_reference(self.navigation, include_original=False)
        if active is None:
            return False
        if navigation_matches(self.navigation, self.reference) is True:
            self._waiting_reference = None
            return False
        return not _same_reference(active, self._waiting_reference)

    def _matches(self, callback):
        # Tools.BoundFunction exposes fnc/args; partial uses func/args.
        if isinstance(callback, _GuardedRetry):
            return callback.owner is self
        return _same_reference(_retry_callback_reference(self.navigation, callback), self.reference)

    def _callbacks_for_other_references(self, callbacks):
        """Check prior ownership by index when copying the list is unavailable."""
        try:
            if callbacks:
                for index in range(len(callbacks)):
                    reference = _retry_callback_reference(self.navigation, callbacks[index])
                    if reference is None or _same_reference(reference, self.reference):
                        return False
                return True
        except _NATIVE_ERRORS:
            pass
        return False

    def _guard_timer(self, before, previous, *, recover_reused=False):
        timer = self._timer()
        if timer is None:
            return
        unobserved_rearm = timer is before and previous is None
        if unobserved_rearm:
            if not recover_reused or _call(timer, 'isActive') in (False, 0):
                return
            # Keep observing a reused timer even if no callback can be identified.
            self._timers[id(timer)] = (timer, True)
        callbacks = _timer_callbacks(timer)
        for index in range(len(callbacks) if callbacks is not None else 0):
            callback = callbacks[index]
            if isinstance(callback, _GuardedRetry) or (timer is before and previous is not None and callback in previous):
                continue
            if self._matches(callback) or (not unobserved_rearm and getattr(callback, 'args', None) is None):
                try:
                    self._timers[id(timer)] = (timer, False)
                    callbacks[index] = _GuardedRetry(self, callback)
                except _NATIVE_ERRORS:
                    # A failed wrapper must not leave this tune armed after EXIT.
                    try:
                        del callbacks[index]
                    except _NATIVE_ERRORS:
                        if len(callbacks) == 1:
                            stop_timer(timer)
                    else:
                        if not callbacks:
                            stop_timer(timer)
                    raise
        if not callbacks and timer is not before:
            self._timers[id(timer)] = (timer, True)

    def _cancel_timer(self, timer, opaque):
        callbacks = _timer_callbacks(timer)
        try:
            if not callbacks:
                if opaque:
                    stop_timer(timer)
                return
            owned_only = True
            # Remove only this tune's callbacks without allocating a copy at EXIT.
            for index in range(len(callbacks) - 1, -1, -1):
                callback = callbacks[index]
                if not isinstance(callback, _GuardedRetry) or callback.owner is not self:
                    owned_only = False
                    continue
                callback.owner = callback.callback = None
                try:
                    del callbacks[index]
                except _NATIVE_ERRORS:
                    pass
            if owned_only:
                stop_timer(timer)
        except _NATIVE_ERRORS:
            pass

    def cancel(self):
        if not self.requested:
            return
        try:
            restore_metadata = (self.deferred_play and self._original_references and not self.superseded()
                                and _call(self.navigation, 'getCurrentService') is self._original_service)
        except _NATIVE_ERRORS:
            restore_metadata = False
        self.requested = False
        self._on_restore_complete = None
        try:
            self._stop_restore_watch()
            for pending in self._deferred.values():
                pending.cancel()
            for timer, opaque in self._timers.values():
                self._cancel_timer(timer, opaque)
            if restore_metadata:
                # OpenViX publishes the new reference before stopping the old
                # decoder. Undo the early assignment if that play was cancelled.
                for attribute, original in self._original_references:
                    if _same_reference(getattr(self.navigation, attribute, None), self.reference):
                        setattr(self.navigation, attribute, original)
        except _NATIVE_ERRORS:
            pass
        finally:
            self._deferred.clear()
            self._timers.clear()
            self._original_service = None
            self._original_references = ()
            self._handed_off = False


def restore_live_navigation(navigation, reference, play, *, require_service=False, on_deferred_failure=None):
    """Restore playback without depending on the closing screen or its timer."""
    def restore(retry_deferred):
        watch = _LIVE_RESTORE_WATCHES.get(id(navigation)) if require_service else None
        if watch is not None:
            if not watch.superseded():
                return True
            watch.cancel()
        if (navigation_pending_reference(navigation) is not None
                or navigation_is_playing(navigation, reference, include_original=not require_service)):
            return True
        previous = navigation_reference(navigation, include_original=False) if require_service else None
        if require_service and navigation_matches(navigation, reference, include_original=False) is True:
            try:
                # Images can reject tuning the same reference before checking its decoder.
                if not navigation.getCurrentService():
                    navigation.stopService()
            except _NATIVE_ERRORS as error:
                log_event('playback', 'Could not clear a stale service before restoring', error)
        def complete():
            if (navigation_taken_over(navigation, reference, previous, include_original=False)
                    or navigation_is_playing(navigation, reference, include_original=False)):
                return
            if retry_deferred:
                try:
                    if restore(False):
                        return
                except Exception as error:
                    log_event('playback', 'Could not retry the deferred service restore', error)
            if on_deferred_failure is not None:
                on_deferred_failure()

        retry = NativeTuneRetry(navigation, reference)
        try:
            retry.play(play)
            was_pending = require_service and retry._has_pending()
            handed_off = retry.handoff(complete if require_service else None)
        except Exception:
            retry.cancel()
            raise
        if handed_off or navigation_is_playing(navigation, reference, include_original=not require_service):
            return True
        if was_pending and retry_deferred:
            # An image with hidden callbacks may also fail to arm our observer.
            if navigation_taken_over(navigation, reference, previous, include_original=False):
                return True
            return restore(False)
        return not require_service and navigation_matches(navigation, reference, include_original=False) is True

    return restore(True)


def _clock_progress(previous, current):
    return (previous is not None and current is not None
            and 0 < ((current - previous) & _PTS_MASK) <= 450000)


def _video_size(snapshot):
    return (snapshot.get('width') or 0) > 0 and (snapshot.get('height') or 0) > 0


def _startup_snapshot(service, information):
    return media_snapshot(service, information, verify_video=True)


def _pid(info, information, name):
    key = getattr(information, name, None)
    value = _call(info, 'getInfo', key) if key is not None else None
    return value if isinstance(value, int) and 0 < value < 0x1fff else None


def _radio(reference, info, information):
    video_key = getattr(information, 'sVideoPID', None)
    video_pid = _call(info, 'getInfo', video_key) if video_key is not None else None
    if video_pid in (0, 0x1fff) and _pid(info, information, 'sAudioPID') is not None:
        return True
    service_type = _call(reference, 'getData', 0)
    if service_type in (2, 10):
        return True
    path = _call(reference, 'getPath')
    if isinstance(path, str):
        return path.split('?', 1)[0].lower().endswith(('.aac', '.flac', '.m4a', '.mp3', '.oga', '.opus', '.wav'))
    return False


def _play_position(service):
    position = _call(_call(service, 'seek'), 'getPlayPosition')
    if isinstance(position, (tuple, list)) and len(position) >= 2 and position[0] == 0:
        return _normalise_pts(position[1])
    return None


class LiveTuneCheck:
    """Sample startup only. A completed check owns no listener or timer."""

    def __init__(self, navigation, reference, information, *, snapshot=None, clock=None,
                 preview_service_type=None, require_media=False):
        self.navigation = navigation
        self.reference = reference
        self.information = information
        self.snapshot = snapshot or _startup_snapshot
        self.clock = clock or time.monotonic
        self.preview_service_type = preview_service_type
        self.require_media = require_media
        started_at = self.clock()
        self.deadline = started_at + LIVE_STARTUP_TIMEOUT
        self._position_sample_at = started_at + _PREVIEW_POSITION_DELAY
        self._decoder_sample_at = self._position_sample_at + _FRAME_COUNTER_GRACE
        self._previous_decoder_clock = None
        self.retry = NativeTuneRetry(navigation, reference)
        self.previous_service = None
        self.previous = None
        self._service_clock_samples = {}
        self._video_measurement_seen = False
        self.frame_sample_since = None
        self.video_steps = {}
        self.audio_steps = self.position_steps = 0
        self._failure_events = set()
        self._events = None
        self._failed = False
        if self.require_media:
            self.deadline += LIVE_SERVICE_INFO_GRACE
            self._watch_service_failure()

    def play(self, operation):
        if not navigation_is_playing(self.navigation, self.reference):
            self.previous_service = _call(self.navigation, 'getCurrentService')
            if self.require_media:
                pts = self._decoder_pts()
                if pts:
                    self._previous_decoder_clock = (pts, self.clock())
        return self.retry.play(operation)

    def cancel(self):
        events, self._events = self._events, None
        if events is not None:
            try:
                events.remove(self._on_service_event)
            except _NATIVE_ERRORS:
                pass
        self.retry.cancel()

    def _watch_service_failure(self):
        for name in ('evTuneFailed', 'evEOF'):
            value = getattr(iPlayableService, name, None)
            if isinstance(value, int):
                self._failure_events.add(value)
        user_event = getattr(iPlayableService, 'evUser', None)
        if self.preview_service_type in (5001, 5002) and isinstance(user_event, int):
            self._failure_events.add(user_event + 12)
        if self._failure_events:
            events = getattr(self.navigation, 'event', None)
            try:
                events.append(self._on_service_event)
            except _NATIVE_ERRORS:
                return
            self._events = events

    def _on_service_event(self, event):
        if (self._events is None or event not in self._failure_events or self.retry.deferred_play
                or navigation_matches(self.navigation, self.reference, include_original=False) is not True):
            return
        service = _call(self.navigation, 'getCurrentService')
        if service is not None and service is not self.previous_service:
            # Let the screen's timer handle the failure outside native event dispatch.
            self._failed = True

    def superseded(self):
        if self.retry.requested:
            return self.retry.superseded()
        return navigation_taken_over(self.navigation, self.reference)

    def _service_media_ready(self, service):
        info = _call(service, 'info')
        width = _call(info, 'getInfo', getattr(self.information, 'sVideoWidth', None))
        height = _call(info, 'getInfo', getattr(self.information, 'sVideoHeight', None))
        if isinstance(width, int) and width > 0 and isinstance(height, int) and height > 0:
            return True
        if _pid(info, self.information, 'sVideoPID') is not None:
            return True
        if _radio(self.reference, info, self.information):
            tracks = _call(_call(service, 'audioTracks'), 'getNumberOfTracks')
            return isinstance(tracks, int) and tracks > 0
        return False

    def _service_clock_advancing(self, name, pts, now, max_gap=_VIDEO_CLOCK_GAP):
        sample = self._service_clock_samples.get(name)
        steps = 0
        if sample is not None:
            previous, sampled_at, previous_steps = sample
            if now - sampled_at <= max_gap:
                if pts is not None and pts == previous:
                    return False
                if _clock_progress(previous, pts):
                    steps = previous_steps + 1
        self._service_clock_samples[name] = (pts, now, steps)
        return steps >= 2

    def _service_video_advancing(self, now):
        # Some images expose the video-plane clock before service metadata.
        # Try procfs first so normal startup does not need a decoder handle.
        try:
            pts = _read_proc_pts('/proc/stb/vmpeg/0/pts')
        except _NATIVE_ERRORS:
            pts = None
        if pts:
            self._video_measurement_seen = True
        return self._service_clock_advancing('video', pts, now)

    @staticmethod
    def _decoder_pts():
        try:
            return _read_dvb_video_pts()
        except _NATIVE_ERRORS:
            return None

    def _poll_decoder_media(self, service, now, allow_unverified_preview, position_clock):
        if now < self._decoder_sample_at:
            return None
        self._decoder_sample_at = now + _DECODER_SAMPLE_INTERVAL
        try:
            frames = _read_displayed_frames()
        except _NATIVE_ERRORS:
            frames = None
        if frames:
            self._video_measurement_seen = True
        if self._service_clock_advancing('displayed_frames', frames, now):
            return True
        if self._video_measurement_seen and position_clock is None:
            return None

        pts = None if self._video_measurement_seen else self._decoder_pts()
        ready = self._service_media_ready(service)
        previous_clock = self._previous_decoder_clock
        if self._service_clock_advancing('decoder_pts', pts, now):
            if previous_clock is not None:
                previous_pts, sampled_at = previous_clock
                predicted = previous_pts + int((now - sampled_at) * 90000)
                difference = ((pts - predicted + (1 << 32)) & _PTS_MASK) - (1 << 32)
                if abs(difference) > _PREVIOUS_CLOCK_TOLERANCE:
                    # The old decoder clock can keep advancing under a black
                    # picture. A new clock plus valid decoder geometry is
                    # also usable when ServiceApp omits dimensions.
                    if ready or read_resolution(service, self.information):
                        return LIVE_DECODER_RUNNING
                elif (ready and self._service_clock_advancing(
                        'position', _play_position(service), now, _POSITION_CLOCK_GAP)):
                    return LIVE_DECODER_RUNNING
            elif ready:
                return LIVE_DECODER_RUNNING
        if position_clock is not None:
            # Some receivers retain a fixed picture counter during IPTV playback.
            # Accept only progress reported by the current, fully selected service.
            active = navigation_reference(self.navigation, include_original=False)
            if (not ready or not _same_reference(active, self.reference)
                    or navigation_pending_reference(self.navigation) is not None):
                self._service_clock_samples.pop(position_clock, None)
                return None
        elif allow_unverified_preview and frames is None and not pts and ready:
            position_clock = 'position'
        if (position_clock is not None and
                self._service_clock_advancing(position_clock, _play_position(service), now, _POSITION_CLOCK_GAP)):
            return LIVE_VIDEO_UNVERIFIED
        return None

    def _poll_required_media(self, service, now, expired, allow_unverified_preview, position_clock):
        # A fresh service may expose its stream info before its clocks. A service
        # adopted from fullscreen can still carry metadata from its last picture.
        if now < self._position_sample_at and not expired:
            return None
        if self._service_video_advancing(now):
            return True
        info = _call(service, 'info')
        if _radio(self.reference, info, self.information):
            if self._service_clock_advancing('position', _play_position(service), now, _POSITION_CLOCK_GAP):
                return LIVE_VIDEO_UNVERIFIED
            try:
                pts = _read_proc_pts('/proc/stb/audio/0/pts')
            except _NATIVE_ERRORS:
                pts = None
            if self._service_clock_advancing('audio', pts, now):
                return LIVE_VIDEO_UNVERIFIED
        else:
            started = self._poll_decoder_media(service, now, allow_unverified_preview, position_clock)
            if started is not None:
                return started
        if expired:
            log_event('playback', 'Live media confirmation expired decoder_samples={} position_samples={} video_counter={}'.format(
                self._service_clock_samples.get('decoder_pts', (None, None, 0))[2],
                self._service_clock_samples.get(position_clock or 'position', (None, None, 0))[2],
                self._video_measurement_seen))
        return False if expired else None

    def poll(self, force=False, *, verify_video=True, allow_unverified_preview=False,
             allow_late_media=False, allow_position_fallback=False):
        """Report observed media, legacy playback, a timeout, or a pending tune."""
        now = self.clock()
        expired = not allow_late_media and (force or now >= self.deadline)
        if self._failed and not allow_late_media:
            log_event('playback', 'Native playback reported a startup failure')
            return False
        service = _call(self.navigation, 'getCurrentService')
        matches = navigation_matches(self.navigation, self.reference, include_original=not self.require_media)
        if (not service or service is self.previous_service or self.retry.deferred_play
                or matches is False or (self.require_media and matches is not True)):
            if expired and self.require_media:
                log_event('playback', 'Live service did not become current active={} matches={} previous={} deferred={}'.format(
                    bool(service), matches, service is not None and service is self.previous_service,
                    self.retry.deferred_play))
            self.previous = None
            self._service_clock_samples.clear()
            self._video_measurement_seen = False
            self.frame_sample_since = None
            self.video_steps.clear()
            self.audio_steps = self.position_steps = 0
            return False if expired else None
        if self.require_media:
            self.previous_service = None
            position_clock = None
            if allow_late_media:
                # Require fresh progress after the original warning or native error.
                position_clock = 'late_play_position'
            elif allow_position_fallback:
                position_clock = 'fullscreen_play_position'
            return self._poll_required_media(service, now, expired, allow_unverified_preview, position_clock)
        if not verify_video:
            # A fullscreen player can show its own buffering. Only the Mini
            # TV overlay needs to wait for evidence before exposing the plane.
            return True
        if self.preview_service_type is not None:
            # Query the current playback service for its stream dimensions.
            # Release the old service and leave the DVB device to the player.
            self.previous_service = None
            if self._service_media_ready(service):
                return True
            if force or now >= self.deadline + LIVE_SERVICE_INFO_GRACE:
                return False
            check_position = (self.preview_service_type in (4097, 5001)
                              and now >= self.deadline - LIVE_STARTUP_TIMEOUT + _PREVIEW_POSITION_DELAY)
            if not expired and not check_position:
                return None
            if navigation_matches(self.navigation, self.reference, include_original=False) is not True:
                self._service_clock_samples.clear()
                return None
            if expired and self._service_video_advancing(now):
                return True
            if check_position and self._service_clock_advancing('position', _play_position(service), now):
                # GStreamer players can play without exposing video dimensions or a video clock.
                return LIVE_VIDEO_UNVERIFIED
            return None
        try:
            media = self.snapshot(service, self.information)
        except _NATIVE_ERRORS:
            media = {}
        info = _call(service, 'info')
        has_video = _video_size(media) or _pid(info, self.information, 'sVideoPID') is not None
        radio = not has_video and _radio(self.reference, info, self.information)
        clocks = media.get('video_clocks') or {media.get('video_pts_source'): media.get('video_pts')}
        video = {source: _normalise_pts(pts) for source, pts in clocks.items()}
        frames = media.get('displayed_frames')
        audio = _normalise_pts(media.get('audio_pts'))
        played = _play_position(service) if radio else None
        advancing = set()
        if self.previous is not None:
            old_frames, old_video, old_audio, old_position = self.previous
            if frames is not None and old_frames is not None and 0 < frames - old_frames <= 1500:
                return True
            if frames != old_frames:
                self.frame_sample_since = now
                self.video_steps.clear()
            for source in self.video_steps.keys() - video.keys():
                del self.video_steps[source]
            for source, pts in video.items():
                previous_pts = old_video.get(source)
                if _clock_progress(previous_pts, pts):
                    steps, last = self.video_steps.get(source, (0, now))
                    steps = steps + 1 if now - last <= _VIDEO_CLOCK_GAP else 1
                    self.video_steps[source] = (steps, now)
                    if steps >= 2:
                        advancing.add(source)
                elif pts is None or pts != previous_pts:
                    self.video_steps.pop(source, None)
            self.audio_steps += int(_clock_progress(old_audio, audio))
            self.position_steps += int(_clock_progress(old_position, played))
        else:
            self.frame_sample_since = now
        self.previous = (frames, video, audio, played)
        static_counter = now - self.frame_sample_since >= _FRAME_COUNTER_GRACE
        # VIDEO_GET_PTS can come from the parser. A stalled frame counter
        # may only be overridden by a currently advancing video-plane clock.
        if 'proc_video' in advancing and (frames is None or static_counter):
            return True
        if radio and max(self.audio_steps, self.position_steps) >= 2:
            return True
        parser_steps, parser_updated = self.video_steps.get('dvb', (0, now))
        if (expired and frames in (None, 0) and video.get('proc_video') in (None, 0)
                and has_video and parser_steps >= 2 and now - parser_updated <= _VIDEO_CLOCK_GAP):
            return LIVE_VIDEO_UNVERIFIED
        return False if expired else None
