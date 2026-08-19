"""
retriever.py
─────────────
ANN Retrieval via FAISS — recherche les chunks les plus pertinents
pour une alerte donnée.

Stratégie de query "code-aware" :
  La query n'est pas juste le message d'erreur brut.
  Elle est enrichie avec :
    - La colonne DB en erreur (extraite du message SQL)
    - Les champs JSON associés (via DB_TO_JSON_MAP)
    - L'exception et la catégorie
    - Le nom de la méthode suspectée (si détectable)

  Cela permet de faire le pont sémantique :
    Alert: "Column 'name' cannot be null"
    Query: "name shortName employerName setAttributes null NOT NULL column"
    Code:  "$this->model->name = $payload['shortName']"
"""

from __future__ import annotations

import logging
import pickle
import re
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

log = logging.getLogger("ZembraRetriever")

INDEX_DIR  = Path(__file__).parent / "indexes"
MODEL_NAME = "BAAI/bge-base-en-v1.5"

# Même map que dans indexer.py
DB_TO_JSON_MAP = {
    "name":                       ["shortName", "name", "employerName"],
    "remote_id":                  ["id", "employerId", "remoteId"],
    "global_rating":              ["overallRating", "ratingValue", "starRating"],
    "native_total_reviews_count": ["reviewCount", "totalReviews", "reviewsCount"],
    "url":                        ["reviewsUrl", "profileUrl", "canonicalUrl"],
    "slug":                       ["slug", "urlSlug", "pageSlug"],
    "author":                     ["author", "authorName", "displayName"],
    "rating":                     ["rating", "starRating", "ratingValue"],
    "body":                       ["pros", "cons", "summary", "text", "reviewText"],
}

# Exception → méthodes suspectées
EXCEPTION_HINTS = {
    "QueryException":                  "setAttributes setCandidateAttributes parseReview null column NOT NULL",
    "InvalidDataFormatFromSource":     "validateCrawledData parseReviews parseReview structure changed",
    "TypeError":                       "parseReview setAttributes undefined array key null coalescing",
    "ErrorException":                  "parseReview setAttributes undefined index null",
    "UnexpectedResponseCodeException": "getBySlug validateResponse 403 bot detection proxy",
    "NetworkTokenExpiredException":    "generateNewToken isTokenExpired adjustRequest OAuth",
    "NetworkTokenGenerationException": "generateNewToken createGQLRequest token CSRF",
    "InvalidPageException":            "getBySlug validateResponse setCandidateAttributes 404",
    "MaxAttemptsExceededException":    "getReviewRequests queue retry exhaustion",
}


class ZembraRetriever:
    """
    Recherche ANN dans l'index FAISS pour trouver les chunks pertinents.
    """

    def __init__(
        self,
        index_dir:  Path = INDEX_DIR,
        model_name: str  = MODEL_NAME,
        top_k:      int  = 6,
    ):
        self.index_dir  = index_dir
        self.top_k      = top_k
        self._indexes:  dict[str, faiss.Index]  = {}
        self._metadata: dict[str, list[dict]]   = {}

        log.info("Chargement du modèle d'embedding : %s", model_name)
        try:
            self.model = SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            self.model = SentenceTransformer(model_name)

    # ── Public API ─────────────────────────────────────────────────────────────
    def retrieve(
        self,
        network:    str,
        alert_data: dict[str, Any],
        raw_alert:  str = "",
        top_k:      int | None = None,
    ) -> list[dict]:
        """
        Recherche les chunks les plus pertinents pour l'alerte.

        Returns:
            Liste de chunks triés par score de pertinence (score inclus).
        """
        k = top_k or self.top_k

        # Charger l'index si pas encore en mémoire
        if network not in self._indexes:
            if not self._load_index(network):
                log.warning("Index '%s' non disponible.", network)
                return []

        index    = self._indexes[network]
        metadata = self._metadata[network]

        # Construire la query enrichie
        query = self._build_query(alert_data, raw_alert)
        log.info("Query ANN : %s", query[:120])

        # Encoder la query
        query_emb = self.model.encode(
            [query],
            convert_to_numpy=True,
            normalize_embeddings=True,
        ).astype(np.float32)

        # Recherche ANN
        scores, indices = index.search(query_emb, min(k, index.ntotal))

        # Construire les résultats
        results: list[dict] = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0:
                continue
            chunk = {**metadata[idx], "faiss_score": float(score)}
            results.append(chunk)

        log.info(
            "ANN retrieval '%s' : %d chunks (top score=%.3f)",
            network, len(results), results[0]["faiss_score"] if results else 0,
        )
        return results

    # ── Query Builder ──────────────────────────────────────────────────────────
    def _build_query(self, alert_data: dict, raw_alert: str) -> str:
        """
        Construit une query sémantique enrichie pour le pont alerte ↔ code.

        Exemple :
          Alert: "Column 'name' cannot be null"
          Query: "setAttributes name shortName employerName null NOT NULL column
                  QueryException Parser Error Glassdoor ReviewNetworks"
        """
        parts: list[str] = []

        exception = alert_data.get("exception", "")
        message   = alert_data.get("message", "")
        category  = alert_data.get("classifier", "")
        service   = alert_data.get("service_target", "")

        # 1. Exception + hints de méthodes
        if exception:
            parts.append(exception)
            hint = EXCEPTION_HINTS.get(exception, "")
            if hint:
                parts.append(hint)

        # 2. Catégorie
        if category:
            parts.append(category)

        # 3. Extraire la colonne DB du message SQL
        #    "Column 'name' cannot be null" → "name"
        col_match = re.search(r"column ['\"]?(\w+)['\"]?", message, re.IGNORECASE)
        if col_match:
            db_col = col_match.group(1).lower()
            parts.append(f"DB column {db_col} NOT NULL null value")
            # Ajouter les champs JSON associés
            json_fields = DB_TO_JSON_MAP.get(db_col, [])
            if json_fields:
                parts.append(f"JSON fields: {' '.join(json_fields)}")
                parts.append(f"payload['{json_fields[0]}'] null coalescing ?? fix")

        # 4. Extraire les colonnes depuis le SQL brut dans l'alerte
        #    "SET name = ?, slug = ?" → ["name", "slug"]
        sql_cols = re.findall(r'(\w+)\s*=\s*\?', raw_alert)
        for col in sql_cols:
            col = col.lower()
            if col in DB_TO_JSON_MAP:
                json_fields = DB_TO_JSON_MAP[col]
                parts.append(f"{col} {' '.join(json_fields)}")

        # 5. Contexte réseau
        network_name = service.replace(" scraper", "").replace(" parser", "").strip()
        if network_name:
            parts.append(f"{network_name} ReviewNetworks setAttributes parseReview")

        # 6. Message brut (tronqué)
        if message:
            parts.append(message[:200])

        return " | ".join(parts)

    # ── Index Loading ──────────────────────────────────────────────────────────
    def _load_index(self, network: str) -> bool:
        """Charge l'index FAISS et les métadonnées depuis le disque."""
        index_path = self.index_dir / f"{network}.faiss"
        meta_path  = self.index_dir / f"{network}_meta.pkl"

        if not index_path.exists() or not meta_path.exists():
            log.warning("Index non trouvé pour '%s'. Lancez ZembraIndexer.build('%s') d'abord.", network, network)
            return False

        try:
            self._indexes[network]  = faiss.read_index(str(index_path))
            with open(meta_path, "rb") as f:
                self._metadata[network] = pickle.load(f)
            log.info("Index '%s' chargé : %d vecteurs.", network, self._indexes[network].ntotal)
            return True
        except Exception as e:
            log.error("Erreur chargement index '%s' : %s", network, e)
            return False
