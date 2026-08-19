import re
from sentence_transformers import SentenceTransformer, util
try:
    from sentence_transformers import CrossEncoder
except Exception:
    CrossEncoder = None
from rank_bm25 import BM25Okapi

class EvidenceManager:
    """
    Reranking hybride : BM25 (lexical) + Cosine Similarity (semantic) + Heuristics.

    Score final = (bm25 * 0.35) + (cosine * 0.45) + (heuristics * 0.20)
    """

    def __init__(self, model_name="BAAI/bge-base-en-v1.5"):
        try:
            self.model = SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            self.model = SentenceTransformer(model_name)
        # Cache cross-encoder at instance level to avoid reloading on every call
        self._cross_encoder = None
        if CrossEncoder is not None:
            try:
                self._cross_encoder = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
            except Exception:
                self._cross_encoder = None
        print(f"   [Evidence] Reranker hybride prêt (BM25 + Cosine + Heuristics | {model_name})")

    # ── Chunking ──────────────────────────────────────────────────────────────
    def chunk_text(self, text: str, chunk_size: int = 1500, overlap: int = 200) -> list:
        """
        Découpe un texte en chunks avec overlap.

        chunk_size=1500 chars — assez grand pour conserver le contexte complet
        d'une réponse Stack Overflow (cause + explication + commandes).
        overlap=200 chars — évite de couper une phrase importante en deux chunks.
        """
        if not text:
            return []
        text = re.sub(r'\s+', ' ', text).strip()
        chunks = []
        step = chunk_size - overlap
        for i in range(0, len(text), step):
            chunk = text[i:i + chunk_size]
            if len(chunk) >= 100:   # ignorer les micro-chunks de fin
                chunks.append(chunk)
        return chunks

    # ── Heuristics ────────────────────────────────────────────────────────────
    def _heuristic_score(
        self,
        chunk: dict,
        query_tokens: set,
        anchor_tokens: set | None = None,
    ) -> float:
        text  = chunk.get("text", "").lower()
        text_tokens = set(re.findall(r'\w+', text))
        score = 0.0

        code_signals = ["```", "$ ", "sudo ", "config", "->", "::", "<?php",
                        "redis", "mysql", "laravel", "artisan", "queue"]
        code_hits = sum(1 for s in code_signals if s in text)
        score += min(code_hits * 0.08, 0.40)

        overlap = len(query_tokens & text_tokens)
        score += min(overlap * 0.05, 0.40)

        # Bonus when classifier keywords / message anchor tokens appear in chunk
        if anchor_tokens:
            anchor_hits = len(anchor_tokens & text_tokens)
            score += min(anchor_hits * 0.06, 0.30)

        score += chunk.get("reliability", 0.5) * 0.20

        return min(score, 1.0)

    # ── Main reranker ─────────────────────────────────────────────────────────
    def rerank_evidence(
        self,
        query: str,
        documents: list,
        top_k: int = 10,
        bm25_query: str | None = None,
        anchor_tokens: set | None = None,
    ) -> list:
        if not documents:
            return []

        # FIX : lire 'text' (WebSearchAgent) avec fallback 'raw_content' (legacy)
        all_chunks = []
        for doc in documents:
            content = doc.get("text") or doc.get("raw_content") or doc.get("content", "")
            for chunk in self.chunk_text(content):
                all_chunks.append({
                    "text":        chunk,
                    "url":         doc.get("url", ""),
                    "reliability": doc.get("reliability", 0.5),
                    "title":       doc.get("title", ""),
                    "query_hit":   doc.get("query_hit", ""),
                })

        if not all_chunks:
            return []

        chunk_texts = [c["text"] for c in all_chunks]
        query_tokens = set(re.findall(r'\w+', query.lower()))
        lexical_query = (bm25_query or query).strip()

        # -------- BM25 scores & ranks (lexical: message anchor + classifier keywords) --------
        tokenized_corpus = [re.findall(r'\w+', t.lower()) for t in chunk_texts]
        bm25 = BM25Okapi(tokenized_corpus)
        query_tok = re.findall(r'\w+', lexical_query.lower())
        bm25_raw = bm25.get_scores(query_tok)
        # produce descending rank (1 = best)
        bm25_order = sorted(range(len(bm25_raw)), key=lambda i: bm25_raw[i], reverse=True)
        bm25_ranks = {idx: rank + 1 for rank, idx in enumerate(bm25_order)}

        # normalize bm25 for record keeping
        bm25_max = max(bm25_raw) if max(bm25_raw) > 0 else 1.0
        bm25_norm = [float(s) / bm25_max for s in bm25_raw]

        # -------- Embedding cosine scores & ranks (semantic: message + exception) --------
        query_emb = self.model.encode(query, convert_to_tensor=True)
        chunk_embs = self.model.encode(chunk_texts, convert_to_tensor=True)
        cos_scores_tensor = util.cos_sim(query_emb, chunk_embs)[0]
        cos_scores = [max(0.0, float(s)) for s in cos_scores_tensor]
        cos_order = sorted(range(len(cos_scores)), key=lambda i: cos_scores[i], reverse=True)
        cos_ranks = {idx: rank + 1 for rank, idx in enumerate(cos_order)}

        # -------- RRF fusion of BM25 + Embedding ranks --------
        # Reciprocal Rank Fusion: sum_{r in ranks} 1/(k + r)
        RRF_K = 60
        rrf_scores = []
        for i in range(len(all_chunks)):
            r1 = bm25_ranks.get(i, len(all_chunks) + 1)
            r2 = cos_ranks.get(i, len(all_chunks) + 1)
            rrf = 1.0 / (RRF_K + r1) + 1.0 / (RRF_K + r2)
            rrf_scores.append(rrf)

        # attach intermediate scores
        for i, chunk in enumerate(all_chunks):
            chunk["bm25_score"] = float(bm25_norm[i])
            chunk["cosine_score"] = float(cos_scores[i])
            chunk["rrf_score"] = float(rrf_scores[i])
            chunk["heuristic"] = self._heuristic_score(
                chunk, query_tokens, anchor_tokens=anchor_tokens
            )

        # -------- Select Top 12 by RRF (reduced from 20 to speed up cross-encoder on CPU) --------
        TOP_RRF = 12
        idxs_by_rrf = sorted(range(len(all_chunks)), key=lambda i: rrf_scores[i], reverse=True)
        top_rrf_idxs = idxs_by_rrf[:min(TOP_RRF, len(all_chunks))]
        top_rrf_chunks = [all_chunks[i] for i in top_rrf_idxs]

        # -------- Cross-Encoder rerank on top candidates --------
        cross_scores = []
        if self._cross_encoder is not None:
            try:
                pairs = [[query, c["text"]] for c in top_rrf_chunks]
                preds = self._cross_encoder.predict(pairs)
                cross_scores = [float(p) for p in preds]
            except Exception:
                cross_scores = []

        # Fallback: if CrossEncoder not available or failed, use embedding scores
        if not cross_scores:
            # use normalized cosine scores among top_rrf_chunks
            cs = [c["cosine_score"] for c in top_rrf_chunks]
            max_cs = max(cs) if cs and max(cs) > 0 else 1.0
            cross_scores = [float(x) / max_cs for x in cs]

        # Normalise the reranker scores so downstream output stays readable.
        # Cross-encoder logits can be negative, which is fine internally but
        # confusing in logs and UI. We keep the raw value separately.
        if cross_scores:
            cross_min = min(cross_scores)
            cross_max = max(cross_scores)
            if cross_max > cross_min:
                normalized_cross_scores = [
                    float((s - cross_min) / (cross_max - cross_min))
                    for s in cross_scores
                ]
            else:
                normalized_cross_scores = [1.0 for _ in cross_scores]
        else:
            normalized_cross_scores = []

        # attach cross scores
        for c, raw_score, norm_score in zip(top_rrf_chunks, cross_scores, normalized_cross_scores):
            c["cross_score_raw"] = float(raw_score)
            c["cross_score"] = float(norm_score)

        # -------- Top 5 after cross-encoder --------
        TOP_CROSS = 5
        top_cross = sorted(top_rrf_chunks, key=lambda x: x.get("cross_score", 0.0), reverse=True)[:min(TOP_CROSS, len(top_rrf_chunks))]

        # -------- Heuristic Bonus Final --------
        # Apply heuristic bonus to reorder within top results. Heuristic already in [0,1]
        for c in top_cross:
            # final_score stays in [0, 1] for easier interpretation.
            heuristic = c.get("heuristic", 0.0)
            c["final_score"] = min(1.0, float(c.get("cross_score", 0.0)) + (heuristic * 0.10))

        final_sorted = sorted(top_cross, key=lambda x: x.get("final_score", 0.0), reverse=True)
        return final_sorted[:top_k]