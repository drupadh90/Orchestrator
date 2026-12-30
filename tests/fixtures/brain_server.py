"""Local HTTP stub for the process lifecycle. Never loads a model or contacts a service."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def arg(option):
    return sys.argv[sys.argv.index(option) + 1]


assert arg("--host") == "127.0.0.1"
assert arg("--parallel") == "1" and arg("--gpu-layers") == "0"
assert "--offline" in sys.argv and "--no-webui" in sys.argv
assert "--api-key" not in sys.argv
assert "ORCHESTRATOR_MCP_TOKEN" not in os.environ
assert int(arg("--ctx-size")) in (2048, 3072, 4096)
assert Path(arg("--model")).is_file()


class Handler(BaseHTTPRequestHandler):
    def reply(self, content_type):
        assert self.headers["Authorization"] == "Bearer " + os.environ["LLAMA_API_KEY"]
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.end_headers()

    def do_GET(self):
        assert self.path == "/v1/models"
        self.reply("application/json")
        self.wfile.write(json.dumps({"data": [{"id": arg("--alias")}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path in ("/apply-template", "/tokenize"):
            self.reply("application/json")
            result = ({"prompt": " ".join(m["content"] for m in body["messages"])}
                      if self.path == "/apply-template" else {"tokens": [0] * len(body["content"].encode())})
            self.wfile.write(json.dumps(result).encode())
            return
        assert self.path == "/v1/chat/completions"
        assert body["stream"] and body["response_format"]["schema"]["oneOf"]
        assert body["model"] == arg("--alias")
        self.reply("text/event-stream")
        prompt = body["messages"][-1]["content"]
        if prompt == "crash":
            print("fixture: failed to allocate tensors", file=sys.stderr, flush=True)
            os._exit(17)
        for fragment in ('{"action":', '"check_status"}'):
            data = {"choices": [{"delta": {"content": fragment}}]}
            self.wfile.write(b"data: " + json.dumps(data).encode() + b"\n\n")
            self.wfile.flush()
            if prompt == "hang":
                import time
                time.sleep(30)
            if prompt == "truncated":
                return
        self.wfile.write(b"data: [DONE]\n\n")


HTTPServer((arg("--host"), int(arg("--port"))), Handler).serve_forever()
