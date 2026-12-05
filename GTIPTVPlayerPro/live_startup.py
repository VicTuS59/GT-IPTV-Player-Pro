# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later
"""Confirm media for a single tune and cancel its image-owned delayed retry."""

import time

from .diagnostics import log_event
from .live_recovery import _normalise_pts, _read_proc_pts, media_snapshot, reference_identity
from .source_loader import stop_timer


LIVE_STARTUP_POLL_MS = 150
LIVE_STARTUP_TIMEOUT = 5.0
LIVE_SERVICE_INFO_GRACE = 5.0
LIVE_VIDEO_UNVERIFIED = object()
_PREVIEW_POSITION_DELAY = 0.6
_FRAME_COUNTER_GRACE = 0.6
_VIDEO_CLOCK_GAP = 0.9
_PTS_MASK = (1 << 33) - 1
_NATIVE_ERRORS = (AttributeError, OSError, RuntimeError, TypeError, ValueError, OverflowError, MemoryError)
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


def navigation_is_playing(navigation, reference):
    """An old service reference is not evidence that its decoder is running."""
    return (navigation_reference(navigation, include_original=False) is not None
            and navigation_matches(navigation, reference) is True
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


def navigation_pending_reference(navigation):
    """Read the requested reference without treating it as the playing service."""
    for attribute, _, _ in _DEFERRED_PLAY:
        reference = _deferred_reference(getattr(navigation, attribute, None))
        if reference is not None:
            return reference
    timer = getattr(navigation, 'retryServicePlayTimer', None)
    if not _call(timer, 'isActive'):
        return None
    for callback in _timer_callbacks(timer) or ():
        actual = callback.callback if isinstance(callback, _GuardedRetry) else callback
        action = getattr(actual, 'fnc', None) or getattr(actual, 'func', None)
        args = getattr(actual, 'args', ())
        if action == getattr(navigation, 'playService', None) and args:
            return args[0]
    return None


def navigation_taken_over(navigation, *owned):
    pending = navigation_pending_reference(navigation)
    if pending is not None:
        return not any(_same_reference(pending, reference) for reference in owned)
    return (navigation_reference(navigation, include_original=False) is not None
            and all(navigation_matches(navigation, reference) is False for reference in owned))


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
        if not owner.superseded():
            return owner._run_native(callback, *args, **kwargs)
        if owner._handed_off:
            owner.cancel()


class _DeferredPlay:
    """Track a native request without removing the image's permanent dispatcher."""

    def __init__(self, owner, attribute, payload, timer, dispatcher):
        self.owner = owner
        self.attribute = attribute
        self.payload = payload
        self.timer = timer
        self.dispatcher = dispatcher
        callbacks = _timer_callbacks(timer)
        for index, callback in enumerate(callbacks or ()):
            actual = callback.dispatcher if isinstance(callback, _DeferredPlay) else callback
            if actual == dispatcher:
                callbacks[index] = self
                break

    def active(self):
        return getattr(self.owner.navigation, self.attribute, None) is self.payload

    def detach(self):
        callbacks = _timer_callbacks(self.timer)
        for index, callback in enumerate(callbacks or ()):
            if callback is self:
                callbacks[index] = self.dispatcher
                break

    def cancel(self):
        self.detach()
        if self.active():
            if self.attribute == '_playRestArgs':
                self.owner.navigation._playRestArgs = None
            else:
                del self.owner.navigation._pendingPlay
            stop_timer(self.timer)

    def __call__(self, *args, **kwargs):
        self.detach()
        if not self.owner.requested:
            return None
        if not self.active():
            return self.dispatcher(*args, **kwargs)
        if self.owner.superseded():
            self.cancel()
            return None
        return self.owner._run_native(self.dispatcher, *args, **kwargs)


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
        callbacks_before = tuple(_timer_callbacks(timer_before) or ())
        failed = False
        try:
            return operation(*args, **kwargs)
        except Exception as error:
            if not self._handed_off:
                raise
            failed = True
            log_event('playback', 'The deferred service restore failed', error)
        finally:
            if self.requested:
                self._track_deferred(before)
                self._guard_timer(timer_before, callbacks_before)
                if failed or (self._handed_off and not self._has_pending()):
                    self.cancel()
                else:
                    self.superseded()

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
            self._deferred[attribute] = _DeferredPlay(
                self, attribute, payload, getattr(self.navigation, timer, None),
                getattr(self.navigation, dispatcher, None))

    @property
    def deferred_play(self):
        return any(pending.active() for pending in self._deferred.values())

    def _has_pending(self):
        if any(pending.active() and pending.timer is not None
               and _call(pending.timer, 'isActive') not in (False, 0)
               for pending in self._deferred.values()):
            return True
        for timer, opaque in self._timers.values():
            if _call(timer, 'isActive') in (False, 0):
                continue
            if opaque or any(isinstance(callback, _GuardedRetry) and callback.owner is self
                             for callback in _timer_callbacks(timer) or ()):
                return True
        return False

    def handoff(self):
        """Leave a queued restore with Navigation and keep its ownership guard."""
        if self.requested and self._has_pending() and not self.superseded():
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
        action = getattr(callback, 'fnc', None) or getattr(callback, 'func', None)
        args = getattr(callback, 'args', ())
        return bool(action == getattr(self.navigation, 'playService', None)
                    and args and _same_reference(args[0], self.reference))

    def _guard_timer(self, before, previous):
        timer = self._timer()
        callbacks = _timer_callbacks(timer)
        existing = tuple(callbacks or ())
        if timer is None or (timer is before and existing == previous):
            return
        for index, callback in enumerate(existing):
            if isinstance(callback, _GuardedRetry) or (timer is before and callback in previous):
                continue
            if self._matches(callback) or getattr(callback, 'args', None) is None:
                callbacks[index] = _GuardedRetry(self, callback)
                self._timers[id(timer)] = (timer, False)
        if not existing and timer is not before:
            self._timers[id(timer)] = (timer, True)

    def _cancel_timer(self, timer, opaque):
        callbacks = _timer_callbacks(timer)
        existing = tuple(callbacks or ())
        matching = [callback for callback in existing if isinstance(callback, _GuardedRetry)
                    and callback.owner is self]
        if opaque and not existing:
            stop_timer(timer)
        if matching:
            if len(matching) == len(existing):
                stop_timer(timer)
            for callback in matching:
                if callback in callbacks:
                    callbacks.remove(callback)

    def cancel(self):
        if not self.requested:
            return
        restore_metadata = (self.deferred_play and self._original_references and not self.superseded()
                            and _call(self.navigation, 'getCurrentService') is self._original_service)
        self.requested = False
        for pending in self._deferred.values():
            pending.cancel()
        self._deferred.clear()
        for timer, opaque in self._timers.values():
            self._cancel_timer(timer, opaque)
        self._timers.clear()
        if restore_metadata:
            # OpenViX publishes the new reference before stopping the old
            # decoder. Undo the early assignment if that play was cancelled.
            for attribute, original in self._original_references:
                if _same_reference(getattr(self.navigation, attribute, None), self.reference):
                    setattr(self.navigation, attribute, original)
        self._original_service = None
        self._original_references = ()
        self._handed_off = False


def restore_live_navigation(navigation, reference, play):
    """Restore once from a closing screen without requiring its UI timer."""
    if navigation_pending_reference(navigation) is not None or navigation_is_playing(navigation, reference):
        return True
    retry = NativeTuneRetry(navigation, reference)
    try:
        retry.play(play)
    except Exception:
        retry.cancel()
        raise
    return (retry.handoff() or navigation_is_playing(navigation, reference)
            or navigation_matches(navigation, reference, include_original=False) is True)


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
                 preview_service_type=None):
        self.navigation = navigation
        self.reference = reference
        self.information = information
        self.snapshot = snapshot or _startup_snapshot
        self.clock = clock or time.monotonic
        self.preview_service_type = preview_service_type
        self.deadline = self.clock() + LIVE_STARTUP_TIMEOUT
        self.retry = NativeTuneRetry(navigation, reference)
        self.previous_service = None
        self.previous = None
        self._service_clock_samples = {}
        self.frame_sample_since = None
        self.video_steps = {}
        self.audio_steps = self.position_steps = 0

    def play(self, operation):
        if not navigation_is_playing(self.navigation, self.reference):
            self.previous_service = _call(self.navigation, 'getCurrentService')
        return self.retry.play(operation)

    def cancel(self):
        self.retry.cancel()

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

    def _service_clock_advancing(self, name, pts, now):
        sample = self._service_clock_samples.get(name)
        steps = 0
        if sample is not None:
            previous, sampled_at, previous_steps = sample
            if now - sampled_at <= _VIDEO_CLOCK_GAP and _clock_progress(previous, pts):
                steps = previous_steps + 1
        self._service_clock_samples[name] = (pts, now, steps)
        return steps >= 2

    def _service_video_advancing(self, now):
        # Some images expose the video-plane clock before service metadata.
        # Read procfs only, leaving the DVB decoder device to the player.
        try:
            pts = _read_proc_pts('/proc/stb/vmpeg/0/pts')
        except _NATIVE_ERRORS:
            pts = None
        return self._service_clock_advancing('video', pts, now)

    def poll(self, force=False, *, verify_video=True):
        """Report observed media, legacy playback, a timeout, or a pending tune."""
        now = self.clock()
        expired = force or now >= self.deadline
        service = _call(self.navigation, 'getCurrentService')
        if (not service or service is self.previous_service or self.retry.deferred_play
                or navigation_matches(self.navigation, self.reference) is False):
            self.previous = None
            self._service_clock_samples.clear()
            self.frame_sample_since = None
            self.video_steps.clear()
            self.audio_steps = self.position_steps = 0
            return False if expired else None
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
