# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later
"""Favorite-relative live channel numbers, scoped to the focused screen."""

from Components.Label import Label
from Screens.Screen import Screen
from enigma import eTimer, getDesktop

from .diagnostics import log_event
from .i18n import _
from .source_loader import connect_timer, stop_timer
from .typography import fit_dynamic_text, font_px


def numbered_live(entries, limit=None):
    """Yield (channel number, actual index, channel) in the visible saved order."""
    number = 0
    for index, item in enumerate(entries):
        if limit is not None and index >= limit:
            break
        if getattr(item, 'content_type', '') == 'live' and not getattr(item, 'm3u_stale', False):
            number += 1
            yield number, index, item


class GTFavoriteNumberOverlay(Screen):
    """Non-modal OSD. Never interrupt the playing service or take remote focus."""

    def __init__(self, session):
        size = getDesktop(0).size()
        scale = min(size.width() / 1920.0, size.height() / 1080.0)
        px = lambda n: max(1, round(n * scale))
        self._font = font_px(px, 32, role='body')
        self.skin = (
            '<screen name="GTFavoriteNumberOverlay" position="{},{}" size="{},{}" '
            'flags="wfNoBorder" backgroundColor="#10081729" zPosition="220">'
            '<widget name="digits" position="0,0" size="{},{}" font="Regular;{}" '
            'foregroundColor="#20D5ED" transparent="1" halign="center" valign="center" noWrap="1" />'
            '<widget name="channel" position="{},0" size="{},{}" font="Regular;{}" '
            'foregroundColor="#EDF2F8" transparent="1" valign="center" noWrap="1" />'
            '</screen>'
        ).format(size.width() - px(894), px(48), px(846), px(80),
                 px(148), px(80), font_px(px, 36, role='body'),
                 px(152), px(674), px(80), self._font)
        Screen.__init__(self, session)
        self['digits'] = Label('')
        self['channel'] = Label('')

    def display(self, digits, item):
        self['digits'].setText(digits)
        title = getattr(item, 'name', '') or _('Not available')
        fit_dynamic_text(self['channel'], title, max_lines=1, preferred_size=self._font,
                         min_size=max(9, self._font * 2 // 3), fallback_chars=35)
        self.show()


class FavoriteNumberInput:
    """Keep a pending number private to one Favorites grid or its live player."""

    def __init__(self, owner, ready, tune):
        self.owner = owner
        self.ready = ready
        self.tune = tune
        self.digits = ''
        self._generation = 0
        self._timer = self._connection = self._overlay = None
        if hasattr(owner, 'onExecEnd'):
            owner.onExecEnd.append(self.cancel)
        owner.onClose.append(self.close)

    def has_focus(self):
        """Ignore keys queued for the parent while a child or EXIT owns input."""
        owner = self.owner
        session = getattr(owner, 'session', None)
        return (getattr(owner, '_closed', True) is False and not getattr(owner, '_closing', False)
                and not getattr(owner, '_live_exit_pending', False)
                and getattr(owner, '_web_suspended', None) is None
                and getattr(session, 'current_dialog', None) is owner
                and getattr(session, 'in_exec', True))

    def _active(self):
        return self.has_focus() and self.ready()

    def _target(self):
        if self.digits.isdigit():
            target = int(self.digits)
            # A short 0 can append a channel from outside Favorites. Never number it.
            limit = getattr(self.owner, '_live_recall_base_count', None)
            for number, index, item in numbered_live(self.owner._entries, limit):
                if number == target:
                    return index, item
        return None, None

    def _disarm(self):
        self._generation += 1
        timer, self._timer = self._timer, None
        self._connection = None
        stop_timer(timer)

    def cancel(self):
        self._disarm()
        self.digits = ''
        if self._overlay is not None:
            try:
                self._overlay.hide()
            except Exception:
                pass

    def close(self):
        owner, self.owner = self.owner, None
        self.ready = self.tune = None
        self.cancel()
        overlay, self._overlay = self._overlay, None
        if overlay is not None:
            try:
                owner.session.deleteDialog(overlay)
            except Exception:
                pass

    def digit(self, digit):
        try:
            if not self._active() or (digit == '0' and not self.digits):
                return 1
            self._disarm()
            generation = self._generation
            # The store is capped at 2000. Do not tune a valid prefix on overflow.
            self.digits = self.digits + digit if len(self.digits) < 4 else '----'
            if self._overlay is None:
                self._overlay = self.owner.session.instantiateDialog(GTFavoriteNumberOverlay)
            self._overlay.display(self.digits, self._target()[1])
            if generation != self._generation or not self._active():
                self.cancel()
                return 1
        except Exception as error:
            # Never schedule an invisible channel switch.
            self.cancel()
            self._failure(error)
            return 1
        try:
            self._timer = eTimer()
            self._connection = connect_timer(self._timer, lambda: self.confirm(generation))
            self._timer.start(1500, True)
        except Exception:
            # A failed native timer still leaves manual OK and EXIT available.
            self._disarm()
        return 1

    def confirm(self, generation=None):
        if generation is not None and generation != self._generation:
            return
        try:
            if not self.digits or not self._active():
                self.cancel()
                return
            index, item = self._target()
            self.cancel()
            if item is not None and self._active():
                self.tune(index)
        except Exception as error:
            self.cancel()
            self._failure(error)

    def _failure(self, error):
        try:
            log_event('favorites', 'Could not select channel number', error=error)
            if self._active():
                from Screens.MessageBox import MessageBox
                self.owner.session.open(MessageBox, _('Could not open the stream.'),
                                        type=MessageBox.TYPE_INFO, timeout=3)
        except Exception:
            pass

    def _dispatch(self, name, action, *args):
        if not self.has_focus():
            if self.digits:
                self.cancel()
            return 1
        if self.digits:
            if name == 'ok':
                self.confirm()
                return 1
            self.cancel()
            if name == 'cancel':
                return 1
        return action(*args)

    def actions(self, mapping, numbers=False):
        """Preserve existing actions, including the image's standalone 0 fallback."""
        def wrap(name, action):
            return lambda *args: self._dispatch(name, action, *args)
        bound = {name: wrap(name, action) for name, action in mapping.items()}
        if numbers:
            zero = mapping.get('0')
            for digit in '0123456789':
                bound[digit] = lambda *args, value=digit: self.digit(value)
            if zero is not None:
                bound['0'] = lambda *args: self.digit('0') if self.digits else self._dispatch('0', zero)
        return bound
