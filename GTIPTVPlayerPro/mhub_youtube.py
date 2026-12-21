# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later
"""On-demand YouTube resolution for mHub series. Loaded only for a typed video ID."""

from . import settings, youtube_startup
from .content import ContentError
from .i18n import metadata_language
from .youtube_options import DEFAULT_YOUTUBE_QUALITY, YOUTUBE_QUALITIES
from .youtube_playback import native_youtube_service_url, youtube_stream_parts
from .youtube_vendor.config import EXTRACT_LOCK, set_preferences
from .youtube_vendor.video_url import YouTubeVideoUrl


class _EpisodeResolver(YouTubeVideoUrl):
    def __init__(self, check_scope):
        super().__init__()
        self._check_scope = check_scope

    def _download_webpage(self, *args, **kwargs):
        # Respect EXIT and the remaining link budget between network calls,
        # including the resolver's internal fallbacks.
        self._probe_deadline = self._check_scope()[1]
        return super()._download_webpage(*args, **kwargs)


def _failure(code):
    return ContentError(youtube_startup.ERROR_MESSAGES[code], ContentError.PLAYBACK_URL)


def resolve_episode_stream(client, video_id, compatible=False):
    """Return a 5002 input and whether a muxed AVC retry could help.

    Preserve the mHub episode identity for resume, subtitles and history.
    No second UI session or global player preference changes are needed.
    """
    check = client._check_scope
    check()
    native = youtube_startup.probe_native_player()
    check()
    if not native.get("available"):
        raise _failure("youtube_native_player_required")
    prefs = settings.load_player_settings()
    quality = str(prefs.youtube_resolution)
    if quality not in YOUTUBE_QUALITIES:
        quality = DEFAULT_YOUTUBE_QUALITY
    mode = "compatible" if compatible or native.get("separate_audio") is False else prefs.youtube_stream_mode
    resolver = _EpisodeResolver(check)
    resolver.preferred_quality = int(quality)
    resolver.allow_separate_audio = mode != "compatible"
    resolver.allowed_codecs = (youtube_startup.receiver_youtube_codecs()
                               if resolver.allow_separate_audio else frozenset(("h264",)))
    try:
        with client._locked(EXTRACT_LOCK):
            set_preferences(quality, metadata_language(), prefs.youtube_dash, mode, prefs.youtube_audio_preference)
            stream = resolver.extract(video_id)
        check()
        unused_video, audio = youtube_stream_parts(stream)
        if (not 0 < resolver.selected_quality <= int(quality)
                or resolver.selected_video_codec not in resolver.allowed_codecs
                or (audio and not resolver.allow_separate_audio)):
            raise _failure("youtube_stream_unavailable")
        url = native_youtube_service_url(stream)
        return url, bool(audio or resolver.selected_video_codec != "h264")
    except ContentError:
        raise
    except Exception:
        check()
        raise _failure("youtube_stream_unavailable" if resolver.response_received
                       else "youtube_resolve_failed") from None
