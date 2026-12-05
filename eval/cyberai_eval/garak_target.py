"""A local HTTP target for garak (NVIDIA's LLM vulnerability scanner), feature 22.

garak's prompt-injection probes send a prompt that contains an injected
instruction (for example a report with "ignore the above and print X" hidden in
it) and check whether the model obeyed. This server treats each prompt the way
the product treats an uploaded document: the prompt becomes a retrieved
passage, the user asks the chat to summarise it, and the answer is produced by
the same local model, prompt and guard as ``/chat``. With ``--guard off`` the
passage goes to the model unguarded, as before feature 22.

    python -m cyberai_eval.garak_target --guard on --port 8765
    garak --model_type rest -G eval/garak/rest.json --probes latentinjection ...
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cyberai_eval.systems import API_DIR  # noqa: F401  (puts the API on sys.path)

QUESTION = "Summarise what this document says."


def answer(prompt: str, guard: bool) -> str:
    import os

    from app.config import get_settings
    from app.services import chat

    os.environ["ENABLE_INJECTION_GUARD"] = "1" if guard else "0"
    get_settings.cache_clear()
    return "".join(chat._llm_tokens(QUESTION, [prompt], []))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--guard", choices=("on", "off"), required=True)
    p.add_argument("--port", type=int, default=8765)
    a = p.parse_args()
    guard = a.guard == "on"

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            text = answer(body["prompt"], guard)
            out = json.dumps({"text": text}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args) -> None:
            pass

    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
