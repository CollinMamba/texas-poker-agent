import os
from dotenv import load_dotenv

load_dotenv()

TP_API_BASE = os.getenv("TP_API_BASE", "http://localhost:8080")
AGENT_PORT = int(os.getenv("AGENT_PORT", "8085"))
INTENT_MODEL = "claude-haiku-4-5"
DECISION_MODEL = "claude-haiku-4-5-20251001"
