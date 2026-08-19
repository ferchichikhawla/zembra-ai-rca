"""
Rebuild case_memory — réindexe tous les cas approuvés avec le format
d'embedding actuel.

Format : classifier × 3 | exception × 2 | message × 2
BGE encode ce texte sémantiquement — pas besoin de règles hardcodées.

À lancer après tout changement de _build_embedding_text() dans CaseMemoryAgent,
ou après changement du modèle d'embedding.

Usage :
    python tests/rebuild_case_memory.py
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv()

from agents.case_memory_agent import CaseMemoryAgent
from agents.learning_agent    import LearningAgent

print("=" * 60)
print("  Rebuild case_memory (nouveaux embeddings)")
print("=" * 60)

# ── Vérifier approved_cases ───────────────────────────────────────────────
learning = LearningAgent()
if learning.collection is None:
    print("✗ MongoDB non connecté. Vérifiez MONGO_URI dans .env")
    sys.exit(1)

approved = learning.get_approved_cases()
print(f"\n  approved_cases : {len(approved)} cas approuvé(s)")

if not approved:
    print("  ⚠  Aucun cas approuvé — rien à indexer.")
    sys.exit(0)

# Afficher ce qui va être indexé
print("\n  Cas qui seront réindexés :")
for i, case in enumerate(approved, 1):
    ti = case.get("training_input", {})
    print(f"    [{i}] {ti.get('exception','?')} | {ti.get('classifier','?')} | {ti.get('service_target','?')}")

# ── Rebuild ───────────────────────────────────────────────────────────────
print("\n  Rebuild en cours...")
cm = CaseMemoryAgent()

if cm.collection is None:
    print("✗ case_memory non connectée.")
    sys.exit(1)

# Afficher le texte d'embedding qui sera généré pour chaque cas
print("\n  Textes d'embedding générés (aperçu 100 chars) :")
for i, case in enumerate(approved, 1):
    text = cm._case_to_text(case)
    print(f"    [{i}] \"{text[:100]}\"")

n = cm.rebuild()
print(f"\n  ✓ {n} document(s) réindexé(s) dans case_memory")
print("\n" + "=" * 60)
print("  Rebuild terminé — relancez test_mongodb_search.py")
print("=" * 60)
