"""Overpass API client and query construction service.

This module builds valid, bounded Overpass QL queries for geographic discovery
and executes them against configurable Overpass API endpoints with robust
error handling, bounded exponential backoff for transient failures, and sensible timeouts.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional, Sequence

import requests

from config.terrain_tags import (
    TERRAIN_REGISTRY,
    get_terrain_definition,
    validate_terrain_ids,
)
from services.distance import validate_coordinates

logger = logging.getLogger(__name__)

# Default public Overpass endpoint and fallback endpoints
DEFAULT_OVERPASS_ENDPOINT: str = "https://overpass-api.de/api/interpreter"
DEFAULT_USER_AGENT: str = "NatureExplorer/0.1.0 (+https://github.com/nature-explorer)"
DEFAULT_TIMEOUT_SECONDS: int = int(os.environ.get("OVERPASS_TIMEOUT_SECONDS", "25"))
DEFAULT_MAX_RETRIES: int = int(os.environ.get("OVERPASS_MAX_RETRIES", "2"))
DEFAULT_MAXSIZE_BYTES: int = 16777216  # 16 MB bounded Overpass memory allocation
MAX_SEARCH_RADIUS_KM: float = 100.0


class OverpassError(Exception):
    """Base exception for all Overpass API communication and parsing errors."""


class OverpassQueryError(OverpassError):
    """Raised when an Overpass query is rejected as syntactically or logically invalid (HTTP 400)."""


class OverpassTimeoutError(OverpassError):
    """Raised when an Overpass request exceeds the client or server timeout."""


class OverpassRateLimitError(OverpassError):
    """Raised when the Overpass endpoint rejects the request due to rate limiting (HTTP 429)."""

    def __init__(self, message: str, retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


class OverpassConnectionError(OverpassError):
    """Raised when network connectivity fails or the host cannot be reached."""


class OverpassCircuitBreakerError(OverpassError):
    """Raised when upstream requests are skipped because the circuit breaker is OPEN."""


class OverpassPayloadError(OverpassError):
    """Raised when the upstream response is not valid JSON or contains an execution error."""


class OverpassClient:
    """HTTP client and query builder for OpenStreetMap Overpass API.

    Attributes:
        endpoint: URL of the Overpass interpreter endpoint.
        user_agent: User-Agent header string sent with HTTP requests.
        timeout_seconds: Network socket and request timeout in seconds.
        max_retries: Maximum number of retry attempts for transient HTTP failures.
        session: Reusable HTTP session for connection pooling.
    """

    def __init__(
        self,
        endpoint: Optional[str] = None,
        user_agent: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.endpoint = (
            endpoint
            or os.environ.get("OVERPASS_ENDPOINT")
            or DEFAULT_OVERPASS_ENDPOINT
        ).strip()
        self.user_agent = (
            user_agent
            or os.environ.get("OVERPASS_USER_AGENT")
            or DEFAULT_USER_AGENT
        ).strip()
        if timeout_seconds is not None:
            self.timeout_seconds = timeout_seconds
        else:
            self.timeout_seconds = int(os.environ.get("OVERPASS_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)))
        self.max_retries = max(0, max_retries)
        self.session = session or requests.Session()

    def build_query(
        self,
        latitude: float,
        longitude: float,
        radius_km: float,
        terrain_types: Sequence[str],
        timeout_sec: Optional[int] = None,
        maxsize_bytes: int = DEFAULT_MAXSIZE_BYTES,
    ) -> str:
        """Construct a valid, bounded Overpass QL query string.

        Args:
            latitude: Center point latitude in decimal degrees.
            longitude: Center point longitude in decimal degrees.
            radius_km: Search radius in kilometres (> 0 and <= MAX_SEARCH_RADIUS_KM).
            terrain_types: Sequence of registered terrain category IDs.
            timeout_sec: Server-side execution timeout in seconds (defaults to self.timeout_seconds).
            maxsize_bytes: Server-side memory limit in bytes.

        Returns:
            Formatted Overpass QL query string.

        Raises:
            ValueError: If input parameters fail validation.
        """
        validate_coordinates(latitude, longitude)

        if radius_km <= 0:
            raise ValueError(f"Radius must be strictly positive, got {radius_km}")
        if radius_km > MAX_SEARCH_RADIUS_KM:
            raise ValueError(
                f"Radius {radius_km} km exceeds maximum permitted radius of {MAX_SEARCH_RADIUS_KM} km"
            )

        validated_terrains = validate_terrain_ids(terrain_types)
        t_timeout = timeout_sec or self.timeout_seconds
        radius_meters = int(round(radius_km * 1000))

        # Build union statements for each selected terrain
        statements: List[str] = []
        for terrain_id in validated_terrains:
            definition = get_terrain_definition(terrain_id)
            if not definition:
                continue

            for clause in definition.clauses:
                selector = clause.to_overpass_selector()
                for elem in definition.element_types:
                    statements.append(
                        f'  {elem}{selector}(around:{radius_meters},{latitude},{longitude});'
                    )

        if not statements:
            raise ValueError("No valid query statements generated for the provided terrain types.")

        statement_block = "\n".join(statements)

        # Overpass QL structure:
        # [out:json][timeout:...][maxsize:...];
        # ( ... );
        # out tags center;
        # Note: 'out tags center;' outputs all tags and adds representative center coordinates
        # for ways and relations, and coordinates for nodes, in compact JSON.
        query = (
            f"[out:json][timeout:{t_timeout}][maxsize:{maxsize_bytes}];\n"
            f"(\n"
            f"{statement_block}\n"
            f");\n"
            f"out tags center;"
        )
        return query

    def execute_query(
        self,
        query: str,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Execute an Overpass QL query with bounded retries and exponential backoff.

        Transient failures (HTTP 429, 502, 503, 504) are retried with exponential
        backoff up to `effective_max_retries` times. Client errors (400, 401, 403, 404)
        fail immediately without retries.

        Args:
            query: Valid Overpass QL query string.
            timeout: Optional strict network socket timeout in seconds.
            max_retries: Optional explicit retry limit (pass 0 to disable internal retries
                         when orchestrated by NATURE-FAST).

        Returns:
            Parsed JSON dictionary containing Overpass response data.

        Raises:
            OverpassQueryError: On invalid syntax or bad request (HTTP 400).
            OverpassRateLimitError: If rate limiting persists after retries.
            OverpassTimeoutError: If request or server times out.
            OverpassConnectionError: On persistent network connectivity failure.
            OverpassPayloadError: If response is non-JSON or contains an execution remark.
            OverpassError: On other non-transient HTTP errors.
        """
        if not query or not query.strip():
            raise OverpassQueryError("Cannot execute an empty Overpass query.")

        effective_max_retries = max_retries if max_retries is not None else self.max_retries
        effective_timeout = float(timeout) if timeout is not None else float(self.timeout_seconds)

        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }

        payload = {"data": query}
        attempts = 0
        backoff_seconds = 1.0

        while attempts <= effective_max_retries:
            attempts += 1
            try:
                # Socket timeout strictly bounded by effective_timeout
                if timeout is not None:
                    connect_timeout = min(3.0, max(0.5, effective_timeout / 3.0))
                    read_timeout = max(0.5, effective_timeout - connect_timeout)
                    socket_timeout = (connect_timeout, read_timeout)
                else:
                    socket_timeout = (10, self.timeout_seconds + 5)

                response = self.session.post(
                    self.endpoint,
                    data=payload,
                    headers=headers,
                    timeout=socket_timeout,
                )

                # HTTP 429: Too Many Requests (Rate limit)
                if response.status_code == 429:
                    retry_after_str = response.headers.get("Retry-After")
                    wait_time = backoff_seconds
                    parsed_wait = None
                    if retry_after_str:
                        try:
                            parsed_wait = float(retry_after_str)
                            # Bounded to [1.0, 30.0] seconds
                            wait_time = max(1.0, min(30.0, parsed_wait))
                        except (ValueError, TypeError):
                            wait_time = backoff_seconds

                    if attempts <= effective_max_retries:
                        logger.warning(
                            "Overpass rate limited (HTTP 429). Backing off %.1fs (attempt %d/%d, Retry-After: %s)",
                            wait_time,
                            attempts,
                            effective_max_retries,
                            retry_after_str or "none",
                        )
                        time.sleep(wait_time)
                        backoff_seconds *= 2.0
                        continue
                    raise OverpassRateLimitError(
                        f"Overpass endpoint {self.endpoint} rate limit exceeded (HTTP 429).",
                        retry_after=parsed_wait if parsed_wait is not None else wait_time,
                    )

                # HTTP 5xx: Server errors (502, 503, 504 are transient gateway errors)
                if response.status_code in (502, 503, 504):
                    if attempts <= effective_max_retries:
                        logger.warning(
                            "Overpass server error (HTTP %d). Backing off %.1fs (attempt %d/%d)",
                            response.status_code,
                            backoff_seconds,
                            attempts,
                            effective_max_retries,
                        )
                        time.sleep(backoff_seconds)
                        backoff_seconds *= 2.0
                        continue
                    raise OverpassError(
                        f"Overpass server error (HTTP {response.status_code}): {response.text[:200]}"
                    )

                # HTTP 400: Bad Request / Query Syntax Error (Do not retry)
                if response.status_code == 400:
                    raise OverpassQueryError(
                        f"Overpass rejected query as invalid (HTTP 400): {response.text[:300]}"
                    )

                # Other HTTP non-200 responses (Do not retry)
                if response.status_code != 200:
                    raise OverpassError(
                        f"Overpass request failed with HTTP {response.status_code}: {response.text[:200]}"
                    )

                # Parse JSON
                try:
                    data = response.json()
                except Exception as json_err:
                    raise OverpassPayloadError(
                        f"Failed to parse Overpass response as JSON: {json_err}. "
                        f"Response preview: {response.text[:200]}"
                    ) from json_err

                # Verify payload structure
                if not isinstance(data, dict):
                    raise OverpassPayloadError("Overpass response is not a valid JSON dictionary.")

                # Check for runtime error remarks inside HTTP 200 payload
                if "remark" in data and "runtime error" in str(data["remark"]).lower():
                    remark_text = str(data["remark"])
                    remark_low = remark_text.lower()
                    if "timed out" in remark_low:
                        raise OverpassTimeoutError(f"Overpass server execution timed out: {remark_text}")
                    if "rate limit" in remark_low or "slot" in remark_low:
                        raise OverpassRateLimitError(f"Overpass rate limit remark: {remark_text}")
                    raise OverpassPayloadError(f"Overpass returned runtime error remark: {remark_text}")

                if "elements" not in data:
                    raise OverpassPayloadError(
                        "Overpass JSON payload is missing required 'elements' array."
                    )

                return data

            except requests.exceptions.Timeout as timeout_err:
                if attempts <= effective_max_retries:
                    logger.warning(
                        "Overpass request timed out. Retrying in %.1fs (attempt %d/%d)",
                        backoff_seconds,
                        attempts,
                        effective_max_retries,
                    )
                    time.sleep(backoff_seconds)
                    backoff_seconds *= 2.0
                    continue
                raise OverpassTimeoutError(
                    f"Overpass request timed out after {effective_timeout:.1f}s."
                ) from timeout_err

            except requests.exceptions.ConnectionError as conn_err:
                if attempts <= effective_max_retries:
                    logger.warning(
                        "Overpass connection error: %s. Retrying in %.1fs (attempt %d/%d)",
                        conn_err,
                        backoff_seconds,
                        attempts,
                        effective_max_retries,
                    )
                    time.sleep(backoff_seconds)
                    backoff_seconds *= 2.0
                    continue
                raise OverpassConnectionError(
                    f"Failed to connect to Overpass endpoint {self.endpoint}: {conn_err}"
                ) from conn_err

        raise OverpassError("Exceeded maximum retries for Overpass request.")
