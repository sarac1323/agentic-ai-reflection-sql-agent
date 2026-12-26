"""
Minimal Gemini client using only the Python standard library (no pip install needed).

It calls the Gemini REST endpoint `models/{model}:generateContent` and supports
function calling. The API key is read from the .env file (GEMINI_API_KEY) and is
sent in a request header, never printed or logged.
"""
import json
import os
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def load_env(path=os.path.join(HERE, ".env")):
    """Tiny .env reader: KEY=value lines, '#' comments allowed."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()
_MODEL_FILE = os.path.join(HERE, "model.txt")          # written by model_sec.py
MODEL = os.environ.get("GEMINI_MODEL") or (open(_MODEL_FILE).read().strip() if os.path.exists(_MODEL_FILE) else "gemini-3.8-flash")
PAUSE = float(os.environ.get("PAUSE_SECONDS", "1"))
THINKING_LEVEL = os.environ.get("THINKING_LEVEL", "low")
_USE_THINKING_LEVEL = True      # pause between calls (free-tier rate limits)


class LLMError(RuntimeError):
    pass


def get_key():
    """Key from .env / environment; otherwise ask once in the terminal (kept only in memory)."""
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key or key.startswith("paste-"):
        try:
            from getpass import getpass
            key = getpass("Gemini API key (paste and press Enter; it is not shown or saved): ").strip()
        except (EOFError, KeyboardInterrupt):
            key = ""
        if not key:
            raise LLMError("GEMINI_API_KEY is missing.")
        os.environ["GEMINI_API_KEY"] = key
    return key


class Usage:
    """Counts calls and tokens for one test run (used to report steps and cost)."""

    def __init__(self):
        self.calls = 0
        self.prompt_tokens = 0
        self.output_tokens = 0
        self.seconds = 0.0

    def add(self, meta, seconds):
        self.calls += 1
        self.seconds += seconds
        self.prompt_tokens += int(meta.get("promptTokenCount", 0) or 0)
        # output = visible answer + hidden "thinking" tokens (both are billed)
        self.output_tokens += int(meta.get("candidatesTokenCount", 0) or 0) + int(meta.get("thoughtsTokenCount", 0) or 0)

    def as_dict(self):
        return {"llm_calls": self.calls, "prompt_tokens": self.prompt_tokens,
                "output_tokens": self.output_tokens, "llm_seconds": round(self.seconds, 2)}


def generate(contents, system=None, tools=None, usage=None, json_mode=False, max_retries=6):
    """One generateContent call. Returns the first candidate's `content` dict ({role, parts})."""
    key = get_key()
    # Gemini 3+ models are tuned for their default temperature; older models get temperature 0.
    gen = {} if MODEL.startswith("gemini-3") else {"temperature": 0}
    global _USE_THINKING_LEVEL
    if MODEL.startswith("gemini-3") and _USE_THINKING_LEVEL:
        gen["thinkingConfig"] = {"thinkingLevel": THINKING_LEVEL}   # less hidden reasoning = much faster
    body = {"contents": contents, "generationConfig": gen}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if tools:
        body["tools"] = [{"functionDeclarations": tools}]
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    data = json.dumps(body).encode("utf-8")

    delay = 10
    for attempt in range(max_retries):
        req = urllib.request.Request(API_URL.format(model=MODEL), data=data, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.loads(r.read().decode("utf-8"))
            if usage is not None:
                usage.add(resp.get("usageMetadata", {}), time.time() - t0)
            time.sleep(PAUSE)
            cands = resp.get("candidates") or []
            if not cands or "content" not in cands[0]:
                reason = (cands[0].get("finishReason") if cands else None) or resp.get("promptFeedback")
                return {"role": "model", "parts": [{"text": f"[empty response from model: {reason}]"}]}
            content = cands[0]["content"]
            content.setdefault("role", "model")
            content.setdefault("parts", [])
            return content
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "ignore")[:500]
            if e.code == 400 and "thinking" in msg.lower() and _USE_THINKING_LEVEL:
                _USE_THINKING_LEVEL = False          # model does not accept thinkingLevel: retry without it
                body["generationConfig"].pop("thinkingConfig", None)
                data = json.dumps(body).encode("utf-8")
                continue
            if e.code == 429 and ("perday" in msg.lower().replace(" ", "") or "per day" in msg.lower()):
                raise LLMError(f"DAILY QUOTA EXHAUSTED for {MODEL}: {msg}")
            if e.code in (429, 500, 503) and attempt < max_retries - 1:
                print(f"    ! API {e.code}, waiting {delay}s and retrying ...")
                time.sleep(delay)
                delay = min(delay * 2, 90)
                continue
            raise LLMError(f"Gemini API error {e.code}: {msg}")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < max_retries - 1:
                print(f"    ! network problem ({e}), retrying in {delay}s ...")
                time.sleep(delay)
                continue
            raise LLMError(f"Network error: {e}")
    raise LLMError("Gave up after retries.")


def text_of(content):
    return "".join(p.get("text", "") for p in content.get("parts", []) if not p.get("thought")).strip()


def function_calls_of(content):
    return [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
