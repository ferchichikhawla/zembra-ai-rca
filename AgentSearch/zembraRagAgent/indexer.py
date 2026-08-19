"""
indexer.py
──────────
Construit et persiste l'index FAISS pour les chunks RAG Zembra.

Stratégie d'embedding "code-aware" :
  Chaque chunk est représenté par un texte enrichi qui combine :
    - Le nom de la méthode
    - Sa signature PHP
    - Les colonnes DB qu'elle écrit (extraites de embedding_text)
    - Les champs JSON qu'elle lit (extraites de embedding_text)
    - Les exceptions qu'elle lève
    - La description sémantique

  Cela permet de faire le pont entre :
    Alert: "Column 'name' cannot be null"
    Code:  "$this->model->name = $payload['shortName']"
  même si les mots sont différents.

Usage :
    from zembraRagAgent.indexer import ZembraIndexer
    indexer = ZembraIndexer()
    indexer.build_all()          # indexe tous les réseaux disponibles
    indexer.build("glassdoor")   # indexe un réseau spécifique
"""

from __future__ import annotations

import json
import logging
import pickle
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

log = logging.getLogger("ZembraIndexer")

NETWORKS_DIR = Path(__file__).parent / "networks"
INDEX_DIR    = Path(__file__).parent / "indexes"
MODEL_NAME   = "BAAI/bge-base-en-v1.5"

# Colonnes DB → champs JSON Glassdoor (pour enrichir les embeddings)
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


class ZembraIndexer:
    """
    Construit l'index FAISS pour la recherche ANN sur les chunks Zembra.
    """

    def __init__(
        self,
        networks_dir: Path = NETWORKS_DIR,
        index_dir:    Path = INDEX_DIR,
        model_name:   str  = MODEL_NAME,
    ):
        self.networks_dir = networks_dir
        self.index_dir    = index_dir
        self.index_dir.mkdir(parents=True, exist_ok=True)

        log.info("Chargement du modèle d'embedding : %s", model_name)
        try:
            self.model = SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            self.model = SentenceTransformer(model_name)
        log.info("Modèle prêt.")

    # ── Public API ─────────────────────────────────────────────────────────────
    def build_all(self) -> None:
        """Indexe tous les fichiers JSON dans networks_dir."""
        files = list(self.networks_dir.glob("*_rag_chunks.json"))
        if not files:
            log.warning("Aucun fichier RAG trouvé dans %s", self.networks_dir)
            return
        for f in files:
            network = f.stem.replace("_rag_chunks", "")
            self.build(network)

    def build(self, network: str) -> None:
        """Indexe un réseau spécifique."""
        filepath = self.networks_dir / f"{network}_rag_chunks.json"
        if not filepath.exists():
            log.error("Fichier introuvable : %s", filepath)
            return

        log.info("Indexation de '%s'...", network)
        data   = json.loads(filepath.read_text(encoding="utf-8"))
        chunks = self._extract_chunks(data, network)

        if not chunks:
            log.warning("Aucun chunk extrait pour '%s'.", network)
            return

        # Construire les textes d'embedding enrichis
        texts = [self._build_embedding_text(c) for c in chunks]

        # Encoder
        log.info("Encodage de %d chunks...", len(texts))
        embeddings = self.model.encode(
            texts,
            convert_to_numpy=True,
            normalize_embeddings=True,   # cosine similarity via dot product
            show_progress_bar=True,
        )

        # Construire l'index FAISS (Inner Product = cosine sur vecteurs normalisés)
        dim   = embeddings.shape[1]
        index = faiss.IndexFlatIP(dim)
        index.add(embeddings.astype(np.float32))

        # Sauvegarder index + metadata
        index_path = self.index_dir / f"{network}.faiss"
        meta_path  = self.index_dir / f"{network}_meta.pkl"

        faiss.write_index(index, str(index_path))
        with open(meta_path, "wb") as f:
            pickle.dump(chunks, f)

        log.info(
            "Index '%s' sauvegardé : %d vecteurs, dim=%d → %s",
            network, index.ntotal, dim, index_path,
        )

    # ── Helpers ────────────────────────────────────────────────────────────────
    def _extract_chunks(self, data: dict, network: str) -> list[dict]:
        """Aplatit tous les chunks depuis le JSON RAG."""
        flat: list[dict] = []
        for file_info in data.get("rag_template", {}).get("files", []):
            file_path = file_info.get("path", "")
            for chunk in file_info.get("chunks", []):
                flat.append({
                    **chunk,
                    "file_path": file_path,
                    "network":   network,
                })
        return flat

    def _build_embedding_text(self, chunk: dict) -> str:
        """
        Construit un texte d'embedding enrichi "code-aware".

        Stratégie :
          1. Nom de méthode + signature
          2. Description sémantique
          3. Champs DB écrits → champs JSON lus (pont alerte ↔ code)
          4. Exceptions levées
          5. embedding_text original
        """
        parts: list[str] = []

        name      = chunk.get("name", "")
        sig       = chunk.get("signature", "")
        desc      = chunk.get("description", "")
        embed     = chunk.get("embedding_text", "")
        throws    = chunk.get("throws", [])
        file_path = chunk.get("file_path", "")

        # 1. Identité de la méthode
        if name:
            parts.append(f"Method: {name}")
        if sig:
            parts.append(f"Signature: {sig}")

        # 2. Description
        if desc:
            parts.append(desc)

        # 3. Pont DB ↔ JSON : enrichir avec les colonnes DB et champs JSON associés
        #    Exemple : "name" → "shortName employerName" pour matcher l'alerte
        embed_lower = embed.lower()
        for db_col, json_fields in DB_TO_JSON_MAP.items():
            if db_col in embed_lower or any(f.lower() in embed_lower for f in json_fields):
                bridge = f"DB column: {db_col} | JSON fields: {', '.join(json_fields)}"
                parts.append(bridge)

        # 4. Exceptions
        if throws:
            parts.append(f"Throws: {', '.join(throws)}")

        # 5. Texte original
        if embed:
            parts.append(embed)

        # 6. Contexte fichier
        if "ReviewNetworks" in file_path:
            parts.append("parsing layer ReviewNetworks code bug fix")
        elif "APIClients" in file_path:
            parts.append("HTTP transport layer APIClients proxy bot detection")

        return " | ".join(parts)
