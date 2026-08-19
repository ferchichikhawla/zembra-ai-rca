"""
Test : Concept Case Memory — MongoDB Vector Search
====================================================
Pipeline testé :
  Alert → Classifier → CaseMemoryAgent (BGE + MongoDB) → Décision de pipeline

Trois scénarios possibles à la sortie :
  REUSE_DIRECT  score > 0.95  → solution réutilisée directement, LLM court-circuité
  HYBRID        score >= 0.85 → cas similaire injecté comme hypothèse principale
  NEW_INCIDENT  score < 0.85  → aucune correspondance, pipeline Web/RAG complet
"""

import sys
import os
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from agents.classifier_agent    import ClassifierAgent
from agents.case_memory_agent   import CaseMemoryAgent
from agents.learning_agent      import LearningAgent

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 1 — Chargement de l'alerte
# ══════════════════════════════════════════════════════════════════════════════
alert_path = os.path.join(os.path.dirname(__file__), "..", "alert.txt")
with open(alert_path, encoding="utf-8") as f:
    raw_alert = f.read().strip()

print("=" * 70)
print("  TEST : Concept Case Memory — MongoDB Vector Search")
print("=" * 70)
print(f"\n  Alerte chargée ({len(raw_alert)} chars)")
print(f"  Aperçu : {raw_alert[:120].replace(chr(10), ' ')}...")

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 2 — Classification
# ══════════════════════════════════════════════════════════════════════════════
print("\n" + "─" * 70)
print("  [1/4] Classification de l'alerte")
print("─" * 70)

classifier     = ClassifierAgent()
classification = classifier.classify(raw_alert)

exception   = classification.get("exception", "—")
message     = classification.get("message", "—")
classifier_ = classification.get("classifier", "—")
service     = classification.get("service_target", "—")
confidence  = classification.get("confidence", "—")

print(f"  Exception   : {exception}")
print(f"  Message     : {message[:80]}")
print(f"  Classifier  : {classifier_}")
print(f"  Service     : {service}")
print(f"  Confidence  : {confidence}")

alert_data = {**classification, "raw_alert": raw_alert}

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 3 — Connexion MongoDB
# ══════════════════════════════════════════════════════════════════════════════
print("\n" + "─" * 70)
print("  [2/4] Connexion MongoDB + chargement modèle BGE")
print("─" * 70)

case_memory = CaseMemoryAgent()

if case_memory.collection is None:
    print("  ✗ Impossible de se connecter à MongoDB.")
    print("    Vérifiez MONGO_URI dans .env — le test s'arrête ici.")
    sys.exit(1)

total_case_memory  = case_memory.collection.count_documents({})
learning           = LearningAgent()
total_approved     = learning.collection.count_documents({}) if learning.collection is not None else 0

print(f"  ✓ MongoDB connecté")
print(f"    case_memory  : {total_case_memory} document(s) indexé(s)")
print(f"    approved_cases: {total_approved} cas approuvé(s)")
print(f"  Seuil min_score configuré : {case_memory.min_score}")

if total_case_memory == 0:
    print("\n  ⚠  La collection case_memory est vide.")
    print("    → Lancez orchestrator.py sur une alerte et approuvez la RCA")
    print("      pour alimenter la base, puis relancez ce test.")
    print("\n  Test terminé (base vide — rien à tester).")
    sys.exit(0)

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 4 — Recherche sémantique BGE
# ══════════════════════════════════════════════════════════════════════════════
print("\n" + "─" * 70)
print("  [3/4] Recherche sémantique BGE : classifier + exception + message")
print("─" * 70)

alert_classifier = classification.get("classifier", "")
alert_exception  = classification.get("exception",  "")
alert_message    = classification.get("message",    "")
alert_service    = classification.get("service_target", "")
alert_file       = (classification.get("file") or "")
alert_keywords   = classification.get("extracted_signals", {}).get("keywords", [])

print(f"  Exception  : {alert_exception}")
print(f"  Message    : {alert_message[:80]}")
print(f"  Classifier : {alert_classifier}")
print(f"  Service    : {alert_service}")
print(f"  File       : {alert_file or '(none)'}")
print(f"  Keywords   : {alert_keywords or '(none)'}")

def _enc(text):
    if not text:
        return None
    return case_memory.model.encode(
        [text], convert_to_numpy=True, normalize_embeddings=True
    )[0]

def _cos(a, b_text):
    if a is None or not b_text:
        return 0.5
    b = _enc(b_text)
    return max(0.0, float(np.dot(a, b)))

def _exact_or_cos(emb, av, dv):
    if not av or not dv:
        return 0.5
    if av == dv:
        return 1.0
    return _cos(emb, dv)

exc_emb = _enc(alert_exception)
msg_emb = _enc(alert_message)
svc_emb = _enc(alert_service)
kw_set  = set(w.lower() for kw in alert_keywords for w in kw.split())

all_docs_raw = list(case_memory.collection.find({}))
raw_scores   = []

for doc in all_docs_raw:
    inner_case = doc.get("case", doc)
    ti  = inner_case.get("training_input", {})
    exp = inner_case.get("expected_output", {})

    exc      = ti.get("exception",      "?")
    svc      = ti.get("service_target", "?")
    clf      = ti.get("classifier",     "?")
    msg      = ti.get("message",        "")
    doc_kws  = ti.get("extracted_signals", {}).get("keywords", [])
    root_sum = exp.get("root_cause_likely", {}).get("summary", "")

    exc_s  = _exact_or_cos(exc_emb, alert_exception, exc)
    msg_s  = _cos(msg_emb, msg)
    root_s = _cos(msg_emb, root_sum) if root_sum else msg_s
    clf_s  = 1.0 if clf == alert_classifier else 0.0
    svc_s  = _exact_or_cos(svc_emb, alert_service, svc)

    doc_kw_set = set(w.lower() for k in doc_kws for w in k.split())
    union  = len(kw_set | doc_kw_set)
    kw_s   = (len(kw_set & doc_kw_set) / union) if union > 0 else 0.5

    combined = 0.25*exc_s + 0.30*msg_s + 0.20*root_s + 0.10*clf_s + 0.08*svc_s + 0.07*kw_s
    raw_scores.append((combined, exc_s, msg_s, root_s, clf_s, svc_s, kw_s, exc, svc, clf))

raw_scores.sort(reverse=True)

print(f"\n  {'Score':>7}  {'Exc':>5}  {'Msg':>5}  {'Root':>5}  {'Clf':>5}  {'Svc':>5}  {'KW':>5}  {'Décision':>14}  Exception / Service")
print(f"  {'─'*7}  {'─'*5}  {'─'*5}  {'─'*5}  {'─'*5}  {'─'*5}  {'─'*5}  {'─'*14}  {'─'*30}")

for combined, exc_s, msg_s, root_s, clf_s, svc_s, kw_s, exc, svc, clf in raw_scores[:10]:
    same = (clf == alert_classifier)
    if not same:
        decision, flag = "EXCLU(clf≠)", "❌"
    elif combined >= 0.88:
        decision, flag = "REUSE_DIRECT", "✅"
    elif combined >= 0.75:
        decision, flag = "HYBRID", "🟡"
    else:
        decision, flag = "NEW_INCIDENT", "🔵"
    print(f"  {flag} {combined:.4f}  {exc_s:.3f}  {msg_s:.3f}  {root_s:.3f}  {clf_s:.3f}  {svc_s:.3f}  {kw_s:.3f}  {decision:>14}  {exc[:18]} / {svc[:10]}")

print(f"\n  Poids : Exc×0.25 + Msg×0.30 + Root×0.20 + Clf×0.10 + Svc×0.08 + KW×0.07")

print(f"\n  Concept recherché : classifier = '{alert_classifier}'")

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 5 — Décision de pipeline
# ══════════════════════════════════════════════════════════════════════════════
print("\n" + "─" * 70)
print("  [4/4] Décision de pipeline")
print("─" * 70)

# Fast-path : correspondance exacte dans approved_cases
exact_match = None
if learning.collection is not None:
    exact_match = learning.collection.find_one({
        "exception":      exception,
        "classifier":     classifier_,
        "service_target": service,
    })

if exact_match:
    print("\n  ✅  FAST-PATH — Correspondance exacte dans approved_cases")
    print("      Le LLM est court-circuité, réponse instantanée.")
    exp = exact_match.get("expected_output", {})
    root = exp.get("root_cause_likely", {})
    if root:
        print(f"      Root cause validée : {str(root.get('summary', '—'))[:100]}")
    print("\n  Décision finale : REUSE_DIRECT (exact match)")
    sys.exit(0)

# Recherche vectorielle
similar_cases = case_memory.retrieve(alert_data, raw_alert, top_k=3)
best_score    = similar_cases[0].get("score", 0.0) if similar_cases else 0.0

print(f"\n  {len(similar_cases)} cas similaire(s) retourné(s) (score >= {case_memory.min_score})")

if not similar_cases:
    print("\n  ══ Décision : NEW_INCIDENT ══")
    print("  Aucun cas similaire dans la base.")
    print("  → Pipeline complet : QueryBuilder + Web Search + Reasoning LLM")

else:
    print()
    for i, item in enumerate(similar_cases, 1):
        score       = item.get("score", 0.0)
        inner_case  = item.get("case", item)
        ti          = inner_case.get("training_input", {})
        exp         = inner_case.get("expected_output", {})
        root        = exp.get("root_cause_likely", {})

        if score >= 0.88:
            tier   = "REUSE_DIRECT"
            symbol = "🟢"
            note   = "Solution réutilisée directement — LLM court-circuité"
        elif score >= 0.75:
            tier   = "HYBRID"
            symbol = "🟡"
            note   = "Injecté comme hypothèse principale — LLM confirme"
        else:
            tier   = "NEW_INCIDENT"
            symbol = "🔵"
            note   = "Score insuffisant — traité comme nouvel incident"

        print(f"  {symbol} CAS #{i} — {tier}  (score={score:.4f})")
        print(f"     {note}")
        print(f"     Exception  : {ti.get('exception', '—')}")
        print(f"     Service    : {ti.get('service_target', '—')}")
        print(f"     Classifier : {ti.get('classifier', '—')}")
        if root:
            print(f"     Root cause : {str(root.get('summary', '—'))[:100]}")
        print()

    if best_score >= 0.88:
        print("  ══ Décision finale : REUSE_DIRECT ══")
        print("  Solution récupérée depuis MongoDB — pipeline LLM ignoré.")
    elif best_score >= 0.75:
        print("  ══ Décision finale : HYBRID ══")
        print("  Cas similaire injecté dans le prompt — LLM affine la réponse.")
    else:
        print("  ══ Décision finale : NEW_INCIDENT ══")
        print("  Aucun cas suffisamment similaire — pipeline complet utilisé.")

print("\n" + "=" * 70)
print("  Test terminé.")
print("=" * 70)
