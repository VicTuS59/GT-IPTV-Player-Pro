# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 VicTuS59
# SPDX-License-Identifier: GPL-2.0-or-later
"""Movie/series catalogues held only in process memory until readers close."""
from contextlib import contextmanager
import threading
import time
import weakref

from .content import ContentError, ContentItem, MovieSearchPage
from .portal_identity import safe_series_id
from .vod_catalog import VodCatalogCache, vod_catalog_account_scope
from .i18n import N_


CATALOG_TTL = 24 * 60 * 60
CATALOG_MAX_ITEMS = 250000
CATALOG_MAX_BYTES = 128 * 1024 * 1024
CATALOG_FREE_BYTES = 64 * 1024 * 1024
RAM_UNAVAILABLE = N_('Not enough available RAM. Please try again.')
_locks_guard = threading.Lock()
_locks = weakref.WeakValueDictionary()


def _check(token):
    if token is not None:
        token.check()


class CatalogStorageError(Exception):
    pass


class CatalogLimitError(Exception):
    pass


def catalog_failure_message(error):
    if isinstance(error, MemoryError) or getattr(error, 'limit_kind', '') == 'available-memory':
        return RAM_UNAVAILABLE
    if isinstance(error, CatalogLimitError):
        return N_('Catalogue limit reached. Results may be incomplete.')
    return N_('Search cache is unavailable. Check receiver storage.')


class MovieCatalogIndex:
    content_type = "movie"
    stream_method = "iter_movie_catalog_items"
    record_method = 'iter_movie_catalog_records'
    storage_namespace = ""

    def __init__(self, client, directory=None, clock=None, max_items=CATALOG_MAX_ITEMS,
                 max_bytes=CATALOG_MAX_BYTES, free_bytes=CATALOG_FREE_BYTES,
                 allow_fallback=None):
        self.client = client
        self.clock = clock or time.time
        self.scope = vod_catalog_account_scope(client)
        # Keep the existing metadata validation/playback codec; none of its
        # filesystem cache load/store methods are used by this facade.
        self.codec = VodCatalogCache(client)
        self.max_items = max(1, min(CATALOG_MAX_ITEMS, int(max_items)))
        self.max_bytes = max(65536, min(CATALOG_MAX_BYTES, int(max_bytes)))
        self._memory = self._finalizer = None
        self._snapshot_generation = None
        self._closed = False
        self._migrate_legacy = directory is None
        self._preferred_category = ""
        self._preference_set = False
        self.category_list = False
        with _locks_guard:
            key = (self.scope, self.content_type)
            self.lock = _locks.setdefault(key, threading.RLock())

    @staticmethod
    def _valid_id(value):
        return str(value or "").isdigit()

    @property
    def preferred_category(self):
        return self._preferred_category

    @preferred_category.setter
    def preferred_category(self, value):
        self._preferred_category = str(value or "")
        self._preference_set = True
        if self._memory is not None:
            self._memory.session.preferred_category = self._preferred_category

    def _record(self, item):
        return self.codec._record(item)

    @property
    def backend_name(self):
        return "memory" if self._memory else ""

    def _select_backend(self, token=None):
        _check(token)
        with self.lock:
            if self._closed:
                raise ContentError(reason=ContentError.CANCELLED)
            if not self.scope:
                raise CatalogStorageError("account identity unavailable")
            if self._memory is None:
                from .memory_catalog import MemoryCatalog
                self._memory = MemoryCatalog(self)
                self._finalizer = weakref.finalize(self, self._memory.session.release)
            return self._memory

    def close(self):
        """Release this reader immediately, including while a worker cancels."""
        with self.lock:
            if self._closed:
                return
            self._closed = True
            if self._finalizer is not None:
                self._finalizer()
            self._memory = None

    def borrow_search(self):
        """Independent close/ownership, with the same complete RAM rows."""
        if not self.lock.acquire(False):
            return None
        try:
            if self._closed or self._memory is None or not self.category_list:
                return None
            reader = type(self)(self.client, directory='shared-ram-reader',
                clock=self.clock, max_items=self.max_items, max_bytes=self.max_bytes)
            reader.category_list, reader.scope = self.category_list, self.scope
            reader.browse_category = getattr(self, 'browse_category', None)
            backend = self._memory.borrow_complete(reader)
            if backend is None:
                return None
            try:
                reader._memory = backend
                reader._finalizer = weakref.finalize(reader, backend.session.release)
            except BaseException:
                backend.session.release()
                raise
            return reader
        finally:
            self.lock.release()

    def state(self):
        return self._select_backend().state()

    def search(self, query, page=1, page_size=14, hidden_category_ids=(), token=None, *, discovery=None):
        return self._select_backend(token).search(query, page, page_size, hidden_category_ids, token, discovery)

    def search_all(self, query, hidden_category_ids=(), token=None, *, discovery=None):
        return self._select_backend(token).search_all(query, hidden_category_ids, token, discovery)

    def browse(self, category_id="", after=0, page_size=80, hidden_category_ids=(), token=None, include_total=True):
        return self._select_backend(token).browse(category_id, after, page_size, hidden_category_ids, token, include_total)

    def prepare(self, token=None, callback=None, force=False):
        backend = None
        try:
            _check(token)
            if self._snapshot_generation is not None:
                # A retained search reader can never refresh its parent's rows.
                if force:
                    raise ContentError(reason=ContentError.CANCELLED)
                state = self.state()
                if callable(callback):
                    callback(state)
                return state
            if self._migrate_legacy:
                from .catalog_cleanup import clean_previous_catalogues
                clean_previous_catalogues(self.codec)
            backend = self._select_backend(token)
            return backend.prepare(token, callback, force)
        except (CatalogStorageError, CatalogLimitError, OSError, MemoryError) as error:
            state = backend.session.state() if backend is not None else dict(movies=0, done=0, total=0)
            state.update(complete=False, preparing=False, backend="memory",
                         reason="limit" if isinstance(error, (CatalogLimitError, MemoryError)) else "storage",
                         limit_kind='available-memory' if isinstance(error, MemoryError)
                         else getattr(error, "limit_kind", ""))
            if callable(callback):
                callback(state)
            return state

    def _hydrate(self, record):
        item = self.codec._item(record)
        if item is None and record.get("i") and str(getattr(self.client, "source_type", "")) == "stalker":
            # Recover non-persistable portal commands through authenticated
            # create_link/category lookup at playback, never store signed URLs.
            item = ContentItem("movie", record["i"], record["n"],
                               category_id=record.get("c", ""), extension=record.get("x", "mp4"),
                               year=record.get("y", ""), rating=record.get("r", ""), icon=record.get("p", ""))
            item.catalog_category_id = record.get("c", "")
            item.catalog_category_name = record.get("g", "")
            item.portal_command = ""
            item.portal_command_is_fallback = True
            item.portal_request_type = record.get("q", "vod")
            item.portal_series = "0"
        if item is not None:
            item.content_type = self.content_type
            if '_provider_entry' in record:
                item._catalogue_entry = record['_provider_entry']
            item.tmdb_id, item.imdb_id = record.get("t", ""), record.get("b", "")
            item.sort_added, item.sort_release = int(record.get("sa", 0) or 0), int(record.get("sr", 0) or 0)
            if "j" in record:
                item.portal_catalog_page = int(record["j"])
        return item

    @contextmanager
    def _request(self, token):
        scope = getattr(self.client, "request_scope", None)
        _check(token)
        if callable(scope):
            with scope(cancel_event=getattr(token, "cancel_event", None),
                       deadline=getattr(token, "deadline", None)):
                yield
        else:
            yield
        _check(token)


class SeriesCatalogIndex(MovieCatalogIndex):
    """Reuse the bounded engine without mixing series and movie identities."""
    content_type = "series"
    stream_method = "iter_series_catalog_items"
    record_method = 'iter_series_catalog_records'
    storage_namespace = "series"

    def _valid_id(self, value):
        if str(getattr(self.client, "source_type", "")) == "stalker":
            return bool(safe_series_id(value))
        return super()._valid_id(value)

    def _record(self, item):
        record = super()._record(item)
        if str(getattr(self.client, "source_type", "")) == "stalker":
            record["i"] = safe_series_id(getattr(item, "stream_id", ""))
            request_type = getattr(item, "portal_request_type", "")
            record["q"] = request_type if request_type in ("series", "vod") else "series"
            parameter = getattr(item, "portal_catalog_category_parameter", "")
            record["h"] = parameter if parameter in ("category", "genre") else "category"
            flag = getattr(item, "portal_catalog_series_flag", "")
            record["f"] = flag if flag in ("series", "is_series") else ""
            # Series headers are API parents, never reusable playback links.
            record.pop("m", None)
        return record

    def _hydrate(self, record):
        if str(getattr(self.client, "source_type", "")) != "stalker":
            return super()._hydrate(record)
        identity = safe_series_id(record.get("i", ""))
        if not identity:
            return None
        item = ContentItem("series", identity, record.get("n", ""),
            category_id=record.get("c", ""), extension=record.get("x", "mp4"),
            icon=record.get("p", ""), year=record.get("y", ""), rating=record.get("r", ""),
            tmdb_id=record.get("t", ""), imdb_id=record.get("b", ""))
        item.catalog_category_id = record.get("c", "")
        item.catalog_category_name = record.get("g", "")
        if '_provider_entry' in record:
            item._catalogue_entry = record['_provider_entry']
        item.sort_added, item.sort_release = int(record.get("sa", 0) or 0), int(record.get("sr", 0) or 0)
        item.portal_command = ""
        item.portal_series = "0"
        item.portal_request_type = record.get("q") if record.get("q") in ("series", "vod") else "series"
        item.portal_catalog_category_parameter = record.get("h") if record.get("h") in ("category", "genre") else "category"
        item.portal_catalog_series_flag = record.get("f") if record.get("f") in ("series", "is_series") else ""
        if isinstance(record.get("j"), int) and 0 <= record["j"] <= 250000:
            item.portal_catalog_page = record["j"]
        return item


class SelectedCategoryCatalog:
    """Search only the chosen categories, retaining already loaded RAM rows."""

    def __init__(self, client, kind, category_ids, browse_catalog=None):
        self.client = client
        self._index_type = SeriesCatalogIndex if kind == "series" else MovieCatalogIndex
        self._categories = tuple(dict.fromkeys(category for category in category_ids if category not in ("", "*")))
        self._lock = threading.RLock()
        self._indexes = {}
        self._states = {}
        self._preparing = False
        self._closed = False
        if browse_catalog is not None:
            try:
                for category in self._categories:
                    reader = browse_catalog.borrow_search(category)
                    if reader is not None:
                        self._indexes[category] = reader
                        self._states[category] = reader.state()
            except BaseException:
                self.close()
                raise

    def _check_open(self, token):
        _check(token)
        if self._closed:
            raise ContentError(reason=ContentError.CANCELLED)

    def state(self):
        with self._lock:
            states = tuple(self._states.values())
            failed = next((state for state in states if state.get("reason")), {})
            return dict(movies=sum(state["movies"] for state in states),
                        complete=len(states) == len(self._categories)
                        and not self._preparing and all(state["complete"] for state in states),
                        preparing=self._preparing, reason=failed.get("reason", ""),
                        limit_kind=failed.get("limit_kind", ""))

    def prepare(self, token=None, callback=None, force=False):
        with self._lock:
            self._check_open(token)
            self._preparing = True
            previous = ()
            if force:
                previous = tuple(self._indexes.values())
                self._indexes.clear()
                self._states.clear()
        try:
            for index in previous:
                index.close()
            for category in self._categories:
                with self._lock:
                    self._check_open(token)
                    if self._states.get(category, {}).get("complete"):
                        continue
                    index = self._indexes.get(category)
                    if index is None:
                        index = self._index_type(self.client)
                        index.category_list = True
                        index.browse_category = category
                        if index.scope:
                            index.scope += ":plain-search:category:" + category
                        self._indexes[category] = index
                state = index.prepare(token, force=force)
                with self._lock:
                    self._check_open(token)
                    self._states[category] = state
                if callable(callback):
                    callback(self.state())
                if state.get("reason") in ("limit", "storage", ContentError.ACCESS_DENIED, ContentError.RATE_LIMITED):
                    break
        finally:
            with self._lock:
                self._preparing = False
        return self.state()

    def _readable_indexes(self, token):
        with self._lock:
            self._check_open(token)
            # Preview ready categories while the producer fetches the next one.
            return tuple(self._indexes[category] for category in self._categories
                         if self._states.get(category, {}).get("movies"))

    def search(self, query, page=1, page_size=14, hidden_category_ids=(), token=None, *, discovery=None):
        """Bounded first-page preview while some selected categories are pending."""
        items, seen = [], set()
        for index in self._readable_indexes(token):
            result = index.search(query, page=page, page_size=page_size,
                                  hidden_category_ids=hidden_category_ids, token=token, discovery=discovery)
            for item in result.items:
                if item.stream_id not in seen:
                    seen.add(item.stream_id)
                    items.append(item)
                    if len(items) == page_size:
                        break
            if len(items) == page_size:
                break
        result = MovieSearchPage(items, page=page, page_size=page_size, total_items=len(items), source="catalog")
        result.catalog_state = dict(self.state(), complete=False)
        return result

    def search_all(self, query, hidden_category_ids=(), token=None, *, discovery=None):
        from .category_content import CategorySearchResults
        views = []
        results = None
        try:
            for index in self._readable_indexes(token):
                result = index.search_all(query, hidden_category_ids, token, discovery=discovery)
                if getattr(result.items, "full_search", False):
                    if result.items:
                        views.append(result.items)
                    else:
                        result.items.close()
            results = CategorySearchResults(views, token)
            result = MovieSearchPage(page_size=len(results), total_items=len(results), source="catalog")
            result.items, result.catalog_state = results, self.state()
            return result
        except BaseException:
            if results is not None:
                results.close()
            else:
                for view in views:
                    view.close()
            raise

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            indexes = tuple(self._indexes.values())
            self._indexes.clear()
            self._states.clear()
        for index in indexes:
            index.close()

