from __future__ import annotations
import hashlib
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from utils.web_search_agent import WebSearchAgent   
from utils.evidence_manager import EvidenceManager  

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s – %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("RetrievalAgent")

MAX_QUERIES:       int = 5
TOP_K_RERANK:      int = 12
MAX_CONTEXT_CHARS: int = int(os.environ.get("RETRIEVAL_CONTEXT_MAX_CHARS", "16000"))
MAX_WORKERS:       int = 4

SOURCE_LABELS: dict[str, str] = {
    "stackoverflow.com": "StackOverflow",
    "stackexchange.com": "StackExchange",
    "reddit.com":        "Reddit",
}


@dataclass
class EvidenceChunk:
    url:          str
    text:         str
    score:        float = 0.0
    source_type:  str   = "Other"
    query_hit:    str   = ""
    bm25_score:   float = 0.0
    cosine_score: float = 0.0
    heuristic:    float = 0.0

    @property
    def content_hash(self) -> str:
        return hashlib.md5(self.text[:300].encode()).hexdigest()


@dataclass
class RetrievalResult:
    full_context:   str
    sources_used:   list[str]           = field(default_factory=list)
    evidence_count: int                 = 0
    query_count:    int                 = 0
    elapsed_ms:     float               = 0.0
    chunks:         list[EvidenceChunk] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "full_context":   self.full_context,
            "sources_used":   self.sources_used,
            "evidence_count": self.evidence_count,
            "query_count":    self.query_count,
            "elapsed_ms":     round(self.elapsed_ms, 1),
            "chunks":         self.chunks,
        }


def _label_source(url: str) -> str:
    for domain, label in SOURCE_LABELS.items():
        if domain in url:
            return label
    return "Other"


def _normalise_queries(
    queries_input: list[str] | dict[str, Any] | str | None,
    classification: dict[str, Any],
) -> list[str]:
    queries: list[str] = []

    if isinstance(queries_input, list):
        queries = [q for q in queries_input if isinstance(q, str) and q.strip()]

    elif isinstance(queries_input, dict):
        queries = [
            q for q in queries_input.get("queries", [])
            if isinstance(q, str) and q.strip()
        ]
        if not queries:
            for val in queries_input.values():
                if isinstance(val, list) and val:
                    queries = [q for q in val if isinstance(q, str) and q.strip()]
                    break

    elif isinstance(queries_input, str) and queries_input.strip():
        queries = [queries_input.strip()]

    # Fallback : message brut uniquement, sans termes génériques de catégorie
    if not queries:
        exc  = classification.get("exception", "")
        msg  = classification.get("message",   "")
        fallback = f"{exc} {msg}".strip()
        if fallback:
            queries = [fallback]
            log.warning("No queries provided — using fallback: %r", fallback)

    return queries[:MAX_QUERIES]


def _extract_classifier_keywords(classification: dict[str, Any]) -> list[str]:
    """Read dynamic keywords produced by ClassifierAgent.extract_query_keywords()."""
    extracted = classification.get("extracted_signals") or {}
    raw = extracted.get("keywords") or classification.get("keywords") or []

    keywords: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        kw = item.strip().lower()
        if kw and kw not in keywords:
            keywords.append(kw)

    # Extra tokens from structured signals (http codes, SQL columns, etc.)
    for field in ("http_codes", "sql_columns", "service_names"):
        for item in extracted.get(field) or []:
            if not isinstance(item, str):
                continue
            kw = item.strip().lower()
            if kw and kw not in keywords:
                keywords.append(kw)

    return keywords[:12]


def _build_rerank_queries(
    queries: list[str],
    classification: dict[str, Any],
    root_cause: str = "",
) -> dict[str, Any]:
    """
    Build two complementary rerank queries:

      semantic_query — message + exception (cosine + cross-encoder)
      bm25_query     — message anchor (×2) + exception + classifier keywords
                       (BM25 lexical match — keywords are incident-specific)
    """
    message = classification.get("message", "").strip()
    exception = classification.get("exception", "").strip()
    service = (classification.get("service_target") or "").strip()
    keywords = _extract_classifier_keywords(classification)

    # ── Semantic query: natural-language anchor for embeddings ───────────────
    semantic_parts: list[str] = []
    if root_cause and len(root_cause.split()) >= 3:
        semantic_parts.append(root_cause)
    if message:
        semantic_parts.append(message)
    if exception:
        semantic_parts.append(exception)
    if not semantic_parts and queries:
        semantic_parts.append(queries[0])
    semantic_query = " | ".join(semantic_parts)

    # ── BM25 query: message anchor + dynamic classifier keywords ─────────────
    # Repeating the message boosts term frequency in BM25Okapi scoring.
    bm25_parts: list[str] = []
    if message:
        bm25_parts.extend([message, message])
    if exception:
        bm25_parts.append(exception)
    if service:
        bm25_parts.append(service)
    bm25_parts.extend(keywords)
    if not bm25_parts and semantic_query:
        bm25_parts.append(semantic_query)
    bm25_query = " ".join(bm25_parts)

    return {
        "semantic_query": semantic_query,
        "bm25_query": bm25_query,
        "anchor_message": message,
        "keywords": keywords,
    }


def _deduplicate(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
  
    seen_hashes: set[str] = set()
    unique: list[dict[str, Any]] = []

    for doc in docs:
        text       = doc.get("text", "")
        normalized = " ".join(text.split())[:200]
        h          = hashlib.md5(normalized.encode()).hexdigest()

        if h in seen_hashes:
            continue

        seen_hashes.add(h)
        unique.append(doc)

    return unique


def _assemble_context(chunks: list[EvidenceChunk], max_chars: int) -> str:
    parts: list[str] = []
    total = 0

    for i, chunk in enumerate(chunks, 1):
        block = (
            f"--- SOURCE #{i} [{chunk.source_type}] (relevance={chunk.score:.3f}) ---\n"
            f"URL   : {chunk.url}\n"
            f"Query : {chunk.query_hit}\n\n"
            f"{chunk.text}\n"
            f"--- END SOURCE #{i} ---\n"
        )
        if total + len(block) > max_chars:
            break
        parts.append(block)
        total += len(block)

    return "\n".join(parts)


class RetrievalAgent:
    def __init__(
        self,
        web_agent:         Any | None = None,
        evidence_mgr:      Any | None = None,
        max_workers:       int = MAX_WORKERS,
        top_k:             int = TOP_K_RERANK,
        max_context_chars: int = MAX_CONTEXT_CHARS,
    ) -> None:
        self.web_agent         = web_agent    or WebSearchAgent()
        self.evidence_mgr      = evidence_mgr or EvidenceManager()
        self.max_workers       = max_workers
        self.top_k             = top_k
        self.max_context_chars = max_context_chars

    def run(
        self,
        classification: dict[str, Any],
        queries_input:  list[str] | dict[str, Any] | str | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            result = self._run(classification, queries_input)
        except Exception as exc:
            log.exception("Retrieval failed unexpectedly: %s", exc)
            result = RetrievalResult(
                full_context=f"Retrieval failed: {exc}",
                elapsed_ms=(time.perf_counter() - t0) * 1_000,
            )
        result.elapsed_ms = (time.perf_counter() - t0) * 1_000
        log.info(
            "Done — %d evidence chunks, %d sources, %.0f ms.",
            result.evidence_count,
            len(result.sources_used),
            result.elapsed_ms,
        )
        return result.to_dict()

    def _run(self, classification: dict[str, Any], queries_input: Any) -> RetrievalResult:

        # 1 — normalise queries
        queries = _normalise_queries(queries_input, classification)

        # Récupère root_cause du QueryBuilder si disponible
        root_cause = ""
        if isinstance(queries_input, dict):
            root_cause = queries_input.get("root_cause", "")

        log.info(
            "Executing %d queries (workers=%d) | Category: %s | Service: %s",
            len(queries), self.max_workers,
            classification.get("classifier", "Unknown"),
            classification.get("service_target", "Unknown"),
        )

        # 2 — parallel search
        raw_docs: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(self._search_one, q): q for q in queries}
            for future in as_completed(futures):
                q = futures[future]
                try:
                    docs = future.result()
                    for d in docs:
                        d.setdefault("query_hit", q)
                    raw_docs.extend(docs)
                except Exception as exc:
                    log.warning("Search failed for query %r: %s", q, exc)

        log.info("Raw documents collected: %d", len(raw_docs))

        # 3 — déduplication par contenu (pas par URL)
        unique_docs = _deduplicate(raw_docs)
        log.info("After deduplication: %d unique documents.", len(unique_docs))

        if not unique_docs:
            return RetrievalResult(full_context="No evidence found for the given queries.")

        # 4 — reranking: semantic query + BM25 enriched with classifier keywords
        rerank_queries = _build_rerank_queries(queries, classification, root_cause)
        semantic_query = rerank_queries["semantic_query"]
        bm25_query = rerank_queries["bm25_query"]
        log.info("Rerank semantic query: %r", semantic_query[:120])
        log.info(
            "Rerank BM25 query   : %r (keywords=%s)",
            bm25_query[:120],
            rerank_queries.get("keywords", []),
        )

        reranked = self.evidence_mgr.rerank_evidence(
            semantic_query,
            unique_docs,
            top_k=self.top_k,
            bm25_query=bm25_query,
            anchor_tokens=set(
                rerank_queries.get("keywords", [])
                + (rerank_queries.get("anchor_message", "") or "").lower().split()
            ),
        )

        # 5 — build evidence chunks
        chunks: list[EvidenceChunk] = []
        for raw in reranked:
            chunks.append(EvidenceChunk(
                url          = raw.get("url",          ""),
                text         = raw.get("text",         ""),
                score        = float(raw.get("final_score",  0.0)),
                source_type  = _label_source(raw.get("url", "")),
                query_hit    = raw.get("query_hit",    semantic_query),
                bm25_score   = float(raw.get("bm25_score",  0.0)),
                cosine_score = float(raw.get("cosine_score", 0.0)),
                heuristic    = float(raw.get("heuristic",    0.0)),
            ))

        # 6 — assemble context
        full_context = _assemble_context(chunks, self.max_context_chars)

        sources_used: list[str] = []
        seen: set[str] = set()
        for c in chunks:
            if c.url not in seen:
                sources_used.append(c.url)
                seen.add(c.url)

        return RetrievalResult(
            full_context   = full_context,
            sources_used   = sources_used,
            evidence_count = len(chunks),
            query_count    = len(queries),
            chunks         = chunks,
        )

    def _search_one(self, query: str) -> list[dict[str, Any]]:
        return self.web_agent.search(query) or []