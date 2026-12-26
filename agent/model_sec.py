"""
Finds a Gemini model that works for this API key right now (not over its daily quota)
and writes its name to model.txt, which llm.py then uses for every system.

Lite models are tried first because the free tier gives them much higher daily limits.
"""
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP = {m.strip() for m in os.environ.get("SKIP_MODELS", "gemini-3.8-flash").split(",") if m.strip()}
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def call(url, key, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 method="POST" if body else "GET",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def main():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        print("GEMINI_API_KEY is missing."); sys.exit(1)
    data = call("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", key)
    names = [m["name"].split("/", 1)[1] for m in data.get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    gem = [n for n in names if n.startswith("gemini") and "flash" in n
           and not any(x in n for x in ("image", "tts", "audio", "live", "embedding", "exp", "preview", "thinking"))]
    lite = sorted([n for n in gem if "lite" in n], reverse=True)
    other = sorted([n for n in gem if "lite" not in n], reverse=True)
    candidates = [n for n in lite + other if n not in SKIP]
    print("Candidate models:", ", ".join(candidates) or "(none)")
    tool = {"functionDeclarations": [{"name": "ping", "description": "Test tool.",
                                      "parameters": {"type": "object", "properties": {"x": {"type": "string"}}}}]}
    for n in candidates:
        try:
            call(f"https://generativelanguage.googleapis.com/v1beta/models/{n}:generateContent", key,
                 {"contents": [{"role": "user", "parts": [{"text": "Reply with OK."}]}], "tools": [tool]})
            print(f"  {n}: OK -> selected")
            with open(os.path.join(HERE, "model.txt"), "w") as f:
                f.write(n)
            return
        except urllib.error.HTTPError as e:
            print(f"  {n}: not usable ({e.code})")
        except Exception as e:
            print(f"  {n}: not usable ({e})")
    print("No usable model found."); sys.exit(1)


if __name__ == "__main__":
    main()
