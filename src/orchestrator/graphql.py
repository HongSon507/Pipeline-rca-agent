"""Typed Dagster 1.13.25 GraphQL HTTP client."""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class DagsterGraphQLError(RuntimeError):
    """Raised on network failure, HTTP error, or GraphQL errors from Dagster."""


class DagsterGraphQLClient:
    def __init__(self, endpoint_url: str, *, timeout_seconds: float = 15.0) -> None:
        self.endpoint_url = endpoint_url
        self.timeout_seconds = timeout_seconds

    def execute(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(
                    self.endpoint_url,
                    json={"query": query, "variables": variables or {}},
                )
                response.raise_for_status()
                body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("Dagster GraphQL request failed for %s: %s", self.endpoint_url, exc)
            raise DagsterGraphQLError(f"Dagster GraphQL request failed: {exc}") from exc

        if not isinstance(body, dict):
            raise DagsterGraphQLError("Invalid non-object response from Dagster GraphQL")
        if body.get("errors"):
            raise DagsterGraphQLError(f"Dagster GraphQL errors: {body['errors']}")
        data = body.get("data")
        if not isinstance(data, dict):
            raise DagsterGraphQLError("Dagster GraphQL response missing 'data' object")
        return data
