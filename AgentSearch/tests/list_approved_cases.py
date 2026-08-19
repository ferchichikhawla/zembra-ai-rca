"""Liste tous les cas approuvés pour détecter les doublons."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from dotenv import load_dotenv; load_dotenv()
from agents.learning_agent import LearningAgent

l = LearningAgent()
cases = l.get_approved_cases()
print(f"Total approved: {len(cases)}\n")

seen = {}
for i, c in enumerate(cases, 1):
    ti  = c.get("training_input", {})
    ts  = c.get("timestamp", "")[:19]
    exc = ti.get("exception", "?")
    clf = ti.get("classifier", "?")
    svc = ti.get("service_target", "?")
    msg = ti.get("message", "?")[:60]
    key = f"{exc}|{clf}|{svc}"
    seen.setdefault(key, []).append(i)
    print(f"[{i}] {ts} | {exc} | {clf} | {svc}")
    print(f"     {msg}")

print("\n--- DOUBLONS DÉTECTÉS ---")
for key, indices in seen.items():
    if len(indices) > 1:
        print(f"  {key} → {len(indices)}x aux positions {indices}")
