import sys
import os
import time
import json
import logging
from pathlib import Path

try:
    import pymongo
except ImportError:
    pymongo = None

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ── Silence verbose third-party loggers ──────────────────────────────────────
for _noisy in (
    "sentence_transformers", "transformers", "huggingface_hub",
    "huggingface_hub.utils._http", "httpx", "httpcore",
    "faiss.loader", "urllib3", "filelock",
):
    logging.getLogger(_noisy).setLevel(logging.ERROR)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from agents.classifier_agent    import ClassifierAgent
from agents.query_builder_agent import QueryBuilderAgent
from agents.retrieval_agent     import RetrievalAgent
from agents.reasoning_agent     import ReasoningAgent
from agents.learning_agent      import LearningAgent
from agents.case_memory_agent   import CaseMemoryAgent
from zembraRagAgent.rag_agent   import RAGAgent
from agents.code_locator_agent  import CodeLocatorAgent
from utils.signal_analyzer     import (
    build_primary_signals_block,
    build_scraping_context_block,
    extract_primary_signals,
)

# ── Seuils de similarité ─────────────────────────────────────────────────────
SIMILARITY_DIRECT_REUSE = 0.90   # > 0.90 → cas MongoDB utilisé comme référence forte


class RCAOrchestrator:
    def __init__(self):
        print("\n" + "="*80)
        print("  ZEMBRA AI RCA ASSISTANT v3.6 — Code Locator Enhanced")
        print("="*80)
        self.classifier    = ClassifierAgent()
        self.query_builder = QueryBuilderAgent()
        self.retriever     = RetrievalAgent()
        self.rag_agent     = RAGAgent()
        self.code_locator  = CodeLocatorAgent()
        self.reasoner      = ReasoningAgent()
        self.learning      = LearningAgent()
        self.case_memory   = CaseMemoryAgent()
        print("Intelligence SRE opérationnelle (RAG + Code Locator + Web Search + Case Memory).\n")

    def _vector_search_and_filter(
        self,
        alert_data: dict,
        raw_alert: str,
        classifier_type: str,
    ) -> tuple[list[dict], float]:
        """Embedding BGE → MongoDB Vector Search → filtre même classifier."""
        print("\n[Pipeline] Étape 2 — Embedding BGE + MongoDB Vector Search...")
        similar_cases = self.case_memory.retrieve(alert_data, raw_alert, top_k=3)

        if similar_cases:
            similar_cases = [
                c for c in similar_cases
                if c.get("case", c).get("training_input", {}).get("classifier") == classifier_type
                or c.get("case", c).get("classifier") == classifier_type
            ]

        best_score = similar_cases[0].get("score", 0.0) if similar_cases else 0.0

        if similar_cases:
            score_str = ", ".join(f"{c.get('score', 0.0):.3f}" for c in similar_cases)
            print(f"[CaseMemory] {len(similar_cases)} cas similaire(s) (scores: {score_str})")
            for i, c in enumerate(similar_cases, 1):
                case_data = c.get("case", c)
                exc = case_data.get("exception") or case_data.get("training_input", {}).get("exception", "?")
                score = c.get("score", 0.0)
                if score > SIMILARITY_DIRECT_REUSE:
                    tier_label = "STRONG HINT"
                else:
                    tier_label = "NEW ALERT"
                print(f"   [{i}] {exc} — score={score:.3f} → {tier_label}")
        else:
            print("[CaseMemory] Aucun cas similaire → NEW ALERT")

        return similar_cases, best_score

    def _run_retrieval_pipeline(
        self,
        classifier_type: str,
        classification: dict,
        raw_alert: str,
    ) -> tuple[dict, list]:
        """Web Search (system bug) ou RAG + Code Locator (Parser Error)."""
        if classifier_type == "Parser Error":
            print(f"[Pipeline] RAG Agent + Code Locator ({classifier_type})")
            rag_result    = self.rag_agent.retrieve(classification, raw_alert)
            code_location = self.code_locator.locate(classification, rag_result, raw_alert)
            return self._build_context_code_bug(rag_result, code_location), []
        print(f"[Pipeline] Query Builder + Web Search ({classifier_type})")
        queries     = self.query_builder.build_queries(classification, raw_alert=raw_alert)
        web_context = self.retriever.run(classification, queries)
        return self._build_context_system_bug(web_context, classifier_type), queries

    def _apply_case_memory_hint(
        self,
        context: dict,
        similar_cases: list[dict],
        best_score: float,
    ) -> dict:
        """Injecte les cas similaires dans le contexte (hint HYBRID ou référence faible)."""
        if not similar_cases:
            context["case_memory_count"] = 0
            context["case_memory_scores"] = []
            return context

        memory_context = self.case_memory.format_context(similar_cases)
        context["similar_cases"]       = similar_cases
        context["case_memory_count"]   = len(similar_cases)
        context["case_memory_scores"]  = [c.get("score", 0.0) for c in similar_cases]
        context["case_memory_context"] = memory_context
        context["hint_reuse"]          = best_score > SIMILARITY_DIRECT_REUSE
        context["hint_best_score"]     = best_score
        return context

    def _attach_primary_signals(
        self,
        context: dict,
        primary_signals: dict,
        alert_data: dict,
        raw_alert: str,
    ) -> dict:
        context["primary_signals"]         = primary_signals
        context["tier1_signals_block"]     = build_primary_signals_block(primary_signals)
        context["scraping_baseline_block"] = build_scraping_context_block(
            primary_signals, alert_data, raw_alert
        )
        return context

    def _similarity_tier(self, best_score: float, classifier_type: str = "") -> str:
        # Parser Error always needs RAG + Code Locator even at high similarity
        if classifier_type == "Parser Error":
            if best_score >= 0.75:
                return "HYBRID"
            return "NEW_ALERT"
        # Simple rule: > 0.90 → use MongoDB case, skip web search
        #              otherwise → full web search pipeline
        if best_score > SIMILARITY_DIRECT_REUSE:
            return "REUSE_DIRECT"
        return "NEW_ALERT"

    def _confirm_and_learn(self, final_report: dict, skip_confirmation: bool = False) -> None:
        if skip_confirmation:
            print("[Learning] Confirmation skipped (automated mode).")
            return
        
        if not sys.stdin.isatty():
            print("[Learning] Confirmation ignorée: terminal non interactif.")
            return

        try:
            answer = input("\n[Learning] Cette RCA est correcte et utile ? [y/N] : ").strip().lower()
        except KeyboardInterrupt:
            print("\n[Learning] Annulé (Ctrl+C) — aucun rapport enregistré dans MongoDB.")
            return

        if answer not in {"y", "yes", "o", "oui"}:
            try:
                correction = input("[Learning] Correction courte à mémoriser (optionnel) : ").strip()
            except KeyboardInterrupt:
                print("\n[Learning] Annulé (Ctrl+C) — aucun rapport enregistré.")
                return
            if correction:
                self.learning.learn(
                    final_report,
                    feedback={
                        "approved": False,
                        "correction": correction,
                    },
                )
            else:
                print("[Learning] Rapport non enregistré comme exemple validé.")
            return

        # ── Confirmed : save to case memory + MongoDB ─────────────────────────
        self.learning.learn(
            final_report,
            feedback={"approved": True, "note": ""},
        )
        indexed = self.case_memory.rebuild()
        print(f"[CaseMemory] Index interne reconstruit ({indexed} cas validé(s)).")

        if pymongo and self.learning.client is not None:
            mongo_uri = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")
            try:
                client = pymongo.MongoClient(
                    mongo_uri, 
                    tls=True, 
                    tlsAllowInvalidCertificates=True,
                    serverSelectionTimeoutMS=2000
                )
                db = client["sre_agents"]
                collection = db["rca_reports"]
                report_copy = final_report.copy()
                result = collection.insert_one(report_copy)
                print(f"[INFO] Rapport inséré dans MongoDB (Collection: sre_agents.rca_reports | ID: {result.inserted_id})")
            except Exception as e:
                print(f"[ERROR] Échec de la sauvegarde dans MongoDB : {e}")

    def _build_context_code_bug(self, rag_result: dict, code_location: dict) -> dict:
        """
        Construit le contexte pour un CODE BUG (Parser Error).
        Utilise uniquement RAG + Code Locator.
        """
        parts = []
        
        # 1. Code Locator (ligne exacte du bug)
        code_location_msg = ""
        if code_location.get("bug_message") and "Unable" not in code_location["bug_message"]:
            parts.append("=" * 80)
            parts.append("  BUG LOCATION (Code Locator)")
            parts.append("=" * 80)
            parts.append(code_location["bug_message"])
            if code_location.get("explanation"):
                parts.append(f"Explanation: {code_location['explanation']}")
            if code_location.get("fix"):
                parts.append(f"Suggested fix: {code_location['fix']}")
            parts.append("")
            code_location_msg = "\n".join([
                code_location["bug_message"],
                f"Explanation: {code_location.get('explanation', '')}",
                f"Fix: {code_location.get('fix', '')}"
            ])
        
        # 2. RAG Context (code Zembra spécifique)
        if rag_result.get("rag_context"):
            parts.append("=" * 80)
            parts.append("  ZEMBRA CODE CONTEXT (RAG)")
            parts.append("=" * 80)
            parts.append(f"Network: {rag_result.get('network', 'Unknown')}")
            parts.append(f"Mode: {rag_result.get('mode', 'Unknown')}")
            parts.append(f"Chunks: {rag_result.get('chunk_count', 0)}")
            parts.append("")
            parts.append(rag_result["rag_context"])
            parts.append("")
        
        merged_context = "\n".join(parts)
        
        return {
            "full_context": merged_context,
            "code_location_message": code_location_msg,
            "bug_located": bool(code_location.get("bug_message") and "Unable" not in code_location["bug_message"]),
            "rag_network": rag_result.get("network"),
            "rag_chunks": rag_result.get("chunk_count", 0),
            "rag_mode": rag_result.get("mode"),
            "pipeline_type": "CODE_BUG",
            "bug_type": "CODE BUG",  # ← Ajouté pour le Reasoning Agent
            "web_sources": [],
            "web_evidence": 0,
            "sources_used": [],
            "evidence_count": rag_result.get("chunk_count", 0),
        }

    def _build_context_system_bug(self, web_context: dict, classifier_type: str) -> dict:

        parts = []
        
        # Web Context (Stack Overflow, Reddit, GitHub)
        if web_context.get("full_context"):
            parts.append("=" * 80)
            parts.append("  TIER 3 — WEB EVIDENCE (SUPPORTING ONLY)")
            parts.append("=" * 80)
            parts.append(f"Type: {classifier_type}")
            parts.append("Authority: LOW-MEDIUM — cannot override alert response signatures")
            parts.append("")
            parts.append(web_context["full_context"])
        
        merged_context = "\n".join(parts)
        
        return {
            "full_context": merged_context,
            "code_location_message": "",
            "bug_located": False,
            "rag_network": None,
            "rag_chunks": 0,
            "rag_mode": None,
            "pipeline_type": "SYSTEM_BUG",
            "bug_type": "SYSTEM BUG",  # ← Ajouté pour le Reasoning Agent
            "web_sources": web_context.get("sources_used", []),
            "web_evidence": web_context.get("evidence_count", 0),
            "sources_used": web_context.get("sources_used", []),
            "evidence_count": web_context.get("evidence_count", 0),
        }

    def run(self, raw_alert: str, progress_file: str = None, skip_confirmation: bool = False):
        t_start = time.time()
        
        def log_progress(step: str):
            """Log progress to file if provided"""
            if progress_file:
                try:
                    with open(progress_file, 'a', encoding='utf-8') as f:
                        f.write(f"{step}\n")
                except:
                    pass
            print(f"[Progress] {step}")

        log_progress("Step 1/6: Starting RCA Analysis...")

        # ── A → B : Classification ────────────────────────────────────────────
        print("\n[Pipeline] Étape 1 — Classification...")
        log_progress("Step 2/6: Classifying alert...")
        classification = self.classifier.classify(raw_alert)
        classifier_type = classification.get("classifier", "Unknown")
        print(f"[Pipeline] Type détecté : {classifier_type}")

        alert_data = {**classification, "raw_alert": raw_alert}
        primary_signals = extract_primary_signals(alert_data, raw_alert)

        # ── C → D → E : Embedding + Vector Search + filtre classifier ─────────
        log_progress("Step 3/6: Searching similar cases in memory...")
        similar_cases, best_score = self._vector_search_and_filter(
            alert_data, raw_alert, classifier_type
        )
        tier = self._similarity_tier(best_score, classifier_type)
        print(f"\n[Pipeline] Palier de similarité : {tier} (best_score={best_score:.3f})")

        queries: list = []
        context: dict = {}

        # ── F : branchement 2 paliers (REUSE_DIRECT supprimé — toujours passer par le LLM)
        # Le cas similaire est injecté comme référence forte, le LLM adapte à l'alerte courante.
        if tier == "REUSE_DIRECT" or tier == "HYBRID":
            log_progress(f"Step 4/6: Running {'RAG + Code Locator' if classifier_type == 'Parser Error' else 'Web Search'}...")
            print(
                f"\n[{tier}] Similarité forte (score={best_score:.3f}) "
                f"→ cas validé injecté + pipeline {'RAG' if classifier_type == 'Parser Error' else 'Web'}"
            )
            context, queries = self._run_retrieval_pipeline(
                classifier_type, classification, raw_alert
            )
            context["pipeline_type"]   = tier
            context["similarity_tier"] = tier
            context["best_score"]      = best_score
            context = self._apply_case_memory_hint(context, similar_cases, best_score)
            context = self._attach_primary_signals(context, primary_signals, alert_data, raw_alert)
            log_progress("Step 5/6: Analyzing root cause with AI...")
            rca = self.reasoner.reason(alert_data, context)

        else:
            # I : NEW ALERT — Web ou RAG complet → J ReasoningAgent
            log_progress(f"Step 4/6: Running full {'RAG + Code Locator' if classifier_type == 'Parser Error' else 'Web Search'} pipeline...")
            print(
                f"\n[NEW_ALERT] Similarité insuffisante (score={best_score:.3f}) "
                f"→ pipeline complet"
            )
            context, queries = self._run_retrieval_pipeline(
                classifier_type, classification, raw_alert
            )
            context["pipeline_type"]   = "NEW_ALERT"
            context["similarity_tier"] = tier
            context["best_score"]      = best_score
            context = self._apply_case_memory_hint(context, similar_cases, best_score)
            context = self._attach_primary_signals(context, primary_signals, alert_data, raw_alert)
            log_progress("Step 5/6: Analyzing root cause with AI...")
            rca = self.reasoner.reason(alert_data, context)

        # ── K : Rapport RCA ───────────────────────────────────────────────────
        print("\n" + "="*80)
        print("  RAPPORT D'INCIDENT SRE")
        print("="*80)

        # ── Métadonnées ───────────────────────────────────────────────────────
        print("\n CLASSIFICATION")
        print(f"  Exception  : {classification.get('exception', '—')}")
        print(f"  Catégorie  : {classification.get('classifier', '—')}")
        print(f"  Service    : {classification.get('service_target', '—')}")
        print(f"  Fichier    : {classification.get('file', '—')}")
        print(f"  Ligne      : {classification.get('line', '—')}")
        if classification.get("reasoning"):
            print(f"  Reasoning  : {classification['reasoning']}")

        print("\n SOURCES DE CONTEXTE")
        print(f"  Pipeline   : {context.get('pipeline_type', 'Unknown')}")
        if context.get("similarity_tier"):
            print(f"  Similarité : {context.get('similarity_tier')} (score={context.get('best_score', 0.0):.3f})")
        if context.get("bug_located"):
            print(f"  ✓ Bug Location : Identifié par Code Locator")
        if context.get("rag_network"):
            print(f"  RAG Network : {context['rag_network']} "
                  f"({context.get('rag_chunks', 0)} chunks, {context.get('rag_mode', '?')})")
        if context.get("web_evidence"):
            print(f"  Web Evidence: {context.get('web_evidence', 0)} sources")
        if context.get("case_memory_count"):
            print(f"  Case Memory : {context.get('case_memory_count', 0)} cas validés similaires")
        print(f"  Total       : {context.get('evidence_count', 0)} evidence chunks")

        # ════════════════════════════════════════════════════════════════════
        # SOURCES WEB UTILISÉES
        # ════════════════════════════════════════════════════════════════════
        web_sources = context.get("web_sources", [])
        if web_sources:
            print("\n" + "="*80)
            print(" SOURCES WEB CONSULTÉES")
            print("="*80)
            for i, url in enumerate(web_sources, 1):
                print(f"  [{i}] {url}")

        # ════════════════════════════════════════════════════════════════════
        # 0. CONTEXTE SCRAPING — uniquement alertes HTTP 403 avec scraping_analysis
        # Le scraping_baseline_block est un contexte interne pour le LLM — ne pas afficher
        # ════════════════════════════════════════════════════════════════════
        scraping_ctx = rca.get("scraping_context", {})

        # ════════════════════════════════════════════════════════════════════
        # 1. ROOT CAUSE (Likely)
        # ════════════════════════════════════════════════════════════════════
        rcl = rca.get("root_cause_likely", {})
        if rcl:
            print("\n" + "="*80)
            print(" 1. ROOT CAUSE (Likely)")
            print("="*80)
            print(f"\n  Bug Type : {rcl.get('bug_type', '—')}")

            # ── Faits observés ────────────────────────────────────────────
            observed = rcl.get("observed_facts", [])
            if observed:
                print(f"\n  Faits observés (directs) :")
                for fact in observed:
                    print(f"    • {fact}")

            # ── Hypothèse (incertitude explicite) ─────────────────────────
            hypothesis = rcl.get("hypothesis", "")
            if hypothesis:
                print(f"\n  Hypothèse (non confirmée) :")
                import textwrap as _tw
                for line in _tw.wrap(hypothesis, width=74):
                    print(f"    {line}")

            # ── Résumé ────────────────────────────────────────────────────
            summary = rcl.get("summary", "")
            if summary:
                print(f"\n  Résumé :")
                import textwrap as _tw2
                for line in _tw2.wrap(summary, width=74):
                    print(f"    {line}")

            analysis = rcl.get("technical_analysis", "")
            if analysis:
                print(f"\n  Technical Analysis :")
                # Split on ". " but NOT inside URLs (avoid cutting source citations)
                # Strategy: split on sentence boundaries, keep citations attached
                import re as _re
                # Replace source citations temporarily to protect them from splitting
                citations = _re.findall(r'\(source:\s*\[\d+\]\s*https?://[^\)]+\)', analysis)
                protected = analysis
                placeholders = {}
                for i, cite in enumerate(citations):
                    ph = f"__CITE_{i}__"
                    placeholders[ph] = cite
                    protected = protected.replace(cite, ph)

                sentences = []
                for part in protected.split(". "):
                    part = part.strip()
                    if not part:
                        continue
                    # Restore citations
                    for ph, cite in placeholders.items():
                        part = part.replace(ph, cite)
                    sentences.append(part)

                for sentence in sentences:
                    # Check if sentence contains a source citation
                    cite_match = _re.search(r'\(source:\s*(\[\d+\])\s*(https?://[^\)]+)\)', sentence)
                    if cite_match:
                        # Print the sentence text without the citation
                        text_part = sentence[:cite_match.start()].strip().rstrip(".")
                        cite_num  = cite_match.group(1)
                        cite_url  = cite_match.group(2).strip()
                        if text_part:
                            print(f"    {text_part}.")
                        print(f"      ↳ {cite_num} {cite_url}")
                    else:
                        if sentence:
                            print(f"    {sentence}.")

            causes = rcl.get("most_common_causes", [])
            if causes:
                print(f"\n  Most Common Causes (ranked) :")
                for item in causes:
                    marker = "►" if item.get("likely") else " "
                    expl   = item.get("explanation", "")
                    print(f"\n    {marker} [{item.get('rank', '?')}] {item.get('cause', '')}")
                    if expl:
                        import textwrap
                        for line in textwrap.wrap(expl, width=70):
                            print(f"         {line}")

        # ════════════════════════════════════════════════════════════════════
        # SCRAPING ANALYSIS (Anti-Bot external targets)
        # ════════════════════════════════════════════════════════════════════
        scraping = rca.get("scraping_analysis", {})
        if scraping:
            print("\n" + "="*80)
            print(" CAUSE RACINE — CONTEXTE SCRAPING")
            print("="*80)
            ctx = scraping.get("root_cause_scraping_context", "")
            if ctx:
                for para in ctx.split(". "):
                    para = para.strip()
                    if para:
                        print(f"  {para}.")

            solutions = scraping.get("recommended_solutions", [])
            if solutions:
                print("\n" + "="*80)
                print(" SOLUTIONS RECOMMANDÉES (responsables & techniques)")
                print("="*80)
                for sol in solutions:
                    print(f"\n  • {sol.get('category', '—')}")
                    print(f"    {sol.get('detail', '')}")

            diag_logs = scraping.get("diagnostic_logging", [])
            if diag_logs:
                print("\n  Logs diagnostiques :")
                for item in diag_logs:
                    print(f"    - {item}")

            next_steps = scraping.get("priority_next_steps", [])
            if next_steps:
                print("\n" + "="*80)
                print(" NEXT STEPS PRIORITAIRES")
                print("="*80)
                for step in next_steps:
                    print(f"\n  [{step.get('priority', '?')}] {step.get('action', '')}")
                    if step.get("command"):
                        print(f"      $ {step['command']}")

            code_ex = scraping.get("code_example", {})
            if code_ex.get("snippet"):
                print("\n" + "="*80)
                print(f" EXEMPLE CODE ({code_ex.get('language', 'php').upper()})")
                print("="*80)
                if code_ex.get("description"):
                    print(f"  {code_ex['description']}")
                print(f"\n{code_ex['snippet']}")

            advice = scraping.get("advice_and_alternatives", [])
            if advice:
                print("\n" + "="*80)
                print(" CONSEILS & ALTERNATIVES")
                print("="*80)
                for item in advice:
                    print(f"  • {item}")

        # ════════════════════════════════════════════════════════════════════
        # 2. ALTERNATIVE HYPOTHESES
        # ════════════════════════════════════════════════════════════════════
        alt_hyps = rca.get("alternative_hypotheses", [])
        if alt_hyps:
            print("\n" + "="*80)
            print(" 2. ALTERNATIVE HYPOTHESES")
            print("="*80)
            for i, hyp in enumerate(alt_hyps, 1):
                print(f"\n  [{i}] {hyp.get('cause', '—')}")
                if hyp.get("reason_not_excluded"):
                    print(f"       Why not excluded : {hyp['reason_not_excluded']}")

        # ════════════════════════════════════════════════════════════════════
        # 3. INVESTIGATION
        # ════════════════════════════════════════════════════════════════════
        investigation = rca.get("investigation", {})
        if investigation:
            print("\n" + "="*80)
            print(" 3. INVESTIGATION")
            print("="*80)
            objective = investigation.get("objective", "")
            if objective:
                print(f"\n  Objective : {objective}")

            checks = investigation.get("checks", [])
            if checks:
                print(f"\n  Checks ({len(checks)}) :")
                for i, chk in enumerate(checks, 1):
                    print(f"\n  [{i}] $ {chk.get('check', '')}")
                    if chk.get("expected_if_confirmed"):
                        print(f"       ✓ Confirmed if : {chk['expected_if_confirmed']}")
                    if chk.get("expected_if_refuted"):
                        print(f"       ✗ Refuted if   : {chk['expected_if_refuted']}")

            evidence_needed = investigation.get("evidence_needed", [])
            if evidence_needed:
                print(f"\n  Evidence to collect :")
                for ev in evidence_needed:
                    print(f"    - {ev}")

        # ════════════════════════════════════════════════════════════════════
        # 4. PRACTICAL ACTIONS
        # ════════════════════════════════════════════════════════════════════
        actions = rca.get("practical_actions", [])
        if actions:
            print("\n" + "="*80)
            print(" 4. PRACTICAL ACTIONS")
            print("="*80)
            import textwrap as _textwrap
            for act in actions:
                step = act.get("step", "")
                narrative = act.get("narrative", "") or act.get("explanation", "")
                command   = act.get("command", "")
                snippet   = act.get("code_snippet", "")
                lang      = act.get("snippet_language", "")

                if step:
                    print(f"\n  ── {step} " + "─" * max(0, 60 - len(step)))

                if narrative:
                    for line in _textwrap.wrap(narrative, width=72):
                        print(f"  {line}")

                if command:
                    print(f"\n    $ {command}")

                if snippet and snippet.strip():
                    label = lang.upper() if lang else "CODE"
                    print(f"\n    [{label}]")
                    for line in snippet.strip().splitlines():
                        print(f"    {line}")

        # ════════════════════════════════════════════════════════════════════
        # 5. DANGEROUS ACTIONS
        # ════════════════════════════════════════════════════════════════════
        dangerous = [d for d in rca.get("dangerous_actions", []) if d.get("command")]
        if dangerous:
            print("\n" + "="*80)
            print(" 5. DANGEROUS ACTIONS  ⚠  Last resort only")
            print("="*80)
            for i, d in enumerate(dangerous, 1):
                print(f"\n  [{i}] ⚠  $ {d.get('command', '')}")
                if d.get("risk"):
                    print(f"        Risk : {d['risk']}")

        elapsed = time.time() - t_start
        print(f"\nTemps d'exécution: {elapsed:.1f}s")
        print("="*80)

        log_progress("Step 6/6: Generating final report...")

        # ── Sauvegarde JSON ───────────────────────────────────────────────────
        output_file = Path("data/final_rca_report.json")
        output_file.parent.mkdir(parents=True, exist_ok=True)

        final_report = {
            "alert":                  classification,
            "pipeline_type":          context.get("pipeline_type", "Unknown"),
            "similarity_tier":        context.get("similarity_tier", tier),
            "best_score":             context.get("best_score", best_score),
            "queries_used":           queries if classifier_type != "Parser Error" else [],
            "context_sources": {
                "bug_located":        context.get("bug_located", False),
                "rag_network":        context.get("rag_network"),
                "rag_chunks":         context.get("rag_chunks", 0),
                "rag_mode":           context.get("rag_mode"),
                "web_sources":        context.get("web_sources", []),
                "web_evidence":       context.get("web_evidence", 0),
                "case_memory_count":  context.get("case_memory_count", 0),
                "case_memory_scores": context.get("case_memory_scores", []),
                "similarity_tier":    context.get("similarity_tier", tier),
                "best_score":         context.get("best_score", best_score),
                "total_evidence":     context.get("evidence_count", 0),
            },
            "rca":                    rca,
            "execution_time_seconds": round(elapsed, 1),
        }

        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(final_report, f, indent=4, ensure_ascii=False)

        print(f"\n[INFO] Rapport complet sauvegardé dans {output_file}")
        log_progress("Complete: RCA report generated successfully!")

        self._confirm_and_learn(final_report, skip_confirmation=skip_confirmation)


if __name__ == "__main__":
    import sys
    alert_path = "alert.txt"
    progress_path = sys.argv[1] if len(sys.argv) > 1 else None
    skip_confirm = sys.argv[2] == "skip" if len(sys.argv) > 2 else False
    
    if os.path.exists(alert_path):
        with open(alert_path, "r", encoding="utf-8") as f:
            content = f.read().strip()
        orchestrator = RCAOrchestrator()
        orchestrator.run(content, progress_file=progress_path, skip_confirmation=skip_confirm)
    else:
        print("Fichier alert.txt introuvable.")
