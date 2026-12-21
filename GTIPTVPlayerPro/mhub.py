# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later
"""Native live and on-demand catalogues from user-configured mHub v2 sources."""

import hashlib
import json
import math
import re
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from fnmatch import fnmatchcase
from urllib.parse import quote, urlencode, urljoin, urlsplit, urlunsplit

from . import PLUGIN_VERSION
from .category_visibility import category_ids_visible, hidden_category_match_ids
from .content_sort import (
    INCOMPLETE, NO_DATES, SAVE_ERROR, VOD_LABELS, SortStore, SortUnavailable,
    date_value, normalized_name, preference_scope, release_year,
)
from .content import (
    LIVE_SEARCH_RESULT_LIMIT,
    ContentCategory,
    ContentError,
    ContentItem,
    EPGEvent,
    MovieInfo,
    MovieSearchPage,
    SeriesInfo,
    _bounded_provider_integer,
    _movie_search_text,
    _validate_provider_json_depth,
    channel_name_matcher,
)
from .i18n import N_, _, device_language
from .network_security import (
    NetworkSecurityError,
    fetch_public_url,
    resolve_public_addresses,
    validate_public_url_syntax,
)


MANIFEST_FILE = "mhub-addon.json"
DEFAULT_TIMEOUT = 12
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_PROVIDER_ENTRIES = 8
MAX_CATEGORIES = 500
MAX_ITEMS_PER_PAGE = 8192
MAX_CATALOG_ITEMS = 20000
MAX_CATALOG_PAGES = 128
MAX_CATALOG_BYTES = 12 * 1024 * 1024
MAX_OPEN_CATEGORIES = 4
INITIAL_ITEMS = 36
MORE_ITEMS = 60
CONTENT_TYPES = {"live": "live", "movie": "video", "series": "series"}
MAX_EPISODES = 2000
MAX_SEASON_PAGES = 32
MAX_VOD_DETAILS = 8
MAX_RESOLVER_PATTERNS = 128

_VOD_GENRE_MESSAGES = {
    "action": N_("Action (genre)"),
    "adventure": N_("Adventure (genre)"),
    "animation": N_("Animation (genre)"),
    "comedy": N_("Comedy (genre)"),
    "crime": N_("Crime (genre)"),
    "documentary": N_("Documentary (genre)"),
    "drama": N_("Drama (genre)"),
    "family": N_("Family (genre)"),
    "fantasy": N_("Fantasy (genre)"),
    "history": N_("History (genre)"),
    "horror": N_("Horror (genre)"),
    "music": N_("Music (genre)"),
    "mystery": N_("Mystery (genre)"),
    "romance": N_("Romance (genre)"),
    "science fiction": N_("Science Fiction (genre)"),
    "tv movie": N_("TV Movie (genre)"),
    "thriller": N_("Thriller (genre)"),
    "war": N_("War (genre)"),
    "western": N_("Western (genre)"),
    "action & adventure": N_("Action & Adventure (genre)"),
    "kids": N_("Kids (genre)"),
    "news": N_("News (genre)"),
    "reality": N_("Reality (genre)"),
    "sci-fi & fantasy": N_("Sci-Fi & Fantasy (genre)"),
    "soap": N_("Soap (genre)"),
    "talk": N_("Talk (genre)"),
    "war & politics": N_("War & Politics (genre)"),
}


def _genre_label(name):
    message = _VOD_GENRE_MESSAGES.get(name.casefold())
    if message is None:
        return name
    translated = _(message)
    return name if translated == message else translated


def _text(value, maximum=180):
    if not isinstance(value, str):
        return ""
    return "".join(
        " " if ord(character) < 32 or 127 <= ord(character) <= 159 else
        "\ufffd" if 0xD800 <= ord(character) <= 0xDFFF else character
        for character in value[:maximum]
    ).strip()


def _identifier(value, maximum=256):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if len(value) > maximum or any(ord(character) < 32 or 0xD800 <= ord(character) <= 0xDFFF
                                   for character in value):
        return ""
    return "" if value in (".", "..") else value


def _list(value):
    return value if isinstance(value, list) else []


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _public_url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(
        ord(character) <= 32 or ord(character) >= 127 or character in "\\|"
        for character in value
    ):
        raise NetworkSecurityError()
    result = validate_public_url_syntax(value)
    if "%" in urlsplit(result["url"]).netloc:
        raise NetworkSecurityError()
    return result


def _asset_url(base, value):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return ""
    try:
        return _public_url(urljoin(base, value))["url"]
    except (NetworkSecurityError, ValueError):
        return ""


def _stable_id(*parts):
    data = json.dumps(parts, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("ascii")).hexdigest()[:32]


def _playback_error():
    return ContentError(N_("Could not create the stream URL"), ContentError.PLAYBACK_URL)


def _access_error(status=None):
    return ContentError(N_("Server denied access to content"), ContentError.ACCESS_DENIED, status)


def _response_error():
    return ContentError(N_("Server returned an invalid content response"), ContentError.INVALID_RESPONSE)


def _number(value, maximum):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,8}", value):
        value = int(value)
    return value if type(value) is int and 0 <= value <= maximum else None


def _vod_metadata(provider, raw, kind):
    images = _mapping(raw.get("images"))
    ratings = _mapping(raw.get("ratings"))
    rating = ratings.get("tmdb", ratings.get("imdb"))
    runtime = _number(raw.get("runtime"), 864000)
    ids = _mapping(raw.get("ids"))
    return {
        "title": _text(raw.get("name")),
        "plot": _text(raw.get("description"), 4000),
        "rating": str(rating) if type(rating) in (int, float) and 0 <= rating <= 10 else "",
        "year": _text(raw.get("releaseDate"), 10)[:4],
        "duration": str(runtime // 60) if runtime else "",
        "genre": ", ".join(_genre_label(name) for name in
                           (_text(value, 50) for value in _list(raw.get("genres"))[:8]) if name),
        "director": ", ".join(filter(None, (_text(_mapping(person).get("name"), 80)
                                            for person in _list(raw.get("director") or raw.get("author"))[:6]))),
        "cast": ", ".join(filter(None, (_text(_mapping(person).get("name"), 80)
                                        for person in _list(raw.get("cast"))[:8]))),
        "cover": next((url for url in (
            _asset_url(provider.manifest_url, images.get(key)) for key in ("poster", "thumbnail", "logo")
        ) if url), ""),
        "backdrop": _asset_url(provider.manifest_url, images.get("backdrop")),
        "tmdb_id": _identifier(ids.get("tmdb"), 32) if kind != "episode" else "",
        "imdb_id": _identifier(ids.get("imdb"), 32),
    }


def _playback_header_suffix(value):
    """Return native playback options, or None for an unsupported stream."""
    if value.get("drm") or value.get("licenseUrl") or value.get("licenseServer"):
        return None
    headers = value.get("headers")
    if headers in (None, {}):
        return ""
    if not isinstance(headers, dict) or len(headers) != 1:
        return None
    name, user_agent = next(iter(headers.items()))
    if not isinstance(name, str) or name.lower() != "user-agent":
        return None
    # ServiceMP3 reads the fragment literally. ServiceApp may decode it first.
    if not isinstance(user_agent, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9 ._()/;,:-]{0,511}", user_agent,
    ):
        return None
    return "#User-Agent=" + user_agent.rstrip()


@dataclass(frozen=True)
class _Provider:
    manifest_url: str
    catalogues: tuple
    resources: frozenset
    prefixes: tuple
    patterns: tuple
    types: frozenset

    def url(self, path, parameters):
        manifest = urlsplit(self.manifest_url)
        base = manifest.path.rsplit("/", 1)[0]
        return urlunsplit((manifest.scheme, manifest.netloc, base + "/" + path, urlencode(parameters), ""))


@dataclass(frozen=True)
class _Category:
    provider: _Provider
    catalogue_id: str
    name: str
    filters: tuple = ()
    content_type: str = "live"
    searchable: bool = False
    added_order: bool = False

    @property
    def key(self):
        parts = (self.provider.manifest_url, self.catalogue_id, self.filters)
        return _stable_id(*parts) if self.content_type == "live" else _stable_id(self.content_type, *parts)


@dataclass
class _Page:
    values: list = field(default_factory=list)
    pending: deque = field(default_factory=deque)
    seen_ids: set = field(default_factory=set)
    seen_cursors: set = field(default_factory=set)
    epg: dict = field(default_factory=dict)
    next_cursor: str = ""
    page_count: int = 0
    bytes_loaded: int = 0
    end: bool = False
    incomplete: bool = False
    remote_added: bool = False


@dataclass
class _VodSearch:
    query: str
    terms: tuple
    catalogues: deque
    values: list = field(default_factory=list)
    stream_ids: set = field(default_factory=set)
    current: tuple = None
    page_count: int = 0
    bytes_loaded: int = 0
    successful: bool = False
    incomplete: bool = False
    error: ContentError = None


class MHubContentClient:
    source_type = "mhub"
    source_label = "mHub"
    capabilities = frozenset(("live", "epg", "search", "movie", "series"))
    async_playback_resolution = True
    vod_service_type = 5002

    def __init__(self, account, timeout=DEFAULT_TIMEOUT, fetcher=None, resolver=None):
        self.account = account
        try:
            self._manifest_url = _public_url(account.location)["url"]
        except (AttributeError, NetworkSecurityError) as error:
            raise _response_error() from error
        self.timeout = float(timeout)
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError(N_("Request timed out"))
        self._fetcher = fetcher or fetch_public_url
        self._resolver = resolver
        self._local = threading.local()
        self._catalogue_lock = threading.Lock()
        self._page_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._providers = None
        self._categories = {}
        self._first_pages = {}
        self._pages = OrderedDict()
        self._vod_details = OrderedDict()
        self._vod_search_pages = {}
        self._vod_search_features = {}

    def supports(self, capability):
        return str(capability or "").strip().lower() in self.capabilities

    @contextmanager
    def request_scope(self, cancel_event=None, deadline=None, timeout=None):
        previous = getattr(self._local, "scope", None)
        if cancel_event is None:
            cancel_event = previous[0] if previous else threading.Event()
        try:
            scope_timeout = self.timeout if timeout is None else min(float(timeout), self.timeout)
            scope_deadline = time.monotonic() + scope_timeout
            if deadline is not None:
                scope_deadline = min(float(deadline), scope_deadline)
            if not math.isfinite(scope_deadline):
                raise ValueError()
        except (TypeError, ValueError, OverflowError) as error:
            raise ContentError(N_("Request timed out"), ContentError.DEADLINE) from error
        if previous:
            scope_deadline = min(scope_deadline, previous[1])
        self._local.scope = cancel_event, scope_deadline
        try:
            self._check_scope()
            yield self
        finally:
            self._local.scope = previous

    def _check_scope(self):
        event, deadline = self._local.scope
        if event.is_set():
            raise ContentError(N_("Request cancelled"), ContentError.CANCELLED)
        if deadline <= time.monotonic():
            raise ContentError(N_("Request timed out"), ContentError.DEADLINE)
        return event, deadline

    @contextmanager
    def _locked(self, lock):
        while True:
            unused_event, deadline = self._check_scope()
            if lock.acquire(timeout=max(0, min(0.05, deadline - time.monotonic()))):
                break
        try:
            self._check_scope()
            yield
        finally:
            lock.release()

    @staticmethod
    def _verify_type(content_type):
        if content_type not in CONTENT_TYPES:
            raise ContentError(N_("Unsupported content type"), ContentError.UNSUPPORTED_TYPE)

    def _request_json(self, url):
        event, deadline = self._check_scope()
        try:
            url = _public_url(url)["url"]
            body, unused_headers, final_url = self._fetcher(
                url,
                maximum=MAX_JSON_BYTES,
                timeout=max(0.001, deadline - time.monotonic()),
                accept="application/json",
                user_agent="GT-IPTV-Player-Pro/{}".format(PLUGIN_VERSION),
                resolver=self._resolver,
                cancel_event=event,
            )
            final_url = _public_url(final_url)["url"]
        except (NetworkSecurityError, OSError) as error:
            self._check_scope()
            status = getattr(error, "status", getattr(error, "code", None))
            if status in (401, 403, 428):
                raise _access_error(status) from error
            if status == 429:
                raise ContentError(
                    N_("Server request limit reached"), ContentError.RATE_LIMITED, status
                ) from error
            if status is not None:
                raise ContentError(
                    _(N_("Server returned HTTP {}")).format(status), ContentError.HTTP_ERROR, status
                ) from error
            raise ContentError(N_("Could not connect to the content server"), ContentError.CONNECTION) from error
        if not isinstance(body, (bytes, str)) or len(body) > MAX_JSON_BYTES:
            raise ContentError(N_("Server content list is too large"), ContentError.RESPONSE_TOO_LARGE)
        try:
            payload = json.loads(body, parse_int=_bounded_provider_integer)
            _validate_provider_json_depth(payload)
        except (TypeError, ValueError, RecursionError) as error:
            raise _response_error() from error
        self._check_scope()
        if not isinstance(payload, dict):
            raise _response_error()
        if "clientFetch" in payload or payload.get("error") in (
            "identity_required", "entitlement_required", "config_required"
        ):
            raise _access_error()
        return payload, final_url, len(body)

    @staticmethod
    def _provider(payload, manifest_url):
        if payload.get("specVersion") != 2 or not _identifier(payload.get("id")) or not _text(payload.get("name")):
            raise _response_error()
        if payload.get("identity") == "required":
            raise _access_error()
        resources = frozenset(
            value for value in _list(payload.get("resources"))
            if value in ("catalog", "item", "source", "resolve")
        )
        types = frozenset(
            kind for kind in _list(payload.get("types")) if kind in CONTENT_TYPES.values()
        )
        catalogues = ()
        if "catalog" in resources:
            catalogues = tuple(
                entry for entry in _list(payload.get("catalogs"))[:MAX_CATEGORIES]
                if isinstance(entry, dict) and isinstance(entry.get("type"), str) and entry["type"] in types
                and _identifier(entry.get("id")) and _text(entry.get("name"))
            )
        prefixes = tuple(
            value for value in (_identifier(entry, 64) for entry in _list(payload.get("idPrefixes"))[:32])
            if value and ":" not in value
        )
        patterns = tuple(
            value for value in (_identifier(entry, 512)
                                for entry in _list(payload.get("urlPatterns"))[:MAX_RESOLVER_PATTERNS])
            if value
        )
        return _Provider(manifest_url, catalogues, resources, prefixes, patterns, types)

    def _language_parameters(self):
        return {"language": device_language().replace("_", "-")}

    def _manifest(self, url):
        split = urlsplit(url)
        parts = [split.query, urlencode(self._language_parameters())]
        request_url = urlunsplit((split.scheme, split.netloc, split.path, "&".join(filter(None, parts)), ""))
        payload, final_url, unused_size = self._request_json(request_url)
        final = urlsplit(final_url)
        # Redirects may serve the manifest under another file name. All
        # resource requests are relative to the final manifest's directory.
        return payload, urlunsplit((final.scheme, final.netloc, final.path, "", ""))

    @staticmethod
    def _manifest_links(payload, manifest_url, repository=False):
        key = "addons" if repository else "requires"
        for entry in _list(payload.get(key))[:MAX_CATEGORIES]:
            if isinstance(entry, dict):
                if entry.get("enabled", not repository) is not True:
                    continue
                entry = entry.get("url")
            elif repository:
                continue
            base = _identifier(entry, 2048)
            if not base:
                continue
            try:
                child = urlsplit(urljoin(manifest_url, base))
                path = child.path.rstrip("/")
                if not path.endswith("/" + MANIFEST_FILE):
                    path += "/" + MANIFEST_FILE
                yield _public_url(urlunsplit(child._replace(path=path)))["url"]
            except (NetworkSecurityError, ValueError):
                continue

    def _load_providers(self):
        payload, manifest_url = self._manifest(self._manifest_url)
        repository = "addons" in payload
        if repository and (payload.get("specVersion") != 2 or not isinstance(payload["addons"], list)):
            raise _response_error()
        providers = [] if repository else [self._provider(payload, manifest_url)]
        pending = deque(self._manifest_links(payload, manifest_url, repository))
        visited = {self._manifest_url, manifest_url}
        first_error = None
        requests = 0
        has_catalogue = any(provider.catalogues for provider in providers)
        while pending and requests < MAX_PROVIDER_ENTRIES:
            url = pending.popleft()
            visit_key = urlunsplit(urlsplit(url)._replace(query="", fragment=""))
            if url in visited or visit_key in visited:
                continue
            visited.update((url, visit_key))
            requests += 1
            # Leave time for siblings and for opening an already usable
            # catalogue when an optional manifest server does not respond.
            unused_event, deadline = self._check_scope()
            remaining = deadline - time.monotonic()
            slots = min(len(pending) + 1, MAX_PROVIDER_ENTRIES - requests + 1)
            if has_catalogue:
                slots = max(2, slots)
            try:
                with self.request_scope(timeout=remaining / slots):
                    result, final_url = self._manifest(url)
                if "addons" in result or any(provider.manifest_url == final_url for provider in providers):
                    continue
                provider = self._provider(result, final_url)
                providers.append(provider)
                has_catalogue = has_catalogue or bool(provider.catalogues)
                visited.add(final_url)
                pending.extend(self._manifest_links(result, final_url))
            except ContentError as error:
                if error.reason == ContentError.CANCELLED:
                    raise
                self._check_scope()
                if first_error is None:
                    first_error = error
        if not has_catalogue and first_error is not None:
            raise first_error
        return tuple(providers)

    def _ensure_providers(self):
        # Publish the validated providers and their capabilities together.
        if self._providers is None:
            providers = self._load_providers()
            kinds = {
                kind for kind, native in CONTENT_TYPES.items()
                if any(entry["type"] == native for provider in providers for entry in provider.catalogues)
            }
            if "live" in kinds:
                kinds.update(("epg", "search"))
            self._check_scope()
            self._providers = providers
            self.capabilities = frozenset(kinds)
        return self._providers

    def discover_capabilities(self):
        with self.request_scope(), self._locked(self._catalogue_lock):
            self._ensure_providers()
            return self.capabilities

    @staticmethod
    def _filter_categories(category, features):
        for option in _list(_mapping(features).get("filter"))[:16]:
            option = _mapping(option)
            key = _identifier(option.get("id"), 64)
            options = ("country", "countries", "group") if category.content_type == "live" else ("genre",)
            if key.lower() not in options:
                continue
            for value in _list(option.get("values"))[:MAX_CATEGORIES]:
                value = _mapping(value)
                name = _text(value.get("name"))
                code = _identifier(value.get("id"), 128)
                if code and name:
                    yield _Category(category.provider, category.catalogue_id, name, ((key, code),), category.content_type,
                                    added_order=category.added_order)

    def load_categories(self, content_type):
        self._verify_type(content_type)
        with self.request_scope(), self._locked(self._catalogue_lock):
            if content_type not in self._categories:
                providers = self._ensure_providers()
                catalogues = [
                    (provider, entry) for provider in providers for entry in provider.catalogues
                    if entry["type"] == CONTENT_TYPES[content_type]
                ][:MAX_CATEGORIES]
                categories = OrderedDict()
                first_pages = {}
                filters = []
                for provider, entry in catalogues:
                    features = _mapping(entry.get("features"))
                    category = _Category(provider, _identifier(entry["id"]), _text(entry["name"]),
                                         content_type=content_type, searchable=features.get("search") is True,
                                         added_order=content_type != "live" and features.get("gtAddedOrder") is True)
                    categories[category.key] = category
                    declared_filters = list(self._filter_categories(category, features))
                    if content_type == "live" and len(catalogues) == 1 and not declared_filters:
                        first_page = self._fetch_page(category, "")
                        first_pages[category.key] = first_page
                        declared_filters = self._filter_categories(category, first_page[0].get("features"))
                    filters.extend(declared_filters)
                for filtered in filters:
                    if len(categories) >= MAX_CATEGORIES:
                        break
                    categories[filtered.key] = filtered
                self._check_scope()
                self._first_pages.update(first_pages)
                self._categories[content_type] = categories
            categories = []
            for category in self._categories[content_type].values():
                name = category.name
                if content_type != "live":
                    name = _genre_label(name) if category.filters else _(name)
                categories.append(ContentCategory(category.key, name))
            return categories

    def _fetch_page(self, category, cursor, search="", *, remote_added=False):
        parameters = self._language_parameters()
        if cursor:
            parameters["cursor"] = cursor
        if search:
            parameters["search"] = search
        if remote_added:
            parameters["sort"] = "added"
        for name, value in category.filters:
            parameters["filter[{}]".format(name)] = value
        path = "catalog/{}/{}.json".format(
            CONTENT_TYPES[category.content_type], quote(category.catalogue_id, safe="")
        )
        url = category.provider.url(path, parameters)
        payload, unused_url, size = self._request_json(url)
        if not isinstance(payload.get("items"), list):
            raise _response_error()
        if remote_added and _mapping(payload.get("features")).get("gtOrder") != "added":
            raise _response_error()
        if len(payload["items"]) > MAX_ITEMS_PER_PAGE:
            raise ContentError(N_("Server content list is too large"), ContentError.RESPONSE_TOO_LARGE)
        if category.content_type != "live" and not category.filters and not cursor and not search:
            features = payload.get("features")
            if isinstance(features, dict):
                self._vod_search_features[category.key] = features.get("search") is True
        return payload, size

    def _get_category(self, content_type, category_id):
        if content_type not in self._categories:
            self.load_categories(content_type)
        categories = self._categories[content_type]
        if not category_id:
            return next(iter(categories.values()), None)
        return categories.get(str(category_id))

    def _fetch_next_page(self, category, page, *, keep_first_page=False, search="", remaining_bytes=MAX_CATALOG_BYTES):
        first_page = self._first_pages.get(category.key) if page.page_count == 0 and not search else None
        payload, size = first_page or self._fetch_page(category, page.next_cursor, search,
                                                      remote_added=page.remote_added)
        if size > remaining_bytes or page.bytes_loaded + size > MAX_CATALOG_BYTES:
            with self._state_lock:
                page.end = page.incomplete = True
            return
        incoming = []
        incoming_ids = set()
        remaining = MAX_CATALOG_ITEMS - len(page.seen_ids)
        for index, item in enumerate(payload["items"]):
            if index % 64 == 0:
                self._check_scope()
            item = _mapping(item)
            item_id = _identifier(item.get("id"))
            if not item_id or item.get("type") != CONTENT_TYPES[category.content_type] or item.get("directory"):
                continue
            if item_id in page.seen_ids or item_id in incoming_ids:
                continue
            incoming_ids.add(item_id)
            incoming.append(item)
            if len(incoming) >= remaining:
                break
        cursor = _identifier(payload.get("nextCursor"), 512)
        self._check_scope()
        with self._state_lock:
            if not keep_first_page:
                self._first_pages.pop(category.key, None)
            page.seen_ids.update(incoming_ids)
            page.pending.extend(incoming)
            page.page_count += 1
            page.bytes_loaded += size
            page.incomplete = (len(page.seen_ids) >= MAX_CATALOG_ITEMS
                               or bool(cursor and (cursor in page.seen_cursors or page.page_count >= MAX_CATALOG_PAGES)))
            page.end = not cursor or page.incomplete
            page.next_cursor = cursor
            if not page.end:
                page.seen_cursors.add(cursor)

    def _item(self, category, raw):
        if category.content_type != "live":
            return self._vod_item(category.provider, category.content_type, raw, category.key)
        stream_id = _stable_id(category.provider.manifest_url, raw["id"].strip())
        images = _mapping(raw.get("images"))
        base = category.provider.manifest_url
        logo = _asset_url(base, images.get("logo")) or _asset_url(base, images.get("poster"))
        item = ContentItem("live", stream_id, _text(raw.get("name")), category.key, icon=logo)
        item._mhub_owner = self
        item._mhub_provider = category.provider
        item._mhub_item = raw
        return item

    def _fill_page(self, category, page, limit, search=""):
        attempts = 0
        while not page.pending and not page.end and attempts < 4:
            self._fetch_next_page(category, page, search=search)
            attempts += 1
        self._check_scope()
        with self._state_lock:
            added = [self._item(category, page.pending.popleft()) for _ in range(min(limit, len(page.pending)))]
            page.values.extend(added)
            if category.content_type == "live":
                page.epg.update((item.stream_id, item._mhub_item["epg"]) for item in added
                                if isinstance(item._mhub_item.get("epg"), list))
        return added

    def _sort_scope(self, category):
        from .playback import resume_account_scope
        return preference_scope(resume_account_scope(self), category.content_type, category.key)

    def _ordered_vod_page(self, category, mode):
        """Prepare an independent page. Never reorder a visible page or its cursor in place."""
        remote_added = mode == "added" and category.added_order
        if mode == "provider" or remote_added:
            page = _Page(remote_added=remote_added)
        else:
            # Sorting the 36 display rows alone mixes orders when the next window arrives.
            # Reuse the raw catalogue rows, with the same request, page and byte limits.
            page = self._catalogue_snapshot(category)
            while not page.end:
                self._check_scope()
                self._fetch_next_page(category, page, keep_first_page=True)
            if page.incomplete:
                raise SortUnavailable(INCOMPLETE)
            has_date = False
            added_fields = ("addedAt", "dateAdded", "added", "date_added", "added_at",
                            "createdAt", "created_at", "created")
            year_fields = ("releaseDate", "release_date", "year", "first_air_date", "release_year")
            def key(raw):
                nonlocal has_date
                self._check_scope()
                name = normalized_name(_text(raw.get("name")))
                if mode in ("alpha", "alpha_desc"):
                    return name
                value = 0
                for field in (year_fields if mode == "year" else added_fields):
                    value = date_value(raw.get(field), year_only=mode == "year")
                    if value:
                        if mode == "year":
                            value = release_year(value)
                        if value:
                            has_date = True
                            break
                return (not value, -value, name)
            rows = sorted(page.pending, key=key, reverse=mode == "alpha_desc")
            if mode in ("added", "year") and not has_date:
                raise SortUnavailable(NO_DATES)
            page.pending = deque(rows)
        self._fill_page(category, page, INITIAL_ITEMS)
        if page.incomplete and not page.values:
            raise SortUnavailable(INCOMPLETE)
        return page

    def _cache_page(self, key, page):
        with self._state_lock:
            self._pages[key] = page
            self._pages.move_to_end(key)
            while len(self._pages) > MAX_OPEN_CATEGORIES:
                self._pages.popitem(last=False)

    def sort_vod(self, content_type, category_id, mode):
        """Commit the preference only once the requested order is available."""
        if content_type not in ("movie", "series") or mode not in VOD_LABELS:
            raise SortUnavailable(INCOMPLETE)
        with self.request_scope(), self._locked(self._page_lock):
            category = self._get_category(content_type, category_id)
            if category is None:
                raise SortUnavailable(INCOMPLETE)
            page = self._ordered_vod_page(category, mode)
            self._check_scope()
            if not page.values:
                raise SortUnavailable(INCOMPLETE)
            if not SortStore().save(self._sort_scope(category), mode):
                raise SortUnavailable(SAVE_ERROR)
            self._cache_page(category.key, page)

    def load_items(self, content_type, category_id=""):
        self._verify_type(content_type)
        with self.request_scope(), self._locked(self._page_lock):
            category = self._get_category(content_type, category_id)
            if category is None:
                return []
            key = category.key
            page = self._pages.get(key)
            if page is None:
                if content_type != "live":
                    mode = SortStore().load(self._sort_scope(category))
                    if mode in VOD_LABELS and mode != "provider":
                        try:
                            page = self._ordered_vod_page(category, mode)
                        except (ContentError, SortUnavailable):
                            # A temporarily unavailable order must not block browsing or
                            # overwrite the saved choice. Respect cancellation and deadline.
                            self._check_scope()
                if page is None:
                    page = _Page()
                    self._fill_page(category, page, INITIAL_ITEMS)
                self._cache_page(key, page)
            else:
                with self._state_lock:
                    self._pages.move_to_end(key)
            return list(page.values)

    def load_more_items(self, content_type, category_id=""):
        self._verify_type(content_type)
        with self.request_scope():
            self.load_items(content_type, category_id)
            with self._locked(self._page_lock):
                category = self._get_category(content_type, category_id)
                page = self._pages.get(category.key) if category else None
                return self._fill_page(category, page, MORE_ITEMS) if page is not None else []

    def search_live_channels(self, query, category_id="", hidden_category_ids=None):
        """Find matching channels throughout the selected live catalogue."""
        matches = channel_name_matcher(query)
        if matches is None:
            return []
        hidden = hidden_category_match_ids((), hidden_category_ids)
        with self.request_scope():
            category = self._get_category("live", category_id)
            if category is None or not category_ids_visible((category.key,), hidden, category.key):
                return []

            # Search from the latest complete snapshot of the browsing pages.
            # Keep the original cursor and pending rows available to the list.
            page = self._catalogue_snapshot(category)

            results = []
            while True:
                self._check_scope()
                for index, raw in enumerate(page.pending):
                    if index % 64 == 0:
                        self._check_scope()
                    if matches(_text(raw.get("name"))):
                        results.append(self._item(category, raw))
                        if len(results) == LIVE_SEARCH_RESULT_LIMIT:
                            return results
                if page.end:
                    return results
                page.pending.clear()
                self._fetch_next_page(category, page, keep_first_page=True)

    def _catalogue_snapshot(self, category):
        page = _Page()
        with self._state_lock:
            cached = self._pages.get(category.key)
            if cached is not None:
                page.pending.extend(item._mhub_item for item in cached.values)
                page.pending.extend(cached.pending)
                page.seen_ids = cached.seen_ids.copy()
                page.seen_cursors = cached.seen_cursors.copy()
                page.next_cursor = cached.next_cursor
                page.page_count = cached.page_count
                page.bytes_loaded = cached.bytes_loaded
                page.end = cached.end
                page.incomplete = cached.incomplete
                page.remote_added = cached.remote_added
        return page

    def has_more_items(self, content_type, category_id=""):
        self._verify_type(content_type)
        categories = self._categories.get(content_type)
        if not categories:
            return False
        key = str(category_id or "") or next(iter(categories))
        with self._state_lock:
            page = self._pages.get(key)
            return bool(page and (page.pending or not page.end))

    def _vod_item(self, provider, kind, raw, category_id="", parent=None, season=None, episode=None):
        metadata = _vod_metadata(provider, raw, "episode" if parent else kind)
        if parent is None:
            identity = (provider.manifest_url, kind, _identifier(raw.get("id")))
        else:
            identity = (parent.stream_id, season, episode)
        stream_id = str(int(_stable_id(*identity), 16))
        item = ContentItem(
            kind, stream_id, metadata["title"], category_id,
            icon=metadata["cover"], year=metadata["year"], rating=metadata["rating"],
            plot=metadata["plot"], duration=metadata["duration"], tmdb_id=metadata["tmdb_id"],
            imdb_id=metadata["imdb_id"], parent_id=parent.stream_id if parent else "",
            season="" if season is None else str(season),
            episode="" if episode is None else str(episode),
        )
        item._mhub_owner = self
        item._mhub_provider = provider
        item._mhub_item = raw
        if parent is not None:
            item.favorite_parent = parent
        return item

    def _find_vod_item(self, kind, stream_id):
        stream_id = str(stream_id)
        with self._state_lock:
            pages = tuple(self._pages.values()) + tuple(self._vod_search_pages.values())
            for page in pages:
                for item in page.values:
                    if item.content_type == kind and item.stream_id == stream_id:
                        return item
        raise ContentError(N_("Invalid playback item"), ContentError.INVALID_PLAYBACK_ITEM)

    def _vod_details_for(self, item):
        key = item.content_type, item.stream_id
        with self._state_lock:
            if key in self._vod_details:
                self._vod_details.move_to_end(key)
                return self._vod_details[key]
        provider = item._mhub_provider
        raw = item._mhub_item
        item_id = _identifier(raw.get("id"))
        if item_id and "item" in provider.resources:
            path = "item/{}/{}.json".format(CONTENT_TYPES[item.content_type], quote(item_id, safe=":"))
            details = self._get_optional(provider, path)
            if details:
                identifiers = dict(_mapping(raw.get("ids")))
                identifiers.update((key, value) for key, value in _mapping(details.get("ids")).items()
                                   if _identifier(value))
                raw = dict(raw, **details)
                raw["ids"] = identifiers
        self._check_scope()
        with self._state_lock:
            self._vod_details[key] = raw
            self._vod_details.move_to_end(key)
            while len(self._vod_details) > MAX_VOD_DETAILS:
                self._vod_details.popitem(last=False)
        return raw

    def load_vod_info(self, stream_id):
        with self.request_scope():
            item = self._find_vod_item("movie", stream_id)
            return MovieInfo(**_vod_metadata(item._mhub_provider, self._vod_details_for(item), "movie"))

    def load_series_summary(self, stream_id):
        with self.request_scope():
            item = self._find_vod_item("series", stream_id)
            values = _vod_metadata(item._mhub_provider, item._mhub_item, "series")
            values.pop("duration")
            return SeriesInfo(**values)

    def _season_items(self, provider, season):
        kind = season.get("type")
        catalogue_id = _identifier(season.get("id") or season.get("catalogId"))
        items = season.get("items")
        cursor = _identifier(season.get("nextCursor"), 512)
        seen = set()
        for unused in range(MAX_SEASON_PAGES):
            self._check_scope()
            if isinstance(items, list):
                yield from items[:MAX_EPISODES]
                if not cursor:
                    return
            if kind not in ("video", "series") or not catalogue_id or cursor in seen:
                return
            seen.add(cursor)
            path = "catalog/{}/{}.json".format(kind, quote(catalogue_id, safe=":"))
            page = self._get_optional(provider, path, {"cursor": cursor} if cursor else {})
            items = _list(page.get("items"))
            cursor = _identifier(page.get("nextCursor"), 512)
        if isinstance(items, list):
            yield from items[:MAX_EPISODES]

    def _series_episodes(self, parent, raw):
        provider = parent._mhub_provider
        entries = {}

        def collect(items, default_season=None):
            for index, value in enumerate(items):
                if index >= MAX_EPISODES or len(entries) >= MAX_EPISODES:
                    break
                if index % 32 == 0:
                    self._check_scope()
                child = _mapping(value)
                if child.get("type") not in ("video", "series") or child.get("directory"):
                    continue
                season = _number(child.get("season", default_season), 9999)
                episode = _number(child.get("episode"), 99999)
                key = season, episode
                if season is not None and episode is not None and key not in entries:
                    entries[key] = self._vod_item(provider, "series", child, parent.category_id,
                                                  parent, season, episode)

        collect(_list(raw.get("children")))
        for section in _list(raw.get("catalogs"))[:MAX_CATALOG_PAGES]:
            season = _mapping(section)
            number = _number(season.get("season"), 9999)
            if len(entries) >= MAX_EPISODES:
                break
            if number is not None or season.get("type") == "video":
                collect(self._season_items(provider, season), number)
        return [entries[key] for key in sorted(entries)]

    def load_series_info(self, stream_id):
        with self.request_scope():
            item = self._find_vod_item("series", stream_id)
            raw = self._vod_details_for(item)
            values = _vod_metadata(item._mhub_provider, raw, "series")
            values.pop("duration")
            return SeriesInfo(episodes=self._series_episodes(item, raw), **values)

    def load_episodes(self, stream_id):
        return self.load_series_info(stream_id).episodes

    def search_vod(self, content_type, query, page=1, page_size=14):
        self._verify_type(content_type)
        query = _text(query, 120)
        terms = tuple(_movie_search_text(query).split())
        page, page_size = max(1, int(page)), max(1, min(60, int(page_size)))
        with self.request_scope(), self._locked(self._page_lock):
            self.load_categories(content_type)
            if not self._categories[content_type]:
                return MovieSearchPage(page=page, page_size=page_size, source="mhub", supported=False)
            if not terms:
                return MovieSearchPage(page=page, page_size=page_size, source="mhub")
            state = self._vod_search_pages.get(content_type)
            if state is None or state.query != query or (page == 1 and state.error is not None):
                catalogues = [category for category in self._categories[content_type].values()
                              if not category.filters or category.key in self._pages]
                catalogues.sort(key=lambda category: (not self._server_search(category), category.key not in self._pages))
                state = _VodSearch(query, terms, deque(catalogues))
                with self._state_lock:
                    self._vod_search_pages[content_type] = state
            start, end = (page - 1) * page_size, page * page_size
            self._advance_vod_search(state, min(end, MAX_CATALOG_ITEMS))
            if not state.successful and state.error is not None:
                raise state.error
            active = state.current[2] if state.current else None
            unscanned = bool(state.catalogues or (active and (active.pending or not active.end)))
            has_more = len(state.values) > end or (end < MAX_CATALOG_ITEMS and unscanned)
            result = MovieSearchPage(state.values[start:end], page, page_size, len(state.values),
                                     has_more, source="mhub")
            result.incomplete = state.incomplete or (end >= MAX_CATALOG_ITEMS and unscanned)
            return result

    def _server_search(self, category):
        return not category.filters and self._vod_search_features.get(category.key, category.searchable)

    def _advance_vod_search(self, state, end):
        while len(state.values) < end and (state.catalogues or state.current is not None):
            self._check_scope()
            if state.current is None:
                category = state.catalogues[0]
                remote = self._server_search(category)
                page = _Page() if remote else self._catalogue_snapshot(category)
                if category.filters:
                    # Filtered categories only contribute their cached titles.
                    # Their full catalogue is searched through its base entry.
                    page.end = True
                state.successful |= page.page_count > 0
                state.current = category, remote, page
                state.catalogues.popleft()
            category, remote, page = state.current
            if page.pending:
                self._collect_vod_match(state, category, page, remote)
            elif page.end:
                state.incomplete |= page.incomplete and not category.filters
                state.current = None
            elif state.page_count >= MAX_CATALOG_PAGES or state.bytes_loaded >= MAX_CATALOG_BYTES:
                state.incomplete = True
                state.catalogues.clear()
                state.current = None
            else:
                self._read_vod_search_page(state, category, page, remote)

    def _collect_vod_match(self, state, category, page, remote):
        raw = page.pending[0]
        title = "" if remote else _movie_search_text(_text(raw.get("name")))
        if remote or all(term in title for term in state.terms):
            item = self._item(category, raw)
            with self._state_lock:
                if item.stream_id not in state.stream_ids:
                    state.stream_ids.add(item.stream_id)
                    try:
                        state.values.append(item)
                    except MemoryError:
                        state.stream_ids.discard(item.stream_id)
                        raise
        page.pending.popleft()

    def _read_vod_search_page(self, state, category, page, remote):
        before = page.bytes_loaded
        try:
            self._fetch_next_page(category, page, keep_first_page=True, search=state.query if remote else "",
                                  remaining_bytes=MAX_CATALOG_BYTES - state.bytes_loaded)
        except ContentError as error:
            if error.reason in (ContentError.CANCELLED, ContentError.DEADLINE):
                raise
            if remote and page.page_count == 0 and error.http_status in (400, 404, 405, 422, 501):
                local = self._catalogue_snapshot(category)
                state.successful |= local.page_count > 0
                state.current = category, False, local
            else:
                state.incomplete = True
                state.error = state.error or error
                state.current = None
        else:
            state.bytes_loaded += page.bytes_loaded - before
            state.successful |= page.page_count > 0 or page.incomplete
            state.incomplete |= page.incomplete
        state.page_count += 1

    def _playable_url(self, value, *, vod=False):
        event, deadline = self._check_scope()
        # ServiceApp treats this delimiter as a second input, outside the URL
        # that our provider checks can validate.
        if vod and isinstance(value, str) and "&suburi=" in value:
            raise _playback_error()
        try:
            info = _public_url(value)
            resolve_public_addresses(
                info["hostname"], info["port"], resolver=self._resolver, deadline=deadline, cancel_event=event
            )
        except (NetworkSecurityError, OSError) as error:
            self._check_scope()
            raise _playback_error() from error
        return info["url"]

    def _get_optional(self, provider, path, extra=None):
        parameters = self._language_parameters()
        parameters.update(extra or {})
        try:
            payload, unused_url, unused_size = self._request_json(provider.url(path, parameters))
        except ContentError as error:
            if error.http_status == 404:
                return {}
            raise
        return payload

    @staticmethod
    def _item_sources(payload):
        sources = _list(payload.get("sources"))[:16]
        if payload.get("url"):
            sources = sources + [payload]
        return sources

    def _play_sources(self, providers, sources, seen, *, vod=False):
        return next(self._iter_play_sources(providers, sources, seen, vod=vod), "")

    def _iter_play_sources(self, providers, sources, seen, *, vod=False):
        for index, candidate in enumerate(sources):
            candidate = _mapping(candidate)
            value = candidate.get("url")
            if not isinstance(value, str) or candidate.get("kind", "stream") != "stream":
                continue
            suffix = _playback_header_suffix(candidate)
            if suffix is None:
                continue
            identity = (value, suffix) if vod else value
            if identity in seen:
                continue
            seen.add(identity)
            candidate_deadline = None
            if vod and index + 1 < len(sources):
                unused_event, deadline = self._check_scope()
                now = time.monotonic()
                # Leave time for other links when one provider is slow.
                candidate_deadline = now + (deadline - now) / min(3, len(sources) - index)
            try:
                with self.request_scope(deadline=candidate_deadline):
                    source_url = self._playable_url(value, vod=vod)
                resolvers = [provider for provider in providers if "resolve" in provider.resources
                             and any(fnmatchcase(source_url, pattern) for pattern in provider.patterns)]
                if not resolvers:
                    yield source_url + suffix
                    continue
                for provider in resolvers:
                    try:
                        with self.request_scope(deadline=candidate_deadline):
                            resolved = self._get_optional(provider, "resolve", {"url": source_url})
                            resolved_suffix = _playback_header_suffix(resolved)
                            if (not resolved.get("url") or resolved_suffix is None
                                    or (vod and resolved.get("kind", "stream") != "stream")):
                                continue
                            url = self._playable_url(resolved["url"], vod=vod) + resolved_suffix
                        yield url
                    except ContentError as error:
                        if not vod or error.reason in (ContentError.CANCELLED, ContentError.DEADLINE):
                            raise
            except ContentError as error:
                if candidate_deadline is not None and error.reason == ContentError.DEADLINE:
                    self._check_scope()
                elif error.reason != ContentError.PLAYBACK_URL:
                    raise

    def _vod_source_ids(self, item, raw, provider):
        ids = _mapping(raw.get("ids"))
        parent = getattr(item, "favorite_parent", None)
        parent_ids = _mapping(self._vod_details_for(parent).get("ids")) if parent is not None else {}
        for prefix in provider.prefixes:
            identifier = _identifier(ids.get(prefix))
            if parent is not None:
                suffix = ":{}:{}".format(item.season, item.episode)
                if not identifier.endswith(suffix):
                    series_id = _identifier(parent_ids.get(prefix))
                    identifier = series_id + suffix if series_id else ""
            if identifier:
                yield "{}:{}".format(prefix, identifier)
        if provider is item._mhub_provider:
            identifier = _identifier(raw.get("id"))
            if identifier:
                yield identifier

    def _youtube_episode_url(self, video_id, compatible=False):
        """Resolve on the playback worker, never on the catalogue/GUI path."""
        self._check_scope()
        try:
            from .mhub_youtube import resolve_episode_stream
            return resolve_episode_stream(self, video_id, compatible)
        except ContentError:
            raise
        except Exception:
            # A missing optional resolver must not prevent normal mHub playback.
            self._check_scope()
            raise _playback_error() from None

    def _vod_playback_urls(self, item):
        if item.content_type == "series" and not item.episode:
            raise _playback_error()
        if getattr(item, "_mhub_owner", None) is not self:
            item = self._find_vod_item(item.content_type, item.stream_id)
        raw = item._mhub_item
        providers = self._providers
        seen = set()
        yielded_urls = set()
        youtube_ids = set()
        youtube_error = None

        def playable(payload):
            nonlocal youtube_error
            sources = self._item_sources(payload)
            for url in self._iter_play_sources(providers, sources, seen, vod=True):
                if url not in yielded_urls:
                    yielded_urls.add(url)
                    yield url
            if item.content_type != "series" or not item.episode:
                return
            for entry in sources:
                candidate = _mapping(entry)
                if candidate.get("kind") != "youtube" or not candidate.keys() <= {"kind", "videoId", "name", "language"}:
                    continue
                video_id = candidate.get("videoId")
                if (not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
                        or video_id in youtube_ids or len(youtube_ids) >= 3):
                    continue
                youtube_ids.add(video_id)
                # A second, muxed AVC rendition is requested only if 5002
                # rejects a split-audio/VP9 stream and asks for an alternative.
                for compatible in (False, True):
                    try:
                        url, can_retry = self._youtube_episode_url(video_id, compatible)
                    except ContentError as error:
                        if error.reason != ContentError.PLAYBACK_URL:
                            raise
                        # Never retain a resolver's traceback/data across playback.
                        youtube_error = str(error)
                        break
                    self._check_scope()
                    if url not in yielded_urls:
                        yielded_urls.add(url)
                        yield url
                    if not can_retry:
                        break

        yield from playable(raw)
        first_error = None
        if item.content_type == "movie":
            try:
                raw = self._vod_details_for(item)
            except ContentError as error:
                if error.reason in (ContentError.CANCELLED, ContentError.DEADLINE):
                    raise
                first_error = error
            yield from playable(raw)
        for provider in providers:
            if "source" not in provider.resources:
                continue
            types = ("video", "series") if item.content_type == "series" else ("video",)
            for identifier in self._vod_source_ids(item, raw, provider):
                for kind in types:
                    if provider.types and kind not in provider.types:
                        continue
                    path = "source/{}/{}.json".format(kind, quote(identifier, safe=":"))
                    try:
                        result = self._get_optional(provider, path)
                        yield from playable(result)
                    except ContentError as error:
                        if error.reason in (ContentError.CANCELLED, ContentError.DEADLINE):
                            raise
                        first_error = first_error or error
                        continue
        if youtube_error is not None:
            raise ContentError(youtube_error, ContentError.PLAYBACK_URL)
        if first_error is not None:
            raise first_error

    def vod_link_resolver(self, item):
        """Advance once per attempt, with a fresh cancellable request scope."""
        if not isinstance(item, ContentItem) or item.content_type not in ("movie", "series"):
            raise ContentError(N_("Invalid playback item"), ContentError.INVALID_PLAYBACK_ITEM)
        candidates = self._vod_playback_urls(item)

        def resolve_next():
            with self.request_scope():
                url = next(candidates, "")
                if url:
                    return url
                raise _playback_error()

        return resolve_next

    def playback_url(self, item):
        if not isinstance(item, ContentItem) or item.content_type not in CONTENT_TYPES:
            raise ContentError(N_("Invalid playback item"), ContentError.INVALID_PLAYBACK_ITEM)
        if item.content_type != "live":
            return self.vod_link_resolver(item)()
        with self.request_scope():
            if getattr(item, "_mhub_owner", None) is not self:
                raise ContentError(N_("Invalid playback item"), ContentError.INVALID_PLAYBACK_ITEM)
            raw = item._mhub_item
            provider = item._mhub_provider
            providers = self._providers
            seen = set()
            url = self._play_sources(providers, self._item_sources(raw), seen)
            if url:
                return url
            identifiers = dict(_mapping(raw.get("ids")))
            if "item" in provider.resources:
                path = "item/live/{}.json".format(quote(raw["id"].strip(), safe=""))
                details = self._get_optional(provider, path)
                url = self._play_sources(providers, self._item_sources(details), seen)
                if url:
                    return url
                identifiers.update(_mapping(details.get("ids")))
            for candidate in providers:
                if "source" not in candidate.resources:
                    continue
                for prefix in candidate.prefixes:
                    identifier = _identifier(identifiers.get(prefix))
                    if not identifier:
                        continue
                    path = "source/live/{}.json".format(quote("{}:{}".format(prefix, identifier), safe=":"))
                    result = self._get_optional(candidate, path)
                    url = self._play_sources(providers, self._item_sources(result), seen)
                    if url:
                        return url
            raise _playback_error()

    def refresh_playback_url(self, item, cancel_event=None, deadline=None):
        with self.request_scope(cancel_event, deadline):
            return self.playback_url(item)

    def load_epg(self, stream_id, limit=2, cache_only=False):
        try:
            limit = max(0, min(64, int(limit)))
        except (TypeError, ValueError, OverflowError):
            return []
        rows = self._cached_epg_rows(stream_id)
        return self._parse_epg(rows[:64], include_finished=False)[:limit]

    def _cached_epg_rows(self, stream_id):
        with self._state_lock:
            return next((page.epg[stream_id] for page in self._pages.values() if page.epg.get(stream_id)), [])

    def load_guide_events(self, item):
        """Read the channel's embedded schedule including finished programmes."""
        from .epg_guide import MAX_GUIDE_EVENTS
        rows = _mapping(getattr(item, "_mhub_item", None)).get("epg")
        if not isinstance(rows, list) or not rows:
            rows = self._cached_epg_rows(item.stream_id)
        return self._parse_epg(rows[:MAX_GUIDE_EVENTS], include_finished=True)

    @staticmethod
    def _parse_epg(rows, *, include_finished):
        events = []
        now = time.time()
        for row in rows:
            row = _mapping(row)
            timestamps = []
            for key in ("start", "end"):
                try:
                    stamp = datetime.fromisoformat(_text(row.get(key), 64).replace("Z", "+00:00"))
                    if stamp.tzinfo is None:
                        break
                    timestamps.append(int(stamp.timestamp()))
                except (ValueError, OverflowError, OSError):
                    break
            if len(timestamps) != 2:
                continue
            start, end = timestamps
            if 0 < start < end and (include_finished or end > now):
                events.append(EPGEvent(_text(row.get("title")), start, end, start <= now < end,
                                       _text(row.get("description"), 1000)))
        return sorted(events, key=lambda event: event.start_timestamp)

    load_short_epg = load_epg
