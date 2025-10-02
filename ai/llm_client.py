from typing import Dict, Any, List, Optional
import json
import os
from dotenv import load_dotenv
import uuid
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parents[1]
PROMPT_PATH = BASE_DIR / "prompts" / "intent_mapping.system.md"
from openai import OpenAI

load_dotenv()


class AIClient:
    def __init__(self):
        # Reads OPENAI_API_KEY from env
        self.client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

    def _read_prompt(self, filename: str) -> str:
        """Read prompt file reliably regardless of current working dir."""
        here = Path(__file__).resolve().parent  # .../backend/ai
        repo_root = here.parent                 # .../backend
        prompt_path = repo_root.parent / "prompts" / filename
        return prompt_path.read_text(encoding="utf-8")

    def classify_intent(self, subject: str, body: str, sender: str = "") -> Dict[str, Any]:
        """Classify email intent using GPT-4o-mini (sync)."""
        session_id = f"intent-{uuid.uuid4()}"
        system_prompt = self._read_prompt("intent_mapping.system.md")

        resp = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": f"Subject: {subject}\nBody: {body}\nSender: {sender}"
                },
            ],
            temperature=0.2,
        )

        return {
            "session_id": session_id,
            "intent": resp.choices[0].message.content,
        }

