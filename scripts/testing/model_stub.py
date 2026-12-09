"""Deterministische Modell-Attrappe mit Ollama-Schnittstelle für die E2E-Suite (scripts/testing/e2e.sh).

Ersetzt Chat- und Embedding-Modell, damit der ganze Weg von der Quelle bis zur belegten Antwort ohne GPU und
mit gleichem Ergebnis bei jedem Lauf geprüft werden kann. Geprüft wird damit Codenas Teil (Abruf, Werkzeug-
schleife, Belege, Oberfläche), nicht die Qualität eines Modells; die misst scripts/eval_chat.py.

- Embeddings: Wortbeutel, je Wort ein gehashter Index; ähnliche Texte bekommen ähnliche Vektoren.
- Chat mit Werkzeugen: Nennt die letzte Frage Code-Namen (Großbuchstaben, z. B. BETRAG-PRUEFEN), ruft die
  Attrappe einmal `answer_context` für diese Namen auf und antwortet danach mit der ersten belegten Stelle
  (`cite`/`location`) aus dem Werkzeugergebnis. Ohne Namen oder ohne Werkzeuge antwortet sie direkt.

Nur Standardbibliothek, damit das Image keine Abhängigkeiten braucht.
"""

import hashlib
import json
import math
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIMENSION = int(os.getenv("STUB_EMBEDDING_DIMENSION", "1024"))
CHAT_MODEL = os.getenv("STUB_CHAT_MODEL", "stub-chat")
EMBED_MODEL = os.getenv("STUB_EMBED_MODEL", "stub-embed")
SYMBOL = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b|\b[A-Z][A-Z0-9]{3,}\b")
# Belegstellen heißen im Beweispaket `cite` oder `location` und können Bereiche sein (`pfad:7-12`); zitiert wird
# die erste Zeile.
CITE = re.compile(r'\\?"(?:cite|location)\\?"\s*:\s*\\?"([^"\\]+?:\d+)')
WORD = re.compile(r"[\w-]+", re.UNICODE)


def embed(text: str) -> list[float]:
    vector = [0.0] * DIMENSION
    for word in WORD.findall(text.lower()):
        index = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big") % DIMENSION
        vector[index] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def _text(content) -> str:
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def reply(request: dict) -> dict:
    """Nächste Assistentennachricht für einen /api/chat-Aufruf."""
    messages = request.get("messages") or []
    if request.get("format"):
        return {"role": "assistant", "content": "{}"}
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    question = _text(messages[last_user].get("content")) if last_user >= 0 else ""
    tool_results = [
        _text(m.get("content")) for m in messages[last_user + 1 :] if m.get("role") == "tool"
    ]
    tool_names = {tool.get("function", {}).get("name") for tool in request.get("tools") or []}
    symbols = sorted(set(SYMBOL.findall(question)))
    if symbols and not tool_results and "answer_context" in tool_names:
        call = {"function": {"name": "answer_context", "arguments": {"symbols": symbols}}}
        return {"role": "assistant", "content": "", "tool_calls": [call]}
    cites = [cite for result in tool_results for cite in CITE.findall(result)]
    if cites:
        # Nur die belegte Stelle: weitere Namen aus dem mitgeschickten Kontext wären unbelegte Behauptungen,
        # die Codenas Belegprüfung zu Recht verwirft.
        return {"role": "assistant", "content": f"Die gesuchte Stelle steht in `{cites[0]}`."}
    return {"role": "assistant", "content": "Dazu liegt kein Beleg vor."}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _send(self, body, status=200, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        if self.path.startswith("/api/tags"):
            models = [
                {"name": name, "model": name, "size": 1} for name in (CHAT_MODEL, EMBED_MODEL)
            ]
            return self._send({"models": models})
        if self.path.startswith("/api/ps"):
            return self._send({"models": []})
        if self.path.startswith("/api/version"):
            return self._send({"version": "0.0.0-stub"})
        return self._send({"status": "ok"})

    def do_POST(self):
        request = self._json()
        if self.path.startswith("/api/embed"):
            texts = request.get("input")
            texts = texts if isinstance(texts, list) else [texts or request.get("prompt") or ""]
            return self._send(
                {"model": request.get("model"), "embeddings": [embed(t) for t in texts]}
            )
        if self.path.startswith("/api/show"):
            info = {"general.architecture": "stub", "stub.context_length": 32768}
            return self._send({"model_info": info, "capabilities": ["completion", "tools"]})
        if self.path.startswith("/api/chat"):
            message = reply(request)
            with open("/tmp/last-chat.json", "w", encoding="utf-8") as handle:
                json.dump(request, handle, ensure_ascii=False, indent=1)
            # Ein Protokollsatz je Modellzug, damit ein roter E2E-Lauf zeigt, was Codena geschickt hat.
            roles = [m.get("role") for m in request.get("messages") or []]
            tools = len(request.get("tools") or [])
            kind = "tool_call" if message.get("tool_calls") else "text"
            question = next(
                (
                    _text(m.get("content"))
                    for m in reversed(request.get("messages") or [])
                    if m.get("role") == "user"
                ),
                "",
            )
            tool_text = " ".join(
                _text(m.get("content"))
                for m in request.get("messages") or []
                if m.get("role") == "tool"
            )
            print(
                json.dumps(
                    {
                        "roles": roles,
                        "tools": tools,
                        "reply": kind,
                        "message": message,
                        "tool": tool_text[:300],
                        "question": question[:600],
                    }
                )[:1600]
            )
            final = {
                "model": request.get("model"),
                "message": message,
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 1,
                "eval_count": 1,
            }
            if request.get("stream", True) is False:
                return self._send(final)
            lines = [json.dumps({"model": request.get("model"), "message": message, "done": False})]
            final["message"] = {"role": "assistant", "content": ""}
            lines.append(json.dumps(final))
            return self._send(
                ("\n".join(lines) + "\n").encode(), content_type="application/x-ndjson"
            )
        return self._send({"error": f"unbekannter Pfad {self.path}"}, status=404)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 11434), Handler).serve_forever()
