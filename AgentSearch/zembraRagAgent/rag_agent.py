"""
rag_agent.py
─────────────
Pipeline : Alert → Signal Extraction → Code Filtering → Exact Evidence → Fallback FAISS

Principe :
  On ne fait PAS une recherche générique.
  On extrait des signaux précis depuis la classification et l'alerte brute,
  puis on filtre les chunks de façon déterministe.
  FAISS n'est utilisé qu'en fallback si les signaux ne suffisent pas.

Exemple concret (alerte Glassdoor) :
  Alert  : "Column 'name' cannot be null, SQL: update review_pages set name=?"
  Signal : table=review_pages, column=name, json_field=shortName, layer=ReviewNetworks
  Filter : chunks qui écrivent dans review_pages → setAttributes(), setCandidateAttributes()
  Result : setAttributes() [L84-103] — c'est là que le bug est
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

log = logging.getLogger("RAGAgent")

NETWORKS_DIR = Path(__file__).parent / "networks"
INDEX_DIR    = Path(__file__).parent / "indexes"

NETWORK_FILES: dict[str, str] = {
    "glassdoor":   "glassdoor_rag_chunks.json",
    "google":      "google_rag_chunks.json",
    "yelp":        "yelp_rag_chunks.json",
    "trustpilot":  "trustpilot_rag_chunks.json",
    "booking":     "booking_rag_chunks.json",
    "booking.com": "booking_rag_chunks.json",
    "capterra":    "capterra_rag_chunks.json",
    "tripadvisor": "tripadvisor_rag_chunks.json",
    "yellowpages": "yellowpages_rag_chunks.json",
    "yell":        "yell_rag_chunks.json",
    "treatwell":   "treatwell_rag_chunks.json",
    "indeed":      "indeed_rag_chunks.json",
}

# ── Signal tables ──────────────────────────────────────────────────────────────

# Quelle table DB → quelles méthodes l'écrivent
TABLE_TO_METHODS: dict[str, list[str]] = {
    "review_pages":   ["setAttributes", "setCandidateAttributes"],
    "reviews":        ["parseReview"],
    "crawl_attempts": ["getBySlug", "getReviewRequests"],
}

# Quelle colonne DB → quels champs JSON la remplissent
DB_TO_JSON: dict[str, list[str]] = {
    "name":                       ["shortName", "employerName", "name"],
    "remote_id":                  ["id", "employerId", "remoteId"],
    "global_rating":              ["overallRating", "ratingValue", "starRating"],
    "native_total_reviews_count": ["reviewCount", "totalReviews"],
    "url":                        ["reviewsUrl", "profileUrl"],
    "slug":                       ["slug", "urlSlug"],
    "author":                     ["author", "authorName", "displayName"],
    "rating":                     ["rating", "starRating"],
    "body":                       ["pros", "cons", "summary", "text"],
}

# Quelle exception → quelles méthodes sont suspectées
EXCEPTION_TO_METHODS: dict[str, list[str]] = {
    "QueryException":                  ["setAttributes", "setCandidateAttributes", "parseReview"],
    "SQLSTATE[23000]":                 ["setAttributes", "setCandidateAttributes"],
    "InvalidDataFormatFromSource":     ["validateCrawledData", "parseReviews", "parseReview"],
    "TypeError":                       ["parseReview", "setAttributes"],
    "ErrorException":                  ["parseReview", "setAttributes"],
    "UnexpectedResponseCodeException": ["getBySlug", "validateResponse"],
    "NetworkTokenExpiredException":    ["generateNewToken", "isTokenExpired"],
    "NetworkTokenGenerationException": ["generateNewToken", "createGQLRequest"],
    "InvalidPageException":            ["getBySlug", "validateResponse", "setCandidateAttributes"],
    "MaxAttemptsExceededException":    ["getReviewRequests", "getBySlug"],
}

# Quelle catégorie → quel layer PHP
CATEGORY_TO_LAYER: dict[str, str] = {
    "Parser Error":   "ReviewNetworks",
    "Anti-Bot Block": "APIClients",
    "Crawl Timeout":  "APIClients",
    "Token Failure":  "APIClients",
    "Infra Failure":  "",   # pas de layer spécifique
    "Target Error":   "APIClients",
}


class RAGAgent:
    """
    Sélectionne les chunks RAG par signaux déterministes + fallback FAISS.
    """

    def __init__(self, networks_dir: Path = NETWORKS_DIR, top_k: int = 6):
        self.networks_dir = networks_dir
        self.top_k        = top_k
        self._cache: dict[str, list[dict]] = {}
        self._retriever = None
        try:
            from zembraRagAgent.retriever import ZembraRetriever
            self._retriever = ZembraRetriever(index_dir=INDEX_DIR, top_k=top_k)
            log.info("RAGAgent: FAISS disponible (fallback activé).")
        except Exception as e:
            log.info("RAGAgent: FAISS non disponible (%s).", e)

    # ── Public ─────────────────────────────────────────────────────────────────
    def retrieve(self, alert_data: dict[str, Any], raw_alert: str = "") -> dict[str, Any]:
        """
        Pipeline principal :
          1. Détecter le réseau
          2. Extraire les signaux
          3. Filtrer les chunks par signaux
          4. Fallback FAISS si résultats insuffisants
        """
        network = self._detect_network(alert_data, raw_alert)
        if not network:
            return {"network": None, "chunks": [], "rag_context": "", "chunk_count": 0, "mode": "none"}

        log.info("RAGAgent: réseau = '%s'", network)

        # ── Étape 1 : Extraction des signaux ──────────────────────────────────
        signals = self._extract_signals(alert_data, raw_alert)
        log.info("RAGAgent: signaux extraits = %s", signals)

        # ── Étape 2 : Chargement des chunks ───────────────────────────────────
        all_chunks = self._load_chunks(network)
        if not all_chunks:
            return {"network": network, "chunks": [], "rag_context": "", "chunk_count": 0, "mode": "none"}

        # ── Étape 3 : Filtrage déterministe par signaux ───────────────────────
        scored = self._score_by_signals(all_chunks, signals)
        selected = [c for _, c in scored if _ > 0][:self.top_k]

        # ── Étape 4 : Fallback FAISS si résultats insuffisants ────────────────
        mode = "signal"
        if len(selected) < 3 and self._retriever and (INDEX_DIR / f"{network}.faiss").exists():
            log.info("RAGAgent: résultats insuffisants (%d) → fallback FAISS.", len(selected))
            faiss_chunks = self._retriever.retrieve(network, alert_data, raw_alert, self.top_k)
            if faiss_chunks:
                selected = faiss_chunks
                mode = "faiss_fallback"

        log.info("RAGAgent [%s]: %d chunks pour '%s'.", mode, len(selected), network)

        return {
            "network":     network,
            "chunks":      selected,
            "rag_context": self._format_chunks(selected, network, signals),
            "chunk_count": len(selected),
            "mode":        mode,
            "signals":     signals,
        }

    # ── Signal Extraction ──────────────────────────────────────────────────────
    def _extract_signals(self, alert_data: dict, raw_alert: str) -> dict:
        """
        Extrait les signaux précis depuis la classification et l'alerte brute.

        Exemple pour l'alerte Glassdoor :
          Input  : exception=SQLSTATE[23000], SQL: update review_pages set name=?
          Output : {
            "exception":   "SQLSTATE[23000]",
            "category":    "Parser Error",
            "layer":       "ReviewNetworks",
            "sql_table":   "review_pages",
            "sql_columns": ["name", "slug", "url"],
            "null_column": "name",
            "json_fields": ["shortName", "employerName"],
            "methods":     ["setAttributes", "setCandidateAttributes"],
          }
        """
        exception = alert_data.get("exception", "")
        category  = alert_data.get("classifier", "")
        message   = alert_data.get("message", "")
        combined  = raw_alert + " " + message

        signals: dict[str, Any] = {
            "exception":   exception,
            "category":    category,
            "layer":       CATEGORY_TO_LAYER.get(category, ""),
            "sql_table":   None,
            "sql_columns": [],
            "null_column": None,
            "json_fields": [],
            "methods":     [],
        }

        # Extraire la table SQL depuis le message brut
        # "update review_pages set ..." → "review_pages"
        table_match = re.search(
            r'\b(update|insert into|from)\s+([`"]?(\w+)[`"]?)',
            combined, re.IGNORECASE
        )
        if table_match:
            signals["sql_table"] = table_match.group(3).lower()

        # Extraire les colonnes SET col = ?
        # "SET name = ?, slug = ?" → ["name", "slug"]
        signals["sql_columns"] = [
            c.lower() for c in re.findall(r'(\w+)\s*=\s*\?', combined)
        ]

        # Identifier la colonne null depuis le message
        # "Column 'name' cannot be null" → "name"
        null_match = re.search(r"column ['\"]?(\w+)['\"]?", message, re.IGNORECASE)
        if null_match:
            signals["null_column"] = null_match.group(1).lower()

        # Mapper colonne null → champs JSON associés
        if signals["null_column"] and signals["null_column"] in DB_TO_JSON:
            signals["json_fields"] = DB_TO_JSON[signals["null_column"]]

        # Déterminer les méthodes candidates
        methods = set()

        # Via la table SQL
        if signals["sql_table"] and signals["sql_table"] in TABLE_TO_METHODS:
            methods.update(TABLE_TO_METHODS[signals["sql_table"]])

        # Via l'exception
        for exc_key, exc_methods in EXCEPTION_TO_METHODS.items():
            if exc_key.lower() in exception.lower():
                methods.update(exc_methods)
                break

        signals["methods"] = list(methods)

        return signals

    # ── Code Filtering ─────────────────────────────────────────────────────────
    def _score_by_signals(
        self, chunks: list[dict], signals: dict
    ) -> list[tuple[float, dict]]:
        """
        Score déterministe basé sur les signaux extraits.

        Score = somme de points selon les correspondances :
          +5  méthode dans signals["methods"]  (table + exception match)
          +3  colonne null dans embedding_text du chunk
          +3  champ JSON dans embedding_text du chunk
          +2  layer correct (ReviewNetworks vs APIClients)
          +1  exception dans throws du chunk
          -2  mauvais layer (APIClients pour Parser Error)
        """
        layer       = signals.get("layer", "")
        methods     = set(signals.get("methods", []))
        null_col    = signals.get("null_column", "")
        json_fields = signals.get("json_fields", [])
        exception   = signals.get("exception", "").lower()

        scored: list[tuple[float, dict]] = []

        for chunk in chunks:
            score     = 0.0
            name      = chunk.get("name", "")
            embed     = (chunk.get("embedding_text", "") + " " + chunk.get("description", "")).lower()
            throws    = [t.lower() for t in chunk.get("throws", [])]
            file_path = chunk.get("file_path", "")

            # +5 : méthode candidate directe
            if name in methods:
                score += 5.0

            # +3 : colonne null mentionnée dans le chunk
            if null_col and null_col in embed:
                score += 3.0

            # +3 : champ JSON associé mentionné dans le chunk
            for jf in json_fields:
                if jf.lower() in embed:
                    score += 3.0
                    break  # un seul bonus

            # +2 : bon layer
            if layer and layer in file_path:
                score += 2.0

            # -2 : mauvais layer (APIClients pour Parser Error)
            if layer == "ReviewNetworks" and "APIClients" in file_path:
                score -= 2.0

            # +1 : exception dans throws
            if any(exception in t for t in throws):
                score += 1.0

            # +0.5 : constants toujours utiles
            if chunk.get("type") == "constants":
                score += 0.5

            scored.append((score, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)
        return scored

    # ── Helpers ────────────────────────────────────────────────────────────────
    def _detect_network(self, alert_data: dict, raw_alert: str) -> str | None:
        text = " ".join([
            alert_data.get("service_target", ""),
            alert_data.get("file", ""),
            raw_alert,
        ]).lower()
        for alias in NETWORK_FILES:
            if re.search(r'\b' + re.escape(alias.replace(".", r"\.")) + r'\b', text):
                return alias
        return None

    def _load_chunks(self, network: str) -> list[dict]:
        if network in self._cache:
            return self._cache[network]
        fp = self.networks_dir / NETWORK_FILES.get(network, "")
        if not fp.exists():
            return []
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            return []
        flat = []
        for fi in data.get("rag_template", {}).get("files", []):
            for c in fi.get("chunks", []):
                flat.append({**c, "file_path": fi.get("path", "")})
        self._cache[network] = flat
        return flat

    def _format_chunks(self, chunks: list[dict], network: str, signals: dict) -> str:
        if not chunks:
            return ""

        lines = [f"=== {network.upper()} — RELEVANT CODE CHUNKS ==="]

        # Afficher les signaux extraits pour transparence
        if signals.get("sql_table"):
            lines.append(f"\nSignals: table={signals['sql_table']}"
                         f" | null_col={signals.get('null_column')}"
                         f" | json_fields={signals.get('json_fields')}"
                         f" | methods={signals.get('methods')}")

        by_file: dict[str, list[dict]] = {}
        for c in chunks:
            by_file.setdefault(c.get("file_path", "unknown"), []).append(c)

        for fp, fchunks in by_file.items():
            lines.append(f"\nFILE: {fp}")
            for c in fchunks:
                name   = c.get("name", c.get("chunk_id", ""))
                sig    = c.get("signature", "")
                desc   = c.get("description", "")
                throws = c.get("throws", [])
                lref   = c.get("lines", "")
                embed  = c.get("embedding_text", "")
                score  = c.get("faiss_score", "")
                score_str = f" [faiss={score:.3f}]" if isinstance(score, float) else ""

                if c.get("type") == "constants":
                    lines.append(f"  CONSTANTS (L{lref}): {', '.join(c.get('names', []))}")
                    lines.append(f"    → {embed[:200]}")
                else:
                    lines.append(f"  METHOD {name}(){score_str} [L{lref}]")
                    if sig:    lines.append(f"    Signature : {sig}")
                    lines.append(f"    Purpose   : {desc}")
                    if throws: lines.append(f"    Throws    : {', '.join(throws)}")
                    if embed and embed != desc:
                        lines.append(f"    Detail    : {embed[:300]}")

        return "\n".join(lines)
