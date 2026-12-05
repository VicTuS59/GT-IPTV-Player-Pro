# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime
import errno
import os
import platform
import threading
from .utility_pages import _text as utility_text
from .auxiliary_presentation import skin_after as aux_skin_after, refresh_after as aux_refresh_after, setup as setup_aux
from .ui_update import (
    restore_parent_after_open_failure as _restore_parent_after_open_failure, set_visible,
)
from .typography import set_text_if_changed
from .search_file_presentation import skin_after as search_file_skin_after, refresh_after as search_file_refresh_after, setup as setup_search_file
from .broadcast_presentation import skin_after as broadcast_skin_after, refresh_after as broadcast_refresh_after, setup as setup_broadcast
from .seven_presentation import skin_after as seven_skin_after, refresh_after as seven_refresh_after, setup as setup_seven
from .utility_pages import skin_after, refresh_after, setup as setup_utility_pages
from .source_loader import (
    MANAGE_SOURCES_REQUESTED, NATIVE_TIMER_ERRORS, SourceLoader,
    connect_timer as _connect_timer, start_timer, stop_timer,
)
import textwrap
import time

from .action_map import ActionMap
try:
    from Components.FileList import FileList
except ImportError:
    FileList = None
from Components.Label import Label
from Components.Pixmap import Pixmap
from Components.Sources.List import List
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from enigma import eTimer, getDesktop

from . import (
    PLUGIN_HOMEPAGE,
    PLUGIN_ISSUES_URL,
    PLUGIN_LICENSE,
    PLUGIN_LICENSE_URL,
    PLUGIN_NAME,
    PLUGIN_VERSION,
)
from .background import attach_background, attach_pixmap, clear_memory_cache
from .appearance_skin import (
    appearance_pixmap, fit_appearance_text, glass_appearance_skin,
    refresh_appearance_palette, set_appearance_pixmap,
)
from .account_test_cache import account_test_fingerprint
from .auto_login import automatic_account, source_identity_key, toggle_auto_login as toggle_auto_login_selection
from .auto_login_ui import install_auto_login_overlay, show_auto_login_overlay, advance_auto_login_spinner
from .channel_highlight import CHANNEL_HIGHLIGHT_KEYS, DEFAULT_CHANNEL_HIGHLIGHT, channel_highlight_art, normalize_channel_highlight, normalize_selection_border, refresh_screen_selection, selection_border_art
from .dashboard_design import DashboardPresentation, dashboard_skin
from .welcome_design import WelcomePresentation, welcome_skin, sentence_caption
from .utility_design import SourcePresentation, SettingsPresentation, source_skin, settings_skin, settings_geometry
from .live_patch import deactivate as _deactivate_live_patch
from .category_lock import CategoryEditLockStore
from .category_lock_ui import (
    GTCategoryCodeInputScreen,
    RECOVERY_REQUEST,
)
from .content import ContentError
from .diagnostics import log_event
from .i18n import (
    N_,
    _,
    device_language,
    device_language_label,
    localized_upper,
    metadata_language,
)
from .metadata import MetadataError, TMDbMetadataClient, clear_metadata_cache
from .health_view import (
    HEALTH_SIGNAL_GREEN,
    HEALTH_SIGNAL_NEUTRAL,
    HEALTH_SIGNAL_RED,
    HEALTH_SIGNAL_YELLOW,
    account_connection_signal,
    account_expiry_signal,
    account_test_is_inactive,
    account_test_signal,
    dashboard_account_text,
    health_account_text,
    health_signal,
    split_health_text,
)
from .paths import plugin_path
from .remote_footer import (
    decorate_remote_footer,
    prepared_skin,
    footer_item,
    install_remote_footer,
    set_remote_footer,
)
from .scrollbar import hide_scrollbar, update_scrollbar
from .selected_row_scroll import clear_selection, select_label
from .settings import (
    DEFAULT_INFOBAR_TIMEOUT,
    INFOBAR_TIMEOUT_CHOICES,
    PlayerSettings,
    configurable_service_types,
    load_dashboard_order,
    load_player_settings,
    load_vod_layout,
    normalize_infobar_timeout,
    normalize_text_size,
    save_dashboard_order,
    save_player_settings,
    service_type_label,
)
from .settings_order import DEFAULT_SETTINGS_ORDER, SettingsOrderStore, normalize_settings_order
from .typography import (
    _component_geometry,
    _skin_font,
    clean_dynamic_text,
    ellipsize_dynamic_text,
    fit_dynamic_text,
    font_px,
    visible_count,
)
from .playlist import (
    MAX_ACCOUNTS,
    PlaylistLoadResult,
    SERVER_HEALTH_DETAILS_TEMPLATE,
    ServerHealth,
    check_source_health,
    delete_source,
    delete_sources,
    import_xtream_txt,
    load_accounts,
    load_sources,
    localized_connection_usage_line,
    save_account_credentials,
)
from .playlist_files import MAX_PLAYLIST_FILES_PER_TYPE, PLAYLIST_FILE_PAGE_SIZE, PLAYLIST_FILES_CONNECTED, default_registry
from .m3u import (
    LOCAL_M3U_ROOTS,
    MAX_M3U_SOURCES,
    M3U_SOURCE_PATH,
    load_m3u_sources,
    validate_local_m3u_path,
)
from .stalker import (
    MAX_PORTAL_ACCOUNTS,
    load_portal_accounts,
)
from .weather import OpenMeteoClient, WeatherError, WeatherLocation, WeatherSettings, last_weather_update, load_weather_settings, prefetch_weather, save_weather_settings, shared_weather_service
try:
    from boxbranding import (
        getImageDistro,
        getImageVersion,
        getMachineBrand,
        getMachineName,
    )
except ImportError:
    getImageDistro = None
    getImageVersion = None
    getMachineBrand = None
    getMachineName = None


DEVELOPER_NAME = "VicTuS59"
UI_NETWORK_JOB_TIMEOUT_SECONDS = 30
UI_SOURCE_DELETE_TIMEOUT_SECONDS = 8
WELCOME_ACCOUNT_QUERY_TIMEOUT_SECONDS = 3.0
WELCOME_ACCOUNT_QUERY_DEBOUNCE_MS = 300
WELCOME_ACCOUNT_QUERY_POLL_MS = 100
ACCOUNT_BATCH_QUERY_POLL_MS = 100
ACCOUNT_BATCH_DELETE_TIMEOUT_SECONDS = 12.0
ACCOUNT_BATCH_OPEN_DELAY_MS = 50
ACCOUNT_BATCH_OPEN_MAX_ATTEMPTS = 3
DEFAULT_LOCAL_M3U_PATH = "/etc/enigma2/gtiptvplayer/IPTV_Liste.m3u"
M3U_FILE_PATTERN = r"(?i)^.*\.m3u8?$"
TXT_FILE_PATTERN = r"(?i)^.*\.txt$"
M3U_BROWSER_LOCATIONS = (
    ("HDD", "/media/hdd"),
    ("USB", "/media/usb"),
    ("NAS", "/media/net"),
    ("AUTOFS", "/media/autofs"),
    ("ETC", "/etc/enigma2/gtiptvplayer"),
    ("MEDIA", "/media"),
    ("MNT", "/mnt"),
)


class _UIJobToken(object):
    """One deadline/cancellation generation for non-browser UI workers."""

    def __init__(self, timeout=UI_NETWORK_JOB_TIMEOUT_SECONDS):
        self.cancel_event = threading.Event()
        self.deadline = time.monotonic() + max(0.1, float(timeout))

    def cancel(self):
        self.cancel_event.set()

    def active(self):
        return (
            not self.cancel_event.is_set()
            and time.monotonic() < self.deadline
        )

    def expired(self):
        return not self.active()

    def check(self):
        if not self.active():
            raise RuntimeError("cancelled")


def _cancel_ui_job(token):
    if token is not None:
        try:
            token.cancel()
        except Exception:
            pass


def _optional_ui_timer(callback):
    timer = None
    try:
        timer = eTimer()
        return timer, _connect_timer(timer, callback)
    except NATIVE_TIMER_ERRORS:
        stop_timer(timer)
        return None, None


def _request_source_reload(screen, load):
    try:
        reader = getattr(screen, "_sources_reader", None)
        if reader is None:
            reader = SourceLoader(eTimer(), _connect_timer, screen._apply_accounts_reload)
            screen.onClose.append(reader.close)
            screen._sources_reader = reader
        reader.request(load)
    except NATIVE_TIMER_ERRORS as error:
        screen._apply_accounts_reload(None, error)
        return False
    return True


SOURCE_LIST_READ_ERROR = N_("Could not open the content list.")


def _show_source_reload_error(screen, error):
    log_event("sources", "source-list-read-failed", error)
    previous = screen.load_result
    screen.load_result = PlaylistLoadResult(
        getattr(previous, "accounts", None),
        getattr(previous, "sources", None),
        SOURCE_LIST_READ_ERROR,
    )
    screen._refresh()


def _is_modal_open_error(error):
    message = str(error or "").lower()
    return (
        "modal open" in message
        and "screen which is modal" in message
    )


def _source_type(source):
    return str(getattr(source, "source_type", "xtream") or "xtream").lower()


def _source_supports(source, capability):
    checker = getattr(source, "supports", None)
    if callable(checker):
        try:
            return bool(checker(capability))
        except Exception:
            return False
    capabilities = getattr(source, "capabilities", ())
    if capabilities:
        return str(capability or "").lower() in capabilities
    return _source_type(source) == "xtream"


def _source_badge(source):
    label = str(getattr(source, "source_label", "") or "").strip()
    if label:
        return label
    if _source_type(source) == "m3u":
        kind = str(getattr(source, "kind", "") or "").upper()
        return "M3U • {}".format(
            kind or localized_upper(_("Source"))
        )
    output = str(getattr(source, "output_format", "ts") or "ts").upper()
    return "XTREAM • {}".format(output)


SOURCE_TYPES = ("xtream", "m3u", "stalker")
SOURCE_LIMITS = {
    "xtream": MAX_ACCOUNTS,
    "m3u": MAX_M3U_SOURCES,
    "stalker": MAX_PORTAL_ACCOUNTS,
}


def _safe_source_endpoint(source):
    """Return a list/detail label that cannot expose source credentials."""
    source_type = _source_type(source)
    if source_type == "stalker":
        return str(getattr(source, "masked_mac", "") or "")
    host = str(getattr(source, "host", "") or "").strip()
    if source_type == "m3u":
        # M3USource.host is a hostname for URLs and basename for files.
        return os.path.basename(host.rstrip("/")) or host
    return host


def _safe_source_name(source):
    """Credential-free server/domain or local basename for shared panels."""
    host = str(getattr(source, "host", "") or "").strip()
    if _source_type(source) == "m3u":
        return os.path.basename(host.rstrip("/")) or host
    return host


def _source_list_labels(source):
    """Return compact, credential-free primary and secondary row labels."""
    source_type = _source_type(source)
    endpoint = _safe_source_endpoint(source)
    badge = _source_badge(source)
    if source_type == "stalker":
        primary = _safe_source_name(source)
    else:
        primary = str(getattr(source, "display_name", "") or "").strip()
    primary = primary or endpoint or badge
    details = [badge]
    if endpoint and endpoint.casefold() != primary.casefold():
        details.append(endpoint)
    return primary, "  •  ".join(details)


def _source_result_key(source):
    """Return a stable in-memory key without exposing it in labels or logs."""
    identity = tuple(getattr(source, "identity", ()) or ())
    if identity:
        return (_source_type(source), identity)
    return (_source_type(source), id(source))


def _account_test_status_text(result):
    # An unsuccessful check is an error, not missing account information.
    # Keep it distinct from provider-confirmed inactivity, including when
    # the user chooses to review and delete failed tests after a batch.
    if str(getattr(result, "status", "") or "").strip().casefold() == "error":
        return _("Error"), HEALTH_SIGNAL_RED
    signal_name = account_test_signal(
        getattr(result, "status", ""),
        getattr(result, "account_status", ""),
        getattr(result, "active_connections", None),
        getattr(result, "max_connections", None),
        getattr(result, "expiry", ""),
    )
    return {
        HEALTH_SIGNAL_GREEN: _("Active"),
        HEALTH_SIGNAL_YELLOW: _("Connection limit reached"),
        HEALTH_SIGNAL_RED: _("Inactive"),
    }.get(signal_name, _("Unknown")), signal_name


def _account_test_is_delete_candidate(result):
    """Offer failed and confirmed inactive checks for explicit deletion review."""
    return (
        str(getattr(result, "status", "") or "").strip().casefold() == "error"
        or account_test_is_inactive(result)
    )


def _account_test_review_summary(error_count, inactive_count):
    parts = []
    for count, label in ((error_count, _("Error")), (inactive_count, _("Inactive"))):
        if count:
            parts.append("{}: {}".format(localized_upper(label), count))
    return "  •  ".join(parts)


def _run_account_health_check(account, checker, cancel_event=None):
    """Use the same full provider check and timeout in auto/manual screens."""
    if checker is check_source_health:
        return checker(account, cancel_event=cancel_event)
    # Preserve the established one-argument custom/injected checker contract.
    return checker(account)


def _account_test_expiry_text(result):
    expiry = str(getattr(result, "expiry", "") or N_("Unknown"))
    return _localized_runtime_text(expiry)


def _account_test_connection_text(result):
    value = result.connection_text()
    return _("Unknown") if value == N_("Unknown") else str(value)


def _account_test_row_detail(account, result):
    status_text, unused_signal = _account_test_status_text(result)
    del unused_signal
    details = [_source_badge(account)]
    if _source_type(account) == "stalker":
        masked_mac = _safe_source_endpoint(account)
        if masked_mac:
            details.append(masked_mac)
    details.extend(
        (
            _account_test_expiry_text(result),
            _account_test_connection_text(result),
            localized_upper(status_text),
        )
    )
    return "  |  ".join(details)


def _account_test_display_name(account):
    """Identify a tested account without exposing Xtream credentials."""
    primary, unused_secondary = _source_list_labels(account)
    del unused_secondary
    endpoint = _safe_source_endpoint(account)
    if endpoint and endpoint.casefold() != primary.casefold():
        return "{}  •  {}".format(primary, endpoint)
    return primary


def _set_signal_label(
    screen,
    prefix,
    text,
    signal_name,
    fallback_chars=32,
):
    signal_name = (
        signal_name
        if signal_name in (
            HEALTH_SIGNAL_GREEN,
            HEALTH_SIGNAL_YELLOW,
            HEALTH_SIGNAL_RED,
        )
        else HEALTH_SIGNAL_NEUTRAL
    )
    widgets = {
        HEALTH_SIGNAL_NEUTRAL: prefix,
        HEALTH_SIGNAL_GREEN: "{}_green".format(prefix),
        HEALTH_SIGNAL_YELLOW: "{}_yellow".format(prefix),
        HEALTH_SIGNAL_RED: "{}_red".format(prefix),
    }
    modern_row = getattr(screen, '_r97_kind', '') == 'accounts' and prefix.startswith(('row_detail_', 'row_status_'))
    batch_row = getattr(screen, '_seven_kind', '') == 'batch' and prefix.startswith('result_status_')
    if modern_row:
        from .accounts_design import _fit
        fitted = _fit(screen, widgets[signal_name], text, 28)
    elif batch_row:
        from .seven_presentation import text as fit
        selected = widgets[signal_name]
        fit(screen, selected, text, 30, 2)
        fitted = screen[selected].getText()
    else:
        fitted = ellipsize_dynamic_text(
            screen[widgets[HEALTH_SIGNAL_NEUTRAL]],
            str(text or ""),
            fallback_chars=fallback_chars,
        )
    for current_signal, widget_name in widgets.items():
        widget = screen[widget_name]
        if not (modern_row or batch_row):
            set_text_if_changed(widget, fitted)
        if current_signal == signal_name:
            set_visible(widget, True)
        else:
            set_visible(widget, False)
    return fitted


def _load_local_source_type(source_type):
    """Load one registry only; never perform DNS, HTTP or a health check."""
    source_type = str(source_type or "").lower()
    if source_type == "xtream":
        return load_accounts()
    if source_type == "m3u":
        try:
            accounts = load_m3u_sources(M3U_SOURCE_PATH)
            sources = [M3U_SOURCE_PATH] if os.path.isfile(M3U_SOURCE_PATH) else []
            error = "" if accounts else N_("No valid M3U source was found")
            return PlaylistLoadResult(accounts, sources, error)
        except (IOError, OSError, TypeError, ValueError) as error:
            return PlaylistLoadResult([], [], str(error))
    if source_type == "stalker":
        try:
            result = load_portal_accounts()
            return PlaylistLoadResult(
                list(result.accounts),
                list(result.sources),
                str(result.error or ""),
            )
        except (IOError, OSError, TypeError, ValueError) as error:
            return PlaylistLoadResult([], [], str(error))
    return PlaylistLoadResult([], [], N_("Unsupported source type"))


def _matching_health_content_client(account, health):
    """Return only a health-check client created for this exact source."""
    candidate = getattr(health, "content_client", None)
    if candidate is None:
        return None
    if _source_type(candidate) != _source_type(account):
        return None
    candidate_account = getattr(candidate, "account", None)
    if candidate_account is account:
        return candidate
    expected = tuple(getattr(account, "identity", ()) or ())
    actual = tuple(getattr(candidate_account, "identity", ()) or ())
    if expected and actual and expected == actual:
        return candidate
    return None


CONTENT_ITEMS = (
    (
        N_("LIVE TV"),
        N_("Access your channels quickly"),
        "live",
    ),
    (
        N_("TV Archive"),
        N_("Watch programmes you missed"),
        "catchup",
    ),
    (
        N_("MOVIES"),
        N_("Explore your movie library"),
        "movie",
    ),
    (
        N_("SERIES"),
        N_("Browse seasons and episodes"),
        "series",
    ),
    (
        N_("Discover"),
        N_("Discover new movies with TMDB recommendations"),
        "discover",
    ),
    (
        N_("CONTINUE WATCHING"),
        N_("Resume unfinished movies and series episodes"),
        "continue",
    ),
    (
        N_("FAVORITES"),
        N_("Favorite channels, movies and series in one place"),
        "favorites",
    ),
    (
        N_("SETTINGS"),
        N_("Manage the player and appearance"),
        "settings",
    ),
)

def _about_notice():
    return _(
        "{} v{}\n"
        "Open-source IPTV player for Enigma2. Supports Xtream Codes accounts "
        "and Live TV from standard local, mounted-network or HTTP(S) M3U "
        "playlists. Plain M3U sources provide Live TV only.\n\n"
        "DEVELOPER\n{}\n\n"
        "LEGAL NOTICE\nThis plugin does not provide channels, streams, accounts "
        "or playlists. The user is responsible for using only content for which "
        "they have access and usage rights.\n\n"
        "PRIVACY\nWhen Open-Meteo is enabled, the selected city and location are "
        "sent to Open-Meteo for the weather forecast. When TMDb is enabled, the "
        "movie/series title and the TMDb key or token entered by the user are sent "
        "to TMDb. The IPTV username and password are not sent to these services."
    )

TMDB_ATTRIBUTION = N_(
    "This product uses the TMDB API but is not endorsed or certified by TMDB."
)


def _provider_credits():
    tmdb_attribution = _(TMDB_ATTRIBUTION)
    if tmdb_attribution != TMDB_ATTRIBUTION:
        # TMDB's attribution guidelines require the original notice.
        tmdb_attribution += "\n" + TMDB_ATTRIBUTION
    return "\n".join((
        _("Weather data by Open-Meteo.com — CC BY 4.0"),
        "https://open-meteo.com/",
        "https://creativecommons.org/licenses/by/4.0/",
        _("Forecast data is reformatted for television display."),
        tmdb_attribution,
        "https://www.themoviedb.org",
        _("TV data by TVmaze — CC BY-SA 4.0"),
        "https://www.tvmaze.com/",
        "https://creativecommons.org/licenses/by-sa/4.0/",
    ))


def _about_text():
    notice = _about_notice().format(
        PLUGIN_NAME,
        PLUGIN_VERSION,
        DEVELOPER_NAME,
    )
    labels = (_("SOURCE CODE"), _("REPORT AN ISSUE"), _("LICENSE"))
    links = (
        "{}: {}".format(labels[0], PLUGIN_HOMEPAGE),
        "{}: {}".format(labels[1], PLUGIN_ISSUES_URL),
        "{}: {} — {}".format(
            labels[2],
            PLUGIN_LICENSE,
            PLUGIN_LICENSE_URL,
        ),
    )
    notice_sections = notice.split("\n\n", 1)
    sections = [
        notice_sections[0],
        _(
            "Users add their own mHub v2 source URLs. "
            "The selected source supplies the streams, and GT IPTV Player Pro "
            "plays them directly on the receiver."
        ),
        *notice_sections[1:],
        _("For live TV posters, programme titles may also be sent to TVmaze."),
        "\n".join(links),
        _provider_credits(),
    ]
    return "\n\n".join(sections)


PLUGIN_PATH = plugin_path()
DASHBOARD_BACKGROUND = os.path.join(
    PLUGIN_PATH,
    "skin",
    "images",
    "dashboard-neon-r96.png",
)
ARCHIVE_HERO_PATH = os.path.join(
    PLUGIN_PATH, "skin", "images", "archive-hero-r88.png",
)
DISCOVERY_HERO_PATH = os.path.join(PLUGIN_PATH, "skin", "images", "discovery-hero.png")
DISCOVERY_MENU_PATH = os.path.join(PLUGIN_PATH, "skin", "images", "dashboard-menu-discovery.png")
DASHBOARD_FOCUS_PATH = os.path.join(PLUGIN_PATH, "skin", "images", "dashboard-menu-focus-r39.png")
# Outline boxes include a six-pixel stroke centred on the wallpaper's rounded
# card edges. Scale their edges with the wallpaper, including 4:3 SD desktops.
DASHBOARD_HERO_RECT = (507, 103, 1386, 447)
DASHBOARD_QUICK_RECTS = (
    (507, 567, 333, 419),
    (853, 567, 345, 419),
    (1211, 567, 340, 419),
    (1565, 567, 329, 419),
)
DASHBOARD_QUICK_ACTIONS = ("movie", "series", "continue", "favorites")
DASHBOARD_HERO_CORNERS_PATH = plugin_path(
    "skin", "images", "dashboard-hero-corners-r30.png"
)
ACCOUNTS_BACKGROUND = os.path.join(
    PLUGIN_PATH,
    "skin",
    "images",
    "accounts-neon-v0912.png",
)
APP_BACKGROUND = os.path.join(
    PLUGIN_PATH,
    "skin",
    "images",
    "global-neon-v0912.png",
)
SETTINGS_GLASS_BACKGROUND = os.path.join(
    PLUGIN_PATH, "skin", "images", "screen-settings-glass-r90.png",
)
ADD_SOURCE_GLASS_BACKGROUND = os.path.join(
    PLUGIN_PATH, "skin", "images", "screen-source-glass-r90.png",
)
MANAGE_SOURCES_BACKGROUND = os.path.join(
    PLUGIN_PATH, "skin", "images", "live-category-background-r84.png"
)
MANAGE_SOURCES_GLASS_ART = os.path.join(
    PLUGIN_PATH, "skin", "images", "category-glass-panel-r84.png"
)
TMDB_LOGO_PATH = os.path.join(
    PLUGIN_PATH,
    "skin",
    "images",
    "tmdb-logo.png",
)
HEALTH_TRAFFIC_PATHS = {
    "base": os.path.join(
        PLUGIN_PATH,
        "skin",
        "images",
        "health-traffic-base-r77.png",
    ),
    HEALTH_SIGNAL_GREEN: os.path.join(
        PLUGIN_PATH,
        "skin",
        "images",
        "health-traffic-green-r77.png",
    ),
    HEALTH_SIGNAL_YELLOW: os.path.join(
        PLUGIN_PATH,
        "skin",
        "images",
        "health-traffic-yellow-r77.png",
    ),
    HEALTH_SIGNAL_RED: os.path.join(
        PLUGIN_PATH,
        "skin",
        "images",
        "health-traffic-red-r77.png",
    ),
}

FEATURE_FOOTER_ITEMS = (
    footer_item("arrows", "navigate"),
    footer_item("exit", "back"),
)
WEATHER_FOOTER_ITEMS = (
    footer_item("up_down", "select"),
    footer_item("left_right", "change"),
    footer_item("ok", "edit"),
    footer_item("exit", "back"),
)
WEATHER_LOCATION_FOOTER_ITEMS = (
    footer_item("arrows", "navigate"),
    footer_item("ok", "select"),
    footer_item("green", "search"),
    footer_item("exit", "back"),
)
PLAYER_SETTINGS_FOOTER_ITEMS = (
    footer_item("up_down", "navigate"), footer_item("left_right", "change"),
    footer_item("ok", "edit"), footer_item("blue", "metadata"),
    footer_item("yellow", "move"), footer_item("green", "save"), footer_item("exit", "back"),
)
PLAYER_SETTINGS_MOVE_FOOTER_ITEMS = (
    footer_item("up_down", "move"), footer_item("", ""), footer_item("ok", "save"),
    footer_item("", ""), footer_item("yellow", "save"), footer_item("green", "save"), footer_item("exit", "cancel"),
)
PLAYLIST_TYPE_FOOTER_ITEMS = (
    footer_item("up_down", "navigate"),
    footer_item("ok", "open"),
    footer_item("exit", "back"),
)
PLAYLIST_MANAGER_FOOTER_ITEMS = (
    footer_item("up_down", "navigate", 0.9),
    footer_item("left_right", "page", 0.9),
    footer_item("ok", "edit", 0.7),
    footer_item("green", "connect_source", 1.15),
    footer_item("yellow", "rename", 0.85),
    footer_item("red", "delete_source", 1.05),
    footer_item("exit", "back", 0.65),
)
TXT_FILE_BROWSER_FOOTER_ITEMS = (
    footer_item("arrows", "navigate"),
    footer_item("ok", "open"),
    footer_item("green", "select"),
    footer_item("blue", "storage"),
    footer_item("exit", "cancel"),
)
APPEARANCE_FOOTER_ITEMS = (
    footer_item("up_down", "select"),
    footer_item("left_right", "change"),
    footer_item("ok", "select"),
    footer_item("exit", "cancel"),
)
ACCOUNTS_FOOTER_ITEMS = (
    footer_item("up_down", "navigate"),
    footer_item("channel", "page"),
    footer_item("ok", "connect_source", 1.25),
    footer_item("red", "delete_source", 1.2),
    footer_item("green", "new", 0.9),
    footer_item("yellow", "server_test", 0.9),
    footer_item("exit", "back", 0.8),
)
M3U_ACCOUNTS_FOOTER_ITEMS = ACCOUNTS_FOOTER_ITEMS[:-1] + (
    footer_item("blue", "xmltv_epg", 1.25),
) + ACCOUNTS_FOOTER_ITEMS[-1:]
ACCOUNT_BATCH_RUNNING_FOOTER_ITEMS = (
    footer_item("exit", "cancel"),
)
ACCOUNT_BATCH_REVIEW_FOOTER_ITEMS = (
    footer_item("left_right", "page"),
    footer_item("green", "delete_source"),
    footer_item("red", "cancel"),
    footer_item("exit", "back"),
)
MANAGE_SOURCES_FOOTER_ITEMS = (
    footer_item("up_down", "navigate"),
    footer_item("ok", "open"),
    footer_item("green", "mHub v2"),
    footer_item("exit", "back"),
)
ADD_SOURCE_TYPE_FOOTER_ITEMS = (
    footer_item("up_down", "navigate"),
    footer_item("ok", "continue"),
    footer_item("green", "mHub v2"),
    footer_item("exit", "cancel"),
)
ADD_M3U_SOURCE_FOOTER_ITEMS = (
    footer_item("arrows", "navigate_change", 1.3),
    footer_item("ok", "edit"),
    footer_item("green", "save"),
    footer_item("exit", "cancel"),
)
M3U_FILE_BROWSER_FOOTER_ITEMS = (
    footer_item("arrows", "navigate"),
    footer_item("ok", "open"),
    footer_item("green", "select"),
    footer_item("blue", "storage"),
    footer_item("exit", "cancel"),
)
ADD_STALKER_SOURCE_FOOTER_ITEMS = (
    footer_item("arrows", "navigate"),
    footer_item("ok", "edit"),
    footer_item("green", "save"),
    footer_item("exit", "cancel"),
)
ADD_ACCOUNT_FOOTER_ITEMS = (
    footer_item("up_down", "select", 1.3),
    footer_item("ok", "edit"),
    footer_item("green", "save"),
    footer_item("blue", N_("Import TXT"), 1.3),
    footer_item("exit", "cancel"),
)
HEALTH_FOOTER_ITEMS = (
    footer_item("green", "retry"),
    footer_item("exit", "sources"),
)
M3U_HEALTH_FOOTER_ITEMS = (
    footer_item("green", "retry"),
    footer_item("blue", "xmltv_epg", 1.15),
    footer_item("exit", "sources"),
)
DASHBOARD_FOOTER_ITEMS = (
    footer_item("up_down", "navigate"),
    footer_item("ok", "select"),
    footer_item("menu", "settings"),
    footer_item("yellow", "about"),
    footer_item("blue", "move"),
    footer_item("exit", "back"),
)
DASHBOARD_MOVE_FOOTER_ITEMS = (
    footer_item("up_down", "move"),
    footer_item("ok", "save"),
    footer_item("", ""),
    footer_item("", ""),
    footer_item("blue", "save"),
    footer_item("exit", "cancel"),
)
WELCOME_FOOTER_ITEMS = (
    footer_item("up_down", "source_select", 1.1),
    footer_item("left_right", "action_select", 1.05),
    footer_item("ok", "confirm", 0.82),
    footer_item("blue", "auto_login", 1.05),
    footer_item("menu", "settings", 0.9),
    footer_item("exit", "exit", 0.72),
)

# Coordinates use the 1920x1080 design canvas. Eight rounded panels in the
# discovery menu overlay preserve the existing four quick-access cards.
# Labels and the complete rounded selection outline follow the same geometry
# so they cannot drift when the OSD is scaled to 720x405.
DASHBOARD_MENU_ROWS = (
    (112, 210),
    (220, 318),
    (328, 426),
    (436, 534),
    (544, 642),
    (652, 750),
    (760, 858),
    (868, 966),
)


def _safe_call(function, fallback=N_("Unknown")):
    if function is None:
        return fallback
    try:
        value = function()
    except Exception:
        return fallback
    value = str(value or "").strip()
    return value or fallback


_SERVER_STATUS_CANONICAL = {
    "active": N_("On"),
    "enabled": N_("On"),
    "online": N_("Connected"),
    "busy": N_("Busy"),
    "stale": N_("Warning"),
    "expired": N_("Off"),
    "disabled": N_("Off"),
    "banned": N_("Blocked"),
    "blocked": N_("Blocked"),
    "inactive": N_("Off"),
    "invalid": N_("Invalid"),
}

M3U_HEALTH_DETAILS_TEMPLATE = N_(
    "Read time: {} ms\n"
    "Source type: {}\n"
    "Size: {} bytes\n"
    "Channels: {}\n"
    "Categories: {}\n"
    "Cache age: {}\n"
    "Last modified: {}\n\n"
    "{}"
)
STALKER_HEALTH_DETAILS_TEMPLATE = N_(
    "Latency: {} ms\n"
    "Account status: {}\n"
    "Protocol: {}\n"
    "Output format: {}\n\n"
    "{}"
)


def _localized_runtime_text(value, fallback=N_("Unknown")):
    """Translate plugin-owned status text without changing server data."""
    text = str(value or fallback).strip() or str(fallback)
    canonical = _SERVER_STATUS_CANONICAL.get(text.casefold())
    return _(canonical or text)


def device_snapshot():
    brand = _safe_call(getMachineBrand, "")
    model = _safe_call(getMachineName, "Enigma2")
    distro = _safe_call(getImageDistro, "Enigma2")
    image_version = _safe_call(getImageVersion, "")
    return {
        "device": "{} {}".format(brand, model).strip(),
        "image": "{} {}".format(distro, image_version).strip(),
        "python": platform.python_version(),
    }


def _desktop_size():
    try:
        size = getDesktop(0).size()
        width = int(size.width())
        height = int(size.height())
        if width > 0 and height > 0:
            return width, height
    except Exception:
        pass
    return 1280, 720


def _scale():
    width, height = _desktop_size()
    factor = min(float(width) / 1920.0, float(height) / 1080.0)

    def px(value):
        return max(1, int(round(value * factor)))

    return width, height, px




def _set_dynamic_lines(component, values, fallback_chars=40, max_lines=12):
    """Fit a bounded set of deliberate rows without flattening the layout."""
    if isinstance(values, str):
        values = values.splitlines()
    rendered = []
    limit = max(1, int(max_lines))
    for index, value in enumerate(values or ()):
        if index >= limit:
            break
        rendered.append(
            ellipsize_dynamic_text(
                component,
                value,
                fallback_chars=fallback_chars,
            )
        )
    component.setText("\n".join(rendered))
    return "\n".join(rendered)


def _ellipsize_inset_text(component, value, fallback_chars=40):
    """Fit one line while preserving deliberate leading-space padding."""
    text = "" if value is None else str(value)
    leading_count = len(text) - len(text.lstrip(" "))
    leading = text[:leading_count]
    return ellipsize_dynamic_text(
        component,
        text[leading_count:],
        fallback_chars=fallback_chars,
        prefix=leading,
    )


def _welcome_skin():
    return welcome_skin(*_scale())


def _dashboard_skin():
    return dashboard_skin(*_scale())


@aux_skin_after('about' )
def _feature_skin():
    width, height, px = _scale()
    margin = px(64)
    content_width = width - (margin * 2)
    footer_y = height - px(92)
    tmdb_h = max(1, px(96))
    tmdb_w = max(1, int(round(tmdb_h * 330.0 / 238.0)))
    return """
<screen name="GTFeatureScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="header" position="{margin},{header_y}" size="{content_width},{header_h}"
            font="Regular;{title_font}" foregroundColor="#FFFFFF"
            transparent="1"
            valign="center" halign="left" />
    <widget name="tmdb_logo" position="{tmdb_x},{tmdb_y}"
            size="{tmdb_w},{tmdb_h}" alphatest="blend" scale="1"
            zPosition="3" />
    <widget name="message_panel" position="{margin},{message_y}"
            size="{content_width},{message_h}" font="Regular;1"
            backgroundColor="#0D1627" transparent="0" />
    <widget name="message" position="{message_x},{message_text_y}"
            size="{message_w},{message_text_h}" font="Regular;{message_font}"
            foregroundColor="#D8E1EF" backgroundColor="#0D1627"
            transparent="1" valign="top" halign="center" />
    <widget name="message_scroll_track" position="{scroll_x},{scroll_y}"
            size="{scroll_w},{scroll_h}" font="Regular;1"
            backgroundColor="#25344D" transparent="0" />
    <widget name="message_scroll_thumb" position="{scroll_x},{scroll_y}"
            size="{scroll_w},{scroll_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="4" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" />
</screen>
""".format(
        width=width,
        height=height,
        margin=margin,
        content_width=content_width,
        header_y=px(30),
        header_h=px(70),
        title_font=px(38),
        tmdb_x=width - margin - tmdb_w,
        tmdb_y=px(18),
        tmdb_w=tmdb_w,
        tmdb_h=tmdb_h,
        message_y=px(150),
        message_h=px(720),
        message_x=margin + px(36),
        message_text_y=px(174),
        message_w=content_width - px(72),
        message_text_h=px(672),
        message_font=px(28),
        scroll_x=margin + content_width - px(18),
        scroll_y=px(170),
        scroll_w=max(1, px(8)),
        scroll_h=px(680),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


@skin_after('weather')
def _weather_settings_skin():
    width, height, px = _scale()
    margin = px(64)
    content_width = width - (margin * 2)
    footer_y = height - px(92)
    rows = []
    row_y = (220, 355, 490, 625)
    for index, y_value in enumerate(row_y):
        rows.append(
            """
    <widget name="row_bg_{index}" position="{margin},{row_y}"
            size="{content_width},{row_h}" font="Regular;1"
            backgroundColor="#0D1627" transparent="0" zPosition="1" />
    <widget name="focus_{index}" position="{margin},{focus_y}"
            size="{focus_w},{focus_h}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="2" />
    <widget name="label_{index}" position="{label_x},{row_y}"
            size="{label_w},{row_h}" font="Regular;{label_font}"
            foregroundColor="#C8D2E3" transparent="1" zPosition="3"
            valign="center" halign="left" />
    <widget name="value_{index}" position="{value_x},{row_y}"
            size="{value_w},{row_h}" font="Regular;{value_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="3"
            valign="center" halign="right" />""".format(
                index=index,
                margin=margin,
                content_width=content_width,
                row_y=px(y_value),
                row_h=px(105),
                focus_y=px(y_value + 100),
                focus_w=content_width,
                focus_h=px(5),
                label_x=margin + px(38),
                label_w=px(760),
                label_font=px(27),
                value_x=margin + px(830),
                value_w=content_width - px(870),
                value_font=px(27),
            )
        )
    return """
<screen name="GTWeatherSettingsScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="top_accent" position="0,0" size="{width},{accent_h}"
            font="Regular;1" backgroundColor="#8B5CF6" transparent="0" />
    <widget name="header" position="{margin},{header_y}"
            size="{content_width},{header_h}" font="Regular;{title_font}"
            foregroundColor="#FFFFFF" transparent="1"
            valign="center" halign="left" />
    <widget name="subtitle" position="{margin},{subtitle_y}"
            size="{content_width},{subtitle_h}" font="Regular;{subtitle_font}"
            foregroundColor="#22D3EE" transparent="1"
            valign="center" halign="left" />
    {rows}
    <widget name="message" position="{margin},{message_y}"
            size="{content_width},{message_h}" font="Regular;{message_font}"
            foregroundColor="#9AA8BE" transparent="1"
            valign="center" halign="left" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" />
</screen>
""".format(
        width=width,
        height=height,
        accent_h=px(5),
        margin=margin,
        content_width=content_width,
        header_y=px(35),
        header_h=px(70),
        title_font=px(38),
        subtitle_y=px(115),
        subtitle_h=px(60),
        subtitle_font=px(22),
        rows="".join(rows),
        message_y=px(770),
        message_h=px(95),
        message_font=px(21),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


@aux_skin_after('weather' )
def _weather_location_search_skin():
    width, height, px = _scale()
    margin = px(64)
    content_width = width - (margin * 2)
    row_width = content_width - px(24)
    footer_y = height - px(92)
    rows = []
    for index in range(7):
        row_y = 220 + (index * 88)
        rows.append(
            """
    <widget name="row_bg_{index}" position="{margin},{row_y}"
            size="{row_width},{row_h}" font="Regular;1"
            backgroundColor="#0D1627" transparent="0" zPosition="1" />
    <widget name="focus_{index}" position="{margin},{row_y}"
            size="{row_width},{row_h}" font="Regular;1"
            backgroundColor="#17536A" transparent="0" zPosition="2" />
    <widget name="marker_{index}" position="{margin},{row_y}"
            size="{marker_w},{row_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="3" />
    <widget name="result_{index}" position="{result_x},{row_y}"
            size="{result_w},{row_h}" font="Regular;{result_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="4"
            valign="center" halign="left" />""".format(
                index=index,
                margin=margin,
                row_y=px(row_y),
                row_width=row_width,
                row_h=px(78),
                marker_w=px(8),
                result_x=margin + px(30),
                result_w=row_width - px(48),
                result_font=px(26),
            )
        )
    return """
<screen name="GTWeatherLocationSearchScreen" position="0,0"
        size="{width},{height}" flags="wfNoBorder"
        backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="top_accent" position="0,0" size="{width},{accent_h}"
            font="Regular;1" backgroundColor="#8B5CF6"
            transparent="0" zPosition="1" />
    <widget name="header" position="{margin},{header_y}"
            size="{content_width},{header_h}" font="Regular;{title_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="subtitle" position="{margin},{subtitle_y}"
            size="{content_width},{subtitle_h}" font="Regular;{subtitle_font}"
            foregroundColor="#22D3EE" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="query" position="{margin},{query_y}"
            size="{content_width},{query_h}" font="Regular;{query_font}"
            foregroundColor="#FFFFFF" backgroundColor="#0D1627"
            transparent="0" zPosition="2" valign="center" halign="left" />
    {rows}
    <widget name="location_scroll_track" position="{scroll_x},{scroll_y}"
            size="{scroll_w},{scroll_h}" font="Regular;1"
            backgroundColor="#26344E" transparent="0" zPosition="5" />
    <widget name="location_scroll_thumb" position="{scroll_x},{scroll_y}"
            size="{scroll_w},{scroll_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="6" />
    <widget name="message" position="{margin},{message_y}"
            size="{content_width},{message_h}" font="Regular;{message_font}"
            foregroundColor="#9AA8BE" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" />
</screen>
""".format(
        width=width,
        height=height,
        accent_h=px(5),
        margin=margin,
        content_width=content_width,
        header_y=px(30),
        header_h=px(65),
        title_font=px(38),
        subtitle_y=px(100),
        subtitle_h=px(45),
        subtitle_font=px(22),
        query_y=px(150),
        query_h=px(55),
        query_font=px(25),
        rows="".join(rows),
        scroll_x=margin + row_width + px(8),
        scroll_y=px(220),
        scroll_w=px(8),
        scroll_h=px(606),
        message_y=px(835),
        message_h=px(115),
        message_font=px(21),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


def _player_settings_skin():
    return settings_skin(*_scale())


@skin_after('appearance')
def _appearance_settings_skin(fill=DEFAULT_CHANNEL_HIGHLIGHT, border=None):
    """Draw the approved glass page; words and values stay native and translated."""
    width, height = _desktop_size()
    return glass_appearance_skin(width, height, fill, border)


@skin_after('accounts')
def _accounts_skin():
    width, height, px = _scale()
    theme_dir = globals().get(
        "ACCOUNTS_BACKGROUND",
        "/usr/lib/enigma2/python/Plugins/Extensions/GTIPTVPlayerPro/skin/images/accounts-neon-v0912.png",
    ).rsplit("/", 1)[0]
    rows = []
    separators = []

    def panel_widgets(name, x, y, w, h):
        line = max(1, px(3))
        return """
    <widget name="{name}_bg" position="{x},{y}" size="{w},{h}"
            font="Regular;1" transparent="1" zPosition="1" />
    <widget name="{name}_top" position="{x},{y}" size="{w},{line}"
            font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="2" />
    <widget name="{name}_bottom" position="{x},{bottom_y}"
            size="{w},{line}" font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="2" />
    <widget name="{name}_left" position="{x},{y}" size="{line},{h}"
            font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="2" />
    <widget name="{name}_right" position="{right_x},{y}"
            size="{line},{h}" font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="2" />""".format(
            name=name,
            x=px(x),
            y=px(y),
            w=px(w),
            h=px(h),
            line=line,
            bottom_y=px(y + h) - line,
            right_x=px(x + w) - line,
        )

    def frame_widgets(name, x, y, w, h):
        line = max(1, px(3))
        return """
    <widget name="{name}_top" position="{x},{y}" size="{w},{line}"
            font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="4" />
    <widget name="{name}_bottom" position="{x},{bottom_y}"
            size="{w},{line}" font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="4" />
    <widget name="{name}_left" position="{x},{y}" size="{line},{h}"
            font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="4" />
    <widget name="{name}_right" position="{right_x},{y}"
            size="{line},{h}" font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="4" />""".format(
            name=name,
            x=px(x),
            y=px(y),
            w=px(w),
            h=px(h),
            line=line,
            bottom_y=px(y + h) - line,
            right_x=px(x + w) - line,
        )

    # Seven tall rows keep both lines readable on 720p and SD skins. The
    # complete width is available for long portal names and status details.
    panels = panel_widgets("account_panel", 35, 170, 1845, 780)
    badge_frames = (
        frame_widgets("count_frame", 215, 104, 310, 64)
        + frame_widgets("page_frame", 535, 104, 270, 64)
    )
    focus_x = px(50)
    focus_w = px(1790)
    focus_line = max(1, px(4))
    number_font = font_px(px, 36, max_height=52, vertical_padding=4)
    row_font = font_px(px, 40, max_height=52, vertical_padding=4)
    detail_font = font_px(px, 29, max_height=38, vertical_padding=3)
    status_font = font_px(px, 26, max_height=56, vertical_padding=5)
    for index in range(7):
        y = 179 + (index * 110)
        rows.append(
            """
    <widget name="account_row_art_{index}" position="{focus_x},{focus_y}"
            size="{focus_w},{focus_h}" pixmap="{row_art}"
            alphatest="blend" scale="1" zPosition="2" />
    <widget name="account_focus_art_{index}" position="{focus_x},{focus_y}"
            size="{focus_w},{focus_h}" pixmap="{focus_art}"
            alphatest="blend" scale="1" zPosition="4" />
    <widget name="row_number_{index}" position="{number_x},{name_y}"
            size="{number_w},{name_h}" font="Regular;{number_font}"
            foregroundColor="#E4EBF8" transparent="1" zPosition="6"
            valign="center" halign="right" noWrap="1" />
    <widget name="row_{index}" position="{row_x},{name_y}"
            size="{row_w},{name_h}" font="Regular;{row_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="6"
            valign="center" halign="left" noWrap="1" />
    <widget name="row_detail_{index}" position="{row_x},{detail_y}"
            size="{row_w},{detail_h}" font="Regular;{detail_font}"
            foregroundColor="#A8BBD0" transparent="1" zPosition="6"
            valign="center" halign="left" noWrap="1" />
    <widget name="row_detail_{index}_green" position="{row_x},{detail_y}"
            size="{row_w},{detail_h}" font="Regular;{detail_font}"
            foregroundColor="#69F0AB" transparent="1" zPosition="6"
            valign="center" halign="left" noWrap="1" />
    <widget name="row_detail_{index}_yellow" position="{row_x},{detail_y}"
            size="{row_w},{detail_h}" font="Regular;{detail_font}"
            foregroundColor="#FACC15" transparent="1" zPosition="6"
            valign="center" halign="left" noWrap="1" />
    <widget name="row_detail_{index}_red" position="{row_x},{detail_y}"
            size="{row_w},{detail_h}" font="Regular;{detail_font}"
            foregroundColor="#FF718C" transparent="1" zPosition="6"
            valign="center" halign="left" noWrap="1" />
    <widget name="row_status_art_{index}_neutral" position="{status_x},{status_y}"
            size="{status_w},{status_h}" pixmap="{status_neutral}"
            alphatest="blend" scale="1" zPosition="7" />
    <widget name="row_status_art_{index}_green" position="{status_x},{status_y}"
            size="{status_w},{status_h}" pixmap="{status_green}"
            alphatest="blend" scale="1" zPosition="7" />
    <widget name="row_status_art_{index}_yellow" position="{status_x},{status_y}"
            size="{status_w},{status_h}" pixmap="{status_yellow}"
            alphatest="blend" scale="1" zPosition="7" />
    <widget name="row_status_art_{index}_red" position="{status_x},{status_y}"
            size="{status_w},{status_h}" pixmap="{status_red}"
            alphatest="blend" scale="1" zPosition="7" />
    <widget name="row_status_{index}" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#72B8FF" transparent="1" zPosition="8"
            valign="center" halign="center" noWrap="1" />
    <widget name="row_status_{index}_green" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#76FFAA" transparent="1" zPosition="8"
            valign="center" halign="center" noWrap="1" />
    <widget name="row_status_{index}_yellow" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#FFDD45" transparent="1" zPosition="8"
            valign="center" halign="center" noWrap="1" />
    <widget name="row_status_{index}_red" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#FF8AA1" transparent="1" zPosition="8"
            valign="center" halign="center" noWrap="1" />
    <widget name="focus_{index}_top" position="{focus_x},{focus_y}"
            size="{focus_w},{focus_line}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="5" />
    <widget name="focus_{index}_bottom" position="{focus_x},{focus_bottom_y}"
            size="{focus_w},{focus_line}" font="Regular;1"
            backgroundColor="#C33BEE" transparent="0" zPosition="5" />
    <widget name="focus_{index}_left" position="{focus_x},{focus_y}"
            size="{focus_line},{focus_h}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="5" />
    <widget name="focus_{index}_right" position="{focus_right_x},{focus_y}"
            size="{focus_line},{focus_h}" font="Regular;1"
            backgroundColor="#C33BEE" transparent="0" zPosition="5" />""".format(
                index=index,
                row_art=theme_dir + "/category-glass-row-r84.png",
                focus_art=theme_dir + "/category-glass-row-r84.png",
                status_neutral=theme_dir + "/status-neutral-r64.png",
                status_green=theme_dir + "/status-green-r64.png",
                status_yellow=theme_dir + "/status-yellow-r64.png",
                status_red=theme_dir + "/status-red-r64.png",
                number_x=px(70), number_w=px(135),
                row_x=px(245), row_w=px(1210),
                name_y=px(y + 4), name_h=px(52),
                detail_y=px(y + 57), detail_h=px(38),
                number_font=number_font, row_font=row_font,
                detail_font=detail_font, status_font=status_font,
                status_x=px(1465), status_y=px(y + 21),
                status_w=px(370), status_h=px(56),
                focus_x=focus_x, focus_y=px(y),
                focus_w=focus_w, focus_line=focus_line,
                focus_h=px(103),
                focus_bottom_y=px(y + 103) - focus_line,
                focus_right_x=focus_x + focus_w - focus_line,
            )
        )
        if index < 6:
            separators.append(
                """
    <widget name="row_separator_{index}" position="{x},{y}"
            size="{w},{h}" font="Regular;1" backgroundColor="#155E75"
            transparent="0" zPosition="2" />""".format(
                    index=index, x=focus_x, y=px(y + 106),
                    w=focus_w, h=max(1, px(2)),
                )
            )

    # Keep the status components bound for test results and source actions.
    # Their visible information now appears on the selected row itself.
    hidden_names = [
        "summary", "accounts", "footer", "selected_caption",
        "selected_account", "detail_action",
    ]
    for prefix in ("selected_status", "selected_expiry", "selected_connection"):
        hidden_names.append(prefix)
        hidden_names.extend(prefix + suffix for suffix in ("_green", "_yellow", "_red"))
    hidden = "".join(
        '<widget name="{}" position="0,0" size="1,1" '
        'font="Regular;1" foregroundColor="#020817" '
        'transparent="1" zPosition="1" />'.format(name)
        for name in hidden_names
    )
    return """
<screen name="GTAccountsScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#020817">
    <widget name="accounts_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    {panels}
    <widget name="account_panel_art" position="{panel_x},{panel_y}"
            size="{panel_w},{panel_h}" pixmap="{panel_art}"
            alphatest="blend" scale="1" zPosition="1" />
    <widget name="accounts_icon" position="{icon_x},{icon_y}"
            size="{icon_w},{icon_h}" pixmap="{accounts_icon}"
            alphatest="blend" scale="1" zPosition="3" />
    <widget name="badge_mask" position="{badge_mask_x},{badge_mask_y}"
            size="{badge_mask_w},{badge_mask_h}" font="Regular;1"
            backgroundColor="#071426" transparent="1" zPosition="1" />
    <widget name="count_badge_bg" position="{count_x},{badge_y}"
            size="{count_w},{badge_h}" font="Regular;1"
            transparent="1" zPosition="2" />
    <widget name="page_badge_bg" position="{source_x},{badge_y}"
            size="{source_w},{badge_h}" font="Regular;1"
            transparent="1" zPosition="2" />
    <widget name="count_badge_art" position="{count_x},{badge_y}"
            size="{count_w},{badge_h}" pixmap="{row_art}"
            alphatest="blend" scale="1" zPosition="2" />
    <widget name="page_badge_art" position="{source_x},{badge_y}"
            size="{source_w},{badge_h}" pixmap="{row_art}"
            alphatest="blend" scale="1" zPosition="2" />
    <widget name="header" position="{header_x},{header_y}"
            size="{header_w},{header_h}" font="Regular;{title_font}"
            foregroundColor="#20DDF4" transparent="1" zPosition="3"
            valign="center" halign="left" noWrap="1" />
    <widget name="count_badge" position="{count_x},{badge_y}"
            size="{count_w},{badge_h}" font="Regular;{badge_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="3"
            valign="center" halign="center" noWrap="1" />
    <widget name="source_badge" position="{source_x},{badge_y}"
            size="{source_w},{badge_h}" font="Regular;{badge_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="3"
            valign="center" halign="center" noWrap="1" />
    {badge_frames}
    {rows}
    {separators}
    <widget name="account_scroll_track" position="{scroll_x},{scroll_y}"
            size="{scroll_w},{scroll_h}" font="Regular;1"
            backgroundColor="#26344E" transparent="0" zPosition="5" />
    <widget name="account_scroll_thumb" position="{scroll_x},{scroll_y}"
            size="{scroll_w},{scroll_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="6" />
    <widget name="message" position="{message_x},{message_y}"
            size="{message_w},{message_h}" font="Regular;{message_font}"
            foregroundColor="#9FB2CC" transparent="1" zPosition="3"
            valign="center" halign="left" noWrap="1" />
    <widget name="account_footer_art" position="{footer_x},{footer_y}"
            size="{footer_w},{footer_h}" pixmap="{row_art}"
            alphatest="blend" scale="1" zPosition="28" />
    {hidden}
</screen>
""".format(
        width=width, height=height, panels=panels,
        panel_x=px(35), panel_y=px(170), panel_w=px(1845), panel_h=px(780),
        panel_art=theme_dir + "/category-glass-panel-r84.png",
        row_art=theme_dir + "/category-glass-row-r84.png",
        accounts_icon=theme_dir + "/accounts-icon-r64.png",
        icon_x=px(49), icon_y=px(24), icon_w=px(106), icon_h=px(109),
        badge_frames=badge_frames, rows="".join(rows),
        separators="".join(separators), hidden=hidden,
        badge_mask_x=px(205), badge_mask_y=px(100),
        badge_mask_w=px(620), badge_mask_h=px(92),
        header_x=px(180), header_y=px(28),
        header_w=px(1450), header_h=px(80),
        title_font=font_px(px, 50, role="title", max_height=80,
                           vertical_padding=10),
        count_x=px(215), source_x=px(535), badge_y=px(104),
        count_w=px(310), source_w=px(270), badge_h=px(64),
        badge_font=font_px(px, 27, max_height=64, vertical_padding=8),
        scroll_x=px(1850), scroll_y=px(180),
        scroll_w=px(9), scroll_h=px(755),
        message_x=px(870), message_y=px(127),
        message_w=px(930), message_h=px(34),
        message_font=font_px(px, 22, max_height=40, vertical_padding=4),
        footer_x=px(45), footer_y=height - px(112),
        footer_w=px(1820), footer_h=px(100),
    )


@seven_skin_after('batch', screen_name=None)
def _account_batch_test_skin():
    """Return the modal-style automatic account-test and review surface."""
    width, height, px = _scale()
    rows = []
    separators = []
    for index in range(8):
        y = 275 + (index * 66)
        rows.append(
            """
    <widget name="result_name_{index}" position="{name_x},{y}"
            size="{name_w},{row_h}" font="Regular;{row_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="5"
            valign="center" halign="left" noWrap="1" />
    <widget name="result_status_{index}" position="{status_x},{y}"
            size="{status_w},{row_h}" font="Regular;{status_font}"
            foregroundColor="#9FB2CC" transparent="1" zPosition="5"
            valign="center" halign="right" noWrap="1" />
    <widget name="result_status_{index}_green" position="{status_x},{y}"
            size="{status_w},{row_h}" font="Regular;{status_font}"
            foregroundColor="#39FF74" transparent="1" zPosition="5"
            valign="center" halign="right" noWrap="1" />
    <widget name="result_status_{index}_yellow" position="{status_x},{y}"
            size="{status_w},{row_h}" font="Regular;{status_font}"
            foregroundColor="#FACC15" transparent="1" zPosition="5"
            valign="center" halign="right" noWrap="1" />
    <widget name="result_status_{index}_red" position="{status_x},{y}"
            size="{status_w},{row_h}" font="Regular;{status_font}"
            foregroundColor="#FF477E" transparent="1" zPosition="5"
            valign="center" halign="right" noWrap="1" />""".format(
                index=index,
                name_x=px(455),
                status_x=px(1080),
                y=px(y),
                name_w=px(610),
                status_w=px(385),
                row_h=px(52),
                row_font=max(10, px(26)),
                status_font=max(9, px(23)),
            )
        )
        if index < 7:
            separators.append(
                """
    <widget name="result_separator_{index}" position="{x},{y}"
            size="{w},{h}" font="Regular;1" backgroundColor="#1E344F"
            transparent="0" zPosition="4" />""".format(
                    index=index,
                    x=px(445),
                    y=px(y + 58),
                    w=px(1030),
                    h=max(1, px(2)),
                )
            )

    line = max(1, px(3))
    panel_x = px(360)
    panel_y = px(115)
    panel_w = px(1200)
    panel_h = px(805)
    return """
<screen name="GTAccountBatchTestScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#020817">
    <widget name="accounts_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="test_panel" position="{panel_x},{panel_y}"
            size="{panel_w},{panel_h}" font="Regular;1"
            backgroundColor="#071426" transparent="0" zPosition="2" />
    <widget name="test_panel_top" position="{panel_x},{panel_y}"
            size="{panel_w},{line}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="3" />
    <widget name="test_panel_bottom" position="{panel_x},{panel_bottom_y}"
            size="{panel_w},{line}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="3" />
    <widget name="test_panel_left" position="{panel_x},{panel_y}"
            size="{line},{panel_h}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="3" />
    <widget name="test_panel_right" position="{panel_right_x},{panel_y}"
            size="{line},{panel_h}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="3" />
    <widget name="header" position="{header_x},{header_y}"
            size="{header_w},{header_h}" font="Regular;{header_font}"
            foregroundColor="#00E5FF" transparent="1" zPosition="4"
            valign="center" halign="center" noWrap="1" />
    <widget name="subtitle" position="{subtitle_x},{subtitle_y}"
            size="{subtitle_w},{subtitle_h}" font="Regular;{subtitle_font}"
            foregroundColor="#D8E1EF" transparent="1" zPosition="4"
            valign="center" halign="center" />
    <widget name="review_page" position="{page_x},{page_y}"
            size="{page_w},{page_h}" font="Regular;{page_font}"
            foregroundColor="#9FB2CC" transparent="1" zPosition="4"
            valign="center" halign="right" noWrap="1" />
    {rows}
    {separators}
    <widget name="progress_track" position="{progress_x},{progress_y}"
            size="{progress_w},{progress_h}" font="Regular;1"
            backgroundColor="#26344E" transparent="0" zPosition="4" />
    <widget name="progress_fill" position="{progress_x},{progress_y}"
            size="1,{progress_h}" font="Regular;1"
            backgroundColor="#00E5FF" transparent="0" zPosition="5" />
    <widget name="progress_text" position="{progress_x},{progress_text_y}"
            size="{progress_w},{progress_text_h}" font="Regular;{progress_font}"
            foregroundColor="#D8E1EF" transparent="1" zPosition="4"
            valign="center" halign="center" noWrap="1" />
    <widget name="current_account" position="{progress_x},{current_y}"
            size="{progress_w},{current_h}" font="Regular;{current_font}"
            foregroundColor="#9FB2CC" transparent="1" zPosition="4"
            valign="center" halign="center" noWrap="1" />
    <widget name="footer" position="0,0" size="1,1" font="Regular;1"
            transparent="1" zPosition="1" />
</screen>
""".format(
        width=width,
        height=height,
        panel_x=panel_x,
        panel_y=panel_y,
        panel_w=panel_w,
        panel_h=panel_h,
        line=line,
        panel_bottom_y=panel_y + panel_h - line,
        panel_right_x=panel_x + panel_w - line,
        header_x=px(420),
        header_y=px(145),
        header_w=px(1080),
        header_h=px(65),
        header_font=max(13, px(38)),
        subtitle_x=px(430),
        subtitle_y=px(205),
        subtitle_w=px(1060),
        subtitle_h=px(62),
        subtitle_font=max(10, px(23)),
        page_x=px(1280),
        page_y=px(218),
        page_w=px(185),
        page_h=px(38),
        page_font=max(9, px(19)),
        rows="".join(rows),
        separators="".join(separators),
        progress_x=px(445),
        progress_y=px(804),
        progress_w=px(1030),
        progress_h=max(3, px(18)),
        progress_text_y=px(825),
        progress_text_h=px(36),
        progress_font=max(9, px(21)),
        current_y=px(861),
        current_h=px(42),
        current_font=max(9, px(20)),
    )


@skin_after('account')
def _add_account_skin():
    width, height, px = _scale()
    panel_width = px(1120)
    panel_x = int((width - panel_width) / 2)
    field_x = panel_x + px(72)
    field_width = panel_width - px(144)
    footer_y = height - px(92)
    return """
<screen name="GTAddAccountScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="top_accent" position="0,0" size="{width},{accent_h}"
            font="Regular;1" backgroundColor="#8B5CF6" transparent="0" />
    <widget name="panel" position="{panel_x},{panel_y}"
            size="{panel_width},{panel_h}" font="Regular;1"
            backgroundColor="#0B1220" transparent="0" />
    <widget name="header" position="{field_x},{header_y}"
            size="{field_width},{header_h}" font="Regular;{title_font}"
            foregroundColor="#22D3EE" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="left" />
    <widget name="instruction" position="{field_x},{instruction_y}"
            size="{field_width},{instruction_h}" font="Regular;{instruction_font}"
            foregroundColor="#9AA8BE" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="left" />
    <widget name="url_field" position="{field_x},{url_y}"
            size="{field_width},{field_h}" font="Regular;{field_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" />
    <widget name="username_field" position="{field_x},{username_y}"
            size="{field_width},{field_h}" font="Regular;{field_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" />
    <widget name="password_field" position="{field_x},{password_y}"
            size="{field_width},{field_h}" font="Regular;{field_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" />
    <widget name="output_field" position="{field_x},{output_y}"
            size="{field_width},{field_h}" font="Regular;{field_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" />
    <widget name="focus_0" position="{field_x},{url_focus_y}"
            size="{field_width},{focus_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" />
    <widget name="focus_1" position="{field_x},{username_focus_y}"
            size="{field_width},{focus_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" />
    <widget name="focus_2" position="{field_x},{password_focus_y}"
            size="{field_width},{focus_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" />
    <widget name="focus_3" position="{field_x},{output_focus_y}"
            size="{field_width},{focus_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" />
    <widget name="message" position="{field_x},{message_y}"
            size="{field_width},{message_h}" font="Regular;{message_font}"
            foregroundColor="#9AA8BE" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="left" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" />
</screen>
""".format(
        width=width,
        height=height,
        accent_h=px(5),
        panel_x=panel_x,
        panel_y=px(55),
        panel_width=panel_width,
        panel_h=px(888),
        field_x=field_x,
        field_width=field_width,
        header_y=px(105),
        header_h=px(72),
        title_font=px(38),
        instruction_y=px(180),
        instruction_h=px(64),
        instruction_font=px(20),
        url_y=px(250),
        username_y=px(365),
        password_y=px(480),
        output_y=px(595),
        field_h=px(94),
        field_font=px(24),
        url_focus_y=px(338),
        username_focus_y=px(453),
        password_focus_y=px(568),
        output_focus_y=px(683),
        focus_h=px(6),
        message_y=px(720),
        message_h=px(150),
        message_font=px(20),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


def _add_source_type_skin():
    return source_skin(*_scale(), manage=False)


def _manage_sources_skin():
    return source_skin(*_scale(), manage=True)


@skin_after('playlist')
def _playlist_type_skin():
    """Two-card chooser for independent Xtream and MAC TXT banks."""
    width, height, px = _scale()
    panel_width = px(1320)
    panel_x = int((width - panel_width) / 2)
    content_x = panel_x + px(70)
    content_width = panel_width - px(140)
    card_y = (px(285), px(520))
    card_h = px(190)
    edge = px(5)
    widgets = []
    for index, y_value in enumerate(card_y):
        widgets.append(
            """
    <widget name="card_{index}" position="{card_x},{card_y}"
            size="{card_w},{card_h}" font="Regular;1"
            backgroundColor="#121D31" transparent="0" zPosition="2" />
    <widget name="icon_{index}" position="{icon_x},{icon_y}"
            size="{icon_w},{icon_h}" font="Regular;{icon_font}"
            foregroundColor="#22D3EE" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="center" zPosition="3" />
    <widget name="title_{index}" position="{text_x},{title_y}"
            size="{text_w},{title_h}" font="Regular;{title_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="3"
            valign="center" halign="left" />
    <widget name="description_{index}" position="{text_x},{description_y}"
            size="{text_w},{description_h}" font="Regular;{description_font}"
            foregroundColor="#B8C3D5" transparent="1" zPosition="3"
            valign="center" halign="left" />
    <widget name="focus_{index}_top" position="{card_x},{card_y}"
            size="{card_w},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="focus_{index}_bottom" position="{card_x},{bottom_y}"
            size="{card_w},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="focus_{index}_left" position="{card_x},{card_y}"
            size="{edge},{card_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="focus_{index}_right" position="{right_x},{card_y}"
            size="{edge},{card_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />""".format(
                index=index,
                card_x=content_x,
                card_y=y_value,
                card_w=content_width,
                card_h=card_h,
                icon_x=content_x + px(42),
                icon_y=y_value + px(27),
                icon_w=px(136),
                icon_h=px(136),
                icon_font=px(31),
                text_x=content_x + px(215),
                title_y=y_value + px(30),
                text_w=content_width - px(260),
                title_h=px(58),
                title_font=px(31),
                description_y=y_value + px(92),
                description_h=px(70),
                description_font=px(22),
                edge=edge,
                bottom_y=y_value + card_h - edge,
                right_x=content_x + content_width - edge,
            )
        )
    footer_y = height - px(92)
    return """
<screen name="GTPlaylistTypeScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}" zPosition="0" />
    <widget name="panel" position="{panel_x},{panel_y}"
            size="{panel_w},{panel_h}" font="Regular;1"
            backgroundColor="#0B1220" transparent="0" zPosition="1" />
    <widget name="header" position="{content_x},{header_y}"
            size="{header_w},{header_h}" font="Regular;{header_font}"
            foregroundColor="#22D3EE" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="step" position="{step_x},{step_y}"
            size="{step_w},{step_h}" font="Regular;{step_font}"
            foregroundColor="#B6C2D4" transparent="1" zPosition="2"
            valign="center" halign="right" />
    <widget name="instruction" position="{content_x},{instruction_y}"
            size="{content_w},{instruction_h}" font="Regular;{instruction_font}"
            foregroundColor="#C8D2E3" transparent="1" zPosition="2"
            valign="center" halign="left" />
    {widgets}
    <widget name="message" position="{content_x},{message_y}"
            size="{content_w},{message_h}" font="Regular;{message_font}"
            foregroundColor="#8EA2C4" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0" zPosition="2"
            valign="center" halign="center" />
</screen>
""".format(
        width=width,
        height=height,
        panel_x=panel_x,
        panel_y=px(55),
        panel_w=panel_width,
        panel_h=px(890),
        content_x=content_x,
        content_w=content_width,
        header_y=px(92),
        header_w=px(700),
        header_h=px(72),
        header_font=px(43),
        step_x=panel_x + panel_width - px(500),
        step_y=px(104),
        step_w=px(430),
        step_h=px(52),
        step_font=px(23),
        instruction_y=px(174),
        instruction_h=px(70),
        instruction_font=px(24),
        widgets="".join(widgets),
        message_y=px(770),
        message_h=px(100),
        message_font=px(22),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


@broadcast_skin_after('playlists')
def _playlist_manager_skin():
    """Show twelve numbered TXT slots at once in a two-column page."""
    width, height, px = _scale()
    margin = px(70)
    gap = px(35)
    column_width = int((width - (margin * 2) - gap) / 2)
    row_h = px(96)
    rows = []
    for index in range(PLAYLIST_FILE_PAGE_SIZE):
        column = index // 6
        row = index % 6
        x_value = margin + (column * (column_width + gap))
        y_value = px(180 + (row * 111))
        rows.append(
            """
    <widget name="row_bg_{index}" position="{x},{y}" size="{w},{h}"
            font="Regular;1" backgroundColor="#101B30" transparent="0" zPosition="1" />
    <widget name="row_focus_{index}" position="{x},{y}" size="{w},{h}"
            font="Regular;1" backgroundColor="#17536A" transparent="0" zPosition="2" />
    <widget name="row_marker_{index}" position="{x},{y}" size="{marker},{h}"
            font="Regular;1" backgroundColor="#22D3EE" transparent="0" zPosition="3" />
    <widget name="row_number_{index}" position="{number_x},{y}"
            size="{number_w},{h}" font="Regular;{number_font}"
            foregroundColor="#22D3EE" transparent="1" zPosition="4"
            valign="center" halign="center" />
    <widget name="row_name_{index}" position="{text_x},{name_y}"
            size="{text_w},{name_h}" font="Regular;{name_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="4"
            valign="center" halign="left" noWrap="1" />
    <widget name="row_path_{index}" position="{text_x},{path_y}"
            size="{path_w},{path_h}" font="Regular;{path_font}"
            foregroundColor="#9AA8BE" transparent="1" zPosition="4"
            valign="center" halign="left" noWrap="1" />
    <widget name="row_status_{index}" position="{status_x},{path_y}"
            size="{status_w},{path_h}" font="Regular;{status_font}"
            foregroundColor="#39FF74" transparent="1" zPosition="4"
            valign="center" halign="right" noWrap="1" />""".format(
                index=index,
                x=x_value,
                y=y_value,
                w=column_width,
                h=row_h,
                marker=px(7),
                number_x=x_value + px(12),
                number_w=px(70),
                number_font=px(25),
                text_x=x_value + px(92),
                name_y=y_value + px(8),
                text_w=column_width - px(112),
                name_h=px(48),
                name_font=px(24),
                path_y=y_value + px(53),
                path_w=column_width - px(265),
                path_h=px(34),
                path_font=px(17),
                status_x=x_value + column_width - px(155),
                status_w=px(135),
                status_font=px(17),
            )
        )
    footer_y = height - px(92)
    return """
<screen name="GTPlaylistManagerScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}" zPosition="0" />
    <widget name="top_accent" position="0,0" size="{width},{accent_h}"
            font="Regular;1" backgroundColor="#8B5CF6" transparent="0" zPosition="1" />
    <widget name="header" position="{margin},{header_y}"
            size="{header_w},{header_h}" font="Regular;{header_font}"
            foregroundColor="#FFFFFF" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="subtitle" position="{margin},{subtitle_y}"
            size="{subtitle_w},{subtitle_h}" font="Regular;{subtitle_font}"
            foregroundColor="#22D3EE" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="page" position="{page_x},{page_y}"
            size="{page_w},{page_h}" font="Regular;{page_font}"
            foregroundColor="#22D3EE" backgroundColor="#0B2734"
            transparent="0" zPosition="2" valign="center" halign="center" />
    {rows}
    <widget name="message" position="{margin},{message_y}"
            size="{message_w},{message_h}" font="Regular;{message_font}"
            foregroundColor="#C8D2E3" transparent="1" zPosition="2"
            valign="center" halign="left" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0" zPosition="4"
            valign="center" halign="center" />
</screen>
""".format(
        width=width,
        height=height,
        accent_h=px(5),
        margin=margin,
        header_y=px(35),
        header_w=width - (margin * 2) - px(300),
        header_h=px(68),
        header_font=px(38),
        subtitle_y=px(105),
        subtitle_w=width - (margin * 2) - px(300),
        subtitle_h=px(48),
        subtitle_font=px(23),
        page_x=width - margin - px(250),
        page_y=px(68),
        page_w=px(250),
        page_h=px(58),
        page_font=px(22),
        rows="".join(rows),
        message_y=px(858),
        message_w=width - (margin * 2),
        message_h=px(105),
        message_font=px(21),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(19),
    )


def _add_stalker_source_skin():
    """Return the two-field Stalker/MAC portal form."""
    width, height, px = _scale()
    panel_width = px(1120)
    panel_x = int((width - panel_width) / 2)
    field_x = panel_x + px(72)
    field_width = panel_width - px(144)
    footer_y = height - px(92)
    portal_y = px(300)
    mac_y = px(465)
    field_h = px(112)
    focus_h = px(6)

    return """
<screen name="GTAddStalkerSourceScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="top_accent" position="0,0" size="{width},{accent_h}"
            font="Regular;1" backgroundColor="#8B5CF6" transparent="0" />
    <widget name="panel" position="{panel_x},{panel_y}"
            size="{panel_width},{panel_h}" font="Regular;1"
            backgroundColor="#0B1220" transparent="0" />
    <widget name="header" position="{field_x},{header_y}"
            size="{field_width},{header_h}" font="Regular;{title_font}"
            foregroundColor="#22D3EE" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="left" />
    <widget name="step" position="{step_x},{step_y}"
            size="{step_w},{step_h}" font="Regular;{step_font}"
            foregroundColor="#B6C2D4" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="right" />
    <widget name="instruction" position="{field_x},{instruction_y}"
            size="{field_width},{instruction_h}" font="Regular;{instruction_font}"
            foregroundColor="#9AA8BE" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="left" />

    <widget name="portal_field" position="{field_x},{portal_y}"
            size="{field_width},{field_h}" font="Regular;{field_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" />
    <widget name="mac_field" position="{field_x},{mac_y}"
            size="{field_width},{field_h}" font="Regular;{field_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" />
    <widget name="focus_0" position="{field_x},{portal_focus_y}"
            size="{field_width},{focus_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" />
    <widget name="focus_1" position="{field_x},{mac_focus_y}"
            size="{field_width},{focus_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" />

    <widget name="info_panel" position="{field_x},{info_y}"
            size="{field_width},{info_h}" font="Regular;1"
            backgroundColor="#0D1829" transparent="0" />
    <widget name="info_icon" position="{info_icon_x},{info_icon_y}"
            size="{info_icon_w},{info_icon_h}" font="Regular;{info_icon_font}"
            foregroundColor="#22D3EE" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="center" />
    <widget name="message" position="{message_x},{message_y}"
            size="{message_w},{message_h}" font="Regular;{message_font}"
            foregroundColor="#C8D2E3" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="left" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" />
</screen>
""".format(
        width=width,
        height=height,
        accent_h=px(5),
        panel_x=panel_x,
        panel_y=px(55),
        panel_width=panel_width,
        panel_h=px(888),
        field_x=field_x,
        field_width=field_width,
        header_y=px(102),
        header_h=px(72),
        title_font=px(38),
        step_x=panel_x + panel_width - px(430),
        step_y=px(112),
        step_w=px(350),
        step_h=px(48),
        step_font=px(22),
        instruction_y=px(190),
        instruction_h=px(68),
        instruction_font=px(21),
        portal_y=portal_y,
        mac_y=mac_y,
        field_h=field_h,
        field_font=px(24),
        portal_focus_y=portal_y + field_h - focus_h,
        mac_focus_y=mac_y + field_h - focus_h,
        focus_h=focus_h,
        info_y=px(635),
        info_h=px(210),
        info_icon_x=field_x + px(28),
        info_icon_y=px(700),
        info_icon_w=px(70),
        info_icon_h=px(65),
        info_icon_font=px(36),
        message_x=field_x + px(115),
        message_y=px(660),
        message_w=field_width - px(155),
        message_h=px(160),
        message_font=px(21),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


@aux_skin_after('source' )
def _add_m3u_source_skin():
    """Return the three-field, remote-friendly M3U source form."""
    width, height, px = _scale()
    panel_width = px(1400)
    panel_x = int((width - panel_width) / 2)
    content_x = panel_x + px(60)
    content_width = panel_width - px(120)
    footer_y = height - px(92)
    name_y = px(220)
    name_h = px(125)
    cards_y = px(370)
    card_h = px(220)
    card_gap = px(30)
    card_width = int((content_width - card_gap) / 2)
    card_0_x = content_x
    card_1_x = card_0_x + card_width + card_gap
    location_y = px(615)
    location_h = px(125)
    info_y = px(765)
    info_h = px(110)
    edge = px(5)
    focus_edge = px(10)

    return """
<screen name="GTAddM3USourceScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="panel" position="{panel_x},{panel_y}"
            size="{panel_width},{panel_h}" font="Regular;1"
            backgroundColor="#0B1220" transparent="0" zPosition="1" />

    <widget name="header" position="{content_x},{header_y}"
            size="{header_w},{header_h}" font="Regular;{title_font}"
            foregroundColor="#22D3EE" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="left" zPosition="2" />
    <widget name="step" position="{step_x},{step_y}"
            size="{step_w},{step_h}" font="Regular;{step_font}"
            foregroundColor="#B6C2D4" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="right" zPosition="2" />
    <widget name="instruction" position="{content_x},{instruction_y}"
            size="{content_width},{instruction_h}" font="Regular;{instruction_font}"
            foregroundColor="#C8D2E3" backgroundColor="#0B1220"
            transparent="0" valign="center" halign="left" zPosition="2" />

    <widget name="name_panel" position="{content_x},{name_y}"
            size="{content_width},{name_h}" font="Regular;1"
            backgroundColor="#121D31" transparent="0" zPosition="2" />
    <widget name="name_caption" position="{field_text_x},{name_caption_y}"
            size="{field_text_w},{caption_h}" font="Regular;{caption_font}"
            foregroundColor="#22D3EE" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="name_value" position="{field_text_x},{name_value_y}"
            size="{field_text_w},{value_h}" font="Regular;{value_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="focus_0" position="{content_x},{name_focus_y}"
            size="{content_width},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="6" />

    <widget name="kind_card_0" position="{card_0_x},{cards_y}"
            size="{card_width},{card_h}" font="Regular;1"
            backgroundColor="#121D31" transparent="0" zPosition="2" />
    <widget name="kind_card_1" position="{card_1_x},{cards_y}"
            size="{card_width},{card_h}" font="Regular;1"
            backgroundColor="#121D31" transparent="0" zPosition="2" />
    <widget name="kind_icon_0" position="{icon_0_x},{icon_y}"
            size="{icon_w},{icon_h}" font="Regular;{icon_font}"
            foregroundColor="#22D3EE" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="center" zPosition="3" />
    <widget name="kind_icon_1" position="{icon_1_x},{icon_y}"
            size="{icon_w},{icon_h}" font="Regular;{icon_font}"
            foregroundColor="#22D3EE" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="center" zPosition="3" />
    <widget name="kind_title_0" position="{kind_text_0_x},{kind_title_y}"
            size="{kind_text_w},{kind_title_h}" font="Regular;{kind_title_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="kind_title_1" position="{kind_text_1_x},{kind_title_y}"
            size="{kind_text_w},{kind_title_h}" font="Regular;{kind_title_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="kind_description_0" position="{kind_text_0_x},{kind_description_y}"
            size="{kind_text_w},{kind_description_h}" font="Regular;{kind_description_font}"
            foregroundColor="#B8C3D5" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="kind_description_1" position="{kind_text_1_x},{kind_description_y}"
            size="{kind_text_w},{kind_description_h}" font="Regular;{kind_description_font}"
            foregroundColor="#B8C3D5" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="kind_meta_0" position="{kind_text_0_x},{kind_meta_y}"
            size="{kind_text_w},{kind_meta_h}" font="Regular;{kind_meta_font}"
            foregroundColor="#22D3EE" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="kind_meta_1" position="{kind_text_1_x},{kind_meta_y}"
            size="{kind_text_w},{kind_meta_h}" font="Regular;{kind_meta_font}"
            foregroundColor="#22D3EE" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />

    <widget name="selected_0_top" position="{card_0_x},{cards_y}"
            size="{card_width},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="selected_0_bottom" position="{card_0_x},{card_bottom_y}"
            size="{card_width},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="selected_0_left" position="{card_0_x},{cards_y}"
            size="{edge},{card_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="selected_0_right" position="{card_0_right_x},{cards_y}"
            size="{edge},{card_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="selected_1_top" position="{card_1_x},{cards_y}"
            size="{card_width},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="selected_1_bottom" position="{card_1_x},{card_bottom_y}"
            size="{card_width},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="selected_1_left" position="{card_1_x},{cards_y}"
            size="{edge},{card_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="selected_1_right" position="{card_1_right_x},{cards_y}"
            size="{edge},{card_h}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="5" />
    <widget name="kind_focus_0" position="{card_0_x},{cards_y}"
            size="{focus_edge},{card_h}" font="Regular;1"
            backgroundColor="#67E8F9" transparent="0" zPosition="6" />
    <widget name="kind_focus_1" position="{card_1_x},{cards_y}"
            size="{focus_edge},{card_h}" font="Regular;1"
            backgroundColor="#67E8F9" transparent="0" zPosition="6" />

    <widget name="location_panel" position="{content_x},{location_y}"
            size="{content_width},{location_h}" font="Regular;1"
            backgroundColor="#121D31" transparent="0" zPosition="2" />
    <widget name="location_caption" position="{field_text_x},{location_caption_y}"
            size="{location_text_w},{caption_h}" font="Regular;{caption_font}"
            foregroundColor="#22D3EE" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="location_value" position="{field_text_x},{location_value_y}"
            size="{location_text_w},{value_h}" font="Regular;{path_font}"
            foregroundColor="#FFFFFF" backgroundColor="#121D31"
            transparent="0" valign="center" halign="left" zPosition="3" />
    <widget name="location_action" position="{action_x},{action_y}"
            size="{action_w},{action_h}" font="Regular;{action_font}"
            foregroundColor="#22D3EE" backgroundColor="#0B2734"
            transparent="0" valign="center" halign="center" zPosition="3" />
    <widget name="focus_2" position="{content_x},{location_focus_y}"
            size="{content_width},{edge}" font="Regular;1"
            backgroundColor="#22D3EE" transparent="0" zPosition="6" />

    <widget name="info_panel" position="{content_x},{info_y}"
            size="{content_width},{info_h}" font="Regular;1"
            backgroundColor="#0D1829" transparent="0" zPosition="2" />
    <widget name="info_icon" position="{info_icon_x},{info_icon_y}"
            size="{info_icon_w},{info_icon_h}" font="Regular;{info_icon_font}"
            foregroundColor="#22D3EE" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="center" zPosition="3" />
    <widget name="message" position="{message_x},{message_y}"
            size="{message_w},{message_h}" font="Regular;{message_font}"
            foregroundColor="#C8D2E3" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="left" zPosition="3" />

    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" zPosition="2" />
</screen>
""".format(
        width=width,
        height=height,
        panel_x=panel_x,
        panel_y=px(55),
        panel_width=panel_width,
        panel_h=px(890),
        content_x=content_x,
        content_width=content_width,
        header_y=px(88),
        header_w=px(720),
        header_h=px(68),
        title_font=px(44),
        step_x=panel_x + panel_width - px(520),
        step_y=px(98),
        step_w=px(460),
        step_h=px(48),
        step_font=px(23),
        instruction_y=px(155),
        instruction_h=px(50),
        instruction_font=px(24),
        name_y=name_y,
        name_h=name_h,
        field_text_x=content_x + px(35),
        field_text_w=content_width - px(70),
        name_caption_y=name_y + px(12),
        name_value_y=name_y + px(48),
        caption_h=px(38),
        caption_font=px(21),
        value_h=px(62),
        value_font=px(33),
        name_focus_y=name_y + name_h - edge,
        edge=edge,
        cards_y=cards_y,
        card_h=card_h,
        card_width=card_width,
        card_0_x=card_0_x,
        card_1_x=card_1_x,
        icon_0_x=card_0_x + px(35),
        icon_1_x=card_1_x + px(35),
        icon_y=cards_y + px(50),
        icon_w=px(120),
        icon_h=px(120),
        icon_font=px(29),
        kind_text_0_x=card_0_x + px(180),
        kind_text_1_x=card_1_x + px(180),
        kind_text_w=card_width - px(210),
        kind_title_y=cards_y + px(22),
        kind_title_h=px(50),
        kind_title_font=px(31),
        kind_description_y=cards_y + px(72),
        kind_description_h=px(82),
        kind_description_font=px(21),
        kind_meta_y=cards_y + px(160),
        kind_meta_h=px(38),
        kind_meta_font=px(20),
        card_bottom_y=cards_y + card_h - edge,
        card_0_right_x=card_0_x + card_width - edge,
        card_1_right_x=card_1_x + card_width - edge,
        focus_edge=focus_edge,
        location_y=location_y,
        location_h=location_h,
        location_caption_y=location_y + px(12),
        location_value_y=location_y + px(48),
        location_text_w=content_width - px(320),
        path_font=px(29),
        action_x=content_x + content_width - px(250),
        action_y=location_y + px(39),
        action_w=px(215),
        action_h=px(54),
        action_font=px(20),
        location_focus_y=location_y + location_h - edge,
        info_y=info_y,
        info_h=info_h,
        info_icon_x=content_x + px(35),
        info_icon_y=info_y + px(22),
        info_icon_w=px(75),
        info_icon_h=px(66),
        info_icon_font=px(36),
        message_x=content_x + px(125),
        message_y=info_y + px(15),
        message_w=content_width - px(165),
        message_h=px(80),
        message_font=px(22),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


def _m3u_file_browser_skin():
    """Return a native single-list browser for local M3U sources."""
    width, height, px = _scale()
    margin = px(64)
    content_width = width - (margin * 2)
    footer_y = height - px(92)
    return """
<screen name="GTM3UFileBrowserScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="header" position="{margin},{header_y}"
            size="{content_width},{header_h}" font="Regular;{title_font}"
            foregroundColor="#22D3EE" transparent="1"
            valign="center" halign="left" zPosition="2" />
    <widget name="instruction" position="{margin},{instruction_y}"
            size="{content_width},{instruction_h}"
            font="Regular;{instruction_font}" foregroundColor="#C8D2E3"
            transparent="1" valign="center" halign="left" zPosition="2" />
    <widget name="path_panel" position="{margin},{path_y}"
            size="{content_width},{path_h}" font="Regular;1"
            backgroundColor="#0D1829" transparent="0" zPosition="1" />
    <widget name="path" position="{path_text_x},{path_text_y}"
            size="{path_text_w},{path_text_h}" font="Regular;{path_font}"
            foregroundColor="#D8E1EF" backgroundColor="#0D1829"
            transparent="0" valign="center" halign="left" zPosition="2" />
    <widget name="filelist" position="{margin},{list_y}"
            size="{content_width},{list_h}" font="Regular;{list_font}"
            foregroundColor="#FFFFFF" foregroundColorSelected="#FFFFFF"
            backgroundColor="#0B1220" backgroundColorSelected="#0E7490"
            scrollbarMode="showOnDemand" enableWrapAround="0" zPosition="2" />
    <widget name="message" position="{margin},{message_y}"
            size="{content_width},{message_h}" font="Regular;{message_font}"
            foregroundColor="#8EA2C4" transparent="1"
            valign="center" halign="left" zPosition="2" />
    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" zPosition="2" />
</screen>
""".format(
        width=width,
        height=height,
        margin=margin,
        content_width=content_width,
        header_y=px(42),
        header_h=px(70),
        title_font=px(40),
        instruction_y=px(112),
        instruction_h=px(48),
        instruction_font=px(23),
        path_y=px(175),
        path_h=px(78),
        path_text_x=margin + px(28),
        path_text_y=px(184),
        path_text_w=content_width - px(56),
        path_text_h=px(60),
        path_font=px(24),
        list_y=px(275),
        list_h=px(620),
        list_font=px(25),
        message_y=px(905),
        message_h=px(56),
        message_font=px(21),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


@search_file_skin_after('files')
def _txt_file_browser_skin():
    return _m3u_file_browser_skin().replace(
        'name="GTM3UFileBrowserScreen"',
        'name="GTTXTFileBrowserScreen"',
        1,
    )


@seven_skin_after('health', screen_name=None)
def _health_skin():
    width, height, px = _scale()
    margin = px(64)
    content_width = width - (margin * 2)
    footer_y = height - px(92)
    return """
<screen name="GTServerHealthScreen" position="0,0" size="{width},{height}"
        flags="wfNoBorder" backgroundColor="#050914">
    <widget name="app_bg" position="0,0" size="{width},{height}"
            zPosition="0" />
    <widget name="header" position="{margin},{header_y}" size="{content_width},{header_h}"
            font="Regular;{title_font}" foregroundColor="#FFFFFF"
            transparent="1" zPosition="5"
            valign="center" halign="left" />
    <widget name="account" position="{margin},{account_y}"
            size="{content_width},{account_h}" font="Regular;{account_font}"
            foregroundColor="#A8B4C8" transparent="1" noWrap="1" zPosition="5"
            valign="center" halign="left" />

    <widget name="health_panel" position="{panel_x},{panel_y}"
            size="{panel_w},{panel_h}" font="Regular;1"
            backgroundColor="#061225" transparent="0" zPosition="1" />
    <widget name="panel_top" position="{panel_x},{panel_y}"
            size="{panel_w},{border}" font="Regular;1"
            backgroundColor="#00CDEB" transparent="0" zPosition="2" />
    <widget name="panel_bottom" position="{panel_x},{panel_bottom_y}"
            size="{panel_w},{border}" font="Regular;1"
            backgroundColor="#155E75" transparent="0" zPosition="2" />
    <widget name="panel_left" position="{panel_x},{panel_y}"
            size="{border},{panel_h}" font="Regular;1"
            backgroundColor="#00CDEB" transparent="0" zPosition="2" />
    <widget name="panel_right" position="{panel_right_x},{panel_y}"
            size="{border},{panel_h}" font="Regular;1"
            backgroundColor="#155E75" transparent="0" zPosition="2" />

    <widget name="traffic_base" position="{traffic_x},{traffic_y}"
            size="{traffic_w},{traffic_h}" transparent="1"
            pixmap="{traffic_base_path}"
            alphatest="blend" scale="1" zPosition="4" />
    <widget name="traffic_red" position="{traffic_overlay_x},{traffic_red_y}"
            size="{traffic_overlay_size},{traffic_overlay_size}" transparent="1"
            pixmap="{traffic_red_path}"
            alphatest="blend" scale="1" zPosition="5" />
    <widget name="traffic_yellow" position="{traffic_overlay_x},{traffic_yellow_y}"
            size="{traffic_overlay_size},{traffic_overlay_size}" transparent="1"
            pixmap="{traffic_yellow_path}"
            alphatest="blend" scale="1" zPosition="5" />
    <widget name="traffic_green" position="{traffic_overlay_x},{traffic_green_y}"
            size="{traffic_overlay_size},{traffic_overlay_size}" transparent="1"
            pixmap="{traffic_green_path}"
            alphatest="blend" scale="1" zPosition="5" />

    <widget name="status" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#94A3B8" transparent="1" zPosition="5"
            valign="center" halign="center" />
    <widget name="status_green" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#39FF74" transparent="1" zPosition="6"
            valign="center" halign="center" />
    <widget name="status_yellow" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#FBBF24" transparent="1" zPosition="6"
            valign="center" halign="center" />
    <widget name="status_red" position="{status_x},{status_y}"
            size="{status_w},{status_h}" font="Regular;{status_font}"
            foregroundColor="#FF4D62" transparent="1" zPosition="6"
            valign="center" halign="center" />
    <widget name="status_badge" position="{badge_x},{badge_y}"
            size="{badge_w},{badge_h}" font="Regular;{badge_font}"
            foregroundColor="#D8E1EF" backgroundColor="#0B1A2D"
            transparent="0" zPosition="5" valign="center" halign="center" />

    <widget name="vertical_divider" position="{divider_x},{divider_y}"
            size="{border},{divider_h}" font="Regular;1"
            backgroundColor="#0E7490" transparent="0" zPosition="3" />
    <widget name="details_left_bg" position="{left_bg_x},{cards_y}"
            size="{left_bg_w},{cards_h}" font="Regular;1"
            backgroundColor="#081426" transparent="0" zPosition="2" />
    <widget name="details_right_bg" position="{right_bg_x},{cards_y}"
            size="{right_bg_w},{cards_h}" font="Regular;1"
            backgroundColor="#081426" transparent="0" zPosition="2" />
    <widget name="details_left_top" position="{left_bg_x},{cards_y}"
            size="{left_bg_w},{border}" font="Regular;1"
            backgroundColor="#155E75" transparent="0" zPosition="3" />
    <widget name="details_right_top" position="{right_bg_x},{cards_y}"
            size="{right_bg_w},{border}" font="Regular;1"
            backgroundColor="#155E75" transparent="0" zPosition="3" />
    <widget name="details_left" position="{left_text_x},{cards_text_y}"
            size="{left_text_w},{cards_text_h}" font="Regular;{details_font}"
            foregroundColor="#E2E8F0" transparent="1" zPosition="5"
            valign="center" halign="left" />
    <widget name="details_right" position="{right_text_x},{cards_text_y}"
            size="{right_text_w},{cards_text_h}" font="Regular;{details_font}"
            foregroundColor="#E2E8F0" transparent="1" zPosition="5"
            valign="center" halign="left" />
    <widget name="details" position="{message_x},{message_y}"
            size="{message_w},{message_h}" font="Regular;{message_font}"
            foregroundColor="#9DE7D0" transparent="1" zPosition="5"
            valign="center" halign="center" />

    <widget name="legend_bg" position="{legend_x},{legend_y}"
            size="{legend_w},{legend_h}" font="Regular;1"
            backgroundColor="#081426" transparent="0" zPosition="2" />
    <widget name="legend_green_dot" position="{legend_green_dot_x},{legend_dot_y}"
            size="{legend_dot},{legend_dot}" font="Regular;1"
            backgroundColor="#39FF74" transparent="0" zPosition="5" />
    <widget name="legend_green" position="{legend_green_x},{legend_text_y}"
            size="{legend_green_w},{legend_text_h}" font="Regular;{legend_font}"
            foregroundColor="#E2E8F0" transparent="1" zPosition="5"
            valign="center" halign="left" />
    <widget name="legend_yellow_dot" position="{legend_yellow_dot_x},{legend_dot_y}"
            size="{legend_dot},{legend_dot}" font="Regular;1"
            backgroundColor="#FBBF24" transparent="0" zPosition="5" />
    <widget name="legend_yellow" position="{legend_yellow_x},{legend_text_y}"
            size="{legend_yellow_w},{legend_text_h}" font="Regular;{legend_font}"
            foregroundColor="#E2E8F0" transparent="1" zPosition="5"
            valign="center" halign="left" />
    <widget name="legend_red_dot" position="{legend_red_dot_x},{legend_dot_y}"
            size="{legend_dot},{legend_dot}" font="Regular;1"
            backgroundColor="#FF3B4E" transparent="0" zPosition="5" />
    <widget name="legend_red" position="{legend_red_x},{legend_text_y}"
            size="{legend_red_w},{legend_text_h}" font="Regular;{legend_font}"
            foregroundColor="#E2E8F0" transparent="1" zPosition="5"
            valign="center" halign="left" />

    <widget name="footer" position="0,{footer_y}" size="{width},{footer_h}"
            font="Regular;{footer_font}" foregroundColor="#C8D2E3"
            backgroundColor="#080E1A" transparent="0"
            valign="center" halign="center" zPosition="5" />
</screen>
""".format(
        width=width,
        height=height,
        margin=margin,
        content_width=content_width,
        header_y=px(30),
        header_h=px(58),
        title_font=px(38),
        account_y=px(88),
        account_h=px(46),
        account_font=px(24),
        panel_x=px(48),
        panel_y=px(150),
        panel_w=width - px(96),
        panel_h=px(770),
        panel_bottom_y=px(917),
        panel_right_x=width - px(51),
        border=px(3),
        traffic_x=px(115),
        traffic_y=px(225),
        traffic_w=px(190),
        traffic_h=px(430),
        traffic_overlay_x=px(140),
        traffic_red_y=px(235),
        traffic_yellow_y=px(370),
        traffic_green_y=px(505),
        traffic_overlay_size=px(140),
        traffic_base_path=HEALTH_TRAFFIC_PATHS["base"],
        traffic_red_path=HEALTH_TRAFFIC_PATHS["red"],
        traffic_yellow_path=HEALTH_TRAFFIC_PATHS["yellow"],
        traffic_green_path=HEALTH_TRAFFIC_PATHS["green"],
        status_x=px(310),
        status_y=px(295),
        status_w=px(330),
        status_h=px(110),
        status_font=px(36),
        badge_x=px(330),
        badge_y=px(425),
        badge_w=px(290),
        badge_h=px(66),
        badge_font=px(25),
        divider_x=px(660),
        divider_y=px(210),
        divider_h=px(470),
        left_bg_x=px(700),
        left_bg_w=px(510),
        right_bg_x=px(1230),
        right_bg_w=px(570),
        cards_y=px(210),
        cards_h=px(450),
        left_text_x=px(730),
        left_text_w=px(450),
        right_text_x=px(1260),
        right_text_w=px(510),
        cards_text_y=px(235),
        cards_text_h=px(400),
        details_font=px(27),
        message_x=px(700),
        message_y=px(675),
        message_w=px(1100),
        message_h=px(76),
        message_font=px(24),
        legend_x=px(110),
        legend_y=px(770),
        legend_w=width - px(220),
        legend_h=px(105),
        legend_dot=px(24),
        legend_dot_y=px(811),
        legend_text_y=px(790),
        legend_text_h=px(66),
        legend_font=px(24),
        legend_green_dot_x=px(205),
        legend_green_x=px(250),
        legend_green_w=px(250),
        legend_yellow_dot_x=px(700),
        legend_yellow_x=px(745),
        legend_yellow_w=px(450),
        legend_red_dot_x=px(1270),
        legend_red_x=px(1315),
        legend_red_w=px(330),
        footer_y=footer_y,
        footer_h=height - footer_y,
        footer_font=px(20),
    )


class GTFeatureScreen(Screen):
    def __init__(self, session, title, message):
        self.skin = decorate_remote_footer(
            prepared_skin(_feature_skin),
            FEATURE_FOOTER_ITEMS,
        )
        Screen.__init__(self, session)
        self._aux_message_source = _(message)
        self["tmdb_logo"] = Pixmap()
        attach_pixmap(
            self,
            "tmdb_logo",
            TMDB_LOGO_PATH,
            key="about-tmdb-logo",
        )
        self["header"] = Label(_(title))
        self["message_panel"] = Label("")
        self["message"] = Label("")
        self["message_scroll_track"] = Label("")
        self["message_scroll_thumb"] = Label("")
        hide_scrollbar(self, "message_scroll")
        width, height, px = _scale()
        self._message_visible_lines = visible_count(18)
        self._message_offset = 0
        self._message_scroll_geometry = (
            width - px(64) - px(18),
            px(170),
            max(1, px(8)),
            px(680),
        )
        wrap_columns = visible_count(
            max(52, int((width - px(200)) / max(1, px(15))))
        )
        self._message_lines = self._wrapped_message_lines(
            _(message),
            wrap_columns,
        )
        self._refresh_message()
        self["footer"] = Label("")
        install_remote_footer(self, FEATURE_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.close,
                "cancel": self.close,
                "red": self.close,
                "up": self.scroll_up,
                "down": self.scroll_down,
                "upRepeated": self.scroll_up,
                "downRepeated": self.scroll_down,
                "left": self.page_up,
                "right": self.page_down,
                "leftRepeated": self.page_up,
                "rightRepeated": self.page_down,
            },
            -1,
        )
        self.setTitle(_(title))

        setup_aux(self, 'about', FEATURE_FOOTER_ITEMS)

    @staticmethod
    def _wrapped_message_lines(message, columns):
        lines = []
        for source_line in str(message or "").splitlines():
            if not source_line.strip():
                lines.append("")
                continue
            lines.extend(
                textwrap.wrap(
                    source_line,
                    width=max(1, int(columns)),
                    break_long_words=False,
                    break_on_hyphens=False,
                    replace_whitespace=False,
                )
                or [""]
            )
        return lines or [""]

    @aux_refresh_after
    def _refresh_message(self):
        total = len(self._message_lines)
        visible = max(1, int(self._message_visible_lines))
        maximum = max(0, total - visible)
        self._message_offset = min(max(0, self._message_offset), maximum)
        window = self._message_lines[
            self._message_offset : self._message_offset + visible
        ]
        set_text_if_changed(self['message'], '\n'.join(window))
        if maximum <= 0:
            hide_scrollbar(self, "message_scroll")
            return
        selected = int(
            round(float(self._message_offset) * (total - 1) / maximum)
        )
        update_scrollbar(
            self,
            "message_scroll",
            total,
            selected,
            visible,
            self._message_scroll_geometry,
        )

    def scroll_up(self):
        if self._message_offset > 0:
            self._message_offset -= 1
            self._refresh_message()

    def scroll_down(self):
        maximum = max(
            0,
            len(self._message_lines) - self._message_visible_lines,
        )
        if self._message_offset < maximum:
            self._message_offset += 1
            self._refresh_message()

    def page_up(self):
        self._message_offset -= max(1, self._message_visible_lines - 2)
        self._refresh_message()

    def page_down(self):
        self._message_offset += max(1, self._message_visible_lines - 2)
        self._refresh_message()


class GTWeatherLocationSearchScreen(Screen):
    page_size = 7

    def __init__(self, session, query, searcher=None):
        self.skin = decorate_remote_footer(
            prepared_skin(_weather_location_search_skin),
            WEATHER_LOCATION_FOOTER_ITEMS,
        )
        Screen.__init__(self, session)
        self.searcher = searcher or OpenMeteoClient().search_locations
        self.query = clean_dynamic_text(query)
        self["location_list"] = List([])
        self.entries = self["location_list"].list
        self.selected_index = 0
        self._closed = False
        self._loading = False
        self._search_ready = False
        self._search_error = ""
        self._search_result = []
        self._search_job = None
        self._timer = eTimer()
        self._timer_connection = _connect_timer(self._timer, self._poll_search)

        self["top_accent"] = Label("")
        self["header"] = Label(_("Weather"))
        self["subtitle"] = Label(_("Search"))
        self["query"] = Label("")
        for index in range(self.page_size):
            self["row_bg_{}".format(index)] = Label("")
            self["focus_{}".format(index)] = Label("")
            self["marker_{}".format(index)] = Label("")
            self["result_{}".format(index)] = Label("")
        self["location_scroll_track"] = Label("")
        self["location_scroll_thumb"] = Label("")
        hide_scrollbar(self, "location_scroll")
        self["message"] = Label("")
        self["footer"] = Label("")
        install_remote_footer(self, WEATHER_LOCATION_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.select_current,
                "cancel": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.page_up,
                "right": self.page_down,
                "leftRepeated": self.page_up,
                "rightRepeated": self.page_down,
                "green": self.new_search,
                "red": self.close,
            },
            -1,
        )
        if hasattr(self, "onClose"):
            self.onClose.append(self._stop)
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh)
        self.setTitle(_("Weather"))
        self._refresh()
        setup_aux(self, 'weather', WEATHER_LOCATION_FOOTER_ITEMS)
        self._start_search(self.query)

    def _start_search(self, query):
        query = clean_dynamic_text(query)
        if not query or self._loading:
            return
        self.query = query
        self._set_entries([])
        self.selected_index = 0
        self._search_result = []
        self._search_error = ""
        self._search_ready = False
        self._loading = True
        self._refresh()
        _cancel_ui_job(self._search_job)
        job = _UIJobToken(12)
        self._search_job = job
        worker = threading.Thread(
            target=lambda: self._run_search(job),
        )
        worker.daemon = True
        worker.start()
        self._timer.start(150, True)

    def _set_entries(self, entries):
        self.entries = list(entries or [])
        self["location_list"].setList(self.entries)

    def _run_search(self, job=None):
        result = []
        error_text = ""
        try:
            if job is not None:
                job.check()
            values = self.searcher(
                self.query,
                count=10,
                cancel_event=(
                    job.cancel_event if job is not None else None
                ),
                deadline=(job.deadline if job is not None else None),
            )
            entries = []
            seen = set()
            for value in list(values or [])[:10]:
                try:
                    location = (
                        value
                        if isinstance(value, WeatherLocation)
                        else WeatherLocation.from_dict(value)
                    )
                except (TypeError, ValueError):
                    continue
                if location.identity in seen:
                    continue
                seen.add(location.identity)
                entries.append(location)
            result = entries
        except WeatherError as error:
            error_text = str(error)
        except Exception:
            error_text = N_("Weather data unavailable.")
        if (job is not None and not job.active()) or getattr(self, "_closed", True):
            return
        self._search_result = result
        self._search_error = error_text
        self._search_ready = True

    def _poll_search(self):
        if self._closed:
            return
        if not self._search_ready:
            if self._search_job is not None and self._search_job.expired():
                self._loading = False
                self._search_job = None
                self._search_error = N_("Weather data unavailable.")
                self._refresh()
                return
            self._timer.start(150, True)
            return
        self._loading = False
        self._search_job = None
        self._set_entries(self._search_result)
        self.selected_index = 0
        self._refresh()

    @aux_refresh_after
    def _refresh(self):
        query = clean_dynamic_text(self.query)
        _ellipsize_inset_text(
            self["query"],
            "  {}".format(query),
            fallback_chars=96,
        )
        if getattr(self, '_aux_kind', None) == 'weather':
            if self._loading:
                set_text_if_changed(self['message'], _('Loading...'))
            elif self._search_error:
                fit_dynamic_text(self['message'], clean_dynamic_text(_(self._search_error)), max_lines=3, fallback_chars=96)
            elif not self.entries:
                set_text_if_changed(self['message'], _('No items found.'))
            else:
                set_text_if_changed(self['message'], '{} / {}'.format(self.selected_index + 1, len(self.entries)))
            return
        count = len(self.entries)
        if count:
            page_start = int(self.selected_index / self.page_size) * self.page_size
            page_entries = self.entries[page_start : page_start + self.page_size]
        else:
            page_start = 0
            page_entries = []
        for offset in range(self.page_size):
            row_bg = self["row_bg_{}".format(offset)]
            focus = self["focus_{}".format(offset)]
            marker = self["marker_{}".format(offset)]
            label = self["result_{}".format(offset)]
            if offset >= len(page_entries):
                set_text_if_changed(label, '')
                set_visible(row_bg, False)
                set_visible(focus, False)
                set_visible(marker, False)
                continue
            index = page_start + offset
            set_visible(row_bg, True)
            ellipsize_dynamic_text(
                label,
                page_entries[offset].display_name,
                fallback_chars=88,
            )
            if index == self.selected_index:
                set_visible(focus, True)
                set_visible(marker, True)
            else:
                set_visible(focus, False)
                set_visible(marker, False)
        if self._loading:
            set_text_if_changed(self["message"], _("Loading..."))
        elif self._search_error:
            fit_dynamic_text(
                self["message"],
                clean_dynamic_text(_(self._search_error)),
                max_lines=3,
                fallback_chars=96,
            )
        elif not count:
            set_text_if_changed(self["message"], _("No items found."))
        else:
            set_text_if_changed(self["message"], "{} / {}".format(self.selected_index + 1, count))
        width, height, px = _scale()
        update_scrollbar(
            self,
            "location_scroll",
            count,
            self.selected_index,
            self.page_size,
            (px(1840), px(220), px(8), px(606)),
        )

    def _select(self, index):
        if self._loading or not self.entries:
            return
        self.selected_index = index % len(self.entries)
        self._refresh()

    def move_up(self):
        self._select(self.selected_index - 1)

    def move_down(self):
        self._select(self.selected_index + 1)

    def _move_page(self, delta):
        if self._loading or not self.entries:
            return
        current_start = int(self.selected_index / self.page_size) * self.page_size
        target_start = current_start + (int(delta) * self.page_size)
        last_start = int((len(self.entries) - 1) / self.page_size) * self.page_size
        target_start = max(0, min(target_start, last_start))
        if target_start == current_start:
            return
        row = self.selected_index - current_start
        target_count = min(self.page_size, len(self.entries) - target_start)
        self.selected_index = target_start + min(row, target_count - 1)
        self._refresh()

    def page_up(self):
        self._move_page(-1)

    def page_down(self):
        self._move_page(1)

    def select_current(self):
        if self._loading or not self.entries:
            return
        self.close(self.entries[self.selected_index])

    def new_search(self):
        if self._loading:
            return
        try:
            from Screens.VirtualKeyBoard import VirtualKeyBoard
        except ImportError:
            set_text_if_changed(self["message"], _("The virtual keyboard is unavailable on this image."))
            return
        if not hasattr(self.session, "openWithCallback"):
            set_text_if_changed(self["message"], _("Could not open the virtual keyboard."))
            return
        self.session.openWithCallback(
            self._query_entered,
            VirtualKeyBoard,
            title=_("Search"),
            text=self.query,
        )

    def _query_entered(self, value):
        query = str(value or "").strip()
        if not query:
            set_text_if_changed(self["message"], _("Cancel"))
            return
        self._start_search(query)

    def _stop(self):
        self._closed = True
        _cancel_ui_job(self._search_job)
        self._search_job = None
        try:
            self._timer.stop()
        except Exception:
            pass


class GTWeatherSettingsScreen(Screen):
    LABELS = (
        N_("Show weather"),
        N_("City"),
        N_("Temperature unit"),
        N_("Last update"),
    )

    def __init__(
        self,
        session,
        settings_loader=None,
        settings_saver=None,
        weather_service=None,
        update_loader=None,
        location_searcher=None,
    ):
        self.skin = decorate_remote_footer(
            prepared_skin(_weather_settings_skin),
            WEATHER_FOOTER_ITEMS,
            transparent_panel=True,
            mask_legacy_frame=False,
            skin_fonts_scaled=True,
            show_web_hint=False,
            show_dividers=False,
        )
        Screen.__init__(self, session)
        self.settings_loader = settings_loader or load_weather_settings
        self.settings_saver = settings_saver or save_weather_settings
        self.weather_service = weather_service or shared_weather_service()
        weather_client = getattr(self.weather_service, "client", None)
        self.location_searcher = location_searcher or getattr(
            weather_client,
            "search_locations",
            None,
        )
        if self.location_searcher is None:
            self.location_searcher = OpenMeteoClient().search_locations
        self.update_loader = update_loader or last_weather_update
        try:
            self._last_update_text = self.update_loader()
        except Exception:
            self._last_update_text = ""
        self.settings = self.settings_loader()
        self.selected_index = 0
        self._closed = False
        self._city_result = None
        self._city_error = ""
        self._city_ready = False
        self._city_checking = False
        self._pending_city = ""
        self._pending_location = None
        self._city_job = None
        self._timer = eTimer()
        self._timer_connection = _connect_timer(self._timer, self._poll_city)

        self["top_accent"] = Label("")
        self["header"] = Label(_("Settings"))
        self["subtitle"] = Label(_("WEATHER"))
        for index, label in enumerate(self.LABELS):
            self["row_bg_{}".format(index)] = Label("")
            self["focus_{}".format(index)] = Label("")
            self["label_{}".format(index)] = Label(_(label))
            self["value_{}".format(index)] = Label("")
        self["message"] = Label(
            _("Press OK on the City row to open the keyboard.")
        )
        self["footer"] = Label("")
        install_remote_footer(self, WEATHER_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.activate_selected,
                "cancel": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.change_selected,
                "right": self.change_selected,
                "red": self.close,
            },
            -1,
        )
        setup_utility_pages(self, 'weather', WEATHER_FOOTER_ITEMS)
        self._refresh()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh)
        if hasattr(self, "onClose"):
            self.onClose.append(self._stop)
        self.setTitle(_("Settings - Weather"))

    @refresh_after
    def _refresh(self):
        values = (
            _("On") if self.settings.enabled else _("Off"),
            self.settings.location_display_name,
            "°{}".format(self.settings.unit),
            self._last_update_text,
        )
        for index, value in enumerate(values):
            widget = self["value_{}".format(index)]
            if getattr(self, '_r97_kind', None) in ('weather', 'epg'):
                utility_text(self, 'value_{}'.format(index), str(value), lines=2, size=28)
            elif index == 1:
                ellipsize_dynamic_text(
                    widget,
                    value,
                    fallback_chars=44,
                )
            else:
                set_text_if_changed(widget, str(value))
            if index == self.selected_index:
                set_visible(self["focus_{}".format(index)], True)
            else:
                set_visible(self["focus_{}".format(index)], False)

    def move_up(self):
        if self._city_checking:
            return
        self.selected_index = (self.selected_index - 1) % len(self.LABELS)
        self._refresh()

    def move_down(self):
        if self._city_checking:
            return
        self.selected_index = (self.selected_index + 1) % len(self.LABELS)
        self._refresh()

    def _save(self):
        try:
            self.settings_saver(self.settings)
        except (IOError, OSError, TypeError, ValueError) as error:
            fit_dynamic_text(
                self["message"],
                _("Settings could not be saved: {}").format(str(error)),
                max_lines=3,
                fallback_chars=96,
            )
            return False
        return True

    def change_selected(self):
        if self._city_checking:
            return
        if self.selected_index == 0:
            self.settings.enabled = not self.settings.enabled
            if self._save():
                set_text_if_changed(self["message"], _("Weather display updated."))
        elif self.selected_index == 2:
            self.settings.unit = "F" if self.settings.unit == "C" else "C"
            if self._save():
                set_text_if_changed(self["message"], _("Temperature unit updated."))
        elif self.selected_index == 1:
            self.edit_city()
            return
        self._refresh()

    def activate_selected(self):
        if self.selected_index in (0, 2):
            self.change_selected()
        elif self.selected_index == 1:
            self.edit_city()
        else:
            set_text_if_changed(self["message"], _("The last-update time refreshes when weather data is received."))

    def edit_city(self):
        if self._city_checking:
            return
        try:
            from Screens.VirtualKeyBoard import VirtualKeyBoard
        except ImportError:
            set_text_if_changed(self["message"], _("The virtual keyboard is unavailable on this image."))
            return
        if not hasattr(self.session, "openWithCallback"):
            set_text_if_changed(self["message"], _("Could not open the virtual keyboard."))
            return
        self.session.openWithCallback(
            self._city_entered,
            VirtualKeyBoard,
            title=_("City"),
            text=self.settings.city,
        )

    def _city_entered(self, value):
        city = str(value or "").strip()
        if not city:
            set_text_if_changed(self["message"], _("City change cancelled."))
            return
        self.session.openWithCallback(
            self._location_selected,
            GTWeatherLocationSearchScreen,
            city,
            searcher=self.location_searcher,
        )

    def _location_selected(self, location=None):
        if location is None:
            return
        if not isinstance(location, WeatherLocation):
            try:
                location = WeatherLocation.from_dict(location)
            except (TypeError, ValueError):
                set_text_if_changed(self["message"], _("Weather data unavailable."))
                return
        self._pending_location = location
        self._begin_city_check(location.name)

    def _begin_city_check(self, city):
        self._pending_city = city
        self._city_result = None
        self._city_error = ""
        self._city_ready = False
        self._city_checking = True
        fit_dynamic_text(
            self["message"],
            _("Checking {}...").format(city),
            max_lines=3,
            fallback_chars=96,
        )
        _cancel_ui_job(self._city_job)
        job = _UIJobToken(12)
        self._city_job = job
        worker = threading.Thread(
            target=lambda: self._run_city_check(job),
        )
        worker.daemon = True
        worker.start()
        self._timer.start(150, True)

    def _run_city_check(self, job=None):
        result = None
        error_text = ""
        try:
            if job is not None:
                job.check()
            candidate = WeatherSettings(
                True,
                self._pending_city,
                self.settings.unit,
            )
            if self._pending_location is not None:
                candidate.set_location(self._pending_location)
            result = self.weather_service.get(
                candidate,
                force=True,
                cancel_event=(
                    job.cancel_event if job is not None else None
                ),
                deadline=(job.deadline if job is not None else None),
            )
        except WeatherError as error:
            error_text = str(error)
        except Exception:
            error_text = "Weather data unavailable."
        if (job is not None and not job.active()) or getattr(self, "_closed", True):
            return
        self._city_result = result
        self._city_error = error_text
        self._city_ready = True

    def _poll_city(self):
        if self._closed:
            return
        if not self._city_ready:
            if self._city_job is not None and self._city_job.expired():
                self._city_checking = False
                self._city_job = None
                self._pending_location = None
                set_text_if_changed(self["message"], _("Weather data unavailable."))
                return
            self._timer.start(150, True)
            return
        self._city_checking = False
        self._city_job = None
        if self._city_error or self._city_result is None:
            fit_dynamic_text(
                self["message"],
                clean_dynamic_text(
                    _(
                        self._city_error
                        or N_("No weather forecast is available for this city.")
                    )
                ),
                max_lines=3,
                fallback_chars=96,
            )
            self._pending_location = None
            return
        if self._pending_location is not None:
            self.settings.set_location(self._pending_location)
        else:
            self.settings.clear_location()
            self.settings.city = self._city_result.city
        saved_name = self.settings.location_display_name
        self._pending_location = None
        if self._save():
            fit_dynamic_text(
                self["message"],
                _("{} was saved.").format(saved_name),
                max_lines=3,
                fallback_chars=96,
            )
        try:
            self._last_update_text = self.update_loader()
        except Exception:
            pass
        self._refresh()

    def _stop(self):
        self._closed = True
        _cancel_ui_job(self._city_job)
        self._city_job = None
        try:
            self._timer.stop()
        except Exception:
            pass


class GTAppearanceSettingsScreen(Screen):
    """Transactional appearance and device main-menu preferences."""

    VALUES = ("standard", "large", "very_large")
    VALUE_LABELS = {
        "standard": N_("Standard"),
        "large": N_("Large"),
        "very_large": N_("Very large"),
    }
    LABELS = (
        N_("Text size"),
        N_("Show in device main menu"),
        N_("Selection color"),
        N_("Selection border color"),
        N_("Infobar auto-hide timeout"),
    )

    def __init__(
        self,
        session,
        value="standard",
        cinematic_view=True,
        show_in_main_menu=True,
        channel_highlight=DEFAULT_CHANNEL_HIGHLIGHT,
        selection_border=None,
        infobar_timeout=DEFAULT_INFOBAR_TIMEOUT,
    ):
        self._appearance_desktop = _desktop_size()
        self.skin = decorate_remote_footer(
            prepared_skin(
                _appearance_settings_skin,
                normalize_channel_highlight(channel_highlight),
                normalize_selection_border(selection_border, channel_highlight),
            ),
            APPEARANCE_FOOTER_ITEMS,
            skin_fonts_scaled=True,
            transparent_panel=True,
            mask_legacy_frame=False,
            show_web_hint=False,
            show_dividers=False,
        )
        Screen.__init__(self, session)
        self.value = normalize_text_size(value)
        self.show_in_main_menu = bool(show_in_main_menu)
        self.infobar_timeout = normalize_infobar_timeout(infobar_timeout)
        self.channel_highlight = normalize_channel_highlight(channel_highlight)
        self.selection_border = normalize_selection_border(
            selection_border, self.channel_highlight
        )
        self.selected_index = 0

        self["top_accent"] = Label("")
        self["header"] = Label(_("Appearance"))
        self["brand"] = Label("GT IPTV PLAYER PRO")
        self["panel"] = appearance_pixmap(self, Pixmap)
        self["section_glass"] = appearance_pixmap(self, Pixmap)
        self["section"] = Label(_("Appearance"))
        for index, label in enumerate(self.LABELS):
            self["row_bg_{}".format(index)] = appearance_pixmap(self, Pixmap)
            self["row_focus_{}".format(index)] = appearance_pixmap(self, Pixmap)
            self["row_marker_{}".format(index)] = appearance_pixmap(self, Pixmap)
            self["row_label_{}".format(index)] = Label(_(label))
            self["value_bg_{}".format(index)] = appearance_pixmap(self, Pixmap)
            self["row_value_{}".format(index)] = Label("")
        self["channel_color_swatch"] = appearance_pixmap(self, Pixmap)
        self["selection_border_swatch"] = appearance_pixmap(self, Pixmap)
        self["message"] = Label(_("Select"))
        self["footer"] = Label("")
        install_remote_footer(self, APPEARANCE_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            [
                "OkCancelActions",
                "DirectionActions",
                "ColorActions",
            ],
            {
                "ok": self.select,
                "cancel": self.cancel,
                "back": self.cancel,
                "left": self.change_left,
                "right": self.change_right,
                "up": self.move_up,
                "down": self.move_down,
                "green": self.select,
                "red": self.cancel,
            },
            -1,
        )
        setup_utility_pages(self, 'appearance', APPEARANCE_FOOTER_ITEMS)
        self._refresh()
        self.onLayoutFinish.append(self._refresh_swatches)
        self.onLayoutFinish.append(self._preview_selection_palette)
        self.onLayoutFinish.append(self._fit_appearance_labels)
        self.setTitle("{} - {}".format(_("Settings"), _("Appearance")))

    def _refresh_swatches(self):
        for name, path in (
            (
                "channel_color_swatch",
                channel_highlight_art(self.channel_highlight, "swatch"),
            ),
            (
                "selection_border_swatch",
                selection_border_art(self.selection_border),
            ),
        ):
            set_appearance_pixmap(self, self[name], path)

    def _preview_selection_palette(self):
        width, height = self._appearance_desktop
        refresh_appearance_palette(
            self, width, height, self.channel_highlight, self.selection_border
        )

    def _fit_appearance_labels(self):
        fit_appearance_text(self, *self._appearance_desktop,
                            rows=getattr(self, '_r97_kind', None) != 'appearance')

    @refresh_after
    def _refresh(self):
        set_text_if_changed(self["row_value_0"], _(self.VALUE_LABELS[self.value]))
        set_text_if_changed(self["row_value_1"], _("On") if self.show_in_main_menu else _("Off"))
        set_text_if_changed(self["row_value_2"], "{:02d} / {:02d}".format(
                CHANNEL_HIGHLIGHT_KEYS.index(self.channel_highlight) + 1,
                len(CHANNEL_HIGHLIGHT_KEYS),
            ))
        set_text_if_changed(self["row_value_3"], "{:02d} / {:02d}".format(
                CHANNEL_HIGHLIGHT_KEYS.index(self.selection_border) + 1,
                len(CHANNEL_HIGHLIGHT_KEYS),
            ))
        set_text_if_changed(self["row_value_4"], _("{} s").format(self.infobar_timeout)
            if self.infobar_timeout else _("Off"))
        set_text_if_changed(self["message"], _("Off: keep the infobar visible until you press OK.")
            if self.selected_index == 4 else _("Select"))
        self._refresh_swatches()
        self._preview_selection_palette()
        for index in range(len(self.LABELS)):
            selected = index == self.selected_index
            for name in ("row_focus_{}", "row_marker_{}"):
                if selected:
                    set_visible(self[name.format(index)], True)
                else:
                    set_visible(self[name.format(index)], False)
        self._fit_appearance_labels()

    def move_up(self):
        self.selected_index = (
            self.selected_index - 1
        ) % len(self.LABELS)
        self._refresh()

    def move_down(self):
        self.selected_index = (
            self.selected_index + 1
        ) % len(self.LABELS)
        self._refresh()

    def _change(self, step):
        if self.selected_index == 1:
            self.show_in_main_menu = not self.show_in_main_menu
        elif self.selected_index == 2:
            index = CHANNEL_HIGHLIGHT_KEYS.index(self.channel_highlight)
            self.channel_highlight = CHANNEL_HIGHLIGHT_KEYS[
                (index + int(step)) % len(CHANNEL_HIGHLIGHT_KEYS)
            ]
        elif self.selected_index == 3:
            index = CHANNEL_HIGHLIGHT_KEYS.index(self.selection_border)
            self.selection_border = CHANNEL_HIGHLIGHT_KEYS[
                (index + int(step)) % len(CHANNEL_HIGHLIGHT_KEYS)
            ]
        elif self.selected_index == 4:
            index = INFOBAR_TIMEOUT_CHOICES.index(self.infobar_timeout)
            self.infobar_timeout = INFOBAR_TIMEOUT_CHOICES[
                (index + int(step)) % len(INFOBAR_TIMEOUT_CHOICES)
            ]
        else:
            try:
                index = self.VALUES.index(self.value)
            except ValueError:
                index = 0
            self.value = self.VALUES[
                (index + int(step)) % len(self.VALUES)
            ]
        self._refresh()

    def change_left(self):
        self._change(-1)

    def change_right(self):
        self._change(1)

    def select(self):
        self.close(
            {
                "ui_text_size": self.value,
                "show_in_main_menu": self.show_in_main_menu,
                "channel_highlight": self.channel_highlight,
                "selection_border": self.selection_border,
                "infobar_timeout": self.infobar_timeout,
            }
        )

    def cancel(self):
        self.close(None)


class GTPlayerSettingsScreen(SettingsPresentation, Screen):
    """Player settings page designed for remote-control navigation."""

    LABELS = (
        N_("Live TV service type"),
        N_("Movie service type"),
        N_("Series service type"),
        N_("TMDb metadata enrichment"),
        N_("TMDb API key / token"),
        N_("DVB EPG"),
        N_("Category edit lock"),
        N_("Appearance"),
        N_("Subtitles"),
        N_("Select playlist"),
        N_("Downloads"),
        N_("Weather"),
        N_("Web Interface"),
        N_("YouTube"),
        N_("Backup"),
        N_("Restore backup"),
        N_("Software update"),
        N_("Classic number key skipping"),
    )

    def __init__(
        self,
        session,
        settings_loader=None,
        settings_saver=None,
        metadata_client_factory=None,
        metadata_cache_clearer=None,
        category_lock_store=None,
        settings_order_store=None,
    ):
        self.skin = decorate_remote_footer(
            prepared_skin(_player_settings_skin),
            PLAYER_SETTINGS_FOOTER_ITEMS,
            alternate_items=PLAYER_SETTINGS_MOVE_FOOTER_ITEMS,
            transparent_panel=True,
            show_dividers=False,
            show_web_hint=False,
            skin_fonts_scaled=True,
            content_y_offset=14,
        )
        Screen.__init__(self, session)
        self.settings_loader = settings_loader or load_player_settings
        self.settings_saver = settings_saver or save_player_settings
        self._metadata_client_factory = (
            metadata_client_factory or TMDbMetadataClient
        )
        self._metadata_cache_clearer = (
            metadata_cache_clearer or clear_metadata_cache
        )
        self.category_lock_store = (
            category_lock_store
            if category_lock_store is not None
            else CategoryEditLockStore()
        )
        try:
            loaded = self.settings_loader()
        except Exception:
            loaded = PlayerSettings()
        if isinstance(loaded, PlayerSettings):
            self.settings = loaded.copy()
        elif isinstance(loaded, dict):
            self.settings = PlayerSettings.from_dict(loaded)
        else:
            self.settings = PlayerSettings()
        self._settings_baseline = self.settings.copy()
        # Always expose every supported Enigma2/ServiceApp ID.  Older builds
        # may already have rewritten all three stored values to 4097, so using
        # those values or executable discovery to build this list would leave
        # the user with no route back to 5002.
        self._service_types = configurable_service_types()
        self._settings_order_store = settings_order_store or SettingsOrderStore()
        self._settings_move_backup = None
        self._settings_move_error = False
        self._load_settings_order()
        self.selected_index = self._settings_order[0]
        self._settings_window = 0
        self._original_metadata_signature = self._metadata_signature()
        self._tmdb_test_pending = False
        self._tmdb_test_result = None
        self._tmdb_test_job = None
        self._category_lock_prompt_open = False
        try:
            self._category_lock_status = self.category_lock_store.status()
        except Exception:
            self._category_lock_status = "corrupt"
        self._tmdb_test_timer = eTimer()
        self._tmdb_test_timer_connection = _connect_timer(self._tmdb_test_timer, self._poll_tmdb_test)

        self["top_accent"] = Label("")
        self["header"] = Label(_("Settings"))
        self["brand"] = Label("GT IPTV PLAYER PRO")
        self["panel"] = Label("")
        self["player_tab_bg"] = Label("")
        self["player_tab"] = Label(_("Player / Codec"))
        self["language_tab_bg"] = Label("")
        self["language_tab"] = Label(_("LANGUAGE"))
        self["language_soon"] = Label(device_language_label())
        self["settings_up"] = Label("▲")
        self["settings_down"] = Label("▼")
        self["settings_scroll_track"] = Label("")
        self["settings_scroll_thumb"] = Label("")
        hide_scrollbar(self, "settings_scroll")
        for index, label in enumerate(self.LABELS[:9]):
            self["row_bg_{}".format(index)] = Label("")
            self["row_focus_{}".format(index)] = Label("")
            self["row_marker_{}".format(index)] = Label("")
            self["row_label_{}".format(index)] = Label(_(label))
            self["value_bg_{}".format(index)] = Label("")
            self["row_value_{}".format(index)] = Label("")
        self["message"] = Label(
            _("Press GREEN to save the changes.")
        )
        self["footer"] = Label("")
        install_remote_footer(self, PLAYER_SETTINGS_FOOTER_ITEMS, fit_horizontal=True)
        self._setup_settings_presentation(_scale(), PLAYER_SETTINGS_FOOTER_ITEMS, PLAYER_SETTINGS_MOVE_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            [
                "OkCancelActions",
                "DirectionActions",
                "ColorActions",
                "SetupActions",
            ],
            {
                "ok": self.accept_or_activate,
                "cancel": self.cancel,
                "back": self.cancel,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.change_left,
                "right": self.change_right,
                "green": self.save,
                "yellow": self.toggle_settings_move,
                "blue": self.test_tmdb,
                "red": self.cancel,
            },
            -1,
        )
        if hasattr(self, "onClose"):
            self.onClose.append(self._stop_tmdb_test)
        if hasattr(self, "onShown"):
            self.onShown.append(self._refresh_device_language)
            self.onShown.append(self._refresh_youtube_settings)
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh)
        self._refresh()

    def _refresh_device_language(self):
        self._refresh()

    def _refresh_settings_language(self):
        language = device_language()
        if language == getattr(self, "_settings_language_code", None):
            return
        set_text_if_changed(self["header"], _("Settings"))
        set_text_if_changed(self["player_tab"], _("Player / Codec"))
        set_text_if_changed(self["language_tab"], _("LANGUAGE"))
        set_text_if_changed(self["language_soon"], device_language_label())
        self.setTitle(_("Settings - Player / Codec"))
        self._settings_language_code = language

    def _metadata_signature(self):
        return (
            bool(getattr(self.settings, "metadata_enabled", True)),
            str(getattr(self.settings, "tmdb_api_key", "") or "").strip(),
            metadata_language(),
        )

    def _field_name(self, index):
        return DEFAULT_SETTINGS_ORDER[index]

    def _options(self, index):
        if index in (0, 1, 2):
            return list(self._service_types)
        if index in (3, 17):
            return [False, True]
        return []

    def _value_text(self, index):
        if index in (5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16):
            return _("Open")
        if index == 6:
            status = getattr(self, "_category_lock_status", None)
            if status is None:
                try:
                    status = self.category_lock_store.status()
                except Exception:
                    status = "corrupt"
                self._category_lock_status = status
            if status == "enabled":
                return _("On")
            if status == "disabled":
                return _("Off")
            return _("Error")
        value = getattr(self.settings, self._field_name(index))
        if index in (0, 1, 2):
            return service_type_label(value)
        if index in (3, 17):
            return _("On") if value else _("Off")
        if index == 4:
            return (
                _("Configured ••••{}").format(value[-4:])
                if value
                else _("Not configured")
            )
        return str(value)

    def _refresh(self, previous_position=None):
        language_changed = device_language() != getattr(self, "_settings_language_code", None)
        self._refresh_settings_language()
        position = self._settings_order.index(self.selected_index)
        previous_window = self._settings_window
        if position < self._settings_window:
            self._settings_window = position
        elif position >= self._settings_window + 9:
            self._settings_window = position - 8
        previous_slot = None
        if (previous_position is not None and previous_window == self._settings_window
                and not language_changed):
            previous_slot = previous_position - self._settings_window
        if previous_slot is None:
            set_visible(self["settings_up"], self._settings_window > 0)
            set_visible(self["settings_down"], self._settings_window + 9 < len(self.LABELS))
        width, height, px = _scale()
        # A short thumb follows the selected setting; the existing arrows
        # continue to show when more rows lie above or below the window.
        update_scrollbar(
            self, "settings_scroll", len(self.LABELS), position,
            1, settings_geometry(width, height, px)['scroll'],
        )
        if self._settings_move_backup is not None:
            message = (_("Settings could not be saved. Check the receiver storage.")
                       if self._settings_move_error else
                       _("Move") + " — " + _(self.LABELS[self.selected_index]))
            set_text_if_changed(self["message"], message)
        self._refresh_settings_presentation(previous_slot)

    def _load_settings_order(self):
        try:
            keys = self._settings_order_store.load()
        except Exception:
            keys = ()
        self._settings_order = [DEFAULT_SETTINGS_ORDER.index(key)
                                for key in normalize_settings_order(keys)]

    def _navigate_settings(self, step):
        position = self._settings_order.index(self.selected_index)
        if self._settings_move_backup is not None:
            target = max(0, min(position + step, len(self._settings_order) - 1))
            self._settings_order.pop(position)
            self._settings_order.insert(target, self.selected_index)
            self._settings_move_error = False
            self._refresh()
        else:
            self.selected_index = self._settings_order[(position + step) % len(self._settings_order)]
            self._refresh(previous_position=position)

    def toggle_settings_move(self):
        if self._settings_move_backup is not None:
            self._finish_settings_move()
            return
        self._stop_tmdb_test()
        self._settings_move_backup = (list(self._settings_order), self._settings_window)
        self._settings_move_error = False
        set_remote_footer(self, PLAYER_SETTINGS_MOVE_FOOTER_ITEMS)
        self._refresh()

    def _finish_settings_move(self):
        if self._settings_move_backup is None:
            return True
        if self._settings_order != self._settings_move_backup[0]:
            try:
                saved = self._settings_order_store.save(
                    [DEFAULT_SETTINGS_ORDER[index] for index in self._settings_order],
                )
            except Exception:
                saved = False
            if not saved:
                self._settings_move_error = True
                self._refresh()
                return False
        self._settings_move_backup = None
        self._settings_move_error = False
        set_remote_footer(self, PLAYER_SETTINGS_FOOTER_ITEMS)
        baseline = getattr(self, "_settings_baseline", None)
        pending = (not isinstance(baseline, PlayerSettings)
                   or self.settings.as_dict() != baseline.as_dict())
        set_text_if_changed(self["message"], _("Press GREEN to save the changes.") if pending
                                else _("Settings saved"))
        self._refresh()
        return True

    def accept_or_activate(self):
        if self._settings_move_backup is not None:
            self._finish_settings_move()
        else:
            self.activate_selected()

    def move_up(self):
        self._navigate_settings(-1)

    def move_down(self):
        self._navigate_settings(1)

    def _change(self, step):
        if self.selected_index in (14, 15, 16):
            set_text_if_changed(self["message"], _(self.LABELS[self.selected_index]))
            return
        if self.selected_index == 13:
            set_text_if_changed(self["message"], _("YouTube settings"))
            return
        if self.selected_index == 12:
            set_text_if_changed(self["message"], _("Web Interface"))
            return
        if self.selected_index == 11:
            set_text_if_changed(self["message"], _("Weather"))
            return
        if self.selected_index == 10:
            set_text_if_changed(self["message"], _("Downloads"))
            return
        if self.selected_index == 5:
            set_text_if_changed(self["message"], _("Press OK to open the DVB EPG settings."))
            return
        if self.selected_index == 6:
            set_text_if_changed(self["message"], _("Press OK to turn the category edit lock on or off."))
            return
        if self.selected_index == 7:
            set_text_if_changed(self["message"], _("Select"))
            return
        if self.selected_index == 8:
            set_text_if_changed(self["message"], _("Open independent subtitle settings."))
            return
        if self.selected_index == 9:
            set_text_if_changed(self["message"], _("Select"))
            return
        if self.selected_index == 4:
            set_text_if_changed(self["message"], _("Press OK to enter or change the TMDb key."))
            return
        field = self._field_name(self.selected_index)
        options = self._options(self.selected_index)
        current = getattr(self.settings, field)
        try:
            index = options.index(current)
        except ValueError:
            index = 0
        setattr(self.settings, field, options[(index + step) % len(options)])
        set_text_if_changed(self["message"], _("Press GREEN to save the changes."))
        self._refresh()

    def change_left(self):
        if self._settings_move_backup is None:
            self._change(-1)

    def change_right(self):
        if self._settings_move_backup is None:
            self._change(1)

    def activate_selected(self):
        if self.selected_index == 16:
            from .update_ui import GTSoftwareUpdateScreen
            try:
                self.session.open(GTSoftwareUpdateScreen)
            except Exception as error:
                _restore_parent_after_open_failure(self, GTSoftwareUpdateScreen)
                log_event('update', 'settings-updater-open-failed', error)
                set_text_if_changed(self['message'], _('Update failed'))
        elif self.selected_index == 5:
            self.open_dvb_epg()
        elif self.selected_index == 6:
            self.toggle_category_lock()
        elif self.selected_index == 7:
            self.open_appearance()
        elif self.selected_index == 8:
            from .subtitle_ui import GTSubtitleSettingsScreen

            self.session.open(GTSubtitleSettingsScreen)
        elif self.selected_index == 9:
            self.open_playlist_files()
        elif self.selected_index == 10:
            from .downloads_ui import GTDownloadsScreen
            self.session.open(GTDownloadsScreen)
        elif self.selected_index == 11:
            self.session.open(GTWeatherSettingsScreen)
        elif self.selected_index == 12:
            from .web_ui import open_web_interface

            open_web_interface(self.session)
        elif self.selected_index == 13:
            from .youtube_ui import GTYouTubeSettingsScreen
            self.session.openWithCallback(
                self._youtube_settings_closed, GTYouTubeSettingsScreen,
                self.settings.copy(),
            )
        elif self.selected_index in (14, 15):
            self.open_backup("restore" if self.selected_index == 15 else "backup")
        elif self.selected_index == 4:
            self.edit_tmdb_key()
        else:
            self.change_right()

    def open_backup(self, mode):
        # Capture edits visible on this page before creating either a full
        # backup or the automatic safety backup used by restoration.
        try:
            saved = self._save_settings_draft()
        except Exception:
            saved = False
        if not saved:
            set_text_if_changed(self["message"], _("Settings could not be saved. Check the receiver storage."))
            return
        from .backup_ui import GTBackupScreen
        self.session.openWithCallback(self._backup_closed, GTBackupScreen, mode)

    def _backup_closed(self, unused_result=None):
        try:
            loaded = self.settings_loader()
            self.settings = loaded.copy() if isinstance(loaded, PlayerSettings) else PlayerSettings.from_dict(loaded)
            self._settings_baseline = self.settings.copy()
            self._category_lock_status = self.category_lock_store.status()
        except Exception:
            pass
        self._original_metadata_signature = self._metadata_signature()
        self._load_settings_order()
        self._refresh()

    def _youtube_settings_closed(self, values):
        if values:
            for field in ("youtube_resolution", "youtube_autoplay"):
                setattr(self.settings, field, values[field])
            self.settings.youtube_dash = True
            self.settings.youtube_stream_mode = "auto"
            self.settings.youtube_audio_preference = "original"
            set_text_if_changed(self["message"], _("Settings saved"))
            self._refresh()

    def _refresh_youtube_settings(self):
        try:
            shared = self.settings_loader()
            if isinstance(shared, dict):
                shared = PlayerSettings.from_dict(shared)
            if not isinstance(shared, PlayerSettings):
                return
            for field in ("youtube_resolution", "youtube_autoplay", "youtube_dash",
                          "youtube_stream_mode", "youtube_audio_preference"):
                setattr(self.settings, field, getattr(shared, field))
        except Exception:
            return

    def _save_settings_draft(self):
        """Merge explicit edits into current settings; edited fields win."""
        self._refresh_youtube_settings()
        current = self.settings_loader()
        if isinstance(current, dict):
            current = PlayerSettings.from_dict(current)
        if not isinstance(current, PlayerSettings):
            return False
        baseline = getattr(self, "_settings_baseline", None)
        original = baseline.as_dict() if isinstance(baseline, PlayerSettings) else {}
        merged = current.copy()
        for field, value in self.settings.as_dict().items():
            if field not in original or value != original[field]:
                setattr(merged, field, value)
        result = self.settings_saver(merged)
        if result is not False:
            self.settings = merged
            self._settings_baseline = merged.copy()
        return result

    def _open_category_code(
        self,
        callback,
        title,
        prompt,
        digits=4,
        allow_recovery=False,
    ):
        if self._category_lock_prompt_open:
            return False
        opener = getattr(self.session, "openWithCallback", None)
        if not callable(opener):
            set_text_if_changed(self["message"], _("The PIN entry screen is unavailable on this image."))
            return False
        self._category_lock_prompt_open = True

        def completed(value):
            self._category_lock_prompt_open = False
            callback(value)

        try:
            opener(
                completed,
                GTCategoryCodeInputScreen,
                title=title,
                prompt=prompt,
                digits=digits,
                allow_recovery=allow_recovery,
            )
        except Exception:
            self._category_lock_prompt_open = False
            set_text_if_changed(self["message"], _("The PIN entry screen is unavailable on this image."))
            return False
        return True

    def _show_category_lock_message(self, message, callback=None):
        opener = getattr(self.session, "openWithCallback", None)
        if callback is not None and callable(opener):
            opener(callback, MessageBox, message, type=MessageBox.TYPE_INFO)
            return
        self.session.open(MessageBox, message, type=MessageBox.TYPE_INFO)

    def toggle_category_lock(self):
        status = getattr(self, "_category_lock_status", None)
        if status is None:
            try:
                status = self.category_lock_store.status()
            except Exception:
                status = "corrupt"
            self._category_lock_status = status
        if status not in ("disabled", "enabled"):
            self._show_category_lock_message(
                _(
                    "Category edit lock data is damaged. Remove and "
                    "reinstall the plugin to reset only this lock."
                )
            )
            return
        if status == "enabled":
            if self._category_lock_prompt_open:
                return
            opener = getattr(self.session, "openWithCallback", None)
            if not callable(opener):
                set_text_if_changed(self["message"], _("The confirmation screen is unavailable on this image."))
                return
            self._category_lock_prompt_open = True

            def completed(answer):
                self._category_lock_prompt_open = False
                self._category_lock_disable_confirmed(answer)

            try:
                opener(
                    completed,
                    MessageBox,
                    _("Disable the category edit lock?"),
                    type=MessageBox.TYPE_YESNO,
                    default=False,
                )
            except Exception:
                self._category_lock_prompt_open = False
                set_text_if_changed(self["message"], _("The confirmation screen is unavailable on this image."))
            return
        self._open_category_code(
            self._category_lock_pin_created,
            _("Create category edit PIN"),
            _("Enter a new 4-digit PIN."),
        )

    def _category_lock_pin_created(self, pin):
        if pin is None:
            return
        self._pending_category_pin = str(pin)
        opened = self._open_category_code(
            self._category_lock_pin_confirmed,
            _("Confirm category edit PIN"),
            _("Enter the same 4-digit PIN again."),
        )
        if not opened:
            self._pending_category_pin = ""

    def _category_lock_pin_confirmed(self, confirmation):
        pin = getattr(self, "_pending_category_pin", "")
        self._pending_category_pin = ""
        if confirmation is None:
            return
        if str(confirmation) != pin:
            set_text_if_changed(self["message"], _("The PIN entries do not match. Nothing was changed."))
            return
        try:
            recovery_code = self.category_lock_store.configure(
                pin,
                confirmation,
            )
        except Exception:
            recovery_code = ""
        if not recovery_code:
            set_text_if_changed(self["message"], _(
                    "Category edit lock could not be saved. "
                    "Check the receiver storage."
                ))
            self._refresh()
            return
        self._category_lock_status = "enabled"
        self._refresh()
        set_text_if_changed(self["message"], _("Category edit lock enabled."))
        self._show_category_lock_message(
            _(
                "Write down this recovery code. It is shown only once:\n\n"
                "{}\n\nIf you forget both codes, removing and reinstalling "
                "the plugin resets only this lock."
            ).format(recovery_code)
        )

    def _category_lock_disable_confirmed(self, answer):
        if not answer:
            return
        self._open_category_code(
            self._category_lock_disable_code_entered,
            _("Disable category edit lock"),
            _("Enter the current 4-digit PIN."),
            allow_recovery=True,
        )

    def _category_lock_disable_code_entered(self, value):
        if value is None:
            return
        if value == RECOVERY_REQUEST:
            self._open_category_code(
                self._category_lock_disable_recovery_entered,
                _("Category lock recovery"),
                _("Enter the 12-digit recovery code."),
                digits=12,
            )
            return
        try:
            valid = self.category_lock_store.verify_pin(value)
        except Exception:
            valid = False
        if not valid:
            set_text_if_changed(self["message"], _("Incorrect PIN. Lock unchanged."))
            return
        self._disable_category_lock()

    def _category_lock_disable_recovery_entered(self, value):
        if value is None:
            return
        try:
            valid = self.category_lock_store.verify_recovery(value)
        except Exception:
            valid = False
        if not valid:
            set_text_if_changed(self["message"], _("Incorrect recovery code. Lock unchanged."))
            return
        self._disable_category_lock()

    def _disable_category_lock(self):
        try:
            disabled = self.category_lock_store.reset()
        except Exception:
            disabled = False
        if disabled:
            self._category_lock_status = "disabled"
            set_text_if_changed(self["message"], _("Category edit lock disabled."))
        else:
            set_text_if_changed(self["message"], _(
                    "Category edit lock could not be removed. "
                    "Check the receiver storage."
                ))
        self._refresh()

    def open_dvb_epg(self):
        try:
            from .dvb_epg_ui import GTDVBEPGSettingsScreen
        except ImportError:
            set_text_if_changed(self["message"], _("DVB EPG settings are unavailable on this image."))
            return
        if hasattr(self.session, "openWithCallback"):
            self.session.openWithCallback(
                self._dvb_epg_closed,
                GTDVBEPGSettingsScreen,
            )
        else:
            self.session.open(GTDVBEPGSettingsScreen)

    def open_appearance(self):
        value = normalize_text_size(
            getattr(self.settings, "ui_text_size", "standard")
        )
        cinematic_view = bool(
            getattr(self.settings, "cinematic_view", True)
        )
        show_in_main_menu = bool(
            getattr(self.settings, "show_in_main_menu", True)
        )
        channel_highlight = normalize_channel_highlight(
            getattr(self.settings, "channel_highlight", DEFAULT_CHANNEL_HIGHLIGHT)
        )
        selection_border = normalize_selection_border(
            getattr(self.settings, "selection_border", None), channel_highlight
        )
        infobar_timeout = normalize_infobar_timeout(
            getattr(self.settings, "infobar_timeout", DEFAULT_INFOBAR_TIMEOUT)
        )
        opener = getattr(self.session, "openWithCallback", None)
        if callable(opener):
            opener(
                self._appearance_closed,
                GTAppearanceSettingsScreen,
                value,
                cinematic_view,
                show_in_main_menu,
                channel_highlight,
                selection_border,
                infobar_timeout,
            )
        else:
            self.session.open(
                GTAppearanceSettingsScreen,
                value,
                cinematic_view,
                show_in_main_menu,
                channel_highlight,
                selection_border,
                infobar_timeout,
            )

    def open_playlist_files(self):
        opener = getattr(self.session, "openWithCallback", None)
        if callable(opener):
            opener(self._playlist_files_closed, GTPlaylistTypeScreen)
        else:
            self.session.open(GTPlaylistTypeScreen)

    def _playlist_files_closed(self, result=None):
        if result == PLAYLIST_FILES_CONNECTED:
            self.close(PLAYLIST_FILES_CONNECTED)
            return
        set_text_if_changed(self["message"], _("Select"))
        self._refresh()

    def _appearance_closed(self, value=None):
        if value is None:
            return
        show_in_main_menu = getattr(self.settings, "show_in_main_menu", True)
        channel_highlight = getattr(
            self.settings, "channel_highlight", DEFAULT_CHANNEL_HIGHLIGHT
        )
        selection_border = getattr(
            self.settings, "selection_border", channel_highlight
        )
        infobar_timeout = getattr(
            self.settings, "infobar_timeout", DEFAULT_INFOBAR_TIMEOUT
        )
        if isinstance(value, dict):
            text_size = value.get("ui_text_size", self.settings.ui_text_size)
            cinematic_view = value.get(
                "cinematic_view",
                getattr(self.settings, "cinematic_view", True),
            )
            show_in_main_menu = value.get(
                "show_in_main_menu", show_in_main_menu
            )
            channel_highlight = value.get(
                "channel_highlight", channel_highlight
            )
            selection_border = value.get(
                "selection_border", selection_border
            )
            infobar_timeout = value.get("infobar_timeout", infobar_timeout)
        elif isinstance(value, (tuple, list)) and len(value) >= 2:
            text_size, cinematic_view = value[:2]
        else:
            # Retain compatibility with the original R78 callback contract.
            text_size = value
            cinematic_view = getattr(
                self.settings,
                "cinematic_view",
                True,
            )
        self.settings.ui_text_size = normalize_text_size(text_size)
        self.settings.cinematic_view = bool(cinematic_view)
        self.settings.show_in_main_menu = bool(show_in_main_menu)
        self.settings.infobar_timeout = normalize_infobar_timeout(infobar_timeout)
        self.settings.channel_highlight = normalize_channel_highlight(
            channel_highlight
        )
        self.settings.selection_border = normalize_selection_border(
            selection_border, self.settings.channel_highlight
        )
        refresh_screen_selection(
            self,
            self.settings.channel_highlight,
            self.settings.selection_border,
        )
        set_text_if_changed(self["message"], _("Press GREEN to save the changes."))
        self._refresh()

    def _dvb_epg_closed(self, *args):
        set_text_if_changed(self["message"], _("DVB EPG settings closed."))
        self._refresh()

    def edit_tmdb_key(self):
        try:
            from Screens.VirtualKeyBoard import VirtualKeyBoard
        except ImportError:
            set_text_if_changed(self["message"], _("The virtual keyboard is unavailable on this image."))
            return
        if not hasattr(self.session, "openWithCallback"):
            set_text_if_changed(self["message"], _("Could not open the virtual keyboard."))
            return
        self.session.openWithCallback(
            self._tmdb_key_entered,
            VirtualKeyBoard,
            title=_(
                "Enter the TMDb API key or access token"
            ),
            text=self.settings.tmdb_api_key,
        )

    def _tmdb_key_entered(self, value):
        if value is None:
            set_text_if_changed(self["message"], _("TMDb key change cancelled."))
            return
        key = "".join(str(value or "").split())[:512]
        self.settings.tmdb_api_key = key
        self._tmdb_test_result = None
        set_text_if_changed(self["message"], _("TMDb key saved; press BLUE to test and GREEN to save.")
            if key
            else _("TMDb key cleared; press GREEN to save."))
        self._refresh()

    def test_tmdb(self):
        if self._settings_move_backup is not None:
            return
        if self._tmdb_test_pending:
            set_text_if_changed(self["message"], _("The TMDb connection test is still running..."))
            return
        if not str(self.settings.tmdb_api_key or "").strip():
            set_text_if_changed(self["message"], _("No TMDb key is configured. Press OK on the key row."))
            return
        self._tmdb_test_pending = True
        self._tmdb_test_result = None
        set_text_if_changed(self["message"], _("Testing the TMDb connection and API key..."))
        _cancel_ui_job(self._tmdb_test_job)
        job = _UIJobToken(15)
        self._tmdb_test_job = job
        worker = threading.Thread(
            target=lambda: self._run_tmdb_test(job),
        )
        worker.daemon = True
        worker.start()
        self._tmdb_test_timer.start(80, True)

    def _run_tmdb_test(self, job=None):
        try:
            if job is not None:
                job.check()
            client = self._metadata_client_factory(
                api_key=self.settings.tmdb_api_key,
                enabled=True,
                language=metadata_language(),
            )
            scope_factory = getattr(client, "request_scope", None)
            if callable(scope_factory) and job is not None:
                with scope_factory(job.cancel_event, job.deadline):
                    client.test_connection()
            else:
                client.test_connection()
            if job is not None:
                job.check()
            message = _(
                "TMDb connection successful; the API key is valid."
            )
            if not self.settings.metadata_enabled:
                message += _(
                    " Metadata enrichment is currently disabled."
                )
            result = (True, message)
        except MetadataError as error:
            result = (
                False,
                _("TMDb test failed: {}.").format(_(str(error))),
            )
        except Exception:
            result = (False, _("TMDb test failed: could not connect."))
        if (
            (job is None or job.active())
            and getattr(self, "_tmdb_test_pending", False)
        ):
            self._tmdb_test_result = result

    def _poll_tmdb_test(self):
        if not self._tmdb_test_pending:
            return
        if self._tmdb_test_result is None:
            if (
                self._tmdb_test_job is not None
                and self._tmdb_test_job.expired()
            ):
                self._tmdb_test_pending = False
                self._tmdb_test_job = None
                set_text_if_changed(self["message"], _("TMDb test failed: could not connect."))
                return
            self._tmdb_test_timer.start(80, True)
            return
        message = self._tmdb_test_result[1]
        self._tmdb_test_pending = False
        self._tmdb_test_job = None
        set_text_if_changed(self["message"], message)

    def _stop_tmdb_test(self):
        self._tmdb_test_pending = False
        _cancel_ui_job(self._tmdb_test_job)
        self._tmdb_test_job = None
        try:
            self._tmdb_test_timer.stop()
        except Exception:
            pass

    def save(self):
        if self._settings_move_backup is not None and not self._finish_settings_move():
            return
        try:
            result = self._save_settings_draft()
        except Exception:
            result = False
        if result is False:
            set_text_if_changed(self["message"], _("Settings could not be saved. Check the receiver storage."))
            return
        if self._metadata_signature() != self._original_metadata_signature:
            try:
                self._metadata_cache_clearer()
            except Exception:
                pass
        self.close(True)

    def cancel(self):
        if self._settings_move_backup is not None:
            self._settings_order, self._settings_window = self._settings_move_backup
            self._settings_move_backup = None
            self._settings_move_error = False
            set_remote_footer(self, PLAYER_SETTINGS_FOOTER_ITEMS)
            set_text_if_changed(self["message"], _("Move cancelled."))
            self._refresh()
            return
        self.close(False)


class _DirectAccountConnection(object):
    """Verify an account in-place and open the dashboard without a result screen."""

    def __init__(
        self,
        session,
        account,
        checker=None,
        on_started=None,
        on_success=None,
        on_failure=None,
        on_return=None,
        automatic=False,
    ):
        self.session = session
        self.account = account
        self.checker = checker or check_source_health
        self.on_started = on_started
        self.on_success = on_success
        self.on_failure = on_failure
        self.on_return = on_return
        self.automatic = bool(automatic)
        self._check_timeout = None
        if _source_type(account) == "m3u" and getattr(account, "kind", None) == "url":
            from .m3u import M3U_REMOTE_PREPARE_TIMEOUT
            self._check_timeout = M3U_REMOTE_PREPARE_TIMEOUT
        self._checking = False
        self._closed = False
        self._result = None
        self._result_ready = False
        self._job = None
        # The timer must not keep a discarded connection attempt alive.
        from weakref import WeakMethod

        poll_result = WeakMethod(self._poll_result)

        def poll():
            callback = poll_result()
            if callback is not None:
                callback()

        self._timer, self._timer_connection = _optional_ui_timer(poll)

    @property
    def active(self):
        return self._checking and not self._closed

    def start(self):
        if self.active:
            return False
        self._checking = True
        self._closed = False
        self._result = None
        self._result_ready = False
        if self.on_started is not None:
            self.on_started(self.account)
        _cancel_ui_job(self._job)
        try:
            job = _UIJobToken(max(UI_NETWORK_JOB_TIMEOUT_SECONDS, (self._check_timeout or 0) + 1))
            self._job = job
            if start_timer(self._timer, 150):
                threading.Thread(target=self._run_check, args=(job,), daemon=True).start()
                return True
        except (OSError, RuntimeError, MemoryError) as error:
            log_event("sources", "connection-check-start-failed", error)
        self._check_failed()
        return False

    def _check_failed(self):
        self.stop()
        if self.on_failure is not None:
            self.on_failure(self.account, ServerHealth(
                "ERROR", detail=N_("The health check could not be completed."),
            ))

    def _run_check(self, job=None):
        try:
            if job is not None:
                job.check()
            if self.checker is check_source_health and job is not None:
                options = {"cancel_event": job.cancel_event}
                if self._check_timeout is not None:
                    options["timeout"] = self._check_timeout
                result = self.checker(self.account, **options)
            else:
                result = self.checker(self.account)
        except Exception:
            result = ServerHealth(
                "ERROR",
                detail=N_("The health check could not be completed."),
            )
        if (job is not None and not job.active()) or getattr(self, "_closed", True):
            return
        self._result = result
        self._result_ready = True

    def _poll_result(self):
        if self._closed or not self._checking:
            return
        if not self._result_ready:
            if self._job is None or self._job.expired() or not start_timer(self._timer, 150):
                self._check_failed()
            return
        self._checking = False
        self._job = None
        result = self._result
        self._result_ready = False
        accepted = ("ONLINE",) if self.automatic else ("ONLINE", "BUSY", "STALE")
        if result.status in accepted:
            if self.on_success is not None:
                self.on_success(self.account, result)
            try:
                self._open_dashboard(result)
            except Exception:
                if self.on_failure is not None:
                    self.on_failure(self.account, ServerHealth(
                        "ERROR", detail=N_("Could not open the content list."),
                    ))
            return
        if self.on_failure is not None:
            self.on_failure(self.account, result)
        dns_warning = getattr(result, "dns_warning", "")
        if dns_warning and not self._closed:
            try:
                self.session.open(MessageBox, _(dns_warning), type=MessageBox.TYPE_ERROR)
            except Exception as error:
                log_event("m3u", "dns-warning-open-failed", error)

    def _open_dashboard(self, result):
        stop_timer(self._timer)
        if hasattr(self.session, "openWithCallback"):
            self.session.openWithCallback(
                self._dashboard_closed,
                GTDashboardScreen,
                self.account,
                result,
            )
        else:
            self.session.open(GTDashboardScreen, self.account, result)

    def _dashboard_closed(self, *args):
        if not self._closed and self.on_return is not None:
            self.on_return(*args)

    def stop(self):
        self._closed = True
        self._checking = False
        _cancel_ui_job(self._job)
        self._job = None
        stop_timer(self._timer)


class GTAccountBatchTestScreen(Screen):
    """Sequential account scan with explicit failed/inactive deletion review."""

    page_size = 8

    def __init__(
        self,
        session,
        accounts,
        account_checker=None,
        batch_deleter=None,
    ):
        self.skin = decorate_remote_footer(
            prepared_skin(_account_batch_test_skin),
            ACCOUNT_BATCH_REVIEW_FOOTER_ITEMS,
            alternate_items=ACCOUNT_BATCH_RUNNING_FOOTER_ITEMS,
            skin_fonts_scaled=True, show_web_hint=False, show_dividers=False, transparent_panel=True,
        )
        Screen.__init__(self, session)
        self.accounts = tuple(accounts or ())
        self.account_checker = account_checker or check_source_health
        self.batch_deleter = batch_deleter or delete_sources
        self._batch_deleter_supports_limits = (
            batch_deleter is None or batch_deleter is delete_sources
        )
        self._state = "testing"
        self._started = False
        self._start_error = ""
        self._closed = False
        self._completed = 0
        self._tests_complete = False
        self._current_account = None
        self._current_pending = False
        self._results = {}
        self._indexed_results = [None] * len(self.accounts)
        self._history = []
        self._inactive_accounts = []
        self._review_page = 0
        self._event_lock = threading.Lock()
        self._events = []
        self._cancel_event = threading.Event()
        self._close_after_delete_cancel = False
        self._timer, self._timer_connection = _optional_ui_timer(self._poll_events)
        unused_width, unused_height, px = _scale()
        del unused_width, unused_height
        self._progress_width = max(1, px(1030))
        self._progress_height = max(3, px(18))

        for name in (
            "test_panel",
            "test_panel_top",
            "test_panel_bottom",
            "test_panel_left",
            "test_panel_right",
            "progress_track",
            "progress_fill",
        ):
            self[name] = Label("")
        self["header"] = Label(localized_upper(_("Information")))
        self["subtitle"] = Label("")
        self["review_page"] = Label("")
        self["progress_text"] = Label("")
        self["current_account"] = Label("")
        for index in range(self.page_size):
            self["result_name_{}".format(index)] = Label("")
            for suffix in ("", "_green", "_yellow", "_red"):
                self["result_status_{}{}".format(index, suffix)] = Label("")
            if index < self.page_size - 1:
                self["result_separator_{}".format(index)] = Label("")
        self["footer"] = Label("")
        install_remote_footer(
            self,
            ACCOUNT_BATCH_REVIEW_FOOTER_ITEMS,
        )
        set_remote_footer(self, ACCOUNT_BATCH_RUNNING_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            [
                "OkCancelActions",
                "DirectionActions",
                "ColorActions",
                "WizardActions",
            ],
            {
                "ok": self.continue_or_keep,
                "cancel": self.cancel_or_keep,
                "back": self.cancel_or_keep,
                "left": self.previous_page,
                "right": self.next_page,
                "leftRepeated": self.previous_page,
                "rightRepeated": self.next_page,
                "green": self.delete_inactive,
                "red": self.keep_inactive,
            },
            -1,
        )
        setup_seven(self, 'batch', ACCOUNT_BATCH_REVIEW_FOOTER_ITEMS)
        self._refresh_testing()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self.start)
            self.onLayoutFinish.append(self._apply_progress_fill)
        if hasattr(self, "onClose"):
            self.onClose.append(self._stop)
        self.setTitle(_("Information"))

    def _drain_events(self):
        with self._event_lock:
            events = list(self._events)
            self._events.clear()
        return events

    def start(self):
        if getattr(self, "_closed", True) is not False or self._started:
            return False
        self._started = True
        if not start_timer(self._timer, ACCOUNT_BATCH_QUERY_POLL_MS):
            stop_timer(self._timer)
            self._start_error = _("The health check could not be completed.")
            self._state = "start_failed"
            set_text_if_changed(self["subtitle"], self._start_error)
            return False
        try:
            worker = threading.Thread(
                target=self._run_tests,
                args=(self.accounts, self.account_checker, self._cancel_event,
                      self._event_lock, self._events),
                daemon=True,
            )
            worker.start()
        except (OSError, RuntimeError, MemoryError) as error:
            if isinstance(error, MemoryError) or getattr(error, "errno", None) == errno.ENOMEM:
                self._start_error = _("Not enough memory to start the account test.")
            else:
                self._start_error = _("Could not start a thread for the account test.")
            log_event("account_batch", "stage=test-start-failed detail={}".format(error), error)
        return not self._start_error

    @staticmethod
    def _run_tests(accounts, account_checker, cancel_event, event_lock, events):
        # Workers own their inputs and queue; Enigma2 can clear the Screen.
        def queue_event(*event):
            with event_lock:
                if not cancel_event.is_set():
                    events.append(event)

        for index, account in enumerate(accounts):
            if cancel_event.is_set():
                return
            queue_event("started", index, account)
            try:
                result = _run_account_health_check(
                    account, account_checker, cancel_event=cancel_event,
                )
            except Exception:
                result = ServerHealth(
                    "ERROR",
                    detail=N_("The health check could not be completed."),
                    source_type=_source_type(account),
                )
            if cancel_event.is_set():
                return
            result = _sanitized_account_preview(result, _source_type(account))
            queue_event("result", index, account, result)
        queue_event("complete")

    def _poll_events(self):
        if getattr(self, "_closed", True) is not False:
            return
        if self._start_error:
            self._close_result()
            return
        for event in self._drain_events():
            kind = event[0]
            if kind == "started":
                self._current_account = event[2]
                self._current_pending = True
                self._refresh_testing()
            elif kind == "result":
                unused_kind, result_index, account, result = event
                del unused_kind
                self._results[_source_result_key(account)] = result
                if 0 <= result_index < len(self._indexed_results):
                    self._indexed_results[result_index] = result
                self._history.append((account, result))
                self._completed += 1
                self._current_account = None
                self._current_pending = False
                self._refresh_testing()
            elif kind == "complete":
                self._finish_testing()
                return
            elif kind == "delete_done":
                self._finish_delete(event[1], event[2])
                return
        if (
            not self._closed
            and self._state in ("testing", "deleting")
            and not start_timer(self._timer, ACCOUNT_BATCH_QUERY_POLL_MS)
        ):
            self._start_error = (
                _("Request cancelled") if self._state == "deleting"
                else _("The health check could not be completed.")
            )
            self._close_result(cancelled=True)

    def _render_entries(self, entries):
        batch = getattr(self, '_seven_kind', None) == 'batch'
        if batch:
            from .seven_presentation import text as fit
        for offset in range(self.page_size):
            name = "result_name_{}".format(offset)
            name_widget = self[name]
            if offset >= len(entries):
                set_text_if_changed(name_widget, '')
                _set_signal_label(
                    self,
                    "result_status_{}".format(offset),
                    "",
                    HEALTH_SIGNAL_NEUTRAL,
                    fallback_chars=28,
                )
                continue
            account, status_text, signal_name = entries[offset]
            display_name = _account_test_display_name(account)
            if batch:
                fit(self, name, display_name, 36)
            else:
                ellipsize_dynamic_text(name_widget, display_name, fallback_chars=44)
            _set_signal_label(
                self,
                "result_status_{}".format(offset),
                sentence_caption(status_text) if batch else localized_upper(status_text),
                signal_name,
                fallback_chars=28,
            )

    @seven_refresh_after
    def _refresh_testing(self):
        if self._state != "testing":
            return
        total = len(self.accounts)
        percent = int((self._completed * 100) / total) if total else 100
        set_text_if_changed(self['header'], localized_upper(_('Accounts')))
        set_text_if_changed(self['subtitle'], _('TESTING...'))
        set_text_if_changed(self['review_page'], '')
        available = self.page_size - (1 if self._current_pending else 0)
        entries = []
        for account, result in self._history[-available:]:
            status_text, signal_name = _account_test_status_text(result)
            entries.append((account, status_text, signal_name))
        if self._current_pending and self._current_account is not None:
            entries.append(
                (
                    self._current_account,
                    _("TESTING..."),
                    HEALTH_SIGNAL_NEUTRAL,
                )
            )
        self._render_entries(entries)
        set_text_if_changed(self['progress_text'], '{} / {}  •  {}%'.format(self._completed, total, percent))
        if self._current_account is None:
            set_text_if_changed(self['current_account'], '')
        else:
            ellipsize_dynamic_text(
                self["current_account"],
                "{}: {}".format(
                    _("Account"),
                    _account_test_display_name(self._current_account),
                ),
                fallback_chars=72,
            )
        self._apply_progress_fill(percent)

    def _apply_progress_fill(self, percent=None):
        if percent is None:
            total = len(self.accounts)
            percent = int((self._completed * 100) / total) if total else 100
        percent = max(0, min(100, int(percent)))
        fill = self["progress_fill"]
        if percent <= 0:
            fill.hide()
            return
        fill.show()
        instance = getattr(fill, "instance", None)
        if instance is None:
            return
        try:
            from enigma import eSize

            width = max(
                1,
                int(round(self._progress_width * (percent / 100.0))),
            )
            instance.resize(eSize(width, self._progress_height))
        except Exception:
            pass

    def _finish_testing(self):
        if getattr(self, "_closed", True) is not False or self._state != "testing":
            return
        self._tests_complete = (
            not self._cancel_event.is_set()
            and self._completed == len(self.accounts)
            and all(result is not None for result in self._indexed_results)
        )
        self._inactive_accounts = [
            account
            for index, account in enumerate(self.accounts)
            if _account_test_is_delete_candidate(self._indexed_results[index])
        ]
        self._current_account = None
        self._current_pending = False
        self._apply_progress_fill(100)
        if not self._inactive_accounts:
            self._close_result()
            return
        # Keep the review and confirmation on the batch screen. The parent
        # account list resumes once the operation has finished.
        self._state = "review"
        self._review_page = 0
        set_remote_footer(self, ACCOUNT_BATCH_REVIEW_FOOTER_ITEMS)
        self._refresh_review()

    def _review_counts(self):
        results = [self._results.get(_source_result_key(account)) for account in self._inactive_accounts]
        errors = sum(
            str(getattr(result, "status", "") or "").strip().casefold() == "error"
            for result in results
        )
        inactive = sum(account_test_is_inactive(result) for result in results)
        return errors, inactive

    @seven_refresh_after
    def _refresh_review(self, error=""):
        if self._state != "review":
            return
        count = len(self._inactive_accounts)
        page_count = max(1, int((count + self.page_size - 1) / self.page_size))
        self._review_page = max(0, min(self._review_page, page_count - 1))
        start = self._review_page * self.page_size
        page_accounts = self._inactive_accounts[start : start + self.page_size]
        set_text_if_changed(self['header'], localized_upper(_('Accounts')))
        set_text_if_changed(self['subtitle'], _account_test_review_summary(*self._review_counts()))
        set_text_if_changed(self['review_page'], '{} / {} {}'.format(self._review_page + 1, page_count, localized_upper(_('Page'))))
        self._render_entries(
            [
                (account,) + _account_test_status_text(self._results.get(_source_result_key(account)))
                for account in page_accounts
            ]
        )
        set_text_if_changed(self['progress_text'], '{}: {}  •  100%'.format(_('Accounts'), count))
        if error:
            message = _("Could not delete the source: {}").format(
                clean_dynamic_text(_localized_runtime_text(error))
            )
        else:
            message = _("Delete {}?").format(localized_upper(_("Accounts")))
        set_text_if_changed(self["current_account"], message)

    def previous_page(self):
        if self._state == "review" and self._review_page > 0:
            self._review_page -= 1
            self._refresh_review()

    def next_page(self):
        if self._state != "review":
            return
        last_page = max(
            0,
            int((len(self._inactive_accounts) - 1) / self.page_size),
        )
        if self._review_page < last_page:
            self._review_page += 1
            self._refresh_review()

    @seven_refresh_after
    def delete_inactive(self):
        if (
            getattr(self, "_closed", True) is not False
            or self._state != "review"
            or not self._inactive_accounts
        ):
            return
        self._state = "deleting"
        self._close_after_delete_cancel = False
        self._cancel_event.clear()
        log_event("account_batch", "stage=confirmed count={}".format(len(self._inactive_accounts)))
        set_text_if_changed(self["header"], localized_upper(_("Delete")))
        set_text_if_changed(self["subtitle"], _("Please wait"))
        set_text_if_changed(self["review_page"], "")
        set_text_if_changed(self["current_account"], "")
        set_remote_footer(self, ACCOUNT_BATCH_RUNNING_FOOTER_ITEMS)
        if not start_timer(self._timer, ACCOUNT_BATCH_QUERY_POLL_MS):
            stop_timer(self._timer)
            self._finish_delete(0, _("Request cancelled"))
            return
        try:
            worker = threading.Thread(
                target=self._run_delete,
                args=(tuple(self._inactive_accounts), self.batch_deleter,
                      self._batch_deleter_supports_limits, self._cancel_event,
                      self._event_lock, self._events),
                daemon=True,
            )
            worker.start()
        except (OSError, RuntimeError, MemoryError) as error:
            stop_timer(self._timer)
            log_event("account_batch", "stage=worker-start-failed", error)
            self._finish_delete(0, str(error))

    @staticmethod
    def _run_delete(accounts, batch_deleter, supports_limits, cancel_event,
                    event_lock, events):
        try:
            deadline = time.monotonic() + ACCOUNT_BATCH_DELETE_TIMEOUT_SECONDS
            if cancel_event.is_set():
                removed = 0
            elif supports_limits:
                removed = batch_deleter(
                    accounts,
                    cancel_event=cancel_event,
                    deadline=deadline,
                )
            else:
                removed = batch_deleter(accounts)
            error = ""
            log_event("account_batch", "stage=worker-done removed={}".format(removed))
        except Exception as caught:
            removed = 0
            error = str(caught)
            log_event("account_batch", "stage=worker-failed", caught)
        with event_lock:
            events.append(("delete_done", removed, error))

    def _finish_delete(self, removed, error):
        if getattr(self, "_closed", True) is not False or self._state != "deleting":
            return
        if error:
            if self._close_after_delete_cancel:
                self._close_result(cancelled=True)
                return
            self._state = "review"
            set_remote_footer(self, ACCOUNT_BATCH_REVIEW_FOOTER_ITEMS)
            self._refresh_review(error)
            return
        self._close_result(
            deleted=removed, cancelled=self._close_after_delete_cancel and not removed,
        )

    def _result_payload(self, deleted=0, cancelled=False):
        if self._start_error:
            payload = {"start_error": self._start_error}
            if self._state == "deleting":
                payload["reload_accounts"] = True
            return payload
        errors, inactive = self._review_counts()
        return {
            "results": dict(self._results),
            "completed": self._tests_complete,
            "inactive_count": inactive,
            "error_count": errors,
            "deleted": max(0, int(deleted or 0)),
            "cancelled": bool(cancelled),
        }

    def _close_result(self, deleted=0, cancelled=False):
        if getattr(self, "_closed", True) is not False:
            return
        # Enigma2 can defer onClose until the next main-loop iteration.
        self._stop()
        self.close(self._result_payload(deleted=deleted, cancelled=cancelled))

    def keep_inactive(self):
        if getattr(self, "_closed", True) is False and self._state == "review":
            self._close_result()

    def continue_or_keep(self):
        if getattr(self, "_closed", True) is not False:
            return
        if self._state == "start_failed":
            self._close_result()
        else:
            self.keep_inactive()

    def cancel_or_keep(self):
        if getattr(self, "_closed", True) is not False:
            return
        if self._state == "deleting":
            self._close_after_delete_cancel = True
            self._cancel_event.set()
            self["subtitle"].setText(_("Please wait"))
            return
        if self._state == "review":
            self.keep_inactive()
            return
        self._close_result(cancelled=True)

    def _stop(self):
        if getattr(self, "_closed", True) is not False:
            return
        self._closed = True
        self._cancel_event.set()
        stop_timer(self._timer)
        self._timer_connection = None
        self._timer = None


class GTAccountsScreen(Screen):
    page_size = 7

    def __init__(
        self,
        session,
        account_loader=None,
        account_deleter=None,
        account_checker=None,
        account_batch_deleter=None,
        source_type="",
    ):
        source_type = str(source_type or "").lower()
        footer_items = (
            M3U_ACCOUNTS_FOOTER_ITEMS
            if source_type == "m3u"
            else ACCOUNTS_FOOTER_ITEMS
        )
        self.skin = decorate_remote_footer(
            prepared_skin(_accounts_skin),
            footer_items,
            # The R64 account panel reaches below the old footer stage's
            # top edge. The stage would cover the seventh row and its status.
            mask_legacy_frame=False,
            transparent_panel=True,
            skin_fonts_scaled=True,
            show_web_hint=False,
            show_dividers=False,
        )
        Screen.__init__(self, session)
        self.source_type = source_type
        self.account_loader = account_loader or (
            (lambda: _load_local_source_type(self.source_type))
            if self.source_type in SOURCE_TYPES
            else load_sources
        )
        self.account_deleter = account_deleter or delete_source
        self._account_deleter_supports_limits = (
            account_deleter is None or account_deleter is delete_source
        )
        self.account_checker = account_checker or check_source_health
        if account_batch_deleter is not None:
            self.account_batch_deleter = account_batch_deleter
        elif account_deleter is None or account_deleter is delete_source:
            self.account_batch_deleter = delete_sources
        else:
            self.account_batch_deleter = self._delete_accounts_one_by_one
        self.load_result = None
        self.selected_index = 0
        self._health_results = {}
        self._account_fingerprints = {}
        self._automatic_test_attempted = set()
        self._automatic_test_accounts = ()
        self._account_screen_shown = False
        self._automatic_test_started = False
        self._automatic_test_open = False
        self._automatic_test_armed = False
        self._automatic_test_open_attempts = 0
        self._account_screen_closed = False
        self._pending_delete = None
        self._direct_connector = None
        self._delete_job = None
        self._delete_account = None
        self._delete_result = None
        self._delete_result_ready = False
        self._delete_closed = False
        self._delete_state_lock = threading.Lock()
        self._automatic_test_timer, self._automatic_test_timer_connection = _optional_ui_timer(
            self._start_automatic_test,
        )
        self._delete_timer, self._delete_timer_connection = _optional_ui_timer(self._poll_delete_result)
        self["account_panel_art"] = Pixmap()
        self["accounts_icon"] = Pixmap()
        self["count_badge_art"] = Pixmap()
        self["page_badge_art"] = Pixmap()
        self["account_footer_art"] = Pixmap()
        self["badge_mask"] = Label("")
        self["count_badge_bg"] = Label("")
        self["page_badge_bg"] = Label("")
        for panel in ("account_panel",):
            self["{}_bg".format(panel)] = Label("")
            for edge in ("top", "bottom", "left", "right"):
                self["{}_{}".format(panel, edge)] = Label("")
        for frame in ("count_frame", "page_frame"):
            for edge in ("top", "bottom", "left", "right"):
                self["{}_{}".format(frame, edge)] = Label("")
        for index in range(self.page_size - 1):
            self["row_separator_{}".format(index)] = Label("")
        self["header"] = Label("")
        self["summary"] = Label("")
        self["accounts"] = Label("")
        self["account_scroll_track"] = Label("")
        self["account_scroll_thumb"] = Label("")
        hide_scrollbar(self, "account_scroll")
        self["message"] = Label("")
        self["count_badge"] = Label("")
        self["source_badge"] = Label("")
        self["selected_caption"] = Label(_("SELECTED SOURCE"))
        self["selected_account"] = Label("")
        self["selected_status"] = Label("")
        for suffix in ("_green", "_yellow", "_red"):
            self["selected_status{}".format(suffix)] = Label("")
        for prefix in ("selected_expiry", "selected_connection"):
            self[prefix] = Label("")
            for suffix in ("_green", "_yellow", "_red"):
                self["{}{}".format(prefix, suffix)] = Label("")
        self["detail_action"] = Label(
            "OK  •  {}".format(localized_upper(_("Connect")))
        )
        for edge in ("top", "bottom", "left", "right"):
            self["detail_{}".format(edge)] = Label("")
        for index in range(self.page_size):
            self["account_row_art_{}".format(index)] = Pixmap()
            set_visible(self["account_row_art_{}".format(index)], False)
            self["account_focus_art_{}".format(index)] = Pixmap()
            set_visible(self["account_focus_art_{}".format(index)], False)
            self["row_number_{}".format(index)] = Label("")
            self["row_{}".format(index)] = Label("")
            self["row_detail_{}".format(index)] = Label("")
            self["row_status_{}".format(index)] = Label("")
            for signal in ("neutral", "green", "yellow", "red"):
                self["row_status_art_{}_{}".format(index, signal)] = Pixmap()
                set_visible(self["row_status_art_{}_{}".format(index, signal)], False)
            for suffix in ("_green", "_yellow", "_red"):
                self["row_detail_{}{}".format(index, suffix)] = Label("")
                self["row_status_{}{}".format(index, suffix)] = Label("")
            for edge in ("top", "bottom", "left", "right"):
                self["focus_{}_{}".format(index, edge)] = Label("")
        self["footer"] = Label("")
        install_remote_footer(self, footer_items)
        actions = {
            "ok": self.connect_selected,
            "cancel": self._close_accounts,
            "back": self._close_accounts,
            "up": self.move_up,
            "down": self.move_down,
            "upRepeated": self.move_up,
            "downRepeated": self.move_down,
            "left": self.previous_page,
            "right": self.next_page,
            "leftRepeated": self.previous_page,
            "rightRepeated": self.next_page,
            "red": self.delete_selected,
            "green": self.add_new,
            "yellow": self.test_selected,
        }
        if self.source_type == "m3u":
            actions["blue"] = self.open_m3u_epg_settings
        self["actions"] = ActionMap(
            [
                "OkCancelActions",
                "DirectionActions",
                "ColorActions",
                "WizardActions",
            ],
            actions,
            -1,
        )
        # Physical CH keys are bound in one context only.  Keeping them out
        # of DirectionActions prevents images that alias page/channel actions
        # from dispatching the same press twice.
        self["channel_actions"] = ActionMap(
            ["MoviePlayerActions"],
            {
                "channelUp": self.previous_page,
                "channelDown": self.next_page,
            },
            -1,
        )
        setup_utility_pages(self, 'accounts', footer_items)
        from .opaque_row_art import DeferredOpaqueArt
        DeferredOpaqueArt(self, (), (
            ('r99_list_panel', 'account_row_art_', self.page_size, ((), ('account_focus_art_',))),
        ), self._install_account_art)
        self.reload_accounts()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh)
        if hasattr(self, "onShown"):
            self.onShown.append(self._arm_automatic_test)
        if hasattr(self, "onClose"):
            self.onClose.append(self._stop_automatic_test_timer)
            self.onClose.append(self._stop_direct_connection)
            self.onClose.append(self._stop_delete_job)
        self.setTitle(self._heading())

    def _install_account_art(self, unused_panels, rows):
        from .accounts_design import refresh
        self._opaque_account_rows, = rows
        refresh(self, selection_only=True)

    def _heading(self):
        return {
            "xtream": _("Xtream Codes Accounts"),
            "m3u": _("M3U Sources"),
            "stalker": _("Stalker / MAC Portal Accounts"),
        }.get(self.source_type, _("Sources"))

    @property
    def accounts(self):
        if self.load_result is None:
            return []
        return self.load_result.accounts

    def reload_accounts(self, *args):
        if getattr(self, "_account_screen_closed", True):
            return False
        self._sources_loading = True
        self._refresh()
        return _request_source_reload(self, self.account_loader)

    def _apply_accounts_reload(self, result, error=None):
        if getattr(self, "_account_screen_closed", True) is not False:
            return
        self._sources_loading = False
        if error is not None:
            _show_source_reload_error(self, error)
            return
        self.load_result = result
        if self.selected_index >= len(self.accounts):
            self.selected_index = max(0, len(self.accounts) - 1)
        fingerprints = {
            _source_result_key(account): account_test_fingerprint(account)
            for account in self.accounts
        }
        self._health_results = {
            key: result for key, result in self._health_results.items()
            if key in fingerprints
            and fingerprints[key] == self._account_fingerprints.get(key)
        }
        self._account_fingerprints = fingerprints
        self._automatic_test_attempted.intersection_update(
            fingerprint or key for key, fingerprint in fingerprints.items()
        )
        if not self._automatic_test_open and self._pending_automatic_test_accounts():
            self._automatic_test_started = False
            self._automatic_test_open_attempts = 0
        self._refresh()
        if self._account_screen_shown:
            self._arm_automatic_test()

    def _pending_automatic_test_accounts(self):
        # Completion belongs to this visit only. Opening the IPTV/MAC account
        # page again starts a fresh scan, even after a completed/manual test.
        # Within one visit keep the attempted set so onShown, cancellation or
        # the deletion review cannot reopen the test dialog in a loop.
        if self.source_type not in ("xtream", "stalker"):
            return ()
        return tuple(
            account for account in self.accounts
            if (account_test_fingerprint(account) or _source_result_key(account))
            not in self._automatic_test_attempted
        )

    def _delete_accounts_one_by_one(self, accounts):
        """Compatibility path for injected legacy single-account deleters."""
        removed = 0
        for account in tuple(accounts or ()):
            removed += int(self.account_deleter(account) or 0)
        return removed

    def _arm_automatic_test(self):
        """Defer the child dialog until this account screen is fully modal."""
        if getattr(self, "_account_screen_closed", True) is not False:
            return False
        self._account_screen_shown = True
        if getattr(self, "_sources_loading", False):
            return False
        if (
            self._automatic_test_started
            or self._automatic_test_open
            or self._automatic_test_armed
            or self._automatic_test_open_attempts
            >= ACCOUNT_BATCH_OPEN_MAX_ATTEMPTS
            or self.source_type not in ("xtream", "stalker")
            or not self._pending_automatic_test_accounts()
        ):
            return False
        self._automatic_test_armed = True
        if start_timer(self._automatic_test_timer, ACCOUNT_BATCH_OPEN_DELAY_MS):
            return True
        self._automatic_test_armed = False
        stop_timer(self._automatic_test_timer)
        self._show_account_test_error()
        return False

    def _show_account_test_error(self, error=None):
        if getattr(self, "_account_screen_closed", True):
            return
        if isinstance(error, MemoryError) or getattr(error, "errno", None) == errno.ENOMEM:
            message = _("Not enough memory to start the account test.")
        else:
            message = _("The health check could not be completed.")
        fit_dynamic_text(self["message"], message, fallback_chars=88)

    def _start_automatic_test(self):
        if (
            getattr(self, "_account_screen_closed", True) is not False
            or not self._automatic_test_armed
        ):
            return False
        self._automatic_test_armed = False
        stop_timer(self._automatic_test_timer)
        if (
            self._automatic_test_started
            or self._automatic_test_open
            or self._automatic_test_open_attempts
            >= ACCOUNT_BATCH_OPEN_MAX_ATTEMPTS
            or self.source_type not in ("xtream", "stalker")
            or not self._pending_automatic_test_accounts()
        ):
            return False
        opener = getattr(self.session, "openWithCallback", None)
        if not callable(opener):
            self._automatic_test_open_attempts = ACCOUNT_BATCH_OPEN_MAX_ATTEMPTS
            self._show_account_test_error()
            return False
        self._automatic_test_open_attempts += 1
        self._automatic_test_started = True
        self._automatic_test_open = True
        pending = self._pending_automatic_test_accounts()
        self._automatic_test_accounts = tuple(
            (account, account_test_fingerprint(account)) for account in pending
        )
        previous_attempted = set(self._automatic_test_attempted)
        self._automatic_test_attempted.update(
            fingerprint or _source_result_key(account)
            for account, fingerprint in self._automatic_test_accounts
        )
        try:
            opener(
                self._automatic_test_closed,
                GTAccountBatchTestScreen,
                pending,
                self.account_checker,
                self.account_batch_deleter,
            )
        except Exception as error:
            self._automatic_test_started = False
            self._automatic_test_open = False
            self._automatic_test_accounts = ()
            self._automatic_test_attempted = previous_attempted
            # Some Enigma2 images emit onShown immediately before the parent
            # dialog becomes modal. Retry only that transient failure.
            if (
                isinstance(error, RuntimeError)
                and _is_modal_open_error(error)
                and self._automatic_test_open_attempts < ACCOUNT_BATCH_OPEN_MAX_ATTEMPTS
            ):
                return self._arm_automatic_test()
            self._automatic_test_open_attempts = ACCOUNT_BATCH_OPEN_MAX_ATTEMPTS
            _restore_parent_after_open_failure(self, GTAccountBatchTestScreen)
            log_event("account_batch", "test-dialog-open-failed", error)
            self._show_account_test_error(error)
            return False
        return True

    def _automatic_test_closed(self, payload=None):
        if getattr(self, "_account_screen_closed", True) or not self._automatic_test_open:
            return
        self._automatic_test_open = False
        tested = self._automatic_test_accounts
        self._automatic_test_accounts = ()
        if not isinstance(payload, dict):
            self._refresh()
            return
        start_error = payload.get("start_error")
        if start_error:
            if payload.get("reload_accounts"):
                if self.reload_accounts() is False:
                    return
            else:
                self._refresh()
            fit_dynamic_text(self["message"], start_error, fallback_chars=88)
            return
        results = payload.get("results")
        if isinstance(results, dict):
            current = {
                _source_result_key(account): account_test_fingerprint(account)
                for account in self.accounts
            }
            for account, fingerprint in tested:
                key = _source_result_key(account)
                result = results.get(key)
                if result is not None and key in current and current[key] == fingerprint:
                    result = _sanitized_account_preview(result, _source_type(account))
                    self._health_results[key] = result
        try:
            deleted = max(0, int(payload.get("deleted", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            deleted = 0
        try:
            inactive_count = max(
                0,
                int(payload.get("inactive_count", 0) or 0),
            )
        except (TypeError, ValueError, OverflowError):
            inactive_count = 0
        try:
            error_count = max(0, int(payload.get("error_count", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            error_count = 0
        if deleted:
            if self.reload_accounts() is False:
                return
            ellipsize_dynamic_text(
                self["message"],
                _("{} was deleted ({} records).").format(
                    localized_upper(_("Accounts")),
                    deleted,
                ),
                fallback_chars=32,
            )
            return
        self._refresh()
        if bool(payload.get("cancelled")):
            set_text_if_changed(self["message"], _("Request cancelled"))
        elif inactive_count or error_count:
            set_text_if_changed(self["message"], _account_test_review_summary(error_count, inactive_count))

    def _close_accounts(self, *result):
        if getattr(self, "_account_screen_closed", True) is not False:
            return
        self._stop_automatic_test_timer()
        reader = getattr(self, "_sources_reader", None)
        if reader is not None:
            reader.close()
        self._stop_direct_connection()
        self._stop_delete_job()
        self.close(*result)

    def _stop_automatic_test_timer(self):
        if getattr(self, "_account_screen_closed", True) is not False:
            return
        self._account_screen_closed = True
        self._automatic_test_armed = False
        stop_timer(self._automatic_test_timer)
        self._automatic_test_timer_connection = None
        self._automatic_test_timer = None

    @refresh_after
    def _refresh(self):
        modern = getattr(self, '_r97_kind', '') == 'accounts'
        if modern:
            from .accounts_design import _fit as fit_account_text
        from .welcome_design import sentence_caption
        heading = self._heading()
        set_text_if_changed(self["header"], localized_upper(heading))
        self.setTitle(heading)
        count = len(self.accounts)
        page_count = int((count + self.page_size - 1) / self.page_size) if count else 0
        current_page = int(self.selected_index / self.page_size) + 1 if count else 0
        source_limit = SOURCE_LIMITS.get(self.source_type, MAX_ACCOUNTS)
        count_label = _("Sources") if self.source_type == "m3u" else _("Accounts")
        badge_label = _("Source") if self.source_type == "m3u" else _("Account")
        set_text_if_changed(self["count_badge"], "{} / {} {}".format(
                count, source_limit, badge_label.lower() if modern else localized_upper(badge_label)
            ))
        set_text_if_changed(self["source_badge"], "{} / {} {}".format(
                current_page, page_count, _("Page").lower() if modern else localized_upper(_("Page"))
            ))
        set_text_if_changed(self["summary"], "{}: {} / {}  |  {}: {} / {}".format(
                count_label, count, source_limit,
                _("Page"), current_page, page_count,
            ))
        loading = bool(getattr(self, "_sources_loading", False))
        source_error = getattr(self.load_result, "error", "") or ""
        if not count:
            clear_selection(self)
            empty_text = _("Please wait") if loading else _(
                "No source was found.\n\n"
                "Create one from the ADD SOURCE panel on the home screen."
            )
            set_text_if_changed(self["accounts"], empty_text)
            for offset in range(self.page_size):
                set_visible(self["account_row_art_{}".format(offset)], False)
                set_visible(self["account_focus_art_{}".format(offset)], False)
                set_text_if_changed(self["row_number_{}".format(offset)], "")
                set_text_if_changed(self["row_{}".format(offset)], "")
                _set_signal_label(
                    self,
                    "row_detail_{}".format(offset),
                    "",
                    HEALTH_SIGNAL_NEUTRAL,
                    fallback_chars=68,
                )
                _set_signal_label(
                    self, "row_status_{}".format(offset), "",
                    HEALTH_SIGNAL_NEUTRAL,
                )
                for signal in ("neutral", "green", "yellow", "red"):
                    set_visible(self["row_status_art_{}_{}".format(offset, signal)], False)
                for edge in ("top", "bottom", "left", "right"):
                    set_visible(self["focus_{}_{}".format(offset, edge)], False)
            set_text_if_changed(self["selected_account"], "{}: 0".format(count_label))
            _set_signal_label(
                self,
                "selected_status",
                localized_upper(_("Please wait") if loading else _("Add Source")),
                HEALTH_SIGNAL_NEUTRAL,
                fallback_chars=25,
            )
            _set_signal_label(
                self,
                "selected_expiry",
                "",
                HEALTH_SIGNAL_NEUTRAL,
                fallback_chars=30,
            )
            _set_signal_label(
                self,
                "selected_connection",
                "",
                HEALTH_SIGNAL_NEUTRAL,
                fallback_chars=30,
            )
            set_text_if_changed(self["detail_action"], localized_upper(_("Please wait") if loading else _("Add Source")))
            ellipsize_dynamic_text(
                self["message"],
                clean_dynamic_text(_(source_error))
                if source_error and not loading else empty_text.splitlines()[0],
                fallback_chars=90,
            )
            hide_scrollbar(self, "account_scroll")
            return
        page_start = int(self.selected_index / self.page_size) * self.page_size
        page_accounts = self.accounts[page_start : page_start + self.page_size]
        lines = []
        for offset, account in enumerate(page_accounts):
            index = page_start + offset
            primary, secondary = _source_list_labels(account)
            result = self._health_results.get(_source_result_key(account))
            if result is not None:
                details = [_source_badge(account)]
                if _source_type(account) == "stalker":
                    masked_mac = _safe_source_endpoint(account)
                    if masked_mac:
                        details.append(masked_mac)
                details.extend((
                    _account_test_expiry_text(result),
                    _account_test_connection_text(result),
                ))
                secondary = "  |  ".join(details)
                status_text, row_signal = _account_test_status_text(result)
            else:
                row_signal = HEALTH_SIGNAL_NEUTRAL
                status_text = _("Ready to connect")
            marker = ">" if index == self.selected_index else " "
            row_number = "row_number_{}".format(offset)
            number = "{:02d}".format(index + 1)
            if modern:
                fit_account_text(self, row_number, number, 40)
            else:
                set_text_if_changed(self[row_number], number)
            set_visible(self["account_row_art_{}".format(offset)], True)
            if index == self.selected_index:
                set_visible(self["account_focus_art_{}".format(offset)], True)
            else:
                set_visible(self["account_focus_art_{}".format(offset)], False)
            if modern:
                rendered_primary = fit_account_text(self, "row_{}".format(offset), primary, 38)
            else:
                rendered_primary = ellipsize_dynamic_text(
                    self["row_{}".format(offset)],
                    primary,
                    fallback_chars=50,
                )
            if modern:
                secondary = secondary.replace('  |  ', ' · ').replace(' • ', ' · ')
            rendered_secondary = _set_signal_label(
                self,
                "row_detail_{}".format(offset),
                secondary,
                row_signal,
                fallback_chars=52,
            )
            _set_signal_label(
                self,
                "row_status_{}".format(offset),
                sentence_caption(status_text) if modern else localized_upper(status_text),
                row_signal,
                fallback_chars=29,
            )
            active_status = (
                row_signal
                if row_signal in ("green", "yellow", "red")
                else "neutral"
            )
            for signal in ("neutral", "green", "yellow", "red"):
                artwork = self["row_status_art_{}_{}".format(offset, signal)]
                if signal == active_status:
                    set_visible(artwork, True)
                else:
                    set_visible(artwork, False)
            # This legacy compatibility label is visually hidden, but it must
            # not receive unbounded provider values either.
            lines.append(
                "{} {:02d}. {}  |  {}".format(
                    marker,
                    index + 1,
                    rendered_primary,
                    rendered_secondary,
                )
            )
            for edge in ("top", "bottom", "left", "right"):
                focus = self["focus_{}_{}".format(offset, edge)]
                if index == self.selected_index:
                    set_visible(focus, True)
                else:
                    set_visible(focus, False)
        for offset in range(len(page_accounts), self.page_size):
            set_visible(self["account_row_art_{}".format(offset)], False)
            set_visible(self["account_focus_art_{}".format(offset)], False)
            set_text_if_changed(self["row_number_{}".format(offset)], "")
            set_text_if_changed(self["row_{}".format(offset)], "")
            _set_signal_label(
                self,
                "row_detail_{}".format(offset),
                "",
                HEALTH_SIGNAL_NEUTRAL,
                fallback_chars=68,
            )
            _set_signal_label(
                self, "row_status_{}".format(offset), "",
                HEALTH_SIGNAL_NEUTRAL,
            )
            for signal in ("neutral", "green", "yellow", "red"):
                set_visible(self["row_status_art_{}_{}".format(offset, signal)], False)
            for edge in ("top", "bottom", "left", "right"):
                set_visible(self["focus_{}_{}".format(offset, edge)], False)
        set_text_if_changed(self["accounts"], "\n\n".join(lines))
        selected = self.accounts[self.selected_index]
        selected_primary, selected_secondary = _source_list_labels(selected)
        ellipsize_dynamic_text(
            self["selected_account"],
            selected_primary,
            fallback_chars=22,
        )
        result = self._health_results.get(_source_result_key(selected))
        if result is None:
            _set_signal_label(
                self,
                "selected_status",
                "{}\n{}".format(
                    localized_upper(_("Ready to connect")),
                    _source_badge(selected),
                ),
                HEALTH_SIGNAL_NEUTRAL,
                fallback_chars=25,
            )
            if _source_type(selected) == "m3u":
                expiry_line = ""
                connection_line = ""
            else:
                expiry_line = _("Expiry: {}").format(_("Unknown"))
                connection_line = localized_connection_usage_line(_("Unknown"))
            _set_signal_label(
                self,
                "selected_expiry",
                expiry_line,
                HEALTH_SIGNAL_NEUTRAL,
                fallback_chars=30,
            )
            _set_signal_label(
                self,
                "selected_connection",
                connection_line,
                HEALTH_SIGNAL_NEUTRAL,
                fallback_chars=30,
            )
        else:
            status_text, result_signal = _account_test_status_text(result)
            _set_signal_label(
                self,
                "selected_status",
                "{}\n{}".format(
                    localized_upper(_("Status")),
                    sentence_caption(status_text) if modern else localized_upper(status_text),
                ),
                result_signal,
                fallback_chars=25,
            )
            expiry_text = _account_test_expiry_text(result)
            expiry_signal = account_expiry_signal(
                getattr(result, "expiry", ""),
                getattr(result, "account_status", ""),
            )
            _set_signal_label(
                self,
                "selected_expiry",
                _("Expiry: {}").format(expiry_text),
                expiry_signal,
                fallback_chars=30,
            )
            _set_signal_label(
                self,
                "selected_connection",
                localized_connection_usage_line(
                    _account_test_connection_text(result)
                ),
                result_signal,
                fallback_chars=30,
            )
        set_text_if_changed(self["detail_action"], "OK  •  {}".format(localized_upper(_("Connect"))))
        # The full-width rows already carry the source metadata. Reserve the
        # line below them for loading and action feedback.
        ellipsize_dynamic_text(
            self["message"],
            _(SOURCE_LIST_READ_ERROR) if source_error == SOURCE_LIST_READ_ERROR and not loading else "",
            fallback_chars=90,
        )
        width, height, px = _scale()
        update_scrollbar(
            self,
            "account_scroll",
            count,
            self.selected_index,
            self.page_size,
            (round(1322*width/1920.), round(184*height/1080.), max(2,round(5*width/1920.)), round(780*height/1080.)) if modern else (round(1867*width/1920.), round(208*height/1080.), max(2,round(5*width/1920.)), round(706*height/1080.)),
        )
        self._scroll_selected_source()

    def _scroll_selected_source(self):
        index = self.selected_index
        primary, _secondary = _source_list_labels(self.accounts[index])
        select_label(self, "row_{}".format(index % self.page_size), primary, key=index)

    def _select(self, index):
        if not self.accounts:
            return
        previous = self.selected_index
        self.selected_index = max(0, min(int(index), len(self.accounts) - 1))
        if (getattr(self, '_r97_kind', None) == 'accounts'
                and previous // self.page_size == self.selected_index // self.page_size):
            if previous != self.selected_index:
                from .accounts_design import refresh as refresh_accounts
                set_visible(self['account_focus_art_{}'.format(previous % self.page_size)], False)
                set_visible(self['account_focus_art_{}'.format(self.selected_index % self.page_size)], True)
                refresh_accounts(self, selection_only=True)
                self._scroll_selected_source()
            set_text_if_changed(self["message"], "")
            return
        self._refresh()

    def move_up(self):
        self._select(self.selected_index - 1)

    def move_down(self):
        self._select(self.selected_index + 1)

    def _move_page(self, delta):
        if not self.accounts:
            return
        current_start = int(self.selected_index / self.page_size) * self.page_size
        target_start = current_start + (int(delta) * self.page_size)
        last_start = int((len(self.accounts) - 1) / self.page_size) * self.page_size
        target_start = max(0, min(target_start, last_start))
        if target_start == current_start:
            return
        row = self.selected_index - current_start
        target_count = min(self.page_size, len(self.accounts) - target_start)
        self.selected_index = target_start + min(row, target_count - 1)
        self._refresh()

    def previous_page(self):
        self._move_page(-1)

    def next_page(self):
        self._move_page(1)

    def add_new(self):
        screen = {
            "xtream": GTAddAccountScreen,
            "m3u": GTAddM3USourceScreen,
            "stalker": GTAddStalkerSourceScreen,
        }.get(self.source_type)
        if screen is None:
            set_text_if_changed(self["message"], _("Choose a source type first."))
            return
        if hasattr(self.session, "openWithCallback"):
            self.session.openWithCallback(
                lambda *unused: self.reload_accounts(),
                screen,
            )
        else:
            self.session.open(screen)

    def delete_selected(self):
        if self._delete_job is not None:
            self._poll_delete_result()
            return
        if not self.accounts:
            set_text_if_changed(self["message"], _("No source is selected for deletion."))
            return
        self._pending_delete = self.accounts[self.selected_index]
        if not hasattr(self.session, "openWithCallback"):
            set_text_if_changed(self["message"], _("Could not open the deletion confirmation."))
            self._pending_delete = None
            return
        self.session.openWithCallback(
            self._delete_confirmed,
            MessageBox,
            _("Delete {}?").format(
                    self._pending_delete.display_name
                ),
            type=MessageBox.TYPE_YESNO,
            default=False,
        )

    def _delete_confirmed(self, confirmed):
        if getattr(self, "_account_screen_closed", True):
            return
        account = self._pending_delete
        self._pending_delete = None
        if not confirmed or account is None:
            set_text_if_changed(self["message"], _("Source deletion cancelled."))
            return
        if self._delete_closed or self._delete_job is not None:
            set_text_if_changed(self["message"], _("Please wait"))
            return
        try:
            job = _UIJobToken(UI_SOURCE_DELETE_TIMEOUT_SECONDS)
            with self._delete_state_lock:
                self._delete_job = job
                self._delete_account = account
                self._delete_result = None
                self._delete_result_ready = False
            if start_timer(self._delete_timer, 100):
                set_text_if_changed(self["message"], _("Please wait"))
                threading.Thread(
                    target=self._run_delete,
                    args=(account, job, self.account_deleter,
                          self._account_deleter_supports_limits, self.__dict__,
                          self._delete_state_lock),
                    daemon=True,
                ).start()
                return
        except (OSError, RuntimeError, MemoryError) as error:
            log_event("sources", "delete-worker-start-failed", error)
        self._clear_delete_job()
        self._show_delete_error()

    @staticmethod
    def _run_delete(account, job, account_deleter, supports_limits, state, state_lock):
        try:
            job.check()
            if supports_limits:
                removed = account_deleter(
                    account,
                    cancel_event=job.cancel_event,
                    deadline=job.deadline,
                )
            else:
                removed = account_deleter(account)
            result = (True, removed, "")
        except Exception as error:
            result = (False, 0, str(error))
        with state_lock:
            if state.get("_delete_closed", True) or state.get("_delete_job") is not job:
                return
            state["_delete_result"] = result
            state["_delete_result_ready"] = True

    def _poll_delete_result(self):
        if getattr(self, "_delete_closed", True):
            return
        with self._delete_state_lock:
            job = self._delete_job
            ready = self._delete_result_ready
            result = self._delete_result
            account = self._delete_account
        if job is None or self._delete_closed:
            return
        if not ready:
            if job.expired():
                job.cancel()
                # The deleter receives this job's cancellation event and
                # deadline.  Keep polling for its authoritative result: an
                # atomic account-file replace may have committed just before
                # the deadline, and reporting failure here would disagree
                # with the data already stored on disk.
            if not start_timer(self._delete_timer, 250):
                # Retain the pending result. A later key press can collect the
                # outcome without launching a second deletion while it runs.
                job.cancel()
                set_text_if_changed(self["message"], _("Please wait"))
            return

        with self._delete_state_lock:
            if self._delete_job is not job:
                return
            self._delete_job = None
            self._delete_account = None
            self._delete_result = None
            self._delete_result_ready = False
        succeeded, removed, detail = result
        if not succeeded:
            self._show_delete_error(detail)
            return
        if str(
            getattr(account, "source_type", "xtream") or "xtream"
        ).lower() == "m3u":
            # Source deletion runs on a worker, but Enigma2 timers are GUI
            # thread owned.  Reload the XMLTV scheduler only after the worker's
            # authoritative result reaches this polling callback.
            try:
                from .m3u_epg_scheduler import notify_settings_changed

                notify_settings_changed()
            except Exception:
                pass
        self.reload_accounts()
        ellipsize_dynamic_text(
            self["message"],
            _("{} was deleted ({} records).").format(
                clean_dynamic_text(account.display_name),
                removed,
            ),
            fallback_chars=32,
        )

    def _show_delete_error(self, detail=""):
        ellipsize_dynamic_text(
            self["message"],
            _("Could not delete the source: {}").format(
                clean_dynamic_text(_localized_runtime_text(detail)) if detail else _("Error")
            ),
            fallback_chars=32,
        )

    def _clear_delete_job(self):
        with self._delete_state_lock:
            job = self._delete_job
            self._delete_job = None
            self._delete_account = None
            self._delete_result = None
            self._delete_result_ready = False
        _cancel_ui_job(job)
        stop_timer(self._delete_timer)

    def _stop_delete_job(self):
        if getattr(self, "_delete_closed", True):
            return
        self._delete_closed = True
        self._clear_delete_job()
        self._delete_timer_connection = None
        self._delete_timer = None

    def open_selected(self):
        """Compatibility alias: OK now follows the direct-connect path."""
        return self.connect_selected()

    def _selected_action_account(self):
        if (
            self._account_screen_closed
            or self._automatic_test_open
            or self._automatic_test_armed
        ):
            return None
        if not self.accounts or not 0 <= self.selected_index < len(self.accounts):
            return None
        if self._delete_job is not None:
            set_text_if_changed(self["message"], _("Please wait"))
            return None
        if self._direct_connector is not None and self._direct_connector.active:
            set_text_if_changed(self["message"], _("A source connection is already in progress."))
            return None
        account = self.accounts[self.selected_index]
        return account if _source_type(account) in SOURCE_TYPES else None

    def _m3u_action_account(self):
        if self.source_type != "m3u":
            return None
        account = self._selected_action_account()
        if account is None:
            return None
        return account if _source_type(account) == "m3u" else None

    def test_selected(self):
        account = self._selected_action_account()
        if account is not None:
            fingerprint = account_test_fingerprint(account)
            try:
                self.session.open(
                    GTServerHealthScreen,
                    account,
                    checker=self.account_checker,
                    on_result=lambda result: self._manual_test_result(account, result, fingerprint),
                )
            except Exception as error:
                _restore_parent_after_open_failure(self, GTServerHealthScreen)
                log_event("health", "test-dialog-open-failed", error)
                self._show_account_test_error(error)

    def _manual_test_result(self, account, result, fingerprint=None):
        if getattr(self, "_account_screen_closed", True):
            return
        key = _source_result_key(account)
        if fingerprint is None:
            fingerprint = account_test_fingerprint(account)
        if not any(_source_result_key(current) == key
                   and account_test_fingerprint(current) == fingerprint
                   for current in self.accounts):
            return
        self._health_results[key] = _sanitized_account_preview(result, _source_type(account))
        if self.source_type in ("xtream", "stalker"):
            # Returning from a manual check must not immediately open another
            # automatic check for the same account in this screen instance.
            self._automatic_test_attempted.add(fingerprint or key)
        self._refresh()

    def open_m3u_epg_settings(self):
        account = self._m3u_action_account()
        if account is None:
            return
        try:
            from .m3u_epg_ui import GTM3UXMLTVSettingsScreen
        except Exception:
            set_text_if_changed(self["message"], _("XMLTV EPG settings could not be opened."))
            return
        self.session.open(GTM3UXMLTVSettingsScreen, account)

    def connect_selected(self):
        if getattr(self, "_account_screen_closed", True):
            return
        if not self.accounts:
            set_text_if_changed(self["message"], _("Please wait") if getattr(self, "_sources_loading", False)
                else _("No source is available to connect."))
            return
        if self._direct_connector is not None and self._direct_connector.active:
            set_text_if_changed(self["message"], _("A source connection is already in progress."))
            return
        account = self.accounts[self.selected_index]
        self._start_connection(account)

    def _start_connection(self, account):
        self._stop_direct_connection()
        self._direct_connector = _DirectAccountConnection(
            self.session,
            account,
            checker=self.account_checker,
            on_started=self._connection_started,
            on_success=self._connection_succeeded,
            on_failure=self._connection_failed,
            on_return=self._connection_returned,
        )
        self._direct_connector.start()

    def _connection_returned(self, *args):
        if getattr(self, "_account_screen_closed", True) is not False:
            return
        if args and args[0] is MANAGE_SOURCES_REQUESTED:
            self._close_accounts()
            return
        if args and args[0] == PLAYLIST_FILES_CONNECTED:
            self._close_accounts(PLAYLIST_FILES_CONNECTED)
            return
        self._refresh()

    def _connection_started(self, account):
        if getattr(self, "_account_screen_closed", True):
            return
        _set_signal_label(
            self,
            "selected_status",
            _("CONNECTING..."),
            HEALTH_SIGNAL_NEUTRAL,
            fallback_chars=25,
        )
        ellipsize_dynamic_text(
            self["detail_action"],
            "{}  •  {}".format(
                _source_badge(account),
                localized_upper(_("Please wait")),
            ),
            fallback_chars=29,
        )
        ellipsize_dynamic_text(
            self["message"],
            _("Connecting to {}, please wait.").format(
                account.display_name
            ),
            fallback_chars=30,
        )

    def _connection_succeeded(self, account, result):
        del result
        if getattr(self, "_account_screen_closed", True):
            return
        _set_signal_label(
            self,
            "selected_status",
            _("CONNECTED"),
            HEALTH_SIGNAL_GREEN,
            fallback_chars=25,
        )
        set_text_if_changed(self["detail_action"], _("OPENING MAIN PANEL"))
        ellipsize_dynamic_text(
            self["message"],
            _("Connected to {}.").format(account.display_name),
            fallback_chars=30,
        )

    def _connection_failed(self, account, result):
        if getattr(self, "_account_screen_closed", True):
            return
        _set_signal_label(
            self,
            "selected_status",
            _localized_runtime_text(result.status),
            health_signal(
                getattr(result, "status", ""),
                getattr(result, "account_status", ""),
            ),
            fallback_chars=25,
        )
        set_text_if_changed(self["detail_action"], "OK  •  {}".format(localized_upper(_("Retry"))))
        ellipsize_dynamic_text(
            self["message"],
            _("Could not connect to {}: {}").format(
                account.display_name,
                _localized_runtime_text(
                    getattr(result, "dns_warning", "") or result.detail or result.status
                ),
            ),
            fallback_chars=30,
        )

    def _stop_direct_connection(self):
        if self._direct_connector is not None:
            self._direct_connector.stop()


def _open_mhub_sources(screen, *, return_via_welcome=False):
    from .mhub_ui import open_mhub_sources

    session = screen.session

    def return_to_manage_sources():
        if getattr(session, "current_dialog", screen) is screen:
            screen.close(MANAGE_SOURCES_REQUESTED)

    open_mhub_sources(session, on_manage_sources=return_to_manage_sources if return_via_welcome else None)


class GTManageSourcesScreen(SourcePresentation, Screen):
    """Local-only source type chooser used by Manage Sources."""

    def __init__(self, session):
        self.skin = decorate_remote_footer(
            prepared_skin(_manage_sources_skin),
            MANAGE_SOURCES_FOOTER_ITEMS,
            transparent_panel=True,
            show_dividers=False,
            show_web_hint=False,
        )
        Screen.__init__(self, session)
        self.selected_index = 0
        self.results = [PlaylistLoadResult(), PlaylistLoadResult(), PlaylistLoadResult()]
        self["panel"] = Label("")
        self["manage_panel_art"] = Pixmap()
        for index in range(3):
            self["manage_card_art_{}".format(index)] = Pixmap()
        self["manage_info_art"] = Pixmap()
        self["manage_footer_art"] = Pixmap()
        self["header"] = Label(localized_upper(_("Manage Sources")))
        self["step"] = Label("")
        self["instruction"] = Label(
            _("Choose the source type you want to manage.")
        )
        for index in range(3):
            self["card_{}".format(index)] = Label("")
            self["count_{}".format(index)] = Label("")
        self["icon_0"] = Label("XC")
        self["icon_1"] = Label("M3U")
        self["icon_2"] = Label("MAC")
        self["title_0"] = Label(localized_upper(_("Xtream Codes Accounts")))
        self["title_1"] = Label(localized_upper(_("M3U Sources")))
        self["title_2"] = Label(localized_upper(_("Stalker / MAC Portal Accounts")))
        self["description_0"] = Label(_("Server URL, username and password"))
        self["description_1"] = Label(_("Local file, NAS or web link"))
        self["description_2"] = Label("{} URL + MAC".format(_("Portal")))
        self["capabilities_0"] = Label(
            "{} | {} | {}".format(
                localized_upper(_("Live TV")),
                localized_upper(_("Movies")),
                localized_upper(_("Series")),
            )
        )
        self["capabilities_1"] = Label(localized_upper(_("Live TV")))
        self["capabilities_2"] = Label(
            "{} | {} | {}".format(
                localized_upper(_("Live TV")),
                localized_upper(_("Movies")),
                localized_upper(_("Series")),
            )
        )
        # This component belongs to the shared geometry; the manage screen
        # uses the dedicated count badges instead.
        self["badge_1"] = Label("")
        self["info_panel"] = Label("")
        self["info_icon"] = Label("i")
        self["message"] = Label("")
        self["footer"] = Label("")
        install_remote_footer(self, MANAGE_SOURCES_FOOTER_ITEMS)
        self._setup_source_presentation(_scale(), MANAGE_SOURCES_FOOTER_ITEMS, manage=True)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "WizardActions", "ColorActions"],
            {
                "ok": self.open_selected,
                "green": lambda: _open_mhub_sources(self),
                "cancel": self.close,
                "back": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.move_up,
                "right": self.move_down,
                "leftRepeated": self.move_up,
                "rightRepeated": self.move_down,
            },
            -1,
        )
        self.reload_counts()
        self.setTitle(_("Manage Sources"))

    def reload_counts(self, *unused):
        del unused
        # Each backend has its own guarded load so one malformed registry can
        # never hide the other two counters.
        results = []
        for source_type in SOURCE_TYPES:
            try:
                result = _load_local_source_type(source_type)
            except Exception as error:
                result = PlaylistLoadResult([], [], str(error))
            results.append(result)
        self.results = results
        self._refresh()

    def _refresh(self):
        for index, result in enumerate(self.results):
            unit = _("Source") if index == 1 else _("Account")
            source_type = SOURCE_TYPES[index]
            value = "{} / {} {}".format(len(result.accounts), SOURCE_LIMITS[source_type], localized_upper(unit))
            set_text_if_changed(self["count_{}".format(index)], sentence_caption(value))
        self._refresh_source_message()
        self._refresh_source_presentation()

    def _refresh_source_message(self):
        selected = self.results[self.selected_index]
        if selected.error:
            fit_dynamic_text(
                self["message"],
                _localized_runtime_text(selected.error),
                max_lines=3,
                fallback_chars=74,
            )
        else:
            set_text_if_changed(self["message"], _("Each source type is listed separately. Each section can contain up to 500 sources."))

    def _move_source(self, step):
        previous = self.selected_index
        self.selected_index = min(len(SOURCE_TYPES) - 1, max(0, previous + step))
        if previous == self.selected_index:
            return
        self._refresh_source_selection(previous)
        self._refresh_source_message()

    def move_up(self):
        self._move_source(-1)

    def move_down(self):
        self._move_source(1)

    def open_selected(self):
        source_type = SOURCE_TYPES[self.selected_index]
        try:
            if hasattr(self.session, "openWithCallback"):
                self.session.openWithCallback(
                    self._accounts_closed,
                    GTAccountsScreen,
                    source_type=source_type,
                )
            else:
                self.session.open(GTAccountsScreen, source_type=source_type)
        except Exception as error:
            _restore_parent_after_open_failure(self, GTAccountsScreen)
            log_event("sources", "account-list-open-failed", error)
            fit_dynamic_text(
                self["message"], _("Could not open the content list."),
                max_lines=3, fallback_chars=74,
            )

    def _accounts_closed(self, *args):
        if args and args[0] == PLAYLIST_FILES_CONNECTED:
            self.close(PLAYLIST_FILES_CONNECTED)
            return
        self.reload_counts()


class GTAddSourceTypeScreen(SourcePresentation, Screen):
    """Choose a source backend without changing the proven Xtream form."""

    SOURCE_TYPES = ("xtream", "m3u", "stalker")
    FOCUS_EDGES = ("top", "bottom", "left", "right")
    SOURCE_MESSAGES = (
        N_("Xtream Codes provides Live TV, Movies and Series."),
        N_(
            "M3U sources provide Live TV only. Categories, search and "
            "favorites are supported."
        ),
        N_(
            "The Stalker / MAC portal will be checked automatically when "
            "this screen opens."
        ),
    )

    def __init__(self, session):
        self.skin = decorate_remote_footer(
            prepared_skin(_add_source_type_skin),
            ADD_SOURCE_TYPE_FOOTER_ITEMS,
            transparent_panel=True,
            show_dividers=False,
            show_web_hint=False,
        )
        Screen.__init__(self, session)
        self.selected_index = 0
        self["panel"] = Label("")
        self["header"] = Label(localized_upper(_("Add Source")))
        self["step"] = Label("")
        self["instruction"] = Label(
            _("Choose the source type to add.")
        )
        for index in range(len(self.SOURCE_TYPES)):
            self["card_{}".format(index)] = Label("")
            for edge in self.FOCUS_EDGES:
                self["focus_{}_{}".format(index, edge)] = Label("")
        self["icon_0"] = Label("XC")
        self["icon_1"] = Label("M3U")
        self["icon_2"] = Label("MAC")
        self["title_0"] = Label("XTREAM CODES")
        self["title_1"] = Label(
            "M3U {}".format(localized_upper(_("Live TV")))
        )
        self["title_2"] = Label("STALKER / MAC PORTAL")
        self["description_0"] = Label(
            _("Server URL, username and password")
        )
        self["description_1"] = Label(
            _("Local file, NAS or web link")
        )
        self["description_2"] = Label(
            "{} URL + MAC".format(_("Portal"))
        )
        self["capabilities_0"] = Label(
            "{} | {} | {}".format(
                localized_upper(_("Live TV")),
                localized_upper(_("Movies")),
                localized_upper(_("Series")),
            )
        )
        self["capabilities_1"] = Label(
            "{} | NAS | HTTP(S)".format(
                localized_upper(_("Local file"))
            )
        )
        self["capabilities_2"] = Label(
            "{} | {} | {}".format(
                localized_upper(_("Live TV")),
                localized_upper(_("Movies")),
                localized_upper(_("Series")),
            )
        )
        self["badge_1"] = Label(localized_upper(_("Live TV")))
        self["info_panel"] = Label("")
        self["info_icon"] = Label("i")
        self["message"] = Label("")
        self["footer"] = Label("")
        install_remote_footer(self, ADD_SOURCE_TYPE_FOOTER_ITEMS)
        self._setup_source_presentation(_scale(), ADD_SOURCE_TYPE_FOOTER_ITEMS, manage=False)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.open_selected,
                "green": lambda: _open_mhub_sources(self, return_via_welcome=True),
                "cancel": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.move_up,
                "right": self.move_down,
                "leftRepeated": self.move_up,
                "rightRepeated": self.move_down,
                "red": self.close,
            },
            -1,
        )
        self._refresh()
        self.setTitle(_("Add Source"))

    def _refresh(self):
        if not hasattr(self, "_r96_source_manage"):
            set_text_if_changed(self["step"], "{} / {} | {}".format(
                self.selected_index + 1,
                len(self.SOURCE_TYPES),
                localized_upper(_("Source type")),
            ))
        set_text_if_changed(self["message"], _(self.SOURCE_MESSAGES[self.selected_index]))
        for index in range(len(self.SOURCE_TYPES)):
            selected = index == self.selected_index
            for edge in self.FOCUS_EDGES:
                focus = self["focus_{}_{}".format(index, edge)]
                if selected:
                    set_visible(focus, True)
                else:
                    set_visible(focus, False)
        self._refresh_source_presentation()

    def move_up(self):
        self.selected_index = (
            self.selected_index - 1
        ) % len(self.SOURCE_TYPES)
        self._refresh()

    def move_down(self):
        self.selected_index = (
            self.selected_index + 1
        ) % len(self.SOURCE_TYPES)
        self._refresh()

    def open_selected(self):
        self.close(self.SOURCE_TYPES[self.selected_index])


class GTAddStalkerSourceScreen(Screen):
    """Remote-friendly form for one Stalker/MAC portal account."""

    FIELD_COUNT = 2
    FIELD_TITLES = (
        N_("Enter a valid portal URL"),
        N_("Enter a valid MAC address"),
    )

    def __init__(self, session, portal_saver=None):
        self.skin = decorate_remote_footer(
            prepared_skin(_add_stalker_source_skin),
            ADD_STALKER_SOURCE_FOOTER_ITEMS,
        )
        Screen.__init__(self, session)
        attach_background(self, "app_bg", APP_BACKGROUND)
        self.portal_saver = portal_saver
        self.selected_field = 0
        self._editing_field = 0
        self._field_values = ["http://", "00:1A:79:"]
        self["top_accent"] = Label("")
        self["panel"] = Label("")
        self["header"] = Label(
            "{}  •  STALKER / MAC".format(localized_upper(_("Add Source")))
        )
        self["step"] = Label(
            "2 / 2 | {}".format(localized_upper(_("Source details")))
        )
        self["instruction"] = Label(
            "OK  •  {}     |     {}  •  {}".format(
                localized_upper(_("Portal URL / MAC")),
                localized_upper(_("GREEN")),
                localized_upper(_("Save"))
            )
        )
        self["portal_field"] = Label("")
        self["mac_field"] = Label("")
        for index in range(self.FIELD_COUNT):
            self["focus_{}".format(index)] = Label("")
        self["info_panel"] = Label("")
        self["info_icon"] = Label("i")
        self["message"] = Label(
            _(
                "The Stalker / MAC portal will be checked automatically "
                "when this screen opens."
            )
        )
        self["footer"] = Label("")
        install_remote_footer(self, ADD_STALKER_SOURCE_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.edit_selected,
                "cancel": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.move_up,
                "right": self.move_down,
                "leftRepeated": self.move_up,
                "rightRepeated": self.move_down,
                "green": self.save,
                "red": self.close,
            },
            -1,
        )
        self._refresh()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh)
        self.setTitle("{} • STALKER / MAC".format(_("Add Source")))

    def _refresh(self):
        portal_url = (
            clean_dynamic_text(self._field_values[0])
            if self._field_values[0]
            else "http://"
        )
        mac = (
            clean_dynamic_text(self._field_values[1])
            if self._field_values[1]
            else "00:1A:79:"
        )
        _ellipsize_inset_text(
            self["portal_field"],
            "  {:<16}{}".format(
                localized_upper(_("Portal URL")),
                portal_url,
            ),
            fallback_chars=54,
        )
        _ellipsize_inset_text(
            self["mac_field"],
            "  {:<16}{}".format(
                localized_upper(_("MAC address")),
                mac,
            ),
            fallback_chars=54,
        )
        for index in range(self.FIELD_COUNT):
            focus = self["focus_{}".format(index)]
            if index == self.selected_field:
                set_visible(focus, True)
            else:
                set_visible(focus, False)

    def move_up(self):
        self.selected_field = (
            self.selected_field - 1
        ) % self.FIELD_COUNT
        self._refresh()

    def move_down(self):
        self.selected_field = (
            self.selected_field + 1
        ) % self.FIELD_COUNT
        self._refresh()

    def edit_selected(self):
        try:
            from Screens.VirtualKeyBoard import VirtualKeyBoard
        except ImportError:
            set_text_if_changed(self["message"], _("The virtual keyboard is unavailable on this image."))
            return
        if not hasattr(self.session, "openWithCallback"):
            set_text_if_changed(self["message"], _("Could not open the virtual keyboard."))
            return
        self._editing_field = self.selected_field
        self.session.openWithCallback(
            self._value_entered,
            VirtualKeyBoard,
            title=_(self.FIELD_TITLES[self.selected_field]),
            text=self._field_values[self.selected_field],
        )

    def _value_entered(self, value):
        if value is None:
            set_text_if_changed(self["message"], _("Field entry cancelled."))
            return
        entered = str(value).strip()
        if self._editing_field == 1:
            entered = entered.upper().replace("-", ":")
        self._field_values[self._editing_field] = entered
        self.selected_field = (
            self._editing_field + 1
        ) % self.FIELD_COUNT
        set_text_if_changed(self["message"], _("Information received. Edit the next field or press GREEN to save."))
        self._refresh()

    def save(self):
        saver = self.portal_saver
        if saver is None:
            from .stalker import save_portal_account

            saver = save_portal_account
        try:
            saved = saver(
                self._field_values[0],
                self._field_values[1],
            )
        except (IOError, OSError, TypeError, ValueError) as error:
            fit_dynamic_text(
                self["message"],
                "STALKER / MAC  •  {}".format(
                    _localized_runtime_text(str(error))
                ),
                max_lines=4,
                fallback_chars=64,
            )
            return
        fit_dynamic_text(
            self["message"],
            "{}  •  {}".format(saved.display_name, _("Active")),
            max_lines=4,
            fallback_chars=64,
        )
        self.close(True)


def _path_within_m3u_roots(path, roots=LOCAL_M3U_ROOTS):
    """Return whether a real absolute path stays inside a runtime M3U root."""
    value = str(path or "").strip()
    if not value or not os.path.isabs(value) or "\x00" in value:
        return False
    absolute = os.path.abspath(value)
    real = os.path.realpath(absolute)
    if real != absolute:
        return False
    if isinstance(roots, (str, os.PathLike)):
        roots = (os.fspath(roots),)
    for root in roots:
        allowed_root = os.path.realpath(os.path.abspath(str(root)))
        try:
            if os.path.commonpath((real, allowed_root)) == allowed_root:
                return True
        except ValueError:
            continue
    return False


def _m3u_browser_directory(location, roots=LOCAL_M3U_ROOTS):
    """Choose a safe existing start directory for the native file list."""
    value = str(location or "").strip()
    if not value or not os.path.isabs(value):
        return None
    absolute = os.path.abspath(value)
    directory = absolute if os.path.isdir(absolute) else os.path.dirname(absolute)
    if not os.path.isdir(directory) or not _path_within_m3u_roots(directory, roots):
        return None
    return os.path.join(directory, "")


def _m3u_file_extension(path):
    return str(path or "").lower().endswith((".m3u", ".m3u8"))


def _m3u_file_list_selection(file_list):
    """Normalize old OpenPLi basenames and newer OpenATV absolute paths."""
    filename = file_list.getFilename()
    if not filename:
        return ""
    filename = str(filename)
    if os.path.isabs(filename):
        return os.path.normpath(filename)
    directory = str(file_list.getCurrentDirectory() or "")
    if not directory:
        return ""
    return os.path.normpath(os.path.join(directory, filename))


def _m3u_storage_locations(partitions=None, is_directory=None):
    """Return fixed shortcuts plus allowed mounts in stable display order."""
    is_directory = is_directory or os.path.isdir
    locations = []
    seen = set()

    def add_location(label, path):
        path = os.path.normpath(str(path or ""))
        if (
            path in seen
            or not is_directory(path)
            or not _path_within_m3u_roots(path)
        ):
            return
        seen.add(path)
        locations.append(("{}  •  {}".format(label, path), path))

    for label, path in M3U_BROWSER_LOCATIONS:
        add_location(label, path)

    if partitions is None:
        try:
            from Components.Harddisk import harddiskmanager

            partitions = harddiskmanager.getMountedPartitions()
        except (AttributeError, ImportError, OSError, RuntimeError, TypeError):
            partitions = ()
    for partition in partitions or ():
        path = getattr(partition, "mountpoint", "")
        label = str(getattr(partition, "description", "") or _("Storage"))
        add_location(label, path)
    return locations


class GTM3UFileBrowserScreen(Screen):
    """Select one existing local playlist from device or mounted storage."""

    def __init__(self, session, current_path=""):
        self.skin = decorate_remote_footer(
            prepared_skin(_m3u_file_browser_skin),
            M3U_FILE_BROWSER_FOOTER_ITEMS,
        )
        Screen.__init__(self, session)
        attach_background(self, "app_bg", APP_BACKGROUND)
        self["header"] = Label(localized_upper(_("Local / NAS file")))
        self["instruction"] = Label(
            "{}  •  M3U / M3U8".format(
                _("Device, USB or mounted network storage")
            )
        )
        self["path_panel"] = Label("")
        self["path"] = Label("")
        self["message"] = Label("HDD  •  USB  •  NAS  •  /media  •  /mnt")
        start_directory = _m3u_browser_directory(current_path)
        self["filelist"] = FileList(
            start_directory,
            showDirectories=True,
            showFiles=True,
            showMountpoints=True,
            matchingPattern=M3U_FILE_PATTERN,
            useServiceRef=False,
            inhibitDirs=False,
            inhibitMounts=False,
            isTop=False,
            enableWrapAround=False,
        )
        self["footer"] = Label("")
        install_remote_footer(self, M3U_FILE_BROWSER_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.open_current,
                "cancel": self.cancel,
                "red": self.cancel,
                "green": self.select_current,
                "blue": self.show_storage,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.page_up,
                "right": self.page_down,
                "leftRepeated": self.page_up,
                "rightRepeated": self.page_down,
            },
            -1,
        )
        self._refresh_path()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh_path)
        self.setTitle(_("Local / NAS file"))

    def _refresh_path(self):
        current = self["filelist"].getCurrentDirectory()
        if current:
            ellipsize_dynamic_text(
                self["path"],
                current,
                fallback_chars=104,
            )
        else:
            self["path"].setText(_("Storage"))

    def _move(self, method):
        method()
        self._refresh_path()

    def move_up(self):
        self._move(self["filelist"].up)

    def move_down(self):
        self._move(self["filelist"].down)

    def page_up(self):
        self._move(self["filelist"].pageUp)

    def page_down(self):
        self._move(self["filelist"].pageDown)

    def open_current(self):
        if self["filelist"].canDescent():
            self["filelist"].descent()
            self._refresh_path()
            return
        self._select_file()

    def select_current(self):
        self.open_current()

    def show_storage(self):
        locations = _m3u_storage_locations()
        try:
            from Screens.ChoiceBox import ChoiceBox
        except ImportError:
            ChoiceBox = None
        if (
            ChoiceBox is None
            or not locations
            or not hasattr(self.session, "openWithCallback")
        ):
            self["filelist"].changeDir(None)
            self._refresh_path()
            return
        self.session.openWithCallback(
            self._storage_selected,
            ChoiceBox,
            title=_("Storage"),
            list=locations,
        )

    def _storage_selected(self, selection):
        if not selection or len(selection) < 2:
            return
        directory = _m3u_browser_directory(selection[1])
        if directory is None:
            self["message"].setText(_("M3U file path is invalid."))
            return
        self["filelist"].changeDir(directory)
        self._refresh_path()

    def _select_file(self):
        path = _m3u_file_list_selection(self["filelist"])
        if not _m3u_file_extension(path):
            self["message"].setText(_("M3U file path is invalid."))
            return
        try:
            path = validate_local_m3u_path(path)
        except ContentError as error:
            ellipsize_dynamic_text(
                self["message"],
                _localized_runtime_text(str(error)),
                fallback_chars=112,
            )
            return
        self.close(path)

    def cancel(self):
        self.close(None)


class GTPlaylistTypeScreen(Screen):
    """Choose which independent TXT playlist bank to manage."""

    SOURCE_TYPES = ("xtream", "stalker")
    FOCUS_EDGES = ("top", "bottom", "left", "right")

    def __init__(self, session):
        self.skin = decorate_remote_footer(
            prepared_skin(_playlist_type_skin),
            PLAYLIST_TYPE_FOOTER_ITEMS,
            transparent_panel=True,
            mask_legacy_frame=False,
            skin_fonts_scaled=True,
            show_web_hint=False,
            show_dividers=False,
        )
        Screen.__init__(self, session)
        self.selected_index = 0
        self["panel"] = Label("")
        self["header"] = Label(localized_upper(_("Select playlist")))
        self["step"] = Label("1 / 2  •  {}".format(_("Source type")))
        self["instruction"] = Label(
            _("Choose the source type you want to manage.")
        )
        for index in range(2):
            self["card_{}".format(index)] = Label("")
            for edge in self.FOCUS_EDGES:
                self["focus_{}_{}".format(index, edge)] = Label("")
        self["icon_0"] = Label("IPTV")
        self["icon_1"] = Label("MAC")
        self["title_0"] = Label("IPTV / XTREAM")
        self["title_1"] = Label("STALKER / MAC")
        self["description_0"] = Label(
            "TXT  •  {}".format(_("Server URL, username and password"))
        )
        self["description_1"] = Label(
            "TXT  •  {} URL + MAC".format(_("Portal"))
        )
        self["message"] = Label(
            "100 TXT  •  IPTV / XTREAM  •  STALKER / MAC"
        )
        self["footer"] = Label("")
        install_remote_footer(self, PLAYLIST_TYPE_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "WizardActions"],
            {
                "ok": self.open_selected,
                "cancel": self.close,
                "back": self.close,
                "up": self.previous,
                "down": self.next,
                "upRepeated": self.previous,
                "downRepeated": self.next,
                "left": self.previous,
                "right": self.next,
                "leftRepeated": self.previous,
                "rightRepeated": self.next,
            },
            -1,
        )
        setup_utility_pages(self, 'playlist', PLAYLIST_TYPE_FOOTER_ITEMS)
        self._refresh()
        self.setTitle(_("Select playlist"))

    @refresh_after
    def _refresh(self):
        set_text_if_changed(self['step'], '{} / 2  •  {}'.format(self.selected_index + 1, _('Source type')))
        for index in range(2):
            for edge in self.FOCUS_EDGES:
                widget = self["focus_{}_{}".format(index, edge)]
                if index == self.selected_index:
                    set_visible(widget, True)
                else:
                    set_visible(widget, False)

    def previous(self):
        self.selected_index = (self.selected_index - 1) % 2
        self._refresh()

    def next(self):
        self.selected_index = (self.selected_index + 1) % 2
        self._refresh()

    def open_selected(self):
        source_type = self.SOURCE_TYPES[self.selected_index]
        opener = getattr(self.session, "openWithCallback", None)
        if callable(opener):
            opener(
                self._manager_closed,
                GTPlaylistManagerScreen,
                source_type,
            )
        else:
            self.session.open(GTPlaylistManagerScreen, source_type)

    def _manager_closed(self, result=None):
        if result == PLAYLIST_FILES_CONNECTED:
            self.close(PLAYLIST_FILES_CONNECTED)
            return
        self._refresh()


class GTPlaylistManagerScreen(Screen):
    """Manage one 100-slot TXT bank, twelve visible entries per page."""

    page_size = PLAYLIST_FILE_PAGE_SIZE

    def __init__(self, session, source_type, registry=None):
        self.skin = decorate_remote_footer(
            prepared_skin(_playlist_manager_skin),
            PLAYLIST_MANAGER_FOOTER_ITEMS,
            skin_fonts_scaled=True, show_web_hint=False,
        )
        Screen.__init__(self, session)
        self.source_type = str(source_type or "").lower()
        if self.source_type not in ("xtream", "stalker"):
            self.source_type = "xtream"
        self.registry = registry or default_registry()
        self.selected_index = 0
        self._slots = [None] * MAX_PLAYLIST_FILES_PER_TYPE
        self._active_index = None
        self._rename_index = None
        self._delete_index = None
        self._delete_was_active = False

        self["top_accent"] = Label("")
        self["header"] = Label(localized_upper(_("Select playlist")))
        self["subtitle"] = Label(
            "IPTV / XTREAM"
            if self.source_type == "xtream"
            else "STALKER / MAC"
        )
        self["page"] = Label("")
        for index in range(self.page_size):
            self["row_bg_{}".format(index)] = Label("")
            self["row_focus_{}".format(index)] = Label("")
            self["row_marker_{}".format(index)] = Label("")
            self["row_number_{}".format(index)] = Label("")
            self["row_name_{}".format(index)] = Label("")
            self["row_path_{}".format(index)] = Label("")
            self["row_status_{}".format(index)] = Label("")
        self["message"] = Label("")
        self["footer"] = Label("")
        install_remote_footer(self, PLAYLIST_MANAGER_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.choose_file,
                "cancel": self.close,
                "back": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.previous_page,
                "right": self.next_page,
                "leftRepeated": self.previous_page,
                "rightRepeated": self.next_page,
                "green": self.connect_selected,
                "yellow": self.rename_selected,
                "red": self.delete_selected,
            },
            -1,
        )
        setup_broadcast(self, 'playlists', PLAYLIST_MANAGER_FOOTER_ITEMS)
        self._load()
        self.setTitle(_("Select playlist"))

    @property
    def page_count(self):
        return (
            MAX_PLAYLIST_FILES_PER_TYPE + self.page_size - 1
        ) // self.page_size

    @property
    def page_index(self):
        return self.selected_index // self.page_size

    def _message(self, value):
        fit_dynamic_text(
            self["message"],
            clean_dynamic_text(str(value or "")),
            max_lines=3,
            fallback_chars=120,
        )

    def _load(self):
        try:
            self._slots = self.registry.slots(self.source_type)
            self._active_index = self.registry.active_index(self.source_type)
        except (IOError, OSError, TypeError, ValueError):
            self._slots = [None] * MAX_PLAYLIST_FILES_PER_TYPE
            self._active_index = None
            self._message(_("Error"))
        self._refresh()

    def _set_row_visible(self, row, visible):
        for prefix in (
            "row_bg_",
            "row_focus_",
            "row_marker_",
            "row_number_",
            "row_name_",
            "row_path_",
            "row_status_",
        ):
            widget = self["{}{}".format(prefix, row)]
            if visible:
                set_visible(widget, True)
            else:
                set_visible(widget, False)

    @broadcast_refresh_after
    def _refresh(self):
        if getattr(self, '_broadcast_kind', None) == 'playlists':
            start = self.page_index * self.page_size
            for row in range(self.page_size):
                index = start + row
                status = _('Active') if index == self._active_index else ''
                set_text_if_changed(self['row_status_{}'.format(row)], status)
            return
        start = self.page_index * self.page_size
        end = min(start + self.page_size, MAX_PLAYLIST_FILES_PER_TYPE)
        set_text_if_changed(self["page"], "{} / {}  •  {}–{} / {}".format(
                self.page_index + 1,
                self.page_count,
                start + 1,
                end,
                MAX_PLAYLIST_FILES_PER_TYPE,
            ))
        for row in range(self.page_size):
            index = start + row
            visible = index < MAX_PLAYLIST_FILES_PER_TYPE
            self._set_row_visible(row, visible)
            if not visible:
                continue
            selected = index == self.selected_index
            path = self._slots[index]
            set_text_if_changed(self["row_number_{}".format(row)], str(index + 1))
            set_text_if_changed(self["row_name_{}".format(row)], os.path.basename(path) if path else "+ {}".format(_("Add playlist")))
            ellipsize_dynamic_text(
                self["row_path_{}".format(row)],
                os.path.dirname(path) if path else "TXT / txt",
                fallback_chars=38,
            )
            status = ""
            if self._active_index == index:
                status = _("Active")
                if path and not os.path.isfile(path):
                    status = "{}  •  {}".format(status, _("Error"))
            set_text_if_changed(self["row_status_{}".format(row)], status)
            for prefix in ("row_focus_", "row_marker_"):
                widget = self["{}{}".format(prefix, row)]
                if selected:
                    set_visible(widget, True)
                else:
                    set_visible(widget, False)

    def _move(self, step):
        self.selected_index = (
            self.selected_index + int(step)
        ) % MAX_PLAYLIST_FILES_PER_TYPE
        self._refresh()

    def move_up(self):
        self._move(-1)

    def move_down(self):
        self._move(1)

    def _change_page(self, step):
        offset = self.selected_index % self.page_size
        page = (self.page_index + int(step)) % self.page_count
        self.selected_index = min(
            (page * self.page_size) + offset,
            MAX_PLAYLIST_FILES_PER_TYPE - 1,
        )
        self._refresh()

    def previous_page(self):
        self._change_page(-1)

    def next_page(self):
        self._change_page(1)

    def choose_file(self):
        current = self._slots[self.selected_index] or ""
        opener = getattr(self.session, "openWithCallback", None)
        if not callable(opener) or FileList is None:
            self._message(_("Not available"))
            return
        opener(self._file_selected, GTTXTFileBrowserScreen, current)

    def _file_selected(self, path=None):
        if not path:
            return
        try:
            self.registry.set_slot(
                self.source_type,
                self.selected_index,
                path,
            )
        except (IOError, OSError, TypeError, ValueError):
            self._message(_("Invalid"))
            return
        self._message(
            "{}  •  {}".format(os.path.basename(path), _("Ready to connect"))
        )
        self._load()

    def connect_selected(self):
        path = self._slots[self.selected_index]
        if not path:
            self._message(_("No source is available to connect."))
            return
        if not os.path.isfile(path) or os.path.islink(path):
            # In particular, never let the legacy Stalker helper recreate a
            # disconnected USB/NAS selection at the stored mount path.
            self._message(_("Not available"))
            return
        try:
            if self.source_type == "xtream":
                result = load_accounts([path])
            else:
                result = load_portal_accounts(path)
            if not result.accounts:
                self._message(
                    _localized_runtime_text(
                        result.error,
                        N_("No valid IPTV source was found"),
                    )
                )
                return
            self.registry.activate(self.source_type, self.selected_index)
        except (IOError, OSError, TypeError, ValueError):
            self._message(_("Error"))
            return
        if self.source_type == "stalker":
            try:
                from .stalker import purge_all_portal_sessions

                purge_all_portal_sessions()
            except Exception:
                pass
        else:
            self._notify_xtream_file_changed()
        self.close(PLAYLIST_FILES_CONNECTED)

    @staticmethod
    def _notify_xtream_file_changed():
        try:
            from .dvb_epg_scheduler import notify_settings_changed

            notify_settings_changed()
        except Exception:
            pass

    def rename_selected(self):
        path = self._slots[self.selected_index]
        if not path:
            self._message(_("Not available"))
            return
        try:
            from Screens.VirtualKeyBoard import VirtualKeyBoard
        except ImportError:
            self._message(_("The virtual keyboard is unavailable on this image."))
            return
        opener = getattr(self.session, "openWithCallback", None)
        if not callable(opener):
            self._message(_("Could not open the virtual keyboard."))
            return
        self._rename_index = self.selected_index
        opener(
            self._rename_entered,
            VirtualKeyBoard,
            title=_("Rename"),
            text=os.path.splitext(os.path.basename(path))[0],
        )

    def _rename_entered(self, value=None):
        index = self._rename_index
        self._rename_index = None
        if value is None or index is None:
            return
        try:
            path = self.registry.rename_slot(
                self.source_type,
                index,
                value,
            )
        except (IOError, OSError, TypeError, ValueError):
            self._message(_("Error"))
            return
        self._message(
            "{}  •  {}".format(os.path.basename(path), _("Ready to connect"))
        )
        self._load()

    def delete_selected(self):
        path = self._slots[self.selected_index]
        if not path:
            self._message(_("Not available"))
            return
        opener = getattr(self.session, "openWithCallback", None)
        if not callable(opener):
            self._message(_("The confirmation screen is unavailable on this image."))
            return
        self._delete_index = self.selected_index
        self._delete_was_active = self._active_index == self.selected_index
        opener(
            self._delete_confirmed,
            MessageBox,
            _("Delete {}?").format(path),
            type=MessageBox.TYPE_YESNO,
            default=False,
        )

    def _delete_confirmed(self, answer=False):
        index = self._delete_index
        was_active = self._delete_was_active
        self._delete_index = None
        self._delete_was_active = False
        if not answer or index is None:
            return
        try:
            path = self.registry.delete_slot_file(self.source_type, index)
        except (IOError, OSError, TypeError, ValueError):
            self._message(
                _("Could not delete the source: {}").format(_("Error"))
            )
            return
        if was_active and self.source_type == "stalker":
            try:
                from .stalker import purge_all_portal_sessions

                purge_all_portal_sessions()
            except Exception:
                pass
        elif was_active:
            self._notify_xtream_file_changed()
        self._load()
        self._message("{}  •  {}".format(os.path.basename(path), _("Delete")))


def _txt_browser_directory(location):
    value = str(location or "").strip()
    if value and os.path.isabs(value):
        absolute = os.path.abspath(value)
        directory = absolute if os.path.isdir(absolute) else os.path.dirname(absolute)
        if os.path.isdir(directory):
            return os.path.join(directory, "")
    return os.path.join(os.path.sep, "")


def _txt_file_extension(path):
    return str(path or "").lower().endswith(".txt")


def _txt_storage_locations(partitions=None, is_directory=None):
    is_directory = is_directory or os.path.isdir
    candidates = (
        ("ROOT", "/"),
        ("ENIGMA2", "/etc/enigma2"),
    ) + M3U_BROWSER_LOCATIONS
    locations = []
    seen = set()

    def add_location(label, path):
        path = os.path.normpath(str(path or ""))
        if path in seen or not os.path.isabs(path) or not is_directory(path):
            return
        seen.add(path)
        locations.append(("{}  •  {}".format(label, path), path))

    for label, path in candidates:
        add_location(label, path)
    if partitions is None:
        try:
            from Components.Harddisk import harddiskmanager

            partitions = harddiskmanager.getMountedPartitions()
        except (AttributeError, ImportError, OSError, RuntimeError, TypeError):
            partitions = ()
    for partition in partitions or ():
        add_location(
            str(getattr(partition, "description", "") or _("Storage")),
            getattr(partition, "mountpoint", ""),
        )
    return locations


class GTTXTFileBrowserScreen(Screen):
    """Browse the full receiver filesystem and select one existing TXT file."""

    def __init__(self, session, current_path=""):
        self.skin = decorate_remote_footer(
            prepared_skin(_txt_file_browser_skin),
            TXT_FILE_BROWSER_FOOTER_ITEMS,
        )
        Screen.__init__(self, session)
        self["header"] = Label(localized_upper(_("Select playlist")))
        self["instruction"] = Label(
            "{}  •  TXT / txt".format(
                _("Device, USB or mounted network storage")
            )
        )
        self["path_panel"] = Label("")
        self["path"] = Label("")
        self["message"] = Label("/  •  HDD  •  USB  •  NAS  •  /media  •  /mnt")
        self["filelist"] = FileList(
            _txt_browser_directory(current_path),
            showDirectories=True,
            showFiles=True,
            showMountpoints=True,
            matchingPattern=TXT_FILE_PATTERN,
            useServiceRef=False,
            inhibitDirs=False,
            inhibitMounts=False,
            isTop=False,
            enableWrapAround=False,
        )
        self["footer"] = Label("")
        install_remote_footer(self, TXT_FILE_BROWSER_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.open_current,
                "cancel": self.cancel,
                "red": self.cancel,
                "green": self.select_current,
                "blue": self.show_storage,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.page_up,
                "right": self.page_down,
                "leftRepeated": self.page_up,
                "rightRepeated": self.page_down,
            },
            -1,
        )
        self._refresh_path()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh_path)
        self.setTitle(_("Select playlist"))

        setup_search_file(self, 'files', TXT_FILE_BROWSER_FOOTER_ITEMS)

    @search_file_refresh_after
    def _refresh_path(self):
        current = self["filelist"].getCurrentDirectory()
        if current:
            ellipsize_dynamic_text(self["path"], current, fallback_chars=104)
        else:
            set_text_if_changed(self["path"], _("Storage"))

    def _move(self, method):
        method()
        self._refresh_path()

    def move_up(self):
        self._move(self["filelist"].up)

    def move_down(self):
        self._move(self["filelist"].down)

    def page_up(self):
        self._move(self["filelist"].pageUp)

    def page_down(self):
        self._move(self["filelist"].pageDown)

    def open_current(self):
        if self["filelist"].canDescent():
            self["filelist"].descent()
            self._refresh_path()
            return
        self._select_file()

    def select_current(self):
        self.open_current()

    def show_storage(self):
        locations = _txt_storage_locations()
        try:
            from Screens.ChoiceBox import ChoiceBox
        except ImportError:
            ChoiceBox = None
        if ChoiceBox is None or not hasattr(self.session, "openWithCallback"):
            self["filelist"].changeDir(os.path.join(os.path.sep, ""))
            self._refresh_path()
            return
        self.session.openWithCallback(
            self._storage_selected,
            ChoiceBox,
            title=_("Storage"),
            list=locations,
        )

    def _storage_selected(self, selection):
        if not selection or len(selection) < 2:
            return
        directory = _txt_browser_directory(selection[1])
        self["filelist"].changeDir(directory)
        self._refresh_path()

    def _select_file(self):
        path = _m3u_file_list_selection(self["filelist"])
        if not _txt_file_extension(path):
            set_text_if_changed(self["message"], _("Invalid"))
            return
        try:
            details = os.lstat(path)
        except OSError:
            set_text_if_changed(self["message"], _("Invalid"))
            return
        if not os.path.isfile(path) or os.path.islink(path):
            del details
            set_text_if_changed(self["message"], _("Invalid"))
            return
        self.close(os.path.abspath(path))

    def cancel(self):
        self.close(None)


class GTAddM3USourceScreen(Screen):
    """Remote-friendly form for one standard M3U Live TV source."""

    SOURCE_KINDS = ("local", "remote")
    SELECTION_EDGES = ("top", "bottom", "left", "right")
    FIELD_COUNT = 3
    FIELD_TITLES = (
        N_("Enter a name for the M3U source"),
        "",
        N_("Enter the M3U file path or HTTP(S) URL"),
    )

    def __init__(self, session, source_saver=None):
        self.skin = decorate_remote_footer(
            prepared_skin(_add_m3u_source_skin),
            ADD_M3U_SOURCE_FOOTER_ITEMS,
        )
        Screen.__init__(self, session)
        self.source_saver = source_saver
        self.selected_field = 0
        self._editing_field = 0
        self._field_values = [
            "",
            "local",
            DEFAULT_LOCAL_M3U_PATH,
        ]
        self["panel"] = Label("")
        self["header"] = Label(localized_upper(_("Add M3U Source")))
        self["step"] = Label(
            "2 / 2 | {}".format(localized_upper(_("Source details")))
        )
        self["instruction"] = Label(
            _("Give the source a name and choose its location.")
        )
        self["name_panel"] = Label("")
        self["name_caption"] = Label(localized_upper(_("Source name")))
        self["name_value"] = Label("")
        self["focus_0"] = Label("")
        for index in range(2):
            self["kind_card_{}".format(index)] = Label("")
            for edge in self.SELECTION_EDGES:
                self["selected_{}_{}".format(index, edge)] = Label("")
            self["kind_focus_{}".format(index)] = Label("")
        self["kind_icon_0"] = Label("NAS")
        self["kind_icon_1"] = Label("URL")
        self["kind_title_0"] = Label(localized_upper(_("Local / NAS")))
        self["kind_title_1"] = Label(localized_upper(_("Web URL")))
        self["kind_description_0"] = Label(
            _("Device, USB or mounted network storage")
        )
        self["kind_description_1"] = Label(
            _("Direct HTTP(S) M3U link")
        )
        self["kind_meta_0"] = Label("HDD  |  USB  |  NAS  |  /mnt")
        self["kind_meta_1"] = Label("HTTP  |  HTTPS")
        self["location_panel"] = Label("")
        self["location_caption"] = Label("")
        self["location_value"] = Label("")
        self["location_action"] = Label("")
        self["focus_2"] = Label("")
        self["info_panel"] = Label("")
        self["info_icon"] = Label("i")
        self["message"] = Label("")
        self["footer"] = Label("")
        install_remote_footer(self, ADD_M3U_SOURCE_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.edit_selected,
                "cancel": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.previous_kind,
                "right": self.next_kind,
                "green": self.save,
                "red": self.close,
            },
            -1,
        )
        self._refresh(self._kind_help())
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh)
        self.setTitle(_("Add M3U Source"))

        setup_aux(self, 'source', ADD_M3U_SOURCE_FOOTER_ITEMS)

    def _kind_help(self):
        if self._field_values[1] == "local":
            return "HDD / USB / NAS  •  /media  •  /mnt"
        return _("M3U URL must start with http:// or https://.")

    @aux_refresh_after
    def _refresh(self, message=None):
        name = self._field_values[0]
        kind = self._field_values[1]
        local_kind = kind == "local"
        selected_kind = 0 if local_kind else 1
        location = self._field_values[2] or (
            DEFAULT_LOCAL_M3U_PATH if local_kind else "https://"
        )
        if name:
            ellipsize_dynamic_text(
                self["name_value"],
                name,
                fallback_chars=50,
            )
        else:
            set_text_if_changed(self["name_value"], _("Enter a source name"))
        set_text_if_changed(self["location_caption"], localized_upper(_("File path") if local_kind else _("Web URL")))
        ellipsize_dynamic_text(
            self["location_value"],
            location,
            fallback_chars=44,
        )
        set_text_if_changed(self["location_action"], "OK  {}".format(
                localized_upper(_("Select") if local_kind else _("Edit"))
            ))
        if message is not None:
            set_text_if_changed(self["message"], message)

        for index in range(2):
            selected = index == selected_kind
            for edge in self.SELECTION_EDGES:
                marker = self["selected_{}_{}".format(index, edge)]
                if selected:
                    set_visible(marker, True)
                else:
                    set_visible(marker, False)
            kind_focus = self["kind_focus_{}".format(index)]
            if self.selected_field == 1 and selected:
                set_visible(kind_focus, True)
            else:
                set_visible(kind_focus, False)

        for index in (0, 2):
            focus = self["focus_{}".format(index)]
            if index == self.selected_field:
                set_visible(focus, True)
            else:
                set_visible(focus, False)

    def move_up(self):
        self.selected_field = (self.selected_field - 1) % self.FIELD_COUNT
        self._refresh()

    def move_down(self):
        self.selected_field = (self.selected_field + 1) % self.FIELD_COUNT
        self._refresh()

    def _change_kind(self, step):
        if self.selected_field != 1:
            return
        current = self._field_values[1]
        try:
            index = self.SOURCE_KINDS.index(current)
        except ValueError:
            index = 0
        new_kind = self.SOURCE_KINDS[(index + step) % len(self.SOURCE_KINDS)]
        old_default = (
            DEFAULT_LOCAL_M3U_PATH if current == "local" else "https://"
        )
        if not self._field_values[2] or self._field_values[2] == old_default:
            self._field_values[2] = (
                DEFAULT_LOCAL_M3U_PATH if new_kind == "local" else "https://"
            )
        self._field_values[1] = new_kind
        self._refresh(self._kind_help())

    def previous_kind(self):
        self._change_kind(-1)

    def next_kind(self):
        self._change_kind(1)

    def edit_selected(self):
        if self.selected_field == 1:
            self.next_kind()
            return
        if (
            self.selected_field == 2
            and self._field_values[1] == "local"
            and FileList is not None
        ):
            if not hasattr(self.session, "openWithCallback"):
                set_text_if_changed(self["message"], _("M3U file path is invalid."))
                return
            self.session.openWithCallback(
                self._file_selected,
                GTM3UFileBrowserScreen,
                current_path=self._field_values[2],
            )
            return
        try:
            from Screens.VirtualKeyBoard import VirtualKeyBoard
        except ImportError:
            set_text_if_changed(self["message"], _("The virtual keyboard is unavailable on this image."))
            return
        if not hasattr(self.session, "openWithCallback"):
            set_text_if_changed(self["message"], _("Could not open the virtual keyboard."))
            return
        self._editing_field = self.selected_field
        self.session.openWithCallback(
            self._value_entered,
            VirtualKeyBoard,
            title=_(self.FIELD_TITLES[self.selected_field]),
            text=self._field_values[self.selected_field],
        )

    def _file_selected(self, value):
        if value is None:
            self._refresh(self._kind_help())
            return
        path = str(value or "").strip()
        if not _m3u_file_extension(path):
            set_text_if_changed(self["message"], _("M3U file path is invalid."))
            return
        try:
            path = validate_local_m3u_path(path)
        except ContentError as error:
            fit_dynamic_text(
                self["message"],
                clean_dynamic_text(_localized_runtime_text(str(error))),
                max_lines=2,
                fallback_chars=78,
            )
            return
        self._field_values[2] = path
        self.selected_field = 2
        self._refresh(
            _(
                "Information received. Edit the next field or press GREEN "
                "to save."
            )
        )

    def _value_entered(self, value):
        if value is None:
            set_text_if_changed(self["message"], _("Field entry cancelled."))
            return
        self._field_values[self._editing_field] = str(value).strip()
        self.selected_field = (self._editing_field + 1) % self.FIELD_COUNT
        self._refresh(
            _(
                "Information received. Edit the next field or press GREEN "
                "to save."
            )
        )

    def save(self):
        saver = self.source_saver
        if saver is None:
            from .m3u import M3USource, save_m3u_source

            saver = save_m3u_source
        else:
            M3USource = None
        try:
            source = (
                M3USource(
                    None,
                    self._field_values[0],
                    self._field_values[1],
                    self._field_values[2],
                )
                if M3USource is not None
                else None
            )
            if source is None:
                saved = saver(
                    self._field_values[0],
                    self._field_values[1],
                    self._field_values[2],
                )
            else:
                saved = saver(source)
        except (IOError, OSError, TypeError, ValueError) as error:
            fit_dynamic_text(
                self["message"],
                _("Could not save the M3U source: {}").format(
                    clean_dynamic_text(_localized_runtime_text(str(error)))
                ),
                max_lines=2,
                fallback_chars=78,
            )
            return
        fit_dynamic_text(
            self["message"],
            _("{} was saved as an M3U Live TV source.").format(
                clean_dynamic_text(saved.display_name)
            ),
            max_lines=2,
            fallback_chars=78,
        )
        self.close(True)


class GTAddAccountScreen(Screen):
    OUTPUT_FORMATS = ("ts", "m3u8")
    FIELD_COUNT = 4
    FIELD_TITLES = (
        N_("Enter the server URL"),
        N_("Enter the username"),
        N_("Enter the password"),
    )

    def __init__(
        self,
        session,
        credential_saver=None,
    ):
        self.skin = decorate_remote_footer(
            prepared_skin(_add_account_skin),
            ADD_ACCOUNT_FOOTER_ITEMS,
            transparent_panel=True,
            mask_legacy_frame=False,
            skin_fonts_scaled=True,
            show_web_hint=False,
            show_dividers=False,
        )
        Screen.__init__(self, session)
        self.credential_saver = credential_saver or save_account_credentials
        self.selected_field = 0
        self._editing_field = 0
        # Screen inherits from dict and its real hide() lifecycle calls
        # self.values().  Never shadow that method with form state.
        self._field_values = ["http://", "", "", "ts"]
        self["top_accent"] = Label("")
        self["panel"] = Label("")
        self["header"] = Label(_("ADD NEW ACCOUNT"))
        self["instruction"] = Label(
            _("Press OK in a text field; use LEFT / RIGHT on the output row.")
        )
        self["url_field"] = Label("")
        self["username_field"] = Label("")
        self["password_field"] = Label("")
        self["output_field"] = Label("")
        for index in range(self.FIELD_COUNT):
            self["focus_{}".format(index)] = Label("")
        self["message"] = Label(
            _("Press GREEN to save  |  Select a TS or M3U8 output supported by the server.")
        )
        self["footer"] = Label("")
        install_remote_footer(self, ADD_ACCOUNT_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            ["OkCancelActions", "DirectionActions", "ColorActions"],
            {
                "ok": self.edit_selected,
                "cancel": self.close,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "left": self.previous_output,
                "right": self.next_output,
                "green": self.save,
                "blue": self.open_txt_import,
                "red": self.close,
            },
            -1,
        )
        setup_utility_pages(self, 'account', ADD_ACCOUNT_FOOTER_ITEMS)
        self._refresh()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refresh)
        self.setTitle(_("Add New Account"))

    @refresh_after
    def _refresh(self):
        set_text_if_changed(self["header"], _("ADD NEW ACCOUNT"))
        self.setTitle(_("Add New Account"))
        set_text_if_changed(self["instruction"], _("Press OK in a text field; use LEFT / RIGHT on the output row."))
        url_value = (
            clean_dynamic_text(self._field_values[0])
            if self._field_values[0]
            else "http://"
        )
        username_value = (
            clean_dynamic_text(self._field_values[1])
            if self._field_values[1]
            else _("Enter the username")
        )
        password_value = "*" * min(len(self._field_values[2]), 24)
        if not password_value:
            password_value = _("Enter the password")
        _ellipsize_inset_text(
            self["url_field"],
            _("  SERVER URL        {}").format(url_value),
            fallback_chars=52,
        )
        _ellipsize_inset_text(
            self["username_field"],
            _("  USERNAME          {}").format(username_value),
            fallback_chars=52,
        )
        set_text_if_changed(self["password_field"], _("  PASSWORD          {}").format(password_value))
        set_text_if_changed(self["output_field"], _("  OUTPUT FORMAT     {}     Change with LEFT / RIGHT").format(
                self._field_values[3].upper()
            ))
        for index in range(self.FIELD_COUNT):
            if index == self.selected_field:
                set_visible(self["focus_{}".format(index)], True)
            else:
                set_visible(self["focus_{}".format(index)], False)

    def move_up(self):
        self.selected_field = (
            self.selected_field - 1
        ) % self.FIELD_COUNT
        self._refresh()

    def move_down(self):
        self.selected_field = (
            self.selected_field + 1
        ) % self.FIELD_COUNT
        self._refresh()

    def _change_output(self, step):
        if self.selected_field != 3:
            return
        current = self._field_values[3]
        try:
            index = self.OUTPUT_FORMATS.index(current)
        except ValueError:
            index = 0
        self._field_values[3] = self.OUTPUT_FORMATS[
            (index + step) % len(self.OUTPUT_FORMATS)
        ]
        message = _("Live TV output selected: {}.").format(
            self._field_values[3].upper()
        )
        set_text_if_changed(self["message"], message)
        self._refresh()

    def previous_output(self):
        self._change_output(-1)

    def next_output(self):
        self._change_output(1)

    def edit_selected(self):
        if self.selected_field == 3:
            self.next_output()
            return
        try:
            from Screens.VirtualKeyBoard import VirtualKeyBoard
        except ImportError:
            set_text_if_changed(self["message"], _("The virtual keyboard is unavailable on this image."))
            return
        if not hasattr(self.session, "openWithCallback"):
            set_text_if_changed(self["message"], _("Could not open the virtual keyboard."))
            return
        self._editing_field = self.selected_field
        keyboard_title = _(
            self.FIELD_TITLES[self.selected_field]
        )
        self.session.openWithCallback(
            self._value_entered,
            VirtualKeyBoard,
            title=keyboard_title,
            text=self._field_values[self.selected_field],
        )

    def _value_entered(self, value):
        if value is None:
            set_text_if_changed(self["message"], _("Field entry cancelled."))
            return
        self._field_values[self._editing_field] = str(value).strip()
        self.selected_field = (
            self._editing_field + 1
        ) % self.FIELD_COUNT
        set_text_if_changed(self["message"], _("Information received. Edit the next field or press GREEN to save."))
        self._refresh()

    def open_txt_import(self):
        opener = getattr(self.session, "openWithCallback", None)
        if FileList is None or not callable(opener):
            self.session.open(MessageBox, _("Not available"), type=MessageBox.TYPE_ERROR)
            return
        opener(self._txt_import_selected, GTTXTFileBrowserScreen)

    def _txt_import_selected(self, path=None):
        if not path:
            return
        try:
            added, duplicates = import_xtream_txt(path, output_format=self._field_values[3])
        except (OSError, ValueError) as error:
            message = (
                _(str(error)) if isinstance(error, ValueError)
                else _("Settings could not be saved. Check the receiver storage.")
            )
            self.session.open(MessageBox, message, type=MessageBox.TYPE_ERROR)
            return
        self.session.openWithCallback(
            lambda *unused: self.close(True),
            MessageBox,
            _("Xtream accounts added ({})\nDuplicates skipped ({})").format(added, duplicates),
            type=MessageBox.TYPE_INFO,
        )

    def save(self):
        try:
            saved = self.credential_saver(
                self._field_values[0],
                self._field_values[1],
                self._field_values[2],
                output_format=self._field_values[3],
            )
        except (IOError, OSError, ValueError) as error:
            fit_dynamic_text(
                self["message"],
                _("Could not save the account: {}").format(
                    _localized_runtime_text(str(error))
                ),
                max_lines=4,
                fallback_chars=68,
            )
            return
        output_format = getattr(
            saved, "output_format", self._field_values[3]
        ).upper()
        message = _("{} was saved with {} output.").format(
            clean_dynamic_text(saved.host),
            output_format,
        )
        fit_dynamic_text(
            self["message"],
            message,
            max_lines=4,
            fallback_chars=68,
        )
        self.close(True)


class GTServerHealthScreen(Screen):
    def __init__(self, session, account, checker=None, on_result=None):
        source_type = _source_type(account)
        is_m3u = source_type == "m3u"
        is_stalker = source_type == "stalker"
        footer_items = M3U_HEALTH_FOOTER_ITEMS if is_m3u else HEALTH_FOOTER_ITEMS
        self.skin = decorate_remote_footer(
            prepared_skin(_health_skin),
            footer_items,
            skin_fonts_scaled=True, show_web_hint=False, show_dividers=False, transparent_panel=True,
        )
        Screen.__init__(self, session)
        self.account = account
        self.checker = checker or check_source_health
        self._on_result = on_result
        self._checking = False
        self._result = None
        self._result_ready = False
        self._closed = False
        self._health_job = None
        self._health_signal = HEALTH_SIGNAL_NEUTRAL
        self._timer, self._timer_connection = _optional_ui_timer(self._poll_result)

        for widget_name in (
            "health_panel",
            "panel_top",
            "panel_bottom",
            "panel_left",
            "panel_right",
            "vertical_divider",
            "details_left_bg",
            "details_right_bg",
            "details_left_top",
            "details_right_top",
            "legend_bg",
            "legend_green_dot",
            "legend_yellow_dot",
            "legend_red_dot",
        ):
            self[widget_name] = Label("")
        self["traffic_base"] = Pixmap()
        self["traffic_red"] = Pixmap()
        self["traffic_yellow"] = Pixmap()
        self["traffic_green"] = Pixmap()
        self["header"] = Label(
            _("Source Health")
            if is_m3u
            else (_("Portal Health") if is_stalker else _("Server Health"))
        )
        account_text = health_account_text(
            source_type,
            getattr(account, "display_name", ""),
            _safe_source_name(account),
            _safe_source_endpoint(account),
        )
        self["account"] = Label("")
        ellipsize_dynamic_text(
            self["account"],
            account_text,
            fallback_chars=108,
        )
        self["status"] = Label(_("WAITING FOR TEST"))
        self["status_green"] = Label("")
        self["status_yellow"] = Label("")
        self["status_red"] = Label("")
        self["status_badge"] = Label(_("Unknown"))
        self["details_left"] = Label("")
        self["details_right"] = Label("")
        details = (
            _("The M3U source will be checked automatically when this screen opens.")
            if is_m3u
            else (
                _(
                    "The Stalker / MAC portal will be checked automatically when this screen opens."
                )
                if is_stalker
                else _(
                    "The Xtream API connection will be tested automatically when this screen opens."
                )
            )
        )
        self["details"] = Label(details)
        self["legend_green"] = Label(_("Active"))
        self["legend_yellow"] = Label(
            "{}  /  {}".format(_("Busy"), _("Blocked"))
        )
        self["legend_red"] = Label(_("Error"))
        self["footer"] = Label("")
        # The skin loads these small RGBA PNGs through native LoadPixmap.
        # ePicLoad composites true-colour PNG alpha onto its background,
        # producing black rectangles around the housing and active lamp.
        self._set_health_visual(
            _("WAITING FOR TEST"),
            HEALTH_SIGNAL_NEUTRAL,
            _("Unknown"),
        )
        install_remote_footer(self, footer_items)
        actions = {
            "ok": self.start_check,
            "cancel": self._close_health,
            "green": self.start_check,
            "red": self._close_health,
        }
        if is_m3u:
            actions["blue"] = self.open_m3u_epg_settings
        self["actions"] = ActionMap(
            ["OkCancelActions", "ColorActions"],
            actions,
            -1,
        )
        if hasattr(self, "onShown"):
            self.onShown.append(self.start_check)
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._apply_traffic_signal)
            self.onLayoutFinish.append(self._refit_account)
        if hasattr(self, "onClose"):
            self.onClose.append(self._stop)
        self.setTitle(
            _("Source Health")
            if is_m3u
            else (_("Portal Health") if is_stalker else _("Server Health"))
        )
        setup_seven(self, 'health', footer_items)

    def _refit_account(self):
        account_text = health_account_text(
            _source_type(self.account),
            getattr(self.account, "display_name", ""),
            _safe_source_name(self.account),
            _safe_source_endpoint(self.account),
        )
        ellipsize_dynamic_text(
            self["account"],
            account_text,
            fallback_chars=108,
        )

    def _apply_traffic_signal(self):
        for signal_name in (
            HEALTH_SIGNAL_RED,
            HEALTH_SIGNAL_YELLOW,
            HEALTH_SIGNAL_GREEN,
        ):
            widget = self["traffic_{}".format(signal_name)]
            if signal_name == self._health_signal:
                set_visible(widget, True)
            else:
                set_visible(widget, False)

    @seven_refresh_after
    def _set_health_visual(self, status_text, signal_name, badge_text):
        signal_name = (
            signal_name
            if signal_name in (
                HEALTH_SIGNAL_GREEN,
                HEALTH_SIGNAL_YELLOW,
                HEALTH_SIGNAL_RED,
            )
            else HEALTH_SIGNAL_NEUTRAL
        )
        status_text = localized_upper(str(status_text or _("Unknown")))
        status_widgets = {
            HEALTH_SIGNAL_NEUTRAL: "status",
            HEALTH_SIGNAL_GREEN: "status_green",
            HEALTH_SIGNAL_YELLOW: "status_yellow",
            HEALTH_SIGNAL_RED: "status_red",
        }
        for widget_name in status_widgets.values():
            widget = self[widget_name]
            ellipsize_dynamic_text(
                widget,
                status_text,
                fallback_chars=18,
            )
            if widget_name == status_widgets[signal_name]:
                set_visible(widget, True)
            else:
                set_visible(widget, False)
        ellipsize_dynamic_text(
            self["status_badge"],
            localized_upper(str(badge_text or _("Unknown"))),
            fallback_chars=20,
        )
        self._health_signal = signal_name
        self._apply_traffic_signal()

    @staticmethod
    def _result_status_text(result):
        status = str(getattr(result, "status", "") or "")
        account_status = str(
            getattr(result, "account_status", "") or ""
        )
        if status.casefold() == "disabled" and account_status:
            return _localized_runtime_text(account_status)
        return _localized_runtime_text(status)

    @staticmethod
    def _result_badge_text(result, signal_name):
        status = str(getattr(result, "status", "") or "").casefold()
        account_status = str(
            getattr(result, "account_status", "") or ""
        ).strip()
        if signal_name == HEALTH_SIGNAL_GREEN:
            return _("Active")
        if signal_name == HEALTH_SIGNAL_YELLOW:
            if status == "stale":
                return _("Warning")
            if status == "busy":
                return _("Busy")
            return _localized_runtime_text(account_status or N_("Blocked"))
        if signal_name == HEALTH_SIGNAL_RED:
            return _("Invalid") if status == "invalid" else _("Error")
        return _("Unknown")

    def _show_result_visual(self, result):
        signal_name = health_signal(
            getattr(result, "status", ""),
            getattr(result, "account_status", ""),
        )
        self._set_health_visual(
            self._result_status_text(result),
            signal_name,
            self._result_badge_text(result, signal_name),
        )

    def open_m3u_epg_settings(self):
        """Open source-scoped XMLTV settings without starting an update."""
        if _source_type(self.account) != "m3u":
            return
        try:
            from .m3u_epg_ui import GTM3UXMLTVSettingsScreen
        except Exception:
            self["details"].setText(_("XMLTV EPG settings could not be opened."))
            return
        if hasattr(self.session, "openWithCallback"):
            self.session.openWithCallback(
                self._m3u_epg_settings_closed,
                GTM3UXMLTVSettingsScreen,
                self.account,
            )
        else:
            self.session.open(GTM3UXMLTVSettingsScreen, self.account)

    def _m3u_epg_settings_closed(self, *unused):
        """Refresh only the small local status record after closing settings."""
        try:
            from .m3u_epg_settings import get_m3u_epg_binding

            binding = get_m3u_epg_binding(self.account.source_id)
        except Exception:
            binding = None
        if binding is None or not bool(getattr(binding, "enabled", False)):
            self["details"].setText(_("XMLTV EPG is disabled for this M3U source."))
            return
        last_success = int(getattr(binding, "last_success_utc", 0) or 0)
        if last_success:
            status = _("XMLTV EPG is ready from the local cache.")
        else:
            status = _("XMLTV EPG is enabled and waiting for its first update.")
        self["details"].setText(status)

    def start_check(self):
        if getattr(self, "_closed", True) or self._checking:
            return
        self._checking = True
        self._result = None
        self._result_ready = False
        self._set_health_visual(
            _("TESTING..."),
            HEALTH_SIGNAL_NEUTRAL,
            _("Unknown"),
        )
        self["details_left"].setText("")
        self["details_right"].setText("")
        source_type = _source_type(self.account)
        details = (
            _("Checking M3U access, catalogue size and cache status.")
            if source_type == "m3u"
            else (
                _("Checking portal authentication, categories and latency.")
                if source_type == "stalker"
                else _(
                    "Checking API access, account status, latency and connection limits."
                )
            )
        )
        self["details"].setText(details)
        _cancel_ui_job(self._health_job)
        try:
            job = _UIJobToken(UI_NETWORK_JOB_TIMEOUT_SECONDS)
            self._health_job = job
            if start_timer(self._timer, 150):
                threading.Thread(target=self._run_check, args=(job,), daemon=True).start()
                return
        except (OSError, RuntimeError, MemoryError) as error:
            log_event("health", "manual-check-start-failed", error)
        self._show_check_failure()

    def _show_check_failure(self):
        self._checking = False
        _cancel_ui_job(self._health_job)
        self._health_job = None
        stop_timer(self._timer)
        self._set_health_visual(_("Error"), HEALTH_SIGNAL_RED, _("Error"))
        self["details_left"].setText("")
        self["details_right"].setText("")
        self["details"].setText(_("The health check could not be completed."))

    def _run_check(self, job=None):
        try:
            if job is not None:
                job.check()
            result = _run_account_health_check(
                self.account, self.checker,
                cancel_event=getattr(job, "cancel_event", None),
            )
        except Exception:
            result = ServerHealth(
                "ERROR",
                detail="The health check could not be completed.",
            )
        if (job is not None and not job.active()) or getattr(self, "_closed", True):
            return
        self._result = result
        self._result_ready = True

    @seven_refresh_after
    def _poll_result(self):
        if getattr(self, "_closed", True) or not self._checking:
            return
        if not self._result_ready:
            if self._health_job is not None and not self._health_job.expired() and start_timer(self._timer, 150):
                return
            self._show_check_failure()
            self._publish_result(ServerHealth(
                "ERROR", detail=N_("The health check could not be completed."),
                source_type=_source_type(self.account),
            ))
            return
        self._checking = False
        self._health_job = None
        result = self._result
        self._result_ready = False
        self._show_result_visual(result)
        self._publish_result(result)
        if (
            str(getattr(result, "source_type", "") or "").lower() == "m3u"
            or _source_type(self.account) == "m3u"
        ):
            source_kind = clean_dynamic_text(
                _localized_runtime_text(
                    getattr(result, "source_kind", "")
                    or _source_badge(self.account)
                )
            )
            source_size = getattr(result, "source_size", None)
            item_count = getattr(result, "item_count", None)
            category_count = getattr(result, "category_count", None)
            cache_age = clean_dynamic_text(
                _localized_runtime_text(
                    getattr(result, "cache_age", "") or N_("Unknown")
                )
            )
            modified = clean_dynamic_text(
                _localized_runtime_text(
                    getattr(result, "modified", "") or N_("Unknown")
                )
            )
            detail = clean_dynamic_text(
                _localized_runtime_text(
                    getattr(result, "dns_warning", "") or getattr(result, "detail", ""),
                    N_("Information"),
                )
            )
            rendered = _(M3U_HEALTH_DETAILS_TEMPLATE).format(
                getattr(result, "latency_ms", 0),
                source_kind,
                source_size if source_size is not None else _("Unknown"),
                item_count if item_count is not None else _("Unknown"),
                category_count if category_count is not None else _("Unknown"),
                cache_age,
                modified,
                detail,
            )
            left, right, message = split_health_text(rendered, 4)
        elif (
            str(getattr(result, "source_type", "") or "").lower()
            == "stalker"
            or _source_type(self.account) == "stalker"
        ):
            account_status = clean_dynamic_text(
                _localized_runtime_text(result.account_status)
            )
            connection_value = getattr(result, "connection_text", None)
            connection_value = (
                connection_value()
                if callable(connection_value)
                else N_("Unknown")
            )
            connection_text = clean_dynamic_text(
                _localized_runtime_text(connection_value)
            )
            account_summary = "{}\n{}".format(
                account_status,
                localized_connection_usage_line(connection_text, _),
            )
            rendered = _(STALKER_HEALTH_DETAILS_TEMPLATE).format(
                getattr(result, "latency_ms", 0),
                account_summary,
                clean_dynamic_text(_localized_runtime_text(result.protocol)),
                clean_dynamic_text(_localized_runtime_text(result.output_format)),
                clean_dynamic_text(
                    _localized_runtime_text(result.detail, N_("Information"))
                ),
            )
            left, right, message = split_health_text(rendered, 3)
            expiry = clean_dynamic_text(
                _localized_runtime_text(
                    getattr(result, "expiry", ""),
                    N_("Server does not report expiry"),
                )
            )
            # Give translated expiry values room to wrap before fitting the
            # deliberate protocol/output rows in the same information card.
            expiry_rows = fit_dynamic_text(
                self["details_right"],
                _("Expiry: {}").format(expiry),
                max_lines=4,
                fallback_chars=31,
            )
            right = "{}\n{}".format(expiry_rows, right)
        else:
            account_status = clean_dynamic_text(
                _localized_runtime_text(result.account_status)
            )
            connection_text = clean_dynamic_text(
                _localized_runtime_text(result.connection_text())
            )
            expiry = clean_dynamic_text(_localized_runtime_text(result.expiry))
            server_time = clean_dynamic_text(
                _localized_runtime_text(result.server_time)
            )
            timezone = clean_dynamic_text(_localized_runtime_text(result.timezone))
            protocol = clean_dynamic_text(_localized_runtime_text(result.protocol))
            output_format = clean_dynamic_text(
                _localized_runtime_text(result.output_format)
            )
            server_version = clean_dynamic_text(
                _localized_runtime_text(result.server_version)
            )
            detail = clean_dynamic_text(
                _localized_runtime_text(result.detail, N_("Information"))
            )
            values = (
                result.latency_ms,
                account_status,
                connection_text,
                expiry,
                server_time,
                timezone,
                protocol,
                output_format,
                server_version,
                detail,
            )
            rendered = _(SERVER_HEALTH_DETAILS_TEMPLATE).format(*values)
            left, right, message = split_health_text(rendered, 5)
        _set_dynamic_lines(
            self["details_left"],
            left,
            fallback_chars=28,
            max_lines=10,
        )
        _set_dynamic_lines(
            self["details_right"],
            right,
            fallback_chars=31,
            max_lines=10,
        )
        fit_dynamic_text(
            self["details"],
            message,
            max_lines=2,
            fallback_chars=66,
        )

    def _publish_result(self, result):
        callback = getattr(self, "_on_result", None)
        if getattr(self, "_closed", True) or not callable(callback):
            return
        try:
            callback(result)
        except Exception as error:
            log_event("health", "manual-result-refresh-failed", error)

    def _close_health(self):
        if getattr(self, "_closed", True):
            return
        self._stop()
        self.close()

    def _stop(self):
        if getattr(self, "_closed", True):
            return
        self._closed = True
        _cancel_ui_job(self._health_job)
        self._health_job = None
        stop_timer(self._timer)
        self._timer_connection = None
        self._timer = None


class GTDashboardScreen(DashboardPresentation, Screen):
    def __init__(self, session, account, health=None, *, content_client=None):
        self.skin = decorate_remote_footer(
            prepared_skin(_dashboard_skin),
            DASHBOARD_FOOTER_ITEMS,
            alternate_items=DASHBOARD_MOVE_FOOTER_ITEMS,
            transparent_panel=True,
            show_dividers=False,
            show_web_hint=False,
        )
        Screen.__init__(self, session)
        self.account = account
        self._content_client = content_client or _matching_health_content_client(
            account,
            health,
        )
        self._archive_client = None
        self._menu_default_order = tuple(item[2] for item in CONTENT_ITEMS)
        items_by_action = {item[2]: item for item in CONTENT_ITEMS}
        self._menu_items = [
            items_by_action[action]
            for action in load_dashboard_order(self._menu_default_order)
        ]
        self._menu_move_backup = None
        self._menu_move_origin = 0
        self._menu_move_error = False
        available = self._available_indexes()
        self.selected_index = available[0] if available else 0
        self._dashboard_child_open = False
        self._dashboard_closed = False
        self._clock_timer, self._clock_timer_connection = _optional_ui_timer(self._update_clock)

        status = getattr(health, "status", "") or "ONLINE"
        self._dashboard_status_text = clean_dynamic_text(_localized_runtime_text(status))
        self._setup_dashboard(_scale(), DASHBOARD_FOOTER_ITEMS, DASHBOARD_MOVE_FOOTER_ITEMS)
        self._refit_source_labels()
        install_remote_footer(self, DASHBOARD_FOOTER_ITEMS)
        self["actions"] = ActionMap(
            [
                "OkCancelActions",
                "DirectionActions",
                "SetupActions",
                "WizardActions",
                "ListboxActions",
                "ColorActions",
                "MenuActions",
                "NavigationActions",
                "ChannelSelectBaseActions",
            ],
            {
                "ok": self.open_selected,
                "cancel": self.cancel_or_close,
                "back": self.cancel_or_close,
                "left": self.move_left,
                "right": self.move_right,
                "up": self.move_up,
                "down": self.move_down,
                "upRepeated": self.move_up,
                "downRepeated": self.move_down,
                "moveUp": self.move_up,
                "moveDown": self.move_down,
                "pageUp": self.move_up,
                "pageDown": self.move_down,
                "channelUp": self.move_up,
                "channelDown": self.move_down,
                "nextBouquet": self.move_up,
                "prevBouquet": self.move_down,
                "green": self.cancel_or_close,
                "yellow": self.open_about,
                "blue": self.toggle_menu_move,
                "menu": self.open_settings,
                "red": self.cancel_or_close,
            },
            -1,
        )
        self._refresh_selection()
        self._update_clock()
        self._activate_remote_actions()
        if hasattr(self, "onShown"):
            self.onShown.append(self._activate_remote_actions)
            self.onShown.append(self._dashboard_shown)
            self.onShown.append(self._refresh_selection)
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._refit_source_labels)
            self.onLayoutFinish.append(self._refresh_selection)
        if hasattr(self, "onClose"):
            self.onClose.append(self._shutdown_dashboard)
        self.setTitle("{} v{}".format(PLUGIN_NAME, PLUGIN_VERSION))

        from .update_ui import attach_update_notice
        attach_update_notice(self)

    def _refit_source_labels(self):
        account_type = _source_type(self.account)
        ellipsize_dynamic_text(
            self["account_bar"],
            dashboard_account_text(
                account_type,
                getattr(self.account, "display_name", ""),
                _safe_source_endpoint(self.account),
            ),
            fallback_chars=15,
        )
        ellipsize_dynamic_text(
            self["server_url"],
            _safe_source_name(self.account),
            fallback_chars=23,
        )
        ellipsize_dynamic_text(
            self["status"],
            self._dashboard_status_text,
            fallback_chars=9,
        )




    def _activate_remote_actions(self):
        action_map = self["actions"]
        set_enabled = getattr(action_map, "setEnabled", None)
        if set_enabled is not None:
            set_enabled(True)

    def _update_clock(self):
        if getattr(self, "_dashboard_closed", True) or self._dashboard_child_open:
            return
        now = datetime.datetime.now()
        self["clock"].setText(now.strftime("%H:%M"))
        remaining = 60 - now.second
        start_timer(self._clock_timer, max(250, remaining * 1000))

    def _stop_clock(self):
        stop_timer(getattr(self, "_clock_timer", None))

    def _shutdown_dashboard(self):
        if getattr(self, "_dashboard_closed", True):
            return
        self._dashboard_closed = True
        self._stop_clock()
        self._clock_timer_connection = None
        self._clock_timer = None
        self._content_client = None
        self._archive_client = None

    def _dashboard_shown(self):
        if getattr(self, "_dashboard_closed", True):
            return
        self._dashboard_child_open = False
        self._update_clock()

    def _dashboard_child_closed(self, *args):
        if getattr(self, "_dashboard_closed", True) is not False:
            return
        if args and (args[0] == PLAYLIST_FILES_CONNECTED or args[0] is MANAGE_SOURCES_REQUESTED):
            self._shutdown_dashboard()
            self.close(args[0])
            return
        if (args and isinstance(args[0], tuple)
                and len(args[0]) == 3 and args[0][0] == "vod-layout"
                and args[0][1] in ("movie", "series")):
            self._open_vod_library(args[0][1], args[0][2])
            return
        self._dashboard_shown()

    def _open_dashboard_child(self, screen, *args, **kwargs):
        self._dashboard_child_open = True
        self._stop_clock()
        opener = getattr(self.session, "openWithCallback", None)
        if callable(opener):
            return opener(self._dashboard_child_closed, screen, *args, **kwargs)
        dialog = self.session.open(screen, *args, **kwargs)
        callbacks = getattr(dialog, "onClose", None)
        if isinstance(callbacks, list):
            callbacks.append(self._dashboard_child_closed)
        return dialog

    def _open_vod_library(self, kind, category_id=None):
        from .browser_categories import GTContentBrowserScreen

        screen = GTContentBrowserScreen
        if load_vod_layout() == "cinematic":
            from .vod_cinematic import GTCinematicContentBrowserScreen
            screen = GTCinematicContentBrowserScreen
        self._open_dashboard_child(screen, self.account, kind, self._dashboard_content_client(),
                                   vod_layout_category=category_id)

    def _dashboard_content_client(self):
        if _source_type(self.account) not in ("stalker", "mhub"):
            return None
        if self._content_client is None:
            from .browser import content_client_for

            self._content_client = content_client_for(self.account)
        return self._content_client

    def _action_available(self, action):
        action = str(action or "")
        if _source_type(self.account) == "mhub":
            client = getattr(self, "_content_client", None)
            return action == "settings" or (client is not None and _source_supports(client, action))
        if action in ("settings", "discover"):
            return True
        if action == "catchup":
            # Archive support is provider/channel metadata, loaded on entry.
            return _source_type(self.account) in SOURCE_TYPES
        if action == "continue":
            return _source_supports(self.account, "continue")
        return _source_supports(self.account, action)

    def _available_indexes(self):
        return [
            index
            for index, item in enumerate(self._menu_items)
            if self._action_available(item[2])
        ]

    def _move(self, step):
        if self._menu_move_backup is not None:
            target = max(
                0, min(self.selected_index + int(step), len(self._menu_items) - 1)
            )
            if target != self.selected_index:
                item = self._menu_items.pop(self.selected_index)
                self._menu_items.insert(target, item)
                self.selected_index = target
                self._menu_move_error = False
                self._refresh_selection()
            return
        available = self._available_indexes()
        if not available:
            return
        try:
            current = available.index(self.selected_index)
        except ValueError:
            current = 0
        self.selected_index = available[(current + int(step)) % len(available)]
        self._refresh_selection()

    def move_left(self):
        if self._menu_move_backup is None:
            self._move(-1)

    def move_right(self):
        if self._menu_move_backup is None:
            self._move(1)

    def move_up(self):
        self._move(-1)

    def move_down(self):
        self._move(1)

    def toggle_menu_move(self):
        if self._menu_move_backup is not None:
            self.save_menu_order()
            return
        self._menu_move_backup = list(self._menu_items)
        self._menu_move_origin = self.selected_index
        self._menu_move_error = False
        set_remote_footer(self, DASHBOARD_MOVE_FOOTER_ITEMS)
        self._refresh_selection()

    def save_menu_order(self):
        if self._menu_move_backup is None:
            return
        if self._menu_items != self._menu_move_backup:
            if not save_dashboard_order(
                [item[2] for item in self._menu_items], self._menu_default_order
            ):
                self._menu_move_error = True
                self._refresh_selection()
                return
        self._menu_move_backup = None
        self._menu_move_error = False
        set_remote_footer(self, DASHBOARD_FOOTER_ITEMS)
        self._refresh_selection()

    def cancel_or_close(self):
        if getattr(self, "_dashboard_closed", True):
            return
        if self._menu_move_backup is not None:
            self._menu_items = self._menu_move_backup
            self.selected_index = self._menu_move_origin
            self._menu_move_backup = None
            self._menu_move_error = False
            set_remote_footer(self, DASHBOARD_FOOTER_ITEMS)
            self._refresh_selection()
            return
        self._shutdown_dashboard()
        self.close()

    def open_selected(self):
        if self._menu_move_backup is not None:
            self.save_menu_order()
            return
        item = self._menu_items[self.selected_index]
        if not self._action_available(item[2]):
            self._open_feature(
                _("Not available"),
                _("This source does not support the selected content type.") if _source_type(self.account) == "mhub"
                else _("Standard M3U sources support Live TV only."),
            )
            return
        if item[2] in ("movie", "series"):
            self._open_vod_library(item[2])
        elif item[2] == "live":
            from .browser import GTContentBrowserScreen

            self._open_dashboard_child(
                GTContentBrowserScreen,
                self.account,
                item[2],
                self._dashboard_content_client(),
                manage_sources_shortcut=callable(getattr(self.session, "openWithCallback", None)),
            )
        elif item[2] == "catchup":
            from .catchup import ArchiveClient
            from .catchup_ui import GTArchiveScreen

            if self._archive_client is None:
                self._archive_client = ArchiveClient(self.account, self._dashboard_content_client())
            self._open_dashboard_child(
                GTArchiveScreen, self.account, None, self._archive_client,
            )
        elif item[2] == "discover":
            from .discovery_ui import GTMovieDiscoveryScreen

            self._open_dashboard_child(
                GTMovieDiscoveryScreen, self.account, self._dashboard_content_client(),
            )
        elif item[2] == "continue":
            from .browser import GTContinueWatchingScreen

            self._open_dashboard_child(
                GTContinueWatchingScreen,
                self.account,
                self._dashboard_content_client(),
            )
        elif item[2] == "favorites":
            from .browser import GTFavoritesScreen

            self._open_dashboard_child(
                GTFavoritesScreen,
                self.account,
                self._dashboard_content_client(),
            )
        elif item[2] == "settings":
            self.open_settings()

    def _open_feature(self, title, message):
        self._open_dashboard_child(GTFeatureScreen, title, message)

    def open_settings(self):
        if self._menu_move_backup is not None:
            return
        self._open_dashboard_child(GTPlayerSettingsScreen)

    def open_about(self):
        if self._menu_move_backup is not None:
            return
        self._open_feature(
            _("About"),
            _about_text(),
        )


def _sanitized_account_preview(result, source_type):
    """Keep only bounded account-summary fields needed by the welcome card."""
    return ServerHealth(
        status=str(getattr(result, "status", "") or N_("Unknown")),
        account_status=str(getattr(result, "account_status", "") or ""),
        active_connections=getattr(result, "active_connections", None),
        max_connections=getattr(result, "max_connections", None),
        expiry=str(getattr(result, "expiry", "") or N_("Unknown")),
        source_type=source_type,
    )


def _check_account_preview(account, checker, timeout):
    """Run the selected-account summary check with one bounded network budget."""
    if checker is check_source_health:
        result = checker(account, timeout=timeout)
    else:
        # Tests and downstream integrations may provide the established
        # one-argument checker contract. The UI deadline still rejects a late
        # result even when that custom callable has no timeout parameter.
        result = checker(account)
    return _sanitized_account_preview(result, _source_type(account))


class GTIPTVPlayerProScreen(WelcomePresentation, Screen):
    def __init__(self, session, account_loader=None, account_checker=None):
        self.skin = decorate_remote_footer(
            prepared_skin(_welcome_skin),
            WELCOME_FOOTER_ITEMS,
            # R88 wallpaper has no baked footer; the legacy cover would paint
            # a dark strip above and around the shared remote guide.
            mask_legacy_frame=False,
            transparent_panel=True,
            show_dividers=False,
            show_web_hint=False,
        )
        Screen.__init__(self, session)
        # Keep the current DVB service running while browsing. Playback
        # screens retain their existing service handoff/restore lifecycle.
        snapshot = device_snapshot()
        self.account_loader = account_loader or load_sources
        self.account_checker = account_checker or check_source_health
        self.load_result = None
        self.selected_account_index = 0
        self.selected_action = 0
        self._direct_connector = None
        self._child_screen_open = False
        self._auto_login_source = ""
        self._auto_login_attempted = False
        self._auto_login_armed = False
        self._auto_login_connecting = False
        self._account_preview_closed = False
        self._auto_login_timer, self._auto_login_timer_connection = _optional_ui_timer(
            self._begin_auto_login,
        )
        self._auto_login_spinner_timer, self._auto_login_spinner_connection = _optional_ui_timer(
            self._animate_auto_login,
        )
        self._account_preview_armed = False
        self._account_preview_generation = 0
        self._account_preview_job = None
        self._account_preview_mailbox = None
        self._account_preview_cache = {}
        self._account_preview_debounce_timer, self._account_preview_debounce_connection = _optional_ui_timer(
            self._start_account_preview_check,
        )
        self._account_preview_poll_timer, self._account_preview_poll_connection = _optional_ui_timer(
            self._poll_account_preview_check,
        )

        desktop_width, desktop_height = _desktop_size()
        self["video_guard"] = Label("")
        self["top_accent"] = Label("")
        self["brand_panel"] = Label("")
        self["brand_mark"] = Label("GT\nTV")
        self["header"] = Label("{}   v{}".format(PLUGIN_NAME, PLUGIN_VERSION))
        self["device_info"] = Label(
            "{}  |  {}  |  Python {}".format(
                snapshot["device"], snapshot["image"], snapshot["python"]
            )
        )
        self["eyebrow"] = Label(_("SECURE SOURCE CONNECTION"))
        self["welcome_title"] = Label(_("Welcome"))
        self["subtitle"] = Label(
            _("Select and connect to a saved source to start watching.")
        )
        self["right_panel"] = Label("")
        self["account_caption"] = Label(_("SAVED SOURCE"))
        self["account_card"] = Label("")
        self["account_status"] = Label("")
        for prefix in ("account_expiry", "account_connection"):
            self[prefix] = Label("")
            for signal_name in (
                HEALTH_SIGNAL_GREEN,
                HEALTH_SIGNAL_YELLOW,
                HEALTH_SIGNAL_RED,
            ):
                self["{}_{}".format(prefix, signal_name)] = Label("")
        self["account_accent"] = Label("")
        self["account_meta"] = Label("")
        self["connect_button"] = Label("")
        self["accounts_button"] = Label("")
        self["add_button"] = Label("")
        self["youtube_button"] = Label("YouTube")
        self["matches_button"] = Label("")
        for index in range(5):
            self["focus_{}".format(index)] = Pixmap()
        self["hint"] = Label("")
        self["footer"] = Label("")
        install_auto_login_overlay(self, desktop_width, desktop_height)
        install_remote_footer(self, WELCOME_FOOTER_ITEMS)
        self._setup_welcome(_scale(), WELCOME_FOOTER_ITEMS, PLUGIN_VERSION)
        # Repeat the installer migration once after GUI restart, in case an
        # old loaded R0 module recreated a disposable cache before restarting.
        from .legacy_storage_cleanup import schedule_legacy_cleanup
        schedule_legacy_cleanup()
        self["actions"] = ActionMap(
            [
                "OkCancelActions",
                "DirectionActions",
                "ColorActions",
                "MenuActions",
                "WizardActions",
            ],
            {
                "ok": self.open_selected,
                "cancel": self._close_welcome,
                "back": self._close_welcome,
                "left": self.previous_action,
                "right": self.next_action,
                "up": self.previous_account,
                "down": self.next_account,
                "green": self.open_accounts,
                "blue": self.toggle_auto_login,
                "menu": self.open_settings,
                "red": self._close_welcome,
            },
            -1,
        )
        self["auto_login_actions"] = ActionMap(
            ["OkCancelActions", "WizardActions"],
            {"cancel": self.cancel_auto_login, "back": self.cancel_auto_login},
            -2,
        )
        self["auto_login_actions"].setEnabled(False)
        self.reload_accounts()
        if hasattr(self, "onLayoutFinish"):
            self.onLayoutFinish.append(self._cover_live_video)
            self.onLayoutFinish.append(self._refresh)
            self.onLayoutFinish.append(self._prefetch_weather)
            self.onLayoutFinish.append(self._prepare_auto_login_overlay)
        if hasattr(self, "onShown"):
            self.onShown.append(self._schedule_auto_login)
        if hasattr(self, "onClose"):
            self.onClose.append(_deactivate_live_patch)
            self.onClose.append(self._stop_account_preview)
            self.onClose.append(self._stop_auto_login)
            self.onClose.append(self._stop_direct_connection)
            self.onClose.append(clear_memory_cache)
        self.setTitle("{} v{}".format(PLUGIN_NAME, PLUGIN_VERSION))

        from .update_ui import attach_update_notice
        attach_update_notice(self, entry=True)

    def _prepare_auto_login_overlay(self):
        # Labels stay native/gettext widgets at every OSD resolution.
        account = automatic_account(self.accounts, self._auto_login_source)
        name = _source_list_labels(account)[0] if account is not None else ""
        show_auto_login_overlay(self, self._auto_login_connecting, name)

    def _schedule_auto_login(self):
        if getattr(self, "_account_preview_closed", True):
            return
        self._sources_shown = True
        if getattr(self, "_sources_loading", False) or self._auto_login_attempted:
            return
        self._auto_login_attempted = True
        if self._auto_login_source:
            self._cancel_account_preview()
            # Defer until the welcome screen and its artwork have been drawn.
            self._auto_login_armed = True
            if not start_timer(self._auto_login_timer, 80):
                self._cancel_auto_login_start()
                self._schedule_account_preview_check()

    def _begin_auto_login(self):
        if getattr(self, "_account_preview_closed", True) or not self._auto_login_armed:
            return
        self._cancel_auto_login_start()
        if self._child_screen_open:
            return
        if self._direct_connector is not None and self._direct_connector.active:
            return
        account = automatic_account(self.accounts, self._auto_login_source)
        if account is None:
            self._schedule_account_preview_check()
            return
        self.selected_account_index = self.accounts.index(account)
        self.selected_action = 0
        self._refresh()
        self._start_connection(account, automatic=True)

    def _set_auto_login_connecting(self, visible, account=None):
        if getattr(self, "_account_preview_closed", True):
            return
        self._auto_login_connecting = bool(visible)
        name = _source_list_labels(account)[0] if account is not None else ""
        show_auto_login_overlay(self, visible, name)
        self._set_remote_actions_enabled(not visible)
        self["auto_login_actions"].setEnabled(bool(visible))
        stop_timer(self._auto_login_spinner_timer)
        if visible:
            start_timer(self._auto_login_spinner_timer, 90)

    def _animate_auto_login(self):
        if getattr(self, "_account_preview_closed", True) or not self._auto_login_connecting:
            return
        advance_auto_login_spinner(self)
        start_timer(self._auto_login_spinner_timer, 90)

    def cancel_auto_login(self):
        if getattr(self, "_account_preview_closed", True) or not self._auto_login_connecting:
            return
        self._stop_direct_connection()
        self._set_auto_login_connecting(False)
        self._refresh()
        self._schedule_account_preview_check()

    def _cancel_auto_login_start(self):
        self._auto_login_armed = False
        stop_timer(self._auto_login_timer)

    def _stop_auto_login(self):
        if not hasattr(self, "_auto_login_timer"):
            return
        self._auto_login_connecting = False
        self._cancel_auto_login_start()
        stop_timer(self._auto_login_spinner_timer)
        self._auto_login_timer_connection = None
        self._auto_login_spinner_connection = None
        self._auto_login_timer = None
        self._auto_login_spinner_timer = None

    def toggle_auto_login(self):
        if not self.accounts or self._child_screen_open or self._auto_login_connecting:
            return
        if self._direct_connector is not None and self._direct_connector.active:
            set_text_if_changed(self["hint"], _("A source connection is already in progress."))
            return
        self._cancel_auto_login_start()
        self._auto_login_attempted = True
        account = self.accounts[self.selected_account_index]
        status, key, owner = toggle_auto_login_selection(account, self.accounts)
        if status == "conflict":
            message = _(
                "Automatic login is already enabled for {}. Disable it for that account first."
            ).format(_source_list_labels(owner)[0])
            self._open_child_screen(MessageBox, None, message, MessageBox.TYPE_INFO)
            return
        if status == "error":
            set_text_if_changed(self["hint"], _("Settings could not be saved. Check the receiver storage."))
            return
        self._auto_login_source = key
        self._refresh()
        message = (
            _("Automatic login enabled for {}.") if status == "enabled"
            else _("Automatic login disabled for {}.")
        ).format(_source_list_labels(account)[0])
        ellipsize_dynamic_text(self["hint"], message, fallback_chars=94)

    def _prefetch_weather(self):
        # OpenPLi dispatches bound methods here; plain functions are passed
        # to exec() as skin code and raise TypeError before the screen opens.
        prefetch_weather()

    def _cover_live_video(self):
        # Draw the full desktop before the asynchronously decoded artwork arrives.
        set_visible(self["video_guard"], True)

    @property
    def accounts(self):
        if self.load_result is None:
            return []
        return self.load_result.accounts

    def reload_accounts(self, *args):
        if getattr(self, "_account_preview_closed", True):
            return False
        self._sources_loading = True
        self._cancel_account_preview()
        self._refresh()
        return _request_source_reload(self, lambda: (self.account_loader(), load_player_settings()))

    def _apply_accounts_reload(self, result, error=None):
        if getattr(self, "_account_preview_closed", True):
            return
        self._sources_loading = False
        if error is not None:
            _show_source_reload_error(self, error)
            return
        self.load_result, settings = result
        self._account_preview_cache.clear()
        self._auto_login_source = settings.auto_login_source
        refresh_screen_selection(
            self, settings.channel_highlight,
            getattr(settings, "selection_border", None),
        )
        if self.selected_account_index >= len(self.accounts):
            self.selected_account_index = max(0, len(self.accounts) - 1)
        self._refresh()
        self._schedule_account_preview_check()

        self._prepare_auto_login_overlay()
        if getattr(self, "_sources_shown", False):
            self._schedule_auto_login()

    def _refresh(self):
        count = len(self.accounts)
        reload_failed = getattr(self.load_result, "error", "") == SOURCE_LIST_READ_ERROR
        if count:
            account = self.accounts[self.selected_account_index]
            account_widget = self["account_card"]
            instance, width, height = _component_geometry(account_widget)
            name, host = account.display_name, account.host
            card_key = (name, host, id(instance), width, height, _skin_font(account_widget))
            rendered_card = getattr(self, '_welcome_account_card', None)
            if rendered_card != (card_key, account_widget.getText()):
                label = ellipsize_dynamic_text(account_widget, name, fallback_chars=32)
                if host and host != name:
                    endpoint = ellipsize_dynamic_text(account_widget, host, fallback_chars=32)
                    label = "{}\n{}".format(label, endpoint)
                set_text_if_changed(account_widget, label)
                self._welcome_account_card = (card_key, label)
            if not host or host == name:
                select_label(self, "account_card", name, key=self.selected_account_index)
            else:
                clear_selection(self)
            automatic = bool(self._auto_login_source) and source_identity_key(account) == self._auto_login_source
            set_text_if_changed(self["account_status"], _("Automatic login: On") if automatic else _("Ready to connect"))
            cached = self._account_preview_cache.get(id(account))
            if cached is not None:
                self._show_account_preview(cached)
            elif reload_failed or _source_type(account) == "m3u":
                self._show_unknown_account_preview()
            else:
                self._show_pending_account_preview()
            account_meta = "{} / {}  •  {}".format(
                self.selected_account_index + 1,
                count,
                _source_badge(account),
            )
            ellipsize_dynamic_text(
                self["account_meta"],
                account_meta,
                fallback_chars=32,
            )
            set_text_if_changed(self["hint"], _("Source status is checked automatically when connecting."))
        else:
            self._welcome_account_card = None
            clear_selection(self)
            set_text_if_changed(self["account_card"], _("No saved source found"))
            set_text_if_changed(self["account_status"], _("Create a new source from the ADD SOURCE panel."))
            self._set_account_preview_line(
                "account_expiry", "", HEALTH_SIGNAL_NEUTRAL
            )
            self._set_account_preview_line(
                "account_connection", "", HEALTH_SIGNAL_NEUTRAL
            )
            set_text_if_changed(self["account_meta"], "{}: 0".format(_("Sources")))
            set_text_if_changed(self["hint"], _("No saved source. Create one from the ADD SOURCE panel."))

        if reload_failed and not getattr(self, "_sources_loading", False):
            ellipsize_dynamic_text(self["hint"], _(SOURCE_LIST_READ_ERROR), fallback_chars=94)
        if not hasattr(self, '_welcome_px'):
            set_text_if_changed(self["connect_button"], _("CONNECT SOURCE"))
            set_text_if_changed(self["accounts_button"], _("MANAGE SOURCES"))
            set_text_if_changed(self["add_button"], _("ADD SOURCE"))
            set_text_if_changed(self["youtube_button"], "YouTube")
            from .matches_text import tr as match_tr
            set_text_if_changed(self["matches_button"], localized_upper(match_tr("Matches")))
            from .welcome_text import fit_action_caption
            unused_w, unused_h, button_px = _scale()
            for name in ("connect_button", "accounts_button", "add_button", "youtube_button", "matches_button"):
                value = self[name].getText()
                set_text_if_changed(self[name], fit_action_caption(self[name], value,
                    preferred_size=font_px(button_px,24), min_size=button_px(20)))

        for index in range(5):
            if self.selected_action == index:
                set_visible(self["focus_{}".format(index)], True)
            else:
                set_visible(self["focus_{}".format(index)], False)
        self._refresh_welcome_chrome()
        self._welcome_account_rendered = True

    def previous_account(self):
        if self.accounts:
            self.selected_account_index = (
                self.selected_account_index - 1
            ) % len(self.accounts)
            self._refresh()
            self._schedule_account_preview_check()

    def next_account(self):
        if self.accounts:
            self.selected_account_index = (
                self.selected_account_index + 1
            ) % len(self.accounts)
            self._refresh()
            self._schedule_account_preview_check()

    def previous_action(self):
        self.selected_action = (self.selected_action - 1) % 5
        if hasattr(self, '_welcome_px') and getattr(self, '_welcome_account_rendered', False):
            self._refresh_welcome_action_focus()
        else:
            self._refresh()

    def next_action(self):
        self.selected_action = (self.selected_action + 1) % 5
        if hasattr(self, '_welcome_px') and getattr(self, '_welcome_account_rendered', False):
            self._refresh_welcome_action_focus()
        else:
            self._refresh()

    def _set_account_preview_line(self, prefix, text, signal_name):
        signal_name = (
            signal_name
            if signal_name in (
                HEALTH_SIGNAL_GREEN,
                HEALTH_SIGNAL_YELLOW,
                HEALTH_SIGNAL_RED,
            )
            else HEALTH_SIGNAL_NEUTRAL
        )
        widgets = {
            HEALTH_SIGNAL_NEUTRAL: prefix,
            HEALTH_SIGNAL_GREEN: "{}_green".format(prefix),
            HEALTH_SIGNAL_YELLOW: "{}_yellow".format(prefix),
            HEALTH_SIGNAL_RED: "{}_red".format(prefix),
        }
        fitted = ellipsize_dynamic_text(
            self[widgets[HEALTH_SIGNAL_NEUTRAL]],
            str(text or ""),
            fallback_chars=52,
        )
        for current_signal, widget_name in widgets.items():
            widget = self[widget_name]
            widget.setText(fitted)
            if current_signal == signal_name:
                set_visible(widget, True)
            else:
                set_visible(widget, False)

    def _show_pending_account_preview(self):
        pending = _("TESTING...")
        self._set_account_preview_line(
            "account_expiry",
            _("Expiry: {}").format(pending),
            HEALTH_SIGNAL_NEUTRAL,
        )
        self._set_account_preview_line(
            "account_connection",
            localized_connection_usage_line(pending),
            HEALTH_SIGNAL_NEUTRAL,
        )

    def _show_unknown_account_preview(self):
        unknown = _("Unknown")
        self._set_account_preview_line(
            "account_expiry",
            _("Expiry: {}").format(unknown),
            HEALTH_SIGNAL_NEUTRAL,
        )
        self._set_account_preview_line(
            "account_connection",
            localized_connection_usage_line(unknown),
            HEALTH_SIGNAL_NEUTRAL,
        )

    def _show_account_preview(self, result):
        expiry = str(getattr(result, "expiry", "") or N_("Unknown"))
        account_status = str(
            getattr(result, "account_status", "") or ""
        )
        expiry_signal = account_expiry_signal(expiry, account_status)
        connection_signal = account_connection_signal(
            getattr(result, "status", ""),
            account_status,
            getattr(result, "active_connections", None),
            getattr(result, "max_connections", None),
        )
        if expiry_signal == HEALTH_SIGNAL_RED:
            connection_signal = HEALTH_SIGNAL_RED
        expiry_text = _localized_runtime_text(expiry)
        if connection_signal == HEALTH_SIGNAL_RED:
            inactive_status = (
                N_("Off")
                if expiry_signal == HEALTH_SIGNAL_RED
                else account_status or getattr(result, "status", "")
            )
            inactive_text = _localized_runtime_text(inactive_status)
            connection_line = _("Account status: {}").format(
                inactive_text or _("Off")
            )
        else:
            connection_text = result.connection_text()
            if connection_text == N_("Unknown"):
                connection_text = _("Unknown")
            connection_line = localized_connection_usage_line(
                connection_text
            )
        self._set_account_preview_line(
            "account_expiry",
            _("Expiry: {}").format(expiry_text),
            expiry_signal,
        )
        self._set_account_preview_line(
            "account_connection",
            connection_line,
            connection_signal,
        )

    def _cancel_account_preview(self):
        self._account_preview_armed = False
        self._account_preview_generation += 1
        _cancel_ui_job(self._account_preview_job)
        self._account_preview_job = None
        self._account_preview_mailbox = None
        stop_timer(self._account_preview_debounce_timer)
        stop_timer(self._account_preview_poll_timer)

    def _account_preview_unavailable(self):
        self._cancel_account_preview()
        if self.accounts and id(self.accounts[self.selected_account_index]) not in self._account_preview_cache:
            self._show_unknown_account_preview()

    def _schedule_account_preview_check(self):
        if getattr(self, "_account_preview_closed", True):
            return
        self._cancel_account_preview()
        if not self.accounts:
            return
        account = self.accounts[self.selected_account_index]
        if _source_type(account) == "m3u":
            self._show_unknown_account_preview()
            return
        self._account_preview_armed = True
        if self._account_preview_poll_timer is None or not start_timer(
            self._account_preview_debounce_timer, WELCOME_ACCOUNT_QUERY_DEBOUNCE_MS,
        ):
            self._account_preview_unavailable()
            return
        if id(account) not in self._account_preview_cache:
            self._show_pending_account_preview()

    def _start_account_preview_check(self):
        if (
            getattr(self, "_account_preview_closed", True)
            or not self._account_preview_armed
            or not self.accounts
        ):
            return
        self._account_preview_armed = False
        account = self.accounts[self.selected_account_index]
        if _source_type(account) == "m3u":
            self._show_unknown_account_preview()
            return
        try:
            job = _UIJobToken(WELCOME_ACCOUNT_QUERY_TIMEOUT_SECONDS)
            self._account_preview_job = job
            mailbox = {"lock": threading.Lock(), "ready": False, "result": None}
            self._account_preview_mailbox = mailbox
            worker = threading.Thread(
                target=GTIPTVPlayerProScreen._run_account_preview_check,
                args=(
                    account,
                    self._account_preview_generation,
                    job,
                    self.account_checker,
                    mailbox,
                ),
                daemon=True,
            )
            if not start_timer(self._account_preview_poll_timer, WELCOME_ACCOUNT_QUERY_POLL_MS):
                self._account_preview_unavailable()
                return
            worker.start()
        except (OSError, RuntimeError, MemoryError):
            self._account_preview_unavailable()

    @staticmethod
    def _run_account_preview_check(account, generation, job, checker, mailbox):
        # Enigma2 can clear a Screen's attributes while a bounded request is
        # still returning. The worker owns only immutable request inputs and
        # its mailbox; it never accesses a closed screen or GUI component.
        try:
            job.check()
            result = _check_account_preview(
                account,
                checker,
                WELCOME_ACCOUNT_QUERY_TIMEOUT_SECONDS,
            )
        except Exception:
            result = ServerHealth(
                N_("Unknown"),
                expiry=N_("Unknown"),
                source_type=_source_type(account),
            )
        with mailbox["lock"]:
            if not job.active():
                return
            mailbox["result"] = (
                generation,
                id(account),
                result,
            )
            mailbox["ready"] = True

    def _poll_account_preview_check(self):
        if getattr(self, "_account_preview_closed", True):
            return
        mailbox = self._account_preview_mailbox
        if mailbox is None:
            return
        with mailbox["lock"]:
            ready = mailbox["ready"]
            payload = mailbox["result"]
            if ready:
                mailbox["result"] = None
                mailbox["ready"] = False
        if not ready:
            job = self._account_preview_job
            if job is None:
                return
            if job.expired():
                self._cancel_account_preview()
                self._show_unknown_account_preview()
                return
            if not start_timer(self._account_preview_poll_timer, WELCOME_ACCOUNT_QUERY_POLL_MS):
                self._account_preview_unavailable()
            return
        self._account_preview_job = None
        self._account_preview_mailbox = None
        if not payload or not self.accounts:
            return
        generation, account_key, result = payload
        selected = self.accounts[self.selected_account_index]
        if (
            generation != self._account_preview_generation
            or account_key != id(selected)
        ):
            return
        self._account_preview_cache[account_key] = result
        self._show_account_preview(result)

    def _stop_account_preview(self):
        if getattr(self, "_account_preview_closed", True):
            return
        self._account_preview_closed = True
        self._cancel_account_preview()
        self._account_preview_debounce_connection = None
        self._account_preview_poll_connection = None
        self._account_preview_debounce_timer = None
        self._account_preview_poll_timer = None

    def _close_welcome(self):
        if getattr(self, "_account_preview_closed", True):
            return
        self._stop_account_preview()
        reader = getattr(self, "_sources_reader", None)
        if reader is not None:
            reader.close()
        self._stop_auto_login()
        self._stop_direct_connection()
        self.close()

    def open_selected(self):
        if self.selected_action == 0:
            if self.accounts:
                self.connect_selected()
            else:
                self.open_add_source()
            return
        if self.selected_action == 1:
            self.open_accounts()
            return
        if self.selected_action == 3:
            self.open_youtube()
            return
        if self.selected_action == 4:
            self.open_matches()
            return
        self.open_add_source()

    def connect_selected(self):
        if getattr(self, "_account_preview_closed", True):
            return
        self._cancel_auto_login_start()
        self._auto_login_attempted = True
        if not self.accounts:
            self.open_accounts()
            return
        if self._direct_connector is not None and self._direct_connector.active:
            set_text_if_changed(self["hint"], _("A source connection is already in progress."))
            return
        account = self.accounts[self.selected_account_index]
        self._start_connection(account)

    def _start_connection(self, account, automatic=False):
        self._cancel_account_preview()
        self._stop_direct_connection()
        if automatic:
            self._set_auto_login_connecting(True, account)
        try:
            self._direct_connector = _DirectAccountConnection(
                self.session,
                account,
                checker=self.account_checker,
                on_started=self._connection_started,
                on_success=self._connection_succeeded,
                on_failure=self._connection_failed,
                on_return=self._connection_returned,
                automatic=automatic,
            )
            self._direct_connector.start()
        except Exception:
            self._stop_direct_connection()
            self._connection_failed(account, ServerHealth(
                "ERROR", detail=N_("The health check could not be completed."),
            ))

    def _connection_returned(self, *args):
        if getattr(self, "_account_preview_closed", True) is not False:
            return
        if args and args[0] is MANAGE_SOURCES_REQUESTED:
            try:
                self.open_accounts()
            except Exception as error:
                log_event("sources", "shortcut-open-failed", error)
                set_text_if_changed(self["hint"], _("Could not open the content list."))
            return
        self.reload_accounts(*args)

    def _connection_started(self, account):
        if getattr(self, "_account_preview_closed", True):
            return
        set_text_if_changed(self["account_status"], _("CONNECTING..."))
        ellipsize_dynamic_text(
            self["hint"],
            _("Checking {}, please wait.").format(
                account.display_name
            ),
            fallback_chars=94,
        )

    def _connection_succeeded(self, account, result):
        del result
        if getattr(self, "_account_preview_closed", True):
            return
        if self._auto_login_connecting:
            self._set_auto_login_connecting(False)
        set_text_if_changed(self["account_status"], _("CONNECTED"))
        ellipsize_dynamic_text(
            self["hint"],
            _("Connected to {}; opening the dashboard.").format(
                account.display_name
            ),
            fallback_chars=94,
        )

    def _connection_failed(self, account, result):
        if getattr(self, "_account_preview_closed", True):
            return
        if self._auto_login_connecting:
            self._set_auto_login_connecting(False)
        ellipsize_dynamic_text(
            self["account_status"],
            _localized_runtime_text(result.status),
            fallback_chars=42,
        )
        ellipsize_dynamic_text(
            self["hint"],
            _("Could not connect to {}: {}").format(
                account.display_name,
                _localized_runtime_text(
                    getattr(result, "dns_warning", "") or result.detail or result.status
                ),
            ),
            fallback_chars=94,
        )

    def _stop_direct_connection(self):
        if self._direct_connector is not None:
            self._direct_connector.stop()

    def _set_remote_actions_enabled(self, enabled):
        action_map = self["actions"]
        set_enabled = getattr(action_map, "setEnabled", None)
        if set_enabled is not None:
            set_enabled(bool(enabled) and not self._auto_login_connecting)

    def _begin_child_screen(self):
        if getattr(self, "_account_preview_closed", True):
            return False
        if self._child_screen_open:
            set_text_if_changed(self["hint"], _("Close the open screen before opening another one."))
            return False
        self._cancel_auto_login_start()
        self._auto_login_attempted = True
        self._child_screen_open = True
        self._set_remote_actions_enabled(False)
        return True

    def _child_screen_closed(self, callback, *args):
        if getattr(self, "_account_preview_closed", True):
            return
        self._child_screen_open = False
        self._set_remote_actions_enabled(True)
        if callback is not None:
            callback(*args)

    def _open_child_screen(self, screen, callback=None, *args):
        if not self._begin_child_screen():
            return False
        try:
            if hasattr(self.session, "openWithCallback"):
                self.session.openWithCallback(
                    lambda *result: self._child_screen_closed(
                        callback,
                        *result
                    ),
                    screen,
                    *args
                )
            else:
                dialog = self.session.open(screen, *args)
                on_close = getattr(dialog, "onClose", None)
                if on_close is not None:
                    on_close.append(
                        lambda: self._child_screen_closed(callback)
                    )
                else:
                    self._child_screen_closed(None)
        except Exception:
            self._child_screen_closed(None)
            raise
        return True

    def open_accounts(self):
        self.selected_action = 1
        self._refresh()
        return self._open_child_screen(
            GTManageSourcesScreen,
            self.reload_accounts,
        )

    def open_add_source(self):
        self.selected_action = 2
        self._refresh()
        return self._open_child_screen(
            GTAddSourceTypeScreen,
            self._source_type_selected,
        )

    def open_add_account(self):
        """Compatibility entry point used by older screen integrations."""
        return self.open_add_source()

    def _source_type_selected(self, source_type=None):
        if source_type is MANAGE_SOURCES_REQUESTED:
            return self._connection_returned(source_type)
        source_type = str(source_type or "").lower()
        if source_type == "xtream":
            screen = GTAddAccountScreen
        elif source_type == "m3u":
            screen = GTAddM3USourceScreen
        elif source_type == "stalker":
            screen = GTAddStalkerSourceScreen
        else:
            self.reload_accounts()
            return False
        return self._open_child_screen(
            screen,
            self.reload_accounts,
        )

    def open_settings(self):
        return self._open_child_screen(
            GTPlayerSettingsScreen,
            self.reload_accounts,
        )

    def open_youtube(self):
        from .youtube_ui import GTYouTubeSearchScreen
        self.selected_action = 3
        self._refresh()
        return self._open_child_screen(GTYouTubeSearchScreen)


    def open_matches(self):
        from .matches_ui import GTMatchesSourceScreen
        self.selected_action = 4
        self._refresh()
        self._cancel_account_preview()
        return self._open_child_screen(
            GTMatchesSourceScreen, lambda *result: self._schedule_account_preview_check()
        )
