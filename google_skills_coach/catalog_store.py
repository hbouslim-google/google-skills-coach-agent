"""Extensible Google Skills catalog and certification blueprint store.

Loads public JSON catalog files (configurable via CATALOG_PATH / CERTIFICATIONS_PATH)
and provides deterministic multi-topic filtering plus lightweight TF-IDF cosine
similarity ranking so the agent works offline or in any cloud environment.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from google_skills_coach.config import get_config

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


class GoogleSkillsCatalogStore:
    """In-memory indexed view over the extensible Google Skills JSON catalog."""

    def __init__(
        self,
        catalog_path: Optional[Path] = None,
        certifications_path: Optional[Path] = None,
    ) -> None:
        cfg = get_config()
        self.catalog_path = catalog_path or cfg.catalog_path
        self.certifications_path = certifications_path or cfg.certifications_path

        with self.catalog_path.open("r", encoding="utf-8") as fh:
            raw_catalog = json.load(fh)
        with self.certifications_path.open("r", encoding="utf-8") as fh:
            raw_certs = json.load(fh)

        self.catalog_version: str = raw_catalog.get("catalog_version", "unknown")
        self.platform: str = raw_catalog.get("platform", "Google Skills")
        self.topics: list[dict[str, str]] = raw_catalog.get("topics", [])
        self.topic_ids: set[str] = {t["id"] for t in self.topics}
        self.items: list[dict[str, Any]] = raw_catalog.get("items", [])
        self.items_by_id: dict[str, dict[str, Any]] = {item["id"]: item for item in self.items}
        self.certifications: dict[str, dict[str, Any]] = raw_certs.get("certifications", {})

        # Precompute TF-IDF vectors for lightweight semantic/keyword search
        self._doc_vectors: dict[str, dict[str, float]] = {}
        self._idf: dict[str, float] = {}
        self._build_tfidf_index()

    def _build_tfidf_index(self) -> None:
        doc_tokens: dict[str, list[str]] = {}
        df: Counter[str] = Counter()
        for item in self.items:
            blob = " ".join(
                [
                    item.get("title", ""),
                    item.get("summary", ""),
                    " ".join(item.get("skills", [])),
                    " ".join(item.get("topics", [])),
                    item.get("content_type", ""),
                    item.get("level", ""),
                ]
            )
            tokens = _tokenize(blob)
            doc_tokens[item["id"]] = tokens
            for token in set(tokens):
                df[token] += 1

        total_docs = max(len(self.items), 1)
        self._idf = {
            token: math.log((total_docs + 1) / (count + 1)) + 1.0
            for token, count in df.items()
        }

        for item_id, tokens in doc_tokens.items():
            tf = Counter(tokens)
            vec = {tok: (cnt / max(len(tokens), 1)) * self._idf.get(tok, 1.0) for tok, cnt in tf.items()}
            self._doc_vectors[item_id] = vec

    def _cosine_similarity(self, query_text: str, item_id: str) -> float:
        q_tokens = _tokenize(query_text)
        if not q_tokens:
            return 1.0
        q_tf = Counter(q_tokens)
        q_vec = {
            tok: (cnt / len(q_tokens)) * self._idf.get(tok, 1.0) for tok, cnt in q_tf.items()
        }
        d_vec = self._doc_vectors.get(item_id, {})
        dot = sum(weight * d_vec.get(tok, 0.0) for tok, weight in q_vec.items())
        q_norm = math.sqrt(sum(v * v for v in q_vec.values()))
        d_norm = math.sqrt(sum(v * v for v in d_vec.values()))
        if q_norm == 0.0 or d_norm == 0.0:
            return 0.0
        return round(dot / (q_norm * d_norm), 4)

    def list_topics(self) -> list[dict[str, str]]:
        return list(self.topics)

    def list_certifications(self) -> list[dict[str, Any]]:
        return [
            {
                "code": code,
                "name": cert["name"],
                "level": cert["level"],
                "recommended_hours": cert["recommended_hours"],
            }
            for code, cert in self.certifications.items()
        ]

    def get_certification(self, code: str) -> Optional[dict[str, Any]]:
        normalized = code.strip().upper().replace(" ", "_").replace("-", "_")
        return self.certifications.get(normalized)

    def get_item(self, item_id: str) -> Optional[dict[str, Any]]:
        return self.items_by_id.get(item_id)

    def search_items(
        self,
        *,
        topics: Optional[list[str]] = None,
        query: str = "",
        level: Optional[str] = None,
        content_types: Optional[list[str]] = None,
        max_hours: Optional[float] = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search catalog items across one or multiple topics with optional TF-IDF ranking."""
        topic_filter = {t.strip().lower() for t in (topics or []) if t.strip()}
        type_filter = {ct.strip().lower() for ct in (content_types or []) if ct.strip()}
        level_filter = level.strip().lower() if level else None

        scored: list[tuple[float, dict[str, Any]]] = []
        for item in self.items:
            if topic_filter and not (topic_filter.intersection(item.get("topics", []))):
                continue
            if level_filter and item.get("level") != level_filter:
                continue
            if type_filter and item.get("content_type") not in type_filter:
                continue
            if max_hours is not None and float(item.get("estimated_hours", 0.0)) > max_hours:
                continue

            sim = self._cosine_similarity(query, item["id"]) if query.strip() else 1.0
            if query.strip() and sim <= 0.0:
                continue

            enriched = dict(item)
            enriched["relevance_score"] = sim
            scored.append((sim, enriched))

        # Sort by relevance desc, then level progression (beginner -> intermediate -> advanced)
        level_rank = {"beginner": 0, "intermediate": 1, "advanced": 2}
        scored.sort(key=lambda pair: (-pair[0], level_rank.get(pair[1]["level"], 9), pair[1]["id"]))
        return [item for _, item in scored[:limit]]


_STORE: Optional[GoogleSkillsCatalogStore] = None


def get_catalog_store() -> GoogleSkillsCatalogStore:
    """Return a cached GoogleSkillsCatalogStore instance."""
    global _STORE
    if _STORE is None:
        _STORE = GoogleSkillsCatalogStore()
    return _STORE
