# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later
"""Separate fullscreen live TV's short 0 from its held restart gesture."""

import time

from .source_loader import connect_timer, stop_timer


HOLD_SECONDS = 1.0
_KEY_ERRORS = (AttributeError, TypeError, RuntimeError, OSError, MemoryError)


class LiveZeroKey(object):
    def __init__(self, timer_factory, is_active, on_short, on_long,
                 prime_native=None, clock=None):
        self._active = is_active
        self._short = on_short
        self._long = on_long
        self._prime_native = prime_native
        self._clock = clock or time.monotonic
        self._pressed_at = None
        self._fired = False
        self._priming = False
        self._closed = False
        self._timer = None
        self._connection = None
        try:
            timer = timer_factory()
            self._connection = connect_timer(timer, self._hold_expired)
        except _KEY_ERRORS:
            pass
        else:
            self._timer = timer

    def cancel(self):
        self._pressed_at = None
        self._fired = False
        stop_timer(self._timer)

    def close(self):
        self._closed = True
        self.cancel()
        self._connection = None

    def _schedule_hold(self, remaining):
        if self._timer is None:
            return
        try:
            self._timer.start(max(1, int(remaining * 1000 + 0.999)), True)
        except _KEY_ERRORS:
            # Native repeat and release events can still complete the hold.
            stop_timer(self._timer)

    def _hold_expired(self):
        if self._closed or self._pressed_at is None or self._fired:
            return
        if not self._active():
            self.cancel()
            return
        remaining = HOLD_SECONDS - (self._clock() - self._pressed_at)
        if remaining > 0:
            self._schedule_hold(remaining)
            return
        self._fired = True
        stop_timer(self._timer)
        self._long()

    def handle(self, flag):
        if self._priming:
            return 1
        if self._closed or not self._active():
            self.cancel()
            return 0
        if flag == 0:
            if self._pressed_at is None:
                self._pressed_at = self._clock()
                self._fired = False
                self._schedule_hold(HOLD_SECONDS)
            return 1
        if self._pressed_at is None:
            # Stray releases/repeats must not reach the ordinary 0 ActionMap.
            return 1
        if flag == 3 and self._prime_native is not None:
            # OpenPLi drops break after its native long flag; OpenATV may
            # replace it with stop. A consumed make preserves native release
            # bookkeeping without resetting our original one-second deadline.
            self._priming = True
            try:
                self._prime_native()
            except _KEY_ERRORS:
                pass
            finally:
                self._priming = False
        if flag in (1, 5):
            elapsed = self._clock() - self._pressed_at
            fired = self._fired
            self.cancel()
            if not fired:
                (self._long if elapsed >= HOLD_SECONDS else self._short)()
        elif flag in (2, 3):
            self._hold_expired()
        return 1
