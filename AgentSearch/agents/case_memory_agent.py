from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger("CaseMemoryAgent")

try:
    import pymongo
except ImportError:
    pymongo = None

try:
    import numpy as np
    from sentence_transformers import SentenceTransformer
except Exception:
    np = None
    SentenceTransformer = None

class CaseMemoryAgent:
    """
    MongoDB Vector Search backed memory for validated RCA cases.
    """

    def __init__(
        self,
        model_name: str = "BAAI/bge-base-en-v1.5",
        top_k: int = 3,
        min_score: float = float(os.environ.get("CASE_MEMORY_MIN_SCORE", "0.75")),
    ) -> None:
        self.top_k = top_k
        self.min_score = min_score
        self.model = None
        self.client = None
        self.db = None
        self.collection = None

        if SentenceTransformer is None or np is None:
            log.warning("Vector memory disabled: SentenceTransformer unavailable.")
            return

        try:
            self.model = SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            self.model = SentenceTransformer(model_name)

        if pymongo:
            mongo_uri = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")
            try:
                self.client = pymongo.MongoClient(
                    mongo_uri, 
                    tls=True, 
                    tlsAllowInvalidCertificates=True,
                    serverSelectionTimeoutMS=2000
                )
                # Verify connection immediately
                self.client.admin.command('ping')
                self.db = self.client["sre_agents"]
                self.collection = self.db["case_memory"]
            except Exception as e:
                log.warning("Unable to connect to MongoDB (vector search memory fallback to offline): %s", e)
                self.client = None
                self.db = None
                self.collection = None

    def rebuild(self) -> int:
        """Rebuild the MongoDB vector collection from approved cases."""
        if self.model is None or self.collection is None:
            return 0

        cases = self._load_approved_cases()
        if not cases:
            try:
                self.collection.delete_many({})
            except Exception:
                pass
            return 0

        texts = [self._case_to_text(case) for case in cases]
        embeddings = self.model.encode(
            texts,
            convert_to_numpy=True,
            normalize_embeddings=True,
        ).astype(np.float32)

        docs = []
        for i, case in enumerate(cases):
            docs.append({
                "case_id": case.get("id", str(i)),
                "text": texts[i],
                "embedding": embeddings[i].tolist(),
                "case": case
            })

        try:
            self.collection.delete_many({})
            if docs:
                self.collection.insert_many(docs)
            return len(docs)
        except Exception as e:
            log.error("Failed to rebuild MongoDB case_memory: %s", e)
            return 0

    def retrieve(
        self,
        alert_data: dict[str, Any],
        raw_alert: str = "",
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Recherche sémantique BGE — compare le vecteur de l'alerte courante
        contre les vecteurs stockés dans case_memory (calculés au rebuild).

        Score = cosine(alert_text_emb, stored_emb)
              + 0.05 si même exception exacte
              + 0.02 × jaccard_keywords

        Le texte encodé suit _build_embedding_text :
          classifier × 3 | exception × 2 | message × 2

        BGE capture la sémantique : 'Column name cannot be null' ≈ 'Column key cannot be null'
        sans aucune règle hardcodée.
        """
        if self.model is None or self.collection is None:
            return []

        k = top_k or self.top_k

        alert_exception  = alert_data.get("exception",  "")
        alert_message    = alert_data.get("message",    "")
        alert_classifier = alert_data.get("classifier", "")
        alert_service    = alert_data.get("service_target", "")
        alert_keywords   = (alert_data.get("extracted_signals") or {}).get("keywords", [])
        kw_set = set(w.lower() for kw in alert_keywords for w in kw.split())

        # ── Charger et filtrer par classifier ────────────────────────────────
        try:
            all_docs = list(self.collection.find({}))
        except Exception as e:
            log.error("Failed to load case_memory: %s", e)
            return []

        if not all_docs:
            if self.rebuild() > 0:
                try:
                    all_docs = list(self.collection.find({}))
                except Exception:
                    return []

        filtered = [
            doc for doc in all_docs
            if doc.get("case", {}).get("training_input", {}).get("classifier", "")
               == alert_classifier
        ] if alert_classifier else all_docs

        if not filtered:
            return []

        # ── Collecter les textes des docs ─────────────────────────────────────
        doc_exceptions:   list[str] = []
        doc_messages:     list[str] = []
        doc_stored_embs:  list      = []   # vecteur stocké au rebuild
        doc_kw_sets:      list[set] = []

        for doc in filtered:
            ti  = doc.get("case", {}).get("training_input",  {})
            doc_exceptions.append(ti.get("exception",     "") or "")
            doc_messages.append(  ti.get("message",       "") or "")
            # Vecteur stocké dans case_memory (calculé par _build_embedding_text)
            stored = doc.get("embedding")
            doc_stored_embs.append(stored if stored else None)
            doc_kws = (ti.get("extracted_signals") or {}).get("keywords", [])
            doc_kw_sets.append(set(w.lower() for kw in doc_kws for w in kw.split()))

        n = len(filtered)

        # ── Encoder le texte de l'alerte avec _build_embedding_text ──────────
        # Même format que ce qui est stocké dans case_memory → comparaison directe
        alert_text = self._build_embedding_text(
            classifier=alert_classifier,
            exception=alert_exception,
            message=alert_message,
        )

        def _safe(t: str) -> str:
            return t.strip() if t.strip() else " "

        # Encoder alerte (1 texte) + exceptions + messages pour le scoring détaillé
        batch = (
            [_safe(alert_text), _safe(alert_exception), _safe(alert_message)]
            + [_safe(t) for t in doc_exceptions]
            + [_safe(t) for t in doc_messages]
        )

        embs = self.model.encode(
            batch,
            convert_to_numpy=True,
            normalize_embeddings=True,
            batch_size=64,
            show_progress_bar=False,
        )

        alert_text_emb = embs[0]
        alert_exc_emb  = embs[1]
        alert_msg_emb  = embs[2]
        offset = 3

        doc_exc_embs = embs[offset       : offset +   n]
        doc_msg_embs = embs[offset +   n : offset + 2*n]

        # ── Scorer ────────────────────────────────────────────────────────────
        scored: list[tuple[float, dict]] = []

        for i, doc in enumerate(filtered):
            # Score principal : vecteur stocké vs vecteur alerte (même format _build_embedding_text)
            stored_emb = doc_stored_embs[i]
            if stored_emb is not None:
                stored_arr = np.array(stored_emb, dtype=np.float32)
                # Normaliser si nécessaire
                norm = np.linalg.norm(stored_arr)
                if norm > 0:
                    stored_arr = stored_arr / norm
                main_score = max(0.0, float(np.dot(alert_text_emb, stored_arr)))
            else:
                # Fallback si pas de vecteur stocké
                main_score = max(0.0, float(np.dot(alert_msg_emb, doc_msg_embs[i])))

            # Score secondaire : exception exacte booste le score
            exc_bonus = 0.0
            if alert_exception and alert_exception == doc_exceptions[i]:
                exc_bonus = 0.05

            # Keywords Jaccard
            union = len(kw_set | doc_kw_sets[i])
            kw_s  = (len(kw_set & doc_kw_sets[i]) / union if union > 0 else 0.0)

            combined = min(1.0, main_score + exc_bonus + 0.02 * kw_s)

            doc["score"]     = combined
            doc["msg_score"] = main_score
            doc["exc_score"] = exc_bonus
            doc["kw_score"]  = kw_s
            scored.append((combined, doc))

        scored.sort(key=lambda x: x[0], reverse=True)
        results = [doc for _, doc in scored if doc["score"] >= self.min_score]

        log.info(
            "Semantic retrieval (batch, n=%d): %d above threshold %.2f",
            n, len(results), self.min_score
        )
        return results[:k]

    def format_context(self, similar_cases: list[dict[str, Any]]) -> str:
        if not similar_cases:
            return ""

        lines = [
            "=== TIER 4 — CASE MEMORY (validated past incidents — use as strong reference) ===",
        ]
        for i, item in enumerate(similar_cases, 1):
            score = float(item.get("score", 0.0))

            if score >= 0.88:
                influence = "DIRECT REUSE — very high confidence match"
            elif score >= 0.75:
                influence = "HYBRID HINT — strong reference, adapt to current alert"
            else:
                influence = "WEAK — low confidence, alert signals take priority"

            case           = item.get("case", {})
            training_input = case.get("training_input", {})
            expected       = case.get("expected_output", {})
            root           = expected.get("root_cause_likely", {})

            # Detect if service/network is different from current alert
            past_service = training_input.get("service_target", "")

            lines.append(f"\n--- VALIDATED CASE #{i} (similarity={score:.3f} — {influence}) ---")
            lines.append(f"Exception : {training_input.get('exception')}")
            lines.append(f"Message   : {training_input.get('message')}")
            lines.append(f"Service   : {past_service}")
            lines.append("⚠ ADAPT: replace the past service/file names with the current alert's service/file.")

            # Root cause — facts + hypothesis + summary + analysis
            observed_facts = root.get("observed_facts", [])
            hypothesis     = root.get("hypothesis", "")
            summary        = root.get("summary", "")
            analysis       = root.get("technical_analysis", "")

            if observed_facts:
                lines.append("\nObserved facts :")
                for fact in observed_facts[:3]:
                    lines.append(f"  • {fact}")
            if hypothesis:
                lines.append(f"\nHypothesis : {hypothesis}")
            if summary:
                lines.append(f"\nValidated root cause : {summary}")
            if analysis and score >= 0.75:
                lines.append(f"Technical detail     : {analysis[:300]}")

            # Alternative causes
            alt_causes = expected.get("alternative_causes", [])
            if alt_causes and score >= 0.75:
                lines.append("\nAlternative causes considered :")
                for alt in alt_causes[:3]:
                    lines.append(f"  - {alt.get('cause', '')} : {alt.get('reason_not_excluded', '')[:100]}")

            # Investigation checks
            investigation = expected.get("investigation", {})
            checks = investigation.get("checks", [])
            if checks and score >= 0.75:
                lines.append("\nValidated investigation steps :")
                for chk in checks[:2]:
                    cmd = chk.get("check", "")
                    if cmd:
                        lines.append(f"  $ {cmd}")

            # Practical actions — full detail
            actions = expected.get("practical_actions", [])
            if actions and score >= 0.70:
                lines.append("\nValidated actions (adapt to current alert) :")
                for act in actions[:3]:
                    step      = act.get("step", "")
                    narrative = act.get("narrative", "") or act.get("explanation", "")
                    command   = act.get("command", "")
                    snippet   = act.get("code_snippet", "")
                    lang      = act.get("snippet_language", "")
                    if step:
                        lines.append(f"\n  {step}")
                    if narrative:
                        lines.append(f"  {narrative}")
                    if command:
                        lines.append(f"  $ {command}")
                    if snippet and snippet.strip():
                        lines.append(f"  [{lang.upper() if lang else 'CODE'}]")
                        for line in snippet.strip().splitlines()[:6]:
                            lines.append(f"    {line}")

            lines.append("")

        return "\n".join(lines)

    def _load_approved_cases(self) -> list[dict[str, Any]]:
        try:
            from agents.learning_agent import LearningAgent
            return LearningAgent().get_approved_cases()
        except Exception as exc:
            log.warning("LearningAgent unavailable: %s", exc)
            return []

    def _build_embedding_text(
        self,
        classifier: str,
        exception: str,
        message: str,
        raw_alert: str = "",
    ) -> str:
        """
        Construit le texte à encoder pour la recherche de similarité.

        Approche générique sans règles hardcodées :
        - classifier  × 3  (type de problème — concept de haut niveau)
        - exception   × 2  (classe d'erreur — discriminant technique)
        - message     × 2  (détail de l'erreur — signal le plus riche)

        Le modèle BGE capture la sémantique :
        'Column name cannot be null' ≈ 'Column key cannot be null'
        car les deux expriment le même concept d'intégrité.

        On n'a PAS besoin de règles spéciales — l'embedding sémantique le fait.
        """
        parts = (
            [classifier] * 3
            + [exception] * 2
            + [message]   * 2
        )
        return " | ".join(str(p) for p in parts if p)

    def _alert_to_text(self, alert_data: dict[str, Any], raw_alert: str) -> str:
        return self._build_embedding_text(
            classifier=alert_data.get("classifier", ""),
            exception=alert_data.get("exception",  ""),
            message=alert_data.get("message",    ""),
            raw_alert=raw_alert,
        )

    def _case_to_text(self, case: dict[str, Any]) -> str:
        ti = case.get("training_input", {})
        return self._build_embedding_text(
            classifier=ti.get("classifier", ""),
            exception=ti.get("exception",  ""),
            message=ti.get("message",    ""),
            raw_alert=ti.get("raw_alert", ""),
        )
