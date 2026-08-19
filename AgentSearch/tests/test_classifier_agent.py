import sys
import json
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from agents.classifier_agent import ClassifierAgent

# Lire l'alerte depuis le répertoire parent
alert_path = Path(__file__).parent.parent / "alert.txt"
alert = alert_path.read_text(encoding="utf-8").strip()

# Lancer le classifier
agent = ClassifierAgent()
result = agent.classify(alert)

# Afficher le résultat
print("\n=== RÉSULTAT CLASSIFIER ===")
print(json.dumps(result, indent=2, ensure_ascii=False))
