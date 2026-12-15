import json
import logging
import os
import re
import threading
import time

import requests
from pathlib import Path
from typing import Any, Dict, List, Optional
from teddy_executor.adapters.outbound.litellm_adapter import IOpenRouterHydrator
from teddy_executor.core.ports.outbound import IConfigService

logger = logging.getLogger(__name__)


class OpenRouterMetadataHydrator(IOpenRouterHydrator):
    """
    Fetches and caches model metadata from the OpenRouter API.
    Supports suffix-stripping for versioned models.
    """

    API_URL = "https://openrouter.ai/api/v1/models"
    TIMEOUT = 10.0
    CACHE_PATH = Path(".teddy/.model_registry_cache.json")
    CACHE_VERSION = 1
    DEFAULT_TTL_DAYS = 7
    TTL_SETTING = "llm.registry_cache_ttl_days"
    SECONDS_PER_DAY = 86400

    def __init__(
        self,
        cache_path: Optional[Path] = None,
        config_service: Optional[IConfigService] = None,
    ) -> None:
        self._cached_models: Optional[List[Dict[str, Any]]] = None
        self._catalog_from_cache = False
        self._refetch_attempted = False
        self._refetch_lock = threading.Lock()
        self.cache_path = cache_path
        self.config_service = config_service

    def _fetch_models(self) -> List[Dict[str, Any]]:
        """Returns the catalog from the memo, the persistent cache, or the network."""
        if self._cached_models is not None:
            return self._cached_models

        cached = self._load_persistent_cache()
        if cached is not None:
            self._cached_models = cached
            self._catalog_from_cache = True
            return cached

        return self._fetch_from_network()

    def _fetch_from_network(self) -> List[Dict[str, Any]]:
        """Fetches the live catalog from OpenRouter, memoizes it, and persists it."""
        try:
            response = requests.get(self.API_URL, timeout=self.TIMEOUT)
            response.raise_for_status()
            data = response.json()
            self._cached_models = data.get("data", [])
            self._catalog_from_cache = False
            self._persist_cache(self._cached_models)
            return self._cached_models or []
        except (requests.RequestException, ValueError):
            return []

    def _load_persistent_cache(self) -> Optional[List[Dict[str, Any]]]:
        """Reads the persistent cache; None means miss (fetch the network).

        Missing, corrupt, or malformed cache files are treated as empty
        (debug-logged for failure transparency). The TTL boundary is
        `now - fetched_at_epoch >= ttl`: exactly-at-TTL is expired.
        """
        if self.cache_path is None:
            return None
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            models = payload["models"]
            fetched_at_epoch = int(payload["fetched_at_epoch"])
        except (OSError, ValueError, KeyError, TypeError):
            logger.debug("model registry cache unusable", exc_info=True)
            return None
        if time.time() - fetched_at_epoch >= self._resolve_ttl_seconds():
            return None
        return models

    def _resolve_ttl_seconds(self) -> int:
        """Resolves the cache TTL in seconds (7-day default)."""
        ttl_days = (
            self.config_service.get_setting(self.TTL_SETTING)
            if self.config_service is not None
            else None
        )
        try:
            days = int(ttl_days) if ttl_days is not None else self.DEFAULT_TTL_DAYS
        except (TypeError, ValueError):
            days = self.DEFAULT_TTL_DAYS
        return days * self.SECONDS_PER_DAY

    def _persist_cache(self, models: List[Dict[str, Any]]) -> None:
        """Atomically persists the catalog (best-effort; never fatal)."""
        if self.cache_path is None or not models:
            return
        payload = {
            "version": self.CACHE_VERSION,
            "fetched_at_epoch": int(time.time()),
            "models": models,
        }
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_name(self.cache_path.name + ".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError:
            logger.warning("Failed to persist model registry cache", exc_info=True)

    def get_metadata(self, model_id: str) -> Optional[Dict[str, Any]]:
        """Returns metadata for a model, refetching once if a cached catalog misses."""
        clean_id = self._normalize_model_id(model_id)
        metadata = self._lookup_metadata(self._fetch_models(), clean_id)
        if metadata is not None:
            return metadata

        if not self._claim_refetch():
            return None

        refreshed = self._fetch_from_network()
        if not refreshed:
            return None
        return self._lookup_metadata(refreshed, clean_id)

    def _normalize_model_id(self, model_id: str) -> str:
        """Strips the provider prefix and the trailing routing-shortcut suffix."""
        clean_id = model_id.removeprefix("openrouter/")
        return re.sub(r":[^/:]+$", "", clean_id)

    def _lookup_metadata(
        self, models: List[Dict[str, Any]], clean_id: str
    ) -> Optional[Dict[str, Any]]:
        """Finds the model by exact ID, then by a stripped date-suffix ID."""
        metadata = self._find_model(models, clean_id)
        if metadata is not None:
            return metadata
        stripped_id = re.sub(r"-\d{8,12}$", "", clean_id)
        if stripped_id != clean_id:
            return self._find_model(models, stripped_id)
        return None

    def _claim_refetch(self) -> bool:
        """Claims the one-shot miss-refetch when a stale cache can justify it.

        The claim is atomic, fires at most once per instance, and only when the
        held catalog came from the persistent cache — a catalog already fetched
        from the network means the miss is genuine, so a second fetch is wasted.
        """
        with self._refetch_lock:
            if self._refetch_attempted or not self._catalog_from_cache:
                return False
            self._refetch_attempted = True
            return True

    def _find_model(
        self, models: List[Dict[str, Any]], model_id: str
    ) -> Optional[Dict[str, Any]]:
        """Helper to find a model in the list and format the result."""
        for m in models:
            if m.get("id") == model_id:
                pricing = m.get("pricing", {})
                try:
                    input_cost = float(pricing.get("prompt", 0))
                    output_cost = float(pricing.get("completion", 0))
                    cache_read = float(pricing.get("input_cache_read", 0))
                    cache_write = float(pricing.get("input_cache_write", 0))
                except (ValueError, TypeError):
                    return None
                formatted_pricing: Dict[str, Any] = {
                    "input_cost_per_token": input_cost,
                    "output_cost_per_token": output_cost,
                }
                # Broadcast cache rates ONLY when present and positive: a 0.0
                # rate would reproduce the cached-tokens-billed-at-$0 defect.
                if cache_read > 0:
                    formatted_pricing["cache_read_input_token_cost"] = cache_read
                if cache_write > 0:
                    formatted_pricing["cache_creation_input_token_cost"] = cache_write
                return {
                    "context_window": m.get("context_length", 0),
                    "pricing": formatted_pricing,
                }
        return None
