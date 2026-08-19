"""
Test : Sauvegarde RCA + Recherche MongoDB
==========================================
Logique complète :

  ÉTAPE 1 — Classifier l'alerte courante (alert.txt)
  ÉTAPE 2 — Vérifier si un cas similaire existe déjà en MongoDB (recherche sémantique BGE)
  ÉTAPE 3 — Si non : simuler approbation → sauvegarder dans approved_cases
  ÉTAPE 4 — Rebuild case_memory avec nouveaux embeddings
  ÉTAPE 5 — Relancer la recherche → confirmer que le nouveau cas est trouvé

Ce test ne lit pas de JSON local — il travaille directement avec MongoDB
en utilisant les paramètres réels de l'alerte (exception, message, classifier,
service_target, keywords).
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from agents.classifier_agent  import ClassifierAgent
from agents.learning_agent    import LearningAgent
from agents.case_memory_agent import CaseMemoryAgent

SEP  = "=" * 70
SEP2 = "─" * 70

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 1 — Alerte + Classification
# ══════════════════════════════════════════════════════════════════════════════
alert_path = os.path.join(os.path.dirname(__file__), "..", "alert.txt")
with open(alert_path, encoding="utf-8") as f:
    raw_alert = f.read().strip()

print(SEP)
print("  TEST : Sauvegarde RCA + Recherche MongoDB")
print(SEP)
print(f"\n  Alerte : {raw_alert[:100].replace(chr(10),' ')}...")

print(f"\n{SEP2}")
print("  [1/5] Classification")
print(SEP2)

classifier     = ClassifierAgent()
classification = classifier.classify(raw_alert)

exception   = classification.get("exception",     "")
message     = classification.get("message",       "")
clf         = classification.get("classifier",    "")
service     = classification.get("service_target","")
keywords    = classification.get("extracted_signals", {}).get("keywords", [])

print(f"  Exception  : {exception}")
print(f"  Message    : {message[:80]}")
print(f"  Classifier : {clf}")
print(f"  Service    : {service}")
print(f"  Keywords   : {keywords}")

alert_data = {**classification, "raw_alert": raw_alert}

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 2 — Recherche sémantique BGE dans MongoDB
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{SEP2}")
print("  [2/5] Recherche sémantique BGE dans case_memory")
print(SEP2)

learning  = LearningAgent()
cm        = CaseMemoryAgent()

if cm.collection is None:
    print("  ✗ MongoDB non connecté.")
    sys.exit(1)

total_cm = cm.collection.count_documents({})
total_ap = learning.collection.count_documents({}) if learning.collection is not None else 0
print(f"  case_memory    : {total_cm} doc(s)")
print(f"  approved_cases : {total_ap} doc(s)")

similar = cm.retrieve(alert_data, raw_alert, top_k=3)
best    = similar[0].get("score", 0.0) if similar else 0.0

if similar:
    print(f"\n  {len(similar)} cas similaire(s) trouvé(s) :")
    for i, s in enumerate(similar, 1):
        ti    = s.get("case", {}).get("training_input", {})
        score = s.get("score", 0.0)
        tier  = "REUSE_DIRECT" if score >= 0.88 else ("HYBRID" if score >= 0.75 else "NEW_INCIDENT")
        print(f"  [{i}] {tier} (score={score:.4f}) | {ti.get('exception','?')} | {ti.get('service_target','?')}")
else:
    print("  Aucun cas similaire → NEW_INCIDENT")

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 3 — Simuler approbation si pas de REUSE_DIRECT
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{SEP2}")
print("  [3/5] Simulation approbation")
print(SEP2)

if best >= 0.88:
    print(f"  ✓ Cas déjà en base avec score {best:.4f} — pas besoin de sauvegarder.")
    print("  → En production : REUSE_DIRECT, LLM court-circuité.")
else:
    print(f"  Score max = {best:.4f} < 0.88 → cas nouveau, simulation de sauvegarde...")

    # Construire un rapport minimal à partir de la classification
    # (en production, ce serait le rapport complet généré par ReasoningAgent)
    mock_report = {
        "alert": {
            **classification,
            "exception":      exception,
            "message":        message,
            "classifier":     clf,
            "service_target": service,
            "extracted_signals": classification.get("extracted_signals", {}),
        },
        "pipeline_type": "SYSTEM_BUG",
        "rca": {
            "root_cause_likely": {
                "bug_type": "SYSTEM BUG",
                "summary":  f"[TEST] It is suspected that the {exception} is caused by {message[:60]}",
                "technical_analysis": f"Test case — {exception} in {service}.",
                "most_common_causes": [{"rank": 1, "cause": message[:50], "likely": True}],
            },
            "alternative_causes":  [],
            "investigation":       {"objective": "Test", "checks": [], "evidence_needed": []},
            "practical_actions":   [],
            "dangerous_actions":   [],
        },
        "queries_used":    [],
        "context_sources": {},
    }

    before = learning.collection.count_documents({}) if learning.collection is not None else 0
    learning.learn(mock_report, feedback={"approved": True, "note": "Test automatique"})
    after  = learning.collection.count_documents({}) if learning.collection is not None else 0

    if after > before:
        print(f"  ✓ Sauvegardé dans approved_cases ({before} → {after})")
    else:
        print(f"  ✗ Sauvegarde échouée (count inchangé: {after})")

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 4 — Rebuild case_memory
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{SEP2}")
print("  [4/5] Rebuild case_memory (embeddings 6D)")
print(SEP2)

n = cm.rebuild()
print(f"  ✓ {n} doc(s) réindexé(s)")

# ══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 5 — Relancer la recherche pour confirmer
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{SEP2}")
print("  [5/5] Recherche après rebuild")
print(SEP2)

similar2 = cm.retrieve(alert_data, raw_alert, top_k=3)
best2    = similar2[0].get("score", 0.0) if similar2 else 0.0

if similar2:
    print(f"  {len(similar2)} cas similaire(s) après rebuild :")
    for i, s in enumerate(similar2, 1):
        ti    = s.get("case", {}).get("training_input", {})
        score = s.get("score", 0.0)
        tier  = "REUSE_DIRECT" if score >= 0.88 else ("HYBRID" if score >= 0.75 else "NEW_INCIDENT")
        print(f"  [{i}] {tier} (score={score:.4f}) | {ti.get('exception','?')} | {ti.get('service_target','?')}")

    root = similar2[0].get("case", {}).get("expected_output", {}).get("root_cause_likely", {})
    print(f"\n  Root cause du meilleur cas :")
    print(f"    {root.get('summary','—')}")
else:
    print("  ✗ Aucun cas trouvé après rebuild")

print(f"\n{SEP}")
if best2 >= 0.88:
    print("  RÉSULTAT : REUSE_DIRECT — prochaine alerte identique → LLM court-circuité")
elif best2 >= 0.75:
    print("  RÉSULTAT : HYBRID — cas similaire injecté dans le prompt LLM")
else:
    print("  RÉSULTAT : NEW_INCIDENT — pipeline complet nécessaire")
print(SEP)
