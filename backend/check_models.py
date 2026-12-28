import os

from dotenv import load_dotenv
from google import genai

load_dotenv()
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

# Main model first, then the fallbacks, as listed in .env
names = [os.getenv("GEMINI_MODEL", "")]
names += os.getenv("GEMINI_FALLBACK_MODELS", "").split(",")

for name in [n.strip() for n in names if n.strip()]:
    try:
        reply = client.models.generate_content(model=name, contents="Say OK")
        print(f"WORKS  {name}: {reply.text.strip()[:20]}")
    except Exception as e:
        print(f"FAILS  {name}: {str(e)[:120]}")